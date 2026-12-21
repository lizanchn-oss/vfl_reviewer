#!/usr/bin/env python3
"""VFL 0.7.2. Local first. Only run-api contacts an explicitly configured endpoint."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from contextlib import closing, contextmanager, nullcontext
import urllib.error
import urllib.parse
import urllib.request

import vfl_batch_store as store
from vfl_packets import DEFAULT, strict_loads, request, byte_limit, validate
from vfl_data import connect, guard, js, write_json, load_records
from vfl_jobs import export_report


class Failure(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call_api(body, profile):
    url=os.environ.get('VFL_API_URL','')
    parts=urllib.parse.urlsplit(url)
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise Failure('set_VFL_API_URL_to_full_endpoint_without_credentials_or_query')
    if not (parts.scheme=='https' or (parts.scheme=='http' and parts.hostname in ('127.0.0.1','::1','localhost'))):
        raise Failure('use_https_or_localhost')
    headers={'Content-Type':'application/json'}
    if os.environ.get('VFL_API_KEY'):
        headers['Authorization']='Bearer '+os.environ['VFL_API_KEY']
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    req=urllib.request.Request(url,data=js(body).encode('utf-8'),headers=headers,method='POST')
    try:
        with client.open(req,timeout=profile['timeout']) as response:
            data=response.read(4*1024*1024+1)
            if len(data)>4*1024*1024:
                raise Failure('length')
            return strict_loads(data.decode('utf-8'))
    except urllib.error.HTTPError as exc:
        with exc:
            msg=exc.read(4096).decode('utf-8',errors='replace')
        if exc.code==413 or (exc.code in (400,422) and re.search(
                r'context.length|context.window|model.len|too many tokens|prompt.{0,20}too long|上下文.{0,10}超',msg,re.I)):
            raise Failure('length') from None
        raise Failure('http_'+str(exc.code)) from None
    except OSError:
        raise Failure('transport_error') from None


def decode(response):
    choice=response['choices'][0]
    if choice.get('finish_reason') in ('length','max_tokens'):
        raise Failure('length')
    if choice.get('finish_reason')!='stop':
        raise Failure('unexpected_finish')
    text=choice['message']['content'].strip()
    match=re.fullmatch(r'```(?:json)?\s*(.*?)\s*```',text,re.S)
    return strict_loads(match[1] if match else text)


def run_api(db,run,cfg,limit,send=call_api):
    if cfg['profile']['model'].startswith('cli:'):
        raise ValueError('CLI plans cannot send requests via API')
    return run_queue(db,run,cfg,limit,send,'api')


def run_queue(db,run,cfg,limit,send,origin):
    p=cfg['profile']
    if p['model']=='offline':
        raise ValueError('specify a model identifier in profile before plan')
    calls=0
    stop=None
    consecutive_overflows=0
    while not limit or calls<limit:
        item=store.job(db,cfg)
        if not item:
            break
        body=request(item['view'],item['id'],p)
        if len(js(body).encode())>byte_limit(p):
            store.split(db,cfg,item['id'],'preflight_size')
            continue
        for attempt in range(p['retries']+1):
            if limit and calls>=limit:
                break
            guard(db,run)
            started=time.monotonic()
            usage={}
            code='ok'
            calls+=1
            try:
                response=send(body,p)
                if isinstance(response.get('usage'),dict):
                    usage=response['usage']
                answer=decode(response)
                validate(item['view'],item['id'],answer)
            except Failure as exc:
                code=str(exc)
            except (ValueError,KeyError,TypeError,IndexError,AttributeError):
                code='invalid_response'
            def number(k):
                n=usage.get(k)
                return n if type(n) is int and 0<=n<10**10 else None
            with db:
                db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?)',(item['id'],time.time(),code,
                    number('prompt_tokens'),number('completion_tokens'),round(time.monotonic()-started,3)))
            if code=='ok':
                consecutive_overflows=0
                guard(db,run)
                store.submit(db,cfg,answer,origin)
                break
            if code=='rotate_context':
                # Re-issue the unchanged packet once in a fresh session. A fresh
                # overflow is reported as length and split by the normal path.
                break
            if code=='length':
                store.split(db,cfg,item['id'],code)
                consecutive_overflows+=1
                if consecutive_overflows>=3:
                    stop='repeated_length_check_service_limits'
                break
            if code in ('invalid_response','transport_error','http_429','http_500','http_502','http_503','http_504') and attempt<p['retries']:
                if not limit or calls<limit:
                    time.sleep(min(8,2**attempt))
                    continue
            stop=code
            break
        if stop:
            break
    return dict(calls=calls,stop=stop,**store.status(db,cfg))


def export_job(db,run,cfg):
    item=store.job(db,cfg)
    if not item:
        return dict(pending=False,**store.status(db,cfg))
    task=run/'outbox'/(item['id']+'.json')
    write_json(task,request(item['view'],item['id'],cfg['profile']))
    return dict(batch=item['id'],kind=item['kind'],items=item['units'],request_bytes=item['bytes'],
                file=str(task),next='Review only messages in a fresh context, save response JSON, submit')


def audit_files(db,out):
    # Stream detail to disk, never print the entire candidate ledger.
    with (out/'coverage.jsonl').open('w',encoding='utf-8') as fd:
        for row in db.execute("SELECT id,kind,state,payload,answer,origin,error FROM batches WHERE state!='split'"):
            packet=json.loads(row['payload'])
            issues=collections_by_unit(json.loads(row['answer'])['issues']) if row['answer'] else {}
            for unit,*keys in packet['units']:
                fd.write(js(dict(batch=row['id'],kind=row['kind'],unit=unit,keys=keys,
                     state=row['state'],origin=row['origin'],error=row['error'],issues=issues.get(unit,[])))+'\n')
    with (out/'retrieval-limits.jsonl').open('w',encoding='utf-8') as fd:
        for row in db.execute('SELECT data FROM gaps'):
            fd.write(row[0]+'\n')
    with (out/'links.jsonl').open('w',encoding='utf-8') as fd:
        for u,a,b,lanes in db.execute('SELECT * FROM links'):
            fd.write(js(dict(unit=u,keys=[a,b],lanes=json.loads(lanes)))+'\n')
    with (out/'calls.jsonl').open('w',encoding='utf-8') as fd:
        for r in db.execute("SELECT * FROM calls"):
            fd.write(js(dict(r))+'\n')
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cli_sessions'").fetchone():
        with (out/'cli-sessions.jsonl').open('w',encoding='utf-8') as fd:
            for row in db.execute('SELECT * FROM cli_sessions ORDER BY rowid'):
                fd.write(js(dict(row))+'\n')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='acp_samples'").fetchone():
        native=db.execute("SELECT 1 FROM sqlite_master WHERE name='native_tickets'").fetchone()
        if native:
            from vfl_parallel import waves
            import vfl_queue
            vfl_queue.export(db,out)
            with (out/'native-memory.jsonl').open('w',encoding='utf-8') as fd:
                for data, in db.execute('SELECT data FROM native_memory ORDER BY id'):
                    fd.write(data+'\n')
            with (out/'native-waves.jsonl').open('w',encoding='utf-8') as fd:
                for wave in waves(db):
                    fd.write(js(wave)+'\n')
        ledger=('native-tickets','SELECT * FROM native_tickets ORDER BY rowid') if native else ('acp-turns','SELECT * FROM acp_turns ORDER BY rowid')
        for name,query in [ledger,
                           ('rechecks','SELECT a.*,b.answer AS original FROM acp_samples a JOIN batches b ON b.id=a.batch ORDER BY a.rowid')]:
            with (out/(name+'.jsonl')).open('w',encoding='utf-8') as fd:
                for row in db.execute(query):
                    d=dict(row)
                    for k in ('original','answer','differences'):
                        if d.get(k):
                            d[k]=json.loads(d[k])
                    fd.write(js(d)+'\n')
    records=store.compact_records(load_records(db))
    write_json(out/'sources.json',{k:r['source_refs'] for k,r in records.items()})


def collections_by_unit(issues):
    result={}
    for issue in issues:
        result.setdefault(issue['unit'],[]).append(issue)
    return result


@contextmanager
def writer_lock(run):
    # A side database keeps status queries available while an external process runs.
    run=Path(run).resolve()
    run.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(run.parent/('.'+run.name+'.writer.sqlite3'),timeout=0)) as lock:
        try:
            lock.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError as exc:
            raise ValueError('writer_busy_or_lock_unavailable') from exc
        yield


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path,help='persistent run directory')
    sub=parser.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('prepare'); q.add_argument('source',type=Path)
    q=sub.add_parser('plan')
    for name in ('mapping','profile','aliases','reuse'):
        q.add_argument('--'+name,type=Path)
    for name in ('status','next','report','profile'):
        sub.add_parser(name)
    q=sub.add_parser('submit'); q.add_argument('answer',type=Path)
    for name in ('split','retry'):
        q=sub.add_parser(name); q.add_argument('batch')
    q=sub.add_parser('run-api')
    q.add_argument('--limit',type=int,default=1,help='max HTTP attempts (default 1, 0 processes queue)')
    q=sub.add_parser('find',help='bounded B–G lookup, no submission')
    group=q.add_mutually_exclusive_group(required=True)
    group.add_argument('--query')
    group.add_argument('--key')
    q.add_argument('--offset',type=int,default=0)
    q=sub.add_parser('list')
    q.add_argument('--state',choices=['pending','done','blocked','split'],default='pending')
    q.add_argument('--offset',type=int,default=0)
    args=parser.parse_args(argv)
    if os.getenv('VFL_WORKER_ACTIVE'):
        print(js(dict(stop='nested_worker_forbidden')))
        return 2
    run=args.run.resolve()
    try:
        with (nullcontext() if args.cmd in ('status','list','find') else writer_lock(run)):
            return dispatch(args,run)
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,AttributeError,IndexError) as exc:
        print(js(dict(error=str(exc),command=args.cmd)),file=sys.stderr)
        return 2


def dispatch(args,run):
    if args.cmd=='prepare':
        result=store.prepare(run,args.source)
    else:
        with closing(connect(run)) as db:
            guard(db,run)
            if args.cmd=='profile':
                path=run/'profile.example.json'
                if not path.exists():
                    write_json(path,DEFAULT)
                result={'example':str(path)}
            elif args.cmd=='plan':
                def read(p):
                    return strict_loads(p.read_text(encoding='utf-8-sig')) if p else None
                result=store.plan(db,run,read(args.profile),args.mapping,read(args.aliases),args.reuse)
            else:
                cfg=store.verify(db,run)
                if cfg.get('native') and args.cmd not in ('status','list','find','report'):
                    raise ValueError('This RUN uses vfl_native.py. Do not mix transports.')
                if args.cmd=='status':
                    result=store.status(db,cfg)
                elif args.cmd=='next':
                    result=export_job(db,run,cfg)
                elif args.cmd=='submit':
                    result=store.submit(db,cfg,strict_loads(args.answer.read_text(encoding='utf-8-sig')))
                elif args.cmd=='split':
                    result=store.split(db,cfg,args.batch)
                elif args.cmd=='retry':
                    result=store.retry(db,cfg,args.batch)
                elif args.cmd=='run-api':
                    if args.limit<0:
                        raise ValueError('limit must be nonnegative')
                    result=run_api(db,run,cfg,args.limit)
                elif args.cmd=='find':
                    rec=store.compact_records(load_records(db))
                    if args.key:
                        if args.key not in rec:
                            raise ValueError('unknown record')
                        hits=[args.key]+[b if a==args.key else a for a,b in db.execute(
                             "SELECT a,b FROM links WHERE a=? OR b=?", (args.key,args.key))]
                    else:
                        hits=[k for k,r in rec.items() if args.query.casefold() in
                              (str(r['raw_id'] or '')+' '+r['text']).casefold()]
                    start=max(args.offset,0)
                    result=dict(total=len(hits),offset=start,records=[
                        dict(key=k,parent=rec[k]['parent_key'],raw_id=str(rec[k]['raw_id'] or '')[:96],
                             text_preview=rec[k]['text'][:240],truncated=len(rec[k]['text'])>240,
                             source=rec[k]['source_refs'][:2]) for k in hits[start:start+10]])
                elif args.cmd=='list':
                    result={'batches':[dict(row) for row in db.execute(
                          'SELECT id,kind,units,bytes,state,error FROM batches WHERE state=? ORDER BY rowid LIMIT 20 OFFSET ?',
                          (args.state,args.offset))]}
                elif args.cmd=='report':
                    out=run/'report'
                    result=export_report(db,run,out)
                    audit_files(db,out)
                    result.update(store.status(db,cfg))
    print(js(result))
    return 2 if result.get('stop') else 0

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
