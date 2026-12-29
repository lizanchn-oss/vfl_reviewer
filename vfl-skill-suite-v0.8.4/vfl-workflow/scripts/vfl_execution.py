"""Bound execution cost independently from frozen logical batches and audit selection."""
from collections import Counter
import json,math,os,re,time
from vfl_data import digest,js
from vfl_objects import arrange
from vfl_packets import SYSTEM,identity

# These published 0.7.0 rule hashes reproduce its tie-break only. They are NEVER
# used for the live integrity guard or for accepting a previous receipt.
LEGACY_RULES={'/':'dd77f12714784a6f5481b56ab27a3b7741e762d8767d81bb7c91fc8997821753',
              '\\':'a0a2ddb36bf6c8124bff322ac49dc21490a72542e9d09fe55030946ad5e4f69d'}


def audit_seed(opts,profile,aliases,legacy_chunk):
    legacy=dict(opts,chunk=legacy_chunk)
    legacy.pop('worker_check',None)
    legacy.pop('short_packets',None)
    for key in ('auto_parallel','launch_per_minute','start_cap','level','adaptive_memory','delivery','probe_reused'):
        legacy.pop(key,None)
    prior=digest(['0.7.0',LEGACY_RULES[os.sep],SYSTEM,profile['model'],aliases,profile['output_tokens']])
    return digest([prior,legacy])


def slices(view,phase,short=False,ceiling=None):
    """Preserve all units; balance the final two slices rather than leaving a tiny tail."""
    units=arrange(view)
    rows={r[0]:r for r in view['records']}
    cost=[]
    for _,*keys in units:
        evidence=[rows[k] for k in keys]
        texts=[r[4] for r in evidence]
        length=sum(len(t.encode('utf-8')) for t in texts)
        branches=len({r[1] for r in evidence})
        clauses=sum(len(re.findall(r'&&|\|\||\b(?:if|when|unless|except)\b|当|除非|否则|且|或|!=|>=|<=',t,re.I)) for t in texts)
        cost.append(10+min(length//100,12)+min(clauses,6)+3*(branches>1)+7*any(not t.strip() for t in texts))
    difficult=sum(cost)>=len(units)*19
    limit=(64 if difficult else 96) if phase=='audit' or view['kind']=='local' else (96 if difficult else 144)
    if not short and phase=='review' and not difficult:
        # Sparse, short comparisons can share a worker. Dense or missing evidence keeps
        # the previous limit. Limit the worst member as well as the average.
        easy=max(cost)<=22 and sum(cost)<=len(cost)*17 and all(r[4].strip() for r in rows.values())
        if easy:
            limit=128 if view['kind']=='local' else 200
        elif view['kind']=='pair' and max(cost)<=25:
            limit=160
    if ceiling:limit=min(limit,ceiling)
    count=math.ceil(len(units)/limit)
    if phase=='audit':
        units=units[::-1]
        cost=cost[::-1]
    for i in range(count):
        a,b=(i*len(units))//count,((i+1)*len(units))//count
        yield [u[0] for u in units[a:b]],sum(cost[a:b])


def schedule(db,batch,phase,view):
    from vfl_data import get
    cfg=get(db,'batch_plan')
    view=dict(view,names=cfg.get('object_names',{}))
    short=cfg['native'].get('short_packets',False)
    for ids,score in slices(view,phase,short):
        db.execute("INSERT INTO work(batch,phase,ids,attempt,priority,ready_ns) VALUES(?,?,?,0,?,?)",
                   (batch,phase,js(ids),score,time.time_ns()))


def plan(db,cfg):
    seed=cfg['native']['audit_seed']
    for k,kind,raw in db.execute("SELECT id,kind,payload FROM batches WHERE state='pending' ORDER BY rowid"):
        view=json.loads(raw)
        rank=digest([kind,identity(view,seed)])
        db.execute('INSERT INTO audit_rank VALUES(?,?)',(k,rank))
        schedule(db,k,'review',view)


def select_audit(db,level='deep'):
    """Pipeline eligible controls; score each kind only once it has settled."""
    def add(k,method,early=False):
        if db.execute('SELECT 1 FROM audit_selection WHERE batch=?',(k,)).fetchone():
            db.execute('UPDATE audit_selection SET method=? WHERE batch=?',(method,k))
            return
        db.execute('INSERT INTO audit_selection VALUES(?,?,?)',(k,method,int(early)))
        db.execute('INSERT INTO acp_samples(batch) VALUES(?)',(k,))
        view=json.loads(db.execute('SELECT payload FROM batches WHERE id=?',(k,)).fetchone()[0])
        schedule(db,k,'audit',view)
    if level=='light':
        return
    if level=='medium':
        if db.execute("SELECT 1 FROM audit_selection").fetchone() or db.execute(
            "SELECT 1 FROM batches WHERE state!='done'").fetchone():
            return
        from vfl_levels import visible
        risks=[]
        for batch,raw,rank in db.execute("SELECT id,answer,rank FROM batches JOIN audit_rank ON batch=id"):
            score=sum(4 if i['type']=='conflict' else 2 if i['status']=='definite' else 1
                      for i in json.loads(raw)['issues'] if visible(level,i))
            if score:risks.append((score,rank,batch))
        if risks:add(max(risks)[2],'risk')
        return
    for kind in ('local','pair'):
        if db.execute('SELECT 1 FROM audit_sealed WHERE kind=?',(kind,)).fetchone():
            continue
        pending=db.execute("""SELECT 1 FROM work w JOIN batches b ON w.batch=b.id
            WHERE b.kind=? AND w.phase='review' AND w.state IN ('active','ready','isolated') LIMIT 1""",(kind,)).fetchone()
        if pending:
            # With >=2 slots, the top blind hash must win either the first risk draw
            # or the following blind draw. No future score can change inclusion.
            done=db.execute("SELECT count(*) FROM batches WHERE kind=? AND state='done'",(kind,)).fetchone()[0]
            if done>20:
                top=db.execute("""SELECT b.id,b.state FROM audit_rank r JOIN batches b ON b.id=r.batch
                                   WHERE b.kind=? ORDER BY r.rank DESC LIMIT 1""",(kind,)).fetchone()
                if top and top[1]=='done':
                    add(top[0],'blind',True)
            continue
        scores={}
        ranks={}
        for k,raw,rank in db.execute("""SELECT b.id,b.answer,r.rank FROM batches b JOIN audit_rank r ON r.batch=b.id
                                        WHERE b.kind=? AND b.state='done'""",(kind,)):
            ranks[k]=rank
            scores[k]=sum(4 if f['type']=='conflict' else 2 if f['status']=='definite' else 1
                          for f in json.loads(raw)['issues'])
        for i in range((len(scores)+19)//20):
            risk=i%2==0 and max(scores.values())>0
            k=max(scores,key=lambda ident:(scores[ident] if risk else 0,ranks[ident]))
            add(k,'risk' if risk else 'blind')
            del scores[k]
        db.execute('INSERT INTO audit_sealed VALUES(?)',(kind,))


def distribute(items,opts,profile,width,phase):
    """Group small repairs without stacking several long packets on the same worker."""
    picked={}
    slots=[]
    ceiling=profile['context_tokens']-profile['reserved_tokens']
    limit=96 if phase=='audit' else 144 if opts.get('short_packets') else 200
    limit=min(limit,opts.get('unit_cap',limit))
    per=opts['packets']
    # With one or two packets left over, put longer jobs first so that
    # remaining short packets can share a slot with the same kind.
    close_tail=(phase=='review' and opts.get('delivery')=='sync' and opts.get('rows',0)>350
                and width<len(items)<=width+2 and per>=2 and all(not item[4] for item in items))
    if close_tail:
        items=sorted(items,key=lambda item:-item[3])
    combined=min(limit,160 if close_tail else 144)
    protected=opts.get('unbundled',set())
    reserved=set()
    for ident,kind,bytes_,units,retry in items:
        if bytes_>ceiling or (units>limit and not retry):
            continue
        choices=[i for i,(n,size,count,typ,repair) in enumerate(slots)
                 if i not in reserved and ident not in protected and count<per and typ==kind and size+bytes_<=ceiling and n+units<=combined
                 and (phase!='audit' or (retry and repair))]
        # Only bundle short fixes early. Do not block independent long jobs.
        small=[i for i in choices if slots[i][4] and slots[i][0]+units<=64]
        merge=retry and units<=32 and bool(small)
        if merge:
            choices=small
        if phase=='review' and not retry and not opts.get('short_packets') and units<=48:
            merge=any(not slots[i][4] and slots[i][0]+units<=128 for i in choices)
        if len(slots)<width and not merge:
            i=len(slots)
            slots.append([0,0,0,kind,retry])
        elif choices:
            i=min(choices,key=lambda j:(slots[j][0],slots[j][1]))
        else:
            continue
        slots[i][0]+=units
        slots[i][1]+=bytes_
        slots[i][2]+=1
        if ident in protected:reserved.add(i)
        picked[ident]=i
    return picked
