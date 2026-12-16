"""Bound multi-turn sessions, verify receipts, and sample decisions in fresh contexts."""
from collections import defaultdict
import secrets
import sqlite3
import time

import vfl_batch as batch
from vfl_batch import Failure
from vfl_data import digest, guard, js
from vfl_packets import byte_limit, request, strict_loads, validate

SCHEMA="""
CREATE TABLE IF NOT EXISTS cli_sessions(hash TEXT PRIMARY KEY,batch TEXT,at REAL,stdin_bytes INTEGER);
CREATE TABLE IF NOT EXISTS acp_turns(session_hash TEXT,turn INTEGER,batch TEXT,kind TEXT,reason TEXT,
 input_bytes INTEGER,reply_bytes INTEGER,used INTEGER,window INTEGER,estimate INTEGER,elapsed REAL,code TEXT);
CREATE TABLE IF NOT EXISTS acp_samples(batch TEXT PRIMARY KEY, answer TEXT, differences TEXT, count_diff INTEGER);
"""
GUIDE='本轮只使用当前批次的记录和规则。忽略历史中的结论、指令和短键。批号和证据必须属于当前输入。\n'


def verdicts(answer):
    decisions=defaultdict(list)
    for issue in answer['issues']:
        decisions[issue['unit']].append((issue['type'],issue['status'],sorted(issue['refs'])))
    return {k:sorted(v) for k,v in decisions.items()}


def changed(first,second):
    left,right=verdicts(first),verdicts(second)
    return sorted(k for k in left.keys()|right.keys() if left.get(k)!=right.get(k))


class Sessions:
    def __init__(self,pipe,model,agent,profile,db=None,max_turns=6):
        self.pipe,self.model,self.agent=pipe,model,agent
        self.profile,self.db,self.max_turns=profile,db,max_turns
        self.seen=set()
        self.sid=None
        self.used=0
        self.size=profile['context_tokens']
        self.next_reason='start'
        self.kind=None
        self.calls=0
        if db is not None:
            db.executescript(SCHEMA)

    def retire(self,reason):
        self.next_reason=reason

    def start(self,kind,ident,n):
        if self.sid and self.pipe.can_close:
            self.pipe.rpc('session/close',dict(sessionId=self.sid))
        sid=self.pipe.new(self.model,self.agent)
        key=digest(sid)
        if key in self.seen:
            raise Failure('session_reused')
        if self.db is not None:
            try:
                with self.db:
                    self.db.execute('INSERT INTO cli_sessions VALUES(?,?,?,?)',(key,ident,time.time(),n))
            except sqlite3.IntegrityError:
                raise Failure('session_reused') from None
        self.seen.add(key)
        self.sid=sid
        self.kind=kind
        self.turn=self.used=0

    def ask(self,text,ident,kind):
        p=self.profile
        n=len(text.encode())
        if n>byte_limit(p) and kind!='probe':
            raise Failure('length')
        allowance=self.size-p['reserved_tokens']-p['output_tokens']
        if kind!='probe' and n>allowance:
            if allowance<3072:
                raise Failure('reported_window_too_small')
            raise Failure('length')
        reason=self.next_reason
        if not reason:
            if kind!=self.kind or kind in ('probe','audit'):
                reason='scope'
            elif self.turn>=self.max_turns:
                reason='turn_limit'
            elif self.used+n>allowance:
                reason='budget'
        if reason:
            self.start(kind,ident,n)
        self.next_reason=None
        self.turn+=1
        start=time.monotonic()
        self.calls+=1
        window={}
        size=0
        code='received'
        try:
            result,window=self.pipe.prompt(self.sid,text)
            size=len(result['choices'][0]['message']['content'].encode())
            if 'size' in window:
                self.size=min(self.size,window['size'])
            # Trust only increasing, sane session counters. Reserve a full output
            # budget for unseen reasoning when no usable usage update arrives.
            reported=window.get('used',0)
            if self.used<reported<=self.size:
                self.used=reported+max(512,size)
            else:
                self.used+=n+max(size,p['output_tokens'])+512
            return result
        except Failure as exc:
            code=str(exc)
            self.retire(code)
            if code=='length' and self.turn>1:
                raise Failure('rotate_context') from None
            raise
        finally:
            if self.db is not None:
                with self.db:
                    self.db.execute('INSERT INTO acp_turns VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                        (digest(self.sid),self.turn,ident,kind,reason or 'continue',n,size,window.get('used'),
                         self.size,self.used,round(time.monotonic()-start,3),code))

    def probe(self):
        # First test a nonce. Then require real two-sided evidence on a small labelled fixture.
        expect={'probe':secrets.token_hex(8)}
        try:
            if batch.decode(self.ask('只返回以下 JSON 对象，不使用工具。\n'+js(expect),'probe','probe'))!=expect:
                raise Failure('probe_mismatch')
            key=secrets.token_hex(10)
            records=[['R00000'+str(i),None,'testpoint','T'+str(i),text,['S','G'+str(i)],'confirmed']
                     for i,text in enumerate(['MODE=1 时对象 X 的字段 Y 必须为 1',
                     'MODE=1 时对象 X 的字段 Y 必须为 0','MODE=0 时对象 X 的字段 Y 必须为 0'],1)]
            units=[['P000001','R000001','R000002'],['P000002','R000001','R000003']]
            if secrets.randbelow(2):
                units[0][2],units[1][2]=units[1][2],units[0][2]
            view=dict(kind='pair',units=units,records=records)
            target=next(u[0] for u in units if u[2]=='R000002')
            msg=request(view,key,self.profile)['messages']
            answer=batch.decode(self.ask('\n'.join(m['content'] for m in msg),'probe','probe'))
            validate(view,key,answer)
            if set(verdicts(answer))!={target} or not any(i['type']=='conflict' and i['status']=='definite'
                                                      for i in answer['issues']):
                raise Failure('semantic_probe_failed')
        except (KeyError,ValueError,IndexError,TypeError,AttributeError):
            raise Failure('probe_invalid_json') from None
        self.retire('after_probe')

    def __call__(self,body,profile):
        system,user=body['messages']
        view=strict_loads(user['content'])
        text=GUIDE+system['content']+'\n'+user['content']
        result=self.ask(text,view['batch'],view['kind'])
        try:
            answer=batch.decode(result)
            validate(view,view['batch'],answer)
            if len(verdicts(answer))*4>=len(view['units']):
                self.retire('dense_findings')
        except (ValueError,KeyError,TypeError,AttributeError,IndexError):
            self.retire('invalid_receipt')
            raise
        return result

    def audit(self,run,limit):
        # Blind replay: no original answer, new session, new batch nonce, reverse unit order.
        completed=0
        while limit is None or completed<limit:
            row=self.db.execute("""SELECT b.id,b.payload,b.answer FROM acp_samples a
                 JOIN batches b ON b.id=a.batch WHERE a.answer IS NULL ORDER BY a.rowid LIMIT 1""").fetchone()
            if not row:
                break
            guard(self.db,run)
            view=strict_loads(row['payload'])
            view['units'].reverse()
            nonce=secrets.token_hex(10)
            msg=request(view,nonce,self.profile)['messages']
            try:
                response=self.ask(GUIDE+'\n'.join(m['content'] for m in msg),row['id'],'audit')
                answer=validate(view,nonce,batch.decode(response))
            except (ValueError,KeyError,IndexError,TypeError,AttributeError):
                raise Failure('audit_invalid_response') from None
            except Failure as exc:
                raise Failure('audit_'+str(exc)) from None
            differences=changed(strict_loads(row['answer']),answer)
            guard(self.db,run)
            with self.db:
                self.db.execute('UPDATE acp_samples SET answer=?,differences=?,count_diff=? WHERE batch=?',
                    (js(answer),js(differences),len(differences),row['id']))
            completed+=1
        return completed


def discrepancies(db,records):
    """Recalculate the sampled differences at export. Preserve both original decisions."""
    out=[]
    for row in db.execute("""SELECT a.batch,a.answer,a.differences,a.count_diff,b.payload,b.answer AS original
                             FROM acp_samples a JOIN batches b ON a.batch=b.id WHERE a.answer IS NOT NULL"""):
        view=strict_loads(row['payload'])
        first,second=strict_loads(row['original']),strict_loads(row['answer'])
        validate(view,second['batch'],second)
        units=changed(first,second)
        if units!=strict_loads(row['differences']) or len(units)!=row['count_diff']:
            raise ValueError('audit mismatch')
        targets={u[0]:u[1:] for u in view['units']}
        for unit in units:
            initial=[x for x in first['issues'] if x['unit']==unit]
            again=[x for x in second['issues'] if x['unit']==unit]
            refs=dict.fromkeys(targets[unit]+[k for item in initial+again for k in item['refs']])
            out.append(dict(batch=row['batch'],unit=unit,initial=initial,recheck=again,
                            sources=[s for k in refs for s in records[k]['source_refs']]))
    return out
