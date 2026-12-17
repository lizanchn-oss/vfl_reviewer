#!/usr/bin/env python3
"""VFL with one persistent OpenCode ACP worker or compatible isolated runs. No direct model API."""
import argparse
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

import vfl_batch as batch
import vfl_batch_store as store
from vfl_batch import Failure, writer_lock
from vfl_data import connect, digest, get, guard, js, write_json
from vfl_packets import strict_loads, byte_limit, settings
from vfl_acp import Pipe
from vfl_sessions import Sessions

AGENT='vfl-auditor'
ASSETS=Path(__file__).resolve().parents[1]/'assets'
WORKER=Path('.opencode/agents')/(AGENT+'.md')
MODEL_RX=r'[A-Za-z0-9_][A-Za-z0-9._-]*/[A-Za-z0-9_][A-Za-z0-9._:+/-]*'
LIMIT=4*1024*1024


def launch(argv, data=b'', timeout=15):
    env=dict(os.environ,VFL_WORKER_ACTIVE='1')
    if os.name=='posix':
        env['PWD']=str(Path.cwd())
    for key in ('VFL_API_KEY','VFL_API_URL'):
        env.pop(key,None)
    try:
        with subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              env=env,start_new_session=os.name=='posix',shell=False) as child:
            try:
                out,err=child.communicate(data,timeout=timeout)
            except (subprocess.TimeoutExpired,KeyboardInterrupt) as exc:
                try:
                    if os.name=='posix':
                        os.killpg(child.pid,signal.SIGKILL)
                    else:
                        child.kill()
                except ProcessLookupError:
                    pass
                if isinstance(exc,KeyboardInterrupt):
                    raise
                raise Failure('cli_timeout') from None
    except OSError:
        raise Failure('cli_unavailable') from None
    # Never echo raw CLI events, server diagnostics or prompts to the parent.
    if len(out)>LIMIT or len(err)>LIMIT:
        raise Failure('cli_output_too_large')
    if re.search(rb'falling back|agent.{0,80}(?:not found|unknown|not available)|unknown agent',err,re.I):
        raise Failure('worker_not_selected')
    if child.returncode:
        if too_long(err[:4096].decode('utf-8','replace')):
            raise Failure('length')
        raise Failure('cli_exit_'+str(child.returncode))
    try:
        return out.decode('utf-8-sig')
    except UnicodeError:
        raise Failure('cli_invalid_utf8') from None


def too_long(text):
    return bool(re.search(r'context.length.exceeded|context window.{0,40}(?:exceed|too (?:long|large))|'
                          r'too many tokens|prompt.{0,30}too long|上下文.{0,10}超',text,re.I))


def check_cli(executable):
    exe=shutil.which(executable)
    if not exe:
        raise Failure('opencode_not_found')
    version=launch([exe,'--version']).strip()
    match=re.search(r'\b(v?([12])\.\d+\.\d+)\b',version)
    if not match:
        raise Failure('unsupported_version')
    template=ASSETS/('worker-v'+match[2]+'.md')
    if not WORKER.is_file() or WORKER.read_text(encoding='utf-8')!=template.read_text(encoding='utf-8'):
        raise Failure('install_project_worker_v'+match[2])
    return exe,match[1]


def check_run(exe):
    help_text=launch([exe,'run','--help'])
    if not all(option in help_text for option in ('--format','--model','--agent')):
        raise Failure('cli_flags_not_supported')


def events(raw):
    """Accept only single-session, plain-text JSONL output. Ignore reasoning."""
    session=None
    texts=[]
    tokens={}
    finished=None
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            event=strict_loads(line)
        except ValueError:
            raise Failure('cli_not_jsonl') from None
        if not isinstance(event,dict) or not isinstance(event.get('part',{}),dict):
            raise Failure('unsupported_event')
        typ=event.get('type')
        part=event.get('part',{})
        if typ=='error':
            raise Failure('length' if too_long(line) else 'cli_error')
        if typ in ('tool_use','tool_call','tool_result','permission','permission_asked'):
            raise Failure('unexpected_tool')
        if typ not in ('text','step_start','step_finish','reasoning'):
            raise Failure('unsupported_event')
        for sid in (event.get('sessionID'),part.get('sessionID')):
            if sid is not None:
                if not isinstance(sid,str) or not sid or (session and sid!=session):
                    raise Failure('mixed_session')
                session=sid
        if typ=='text':
            if not isinstance(part.get('text'),str):
                raise Failure('unsupported_text')
            texts.append(part['text'])
        if typ=='step_finish':
            finished=part.get('reason')
            if finished in ('length','max_tokens'):
                raise Failure('length')
            if finished not in ('stop',None):
                raise Failure('cli_unexpected_finish')
            if isinstance(part.get('tokens'),dict):
                tokens=part['tokens']
    if not session or not texts:
        raise Failure('missing_session_or_text')
    return session,dict(choices=[dict(finish_reason='stop',message=dict(content=''.join(texts)))],
                        usage=dict(prompt_tokens=tokens.get('input'),completion_tokens=tokens.get('output')))


class Client:
    def __init__(self,exe,model,timeout,db=None):
        self.argv=[exe,'run','--format','json','--model',model,'--agent',AGENT]
        self.timeout=timeout
        self.db=db
        self.seen=set()
        if db is not None:
            with db:
                db.execute('''CREATE TABLE IF NOT EXISTS cli_sessions
                    (hash TEXT PRIMARY KEY, batch TEXT, at REAL, stdin_bytes INTEGER)''')

    def send(self,payload,ident):
        session,result=events(launch(self.argv,payload,self.timeout))
        key=digest(session)
        if key in self.seen:
            raise Failure('session_reused')
        self.seen.add(key)
        if self.db is not None:
            try:
                with self.db:
                    self.db.execute('INSERT INTO cli_sessions VALUES(?,?,?,?)',(key,ident,time.time(),len(payload)))
            except sqlite3.IntegrityError:
                raise Failure('session_reused') from None
        return result

    def probe(self):
        for _ in range(2):
            expected={'probe':secrets.token_hex(8)}
            payload=('自检。不要使用工具。只输出以下 JSON 对象，逐字保留随机值。\n'+js(expected)).encode()
            try:
                actual=batch.decode(self.send(payload,'probe'))
            except (ValueError,KeyError,TypeError,IndexError,AttributeError):
                raise Failure('probe_invalid_json') from None
            if actual!=expected:
                raise Failure('probe_mismatch')

    def __call__(self,body,profile):
        system,user=body['messages']
        payload=(system['content']+'\n'+user['content']).encode()
        if len(payload)>byte_limit(profile):
            raise Failure('length')
        return self.send(payload,strict_loads(user['content'])['batch'])


def model_id(value):
    if not value or len(value)>155 or not re.fullmatch(MODEL_RX,value):
        raise Failure('set_approved_provider_and_model')
    return value


@contextmanager
def worker(args,exe,model,p,db,summary):
    pipe=cli=None
    try:
        if args.transport!='run':
            try:
                pipe=Pipe(exe,p['timeout'])
                pipe.initialize()
                cli=Sessions(pipe,model,AGENT,p,db,args.turns)
                cli.probe()
            except Failure as exc:
                if (args.transport!='auto' or (cli and cli.calls) or str(exc) not in ('acp_closed','acp_start_failed',
                        'acp_unsupported','acp_options_unsupported') or
                        (db is not None and db.execute("SELECT 1 FROM batches WHERE origin='opencode-acp'").fetchone())):
                    raise
                if pipe:
                    pipe.close()
                    pipe=None
                summary['fallback']=str(exc)
            else:
                summary.update(transport='acp',worker_processes=1,probe_calls=2,semantic_probe=True)
                try:
                    yield cli
                finally:
                    summary.update(process_prompts=cli.calls,sessions_started=len(cli.seen))
                return
        check_run(exe)
        cli=Client(exe,model,p['timeout'],db)
        cli.probe()
        summary.update(transport='run',probe_calls=2,semantic_probe=False)
        yield cli
        summary['worker_processes']=summary.get('calls',0)+2
    finally:
        if pipe:
            pipe.close()


def pending_checks(db):
    return (db.execute("SELECT 1 FROM sqlite_master WHERE name='acp_samples'").fetchone() and
            db.execute("SELECT 1 FROM acp_samples WHERE answer IS NULL").fetchone())


def review(args):
    run=args.run.resolve()
    source=args.source.resolve() if args.source else None
    model=model_id(args.model)
    tag='cli:opencode:'+model
    with writer_lock(run):
        if not (run/'state.sqlite3').is_file():
            if not source:
                raise Failure('source_required_for_new_run')
            layout=store.prepare(run,source)
            if not layout['auto_core_layout_confirmed'] and not args.mapping:
                return dict(stop='layout_needs_confirmation',**layout)
        with closing(connect(run)) as db:
            src=guard(db,run)
            if not Path(src['original_path']).is_file():
                raise Failure('original_missing_check_path')
            if source and Path(src['original_path']).resolve()!=source:
                raise Failure('different_source_use_new_run')
            if not get(db,'batch_plan'):
                if not (args.mapping or run/'mapping.confirmed.json').is_file():
                    raise Failure('layout_needs_confirmation')
                def read(path):
                    return strict_loads(path.read_text(encoding='utf-8-sig')) if path else None
                profile=read(args.profile or ASSETS/'glm-200k-16k.json')
                if not isinstance(profile,dict) or profile.get('model','offline') not in ('offline',tag,model):
                    raise Failure('profile_model_mismatch')
                store.plan(db,run,{**profile,'model':tag},args.mapping,read(args.aliases),args.reuse)
            elif any((args.mapping,args.profile,args.aliases,args.reuse)):
                raise Failure('resume_without_plan_options')
            cfg=store.verify(db,run)
            if cfg['profile']['model']!=tag:
                raise Failure('different_model_or_mode_use_new_run')
            result=dict(calls=0,stop=None)
            stage='queue'
            if store.job(db,cfg) or pending_checks(db):
                try:
                    stage='doctor'
                    exe,version=check_cli(args.exe)
                    result['cli_version']=version
                    stage='probe'
                    if args.transport=='run' and pending_checks(db):
                        raise Failure('resume_pending_checks_with_acp')
                    with worker(args,exe,model,cfg['profile'],db,result) as cli:
                        stage='review'
                        acp=result['transport']=='acp'
                        result.update(batch.run_queue(db,run,cfg,args.limit,cli,'opencode-acp' if acp else 'opencode'))
                        if acp and not result['stop'] and not store.job(db,cfg) and pending_checks(db):
                            stage='audit'
                            left=args.limit-result['calls'] if args.limit else None
                            result['audited_now']=cli.audit(run,left)
                except Failure as exc:
                    result['stop']=str(exc)
                except KeyboardInterrupt:
                    result['stop']='interrupted'
            result.update(store.status(db,cfg))
            if not result['stop'] and result['batches'].get('blocked') and not result['batches'].get('pending'):
                result['stop']='blocked_units'
            result['stage']=stage
            result['run']=str(run)
            if result['stop'] or not result['batches'].get('pending') or args.report:
                out=run/'report'
                result.update(batch.export_report(db,run,out))
                batch.audit_files(db,out)
            write_json(run/'last-dispatch.json',result)
            return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    for mode in ('doctor','probe','review'):
        q=sub.add_parser(mode)
        q.add_argument('--exe',default='opencode')
        q.add_argument('--transport',choices=('auto','acp','run'),default='auto')
        q.add_argument('--turns',type=int,choices=range(1,13),default=6)
        if mode!='doctor':
            q.add_argument('--model',default=os.environ.get('VFL_OPENCODE_MODEL'))
        if mode=='review':
            q.add_argument('--run',required=True,type=Path)
            for key in ('source','mapping','profile','aliases','reuse'):
                q.add_argument('--'+key,type=Path)
            q.add_argument('--limit',type=int,default=1,help='real packet attempts, 0 drains queue')
            q.add_argument('--report',action='store_true',help='also export when pausing at limit')
    args=p.parse_args()
    try:
        if os.getenv('VFL_WORKER_ACTIVE'):
            raise Failure('nested_worker_forbidden')
        if args.command=='review':
            if args.limit<0:
                raise Failure('invalid_limit')
            result=review(args)
        else:
            exe,version=check_cli(args.exe)
            result=dict(cli_version=version,worker=AGENT,model_calls=0)
            if args.command=='doctor':
                try:
                    help_text=launch([exe,'acp','--help'])
                    result['acp_help']='acp' in help_text.lower()
                except Failure:
                    result['acp_help']=False
                if args.transport=='run' or (args.transport=='auto' and not result['acp_help']):
                    check_run(exe)
                    result['run_flags']=True
            if args.command=='probe':
                profile=settings(strict_loads((ASSETS/'glm-200k-16k.json').read_text(encoding='utf-8')))
                with worker(args,exe,model_id(args.model),profile,None,result):
                    result.update(model_calls=2,distinct_sessions=True,workbook_read=False)
    except (Failure,OSError,sqlite3.Error,ValueError,KeyError,TypeError) as exc:
        result=dict(stop=str(exc) if isinstance(exc,(Failure,ValueError)) else type(exc).__name__,stage=args.command)
    print(js(result))
    return 2 if result.get('stop') else 0


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
