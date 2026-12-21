#!/usr/bin/env python3
"""Model-independent large VFL execution CLI. No API credentials or model calls."""
import argparse
import json
import sys
from pathlib import Path
from vfl_data import connect, get, guard, ingest, inspect, import_corpus, js, normalize, read_json, write_json
from vfl_jobs import audit, build_cross, claim_task, export_report, plan_local, raw_windows, requeue, reset_tasks, submit


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',required=True,help='Persistent run directory, not the skill directory')
    p.add_argument('--out',help='Write complete command output to JSON, print only path')
    sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('ingest');q.add_argument('source')
    q=sub.add_parser('inspect');q.add_argument('--sheet');q.add_argument('--start',type=int,default=1);q.add_argument('--end',type=int,default=12)
    q=sub.add_parser('raw-windows');q.add_argument('--budget',type=int,default=16000);q.add_argument('--counter',default='utf8-bytes');q.add_argument('--rows',type=int,default=40);q.add_argument('--overlap',type=int,default=2)
    q=sub.add_parser('normalize');q.add_argument('mapping');q.add_argument('--corpus-out',required=True)
    q=sub.add_parser('import');q.add_argument('corpus')
    q=sub.add_parser('plan');q.add_argument('--budget',type=int,default=20000);q.add_argument('--counter',default='utf8-bytes');q.add_argument('--reserve',type=int,default=1024);q.add_argument('--rules-version',required=True)
    q=sub.add_parser('next');q.add_argument('--worker',required=True);q.add_argument('--lease',type=int,default=1800);q.add_argument('--kind',choices=['structure','local','cross'])
    q=sub.add_parser('submit');q.add_argument('result')
    q=sub.add_parser('requeue');q.add_argument('task_id')
    q=sub.add_parser('reset-tasks');q.add_argument('--kind',required=True,choices=['structure','local','cross'])
    q=sub.add_parser('cross');q.add_argument('--max-pairs',type=int,default=20000);q.add_argument('--posting-limit',type=int,default=100);q.add_argument('--similarity',type=float,default=.45)
    sub.add_parser('audit');sub.add_parser('status')
    q=sub.add_parser('report');q.add_argument('--directory',required=True)
    sub.add_parser('check-source')
    return p


def main(argv=None):
    args=parser().parse_args(argv)
    try:
        if args.cmd=='next' and not args.out:
            raise ValueError('next requires --out to persist the complete claimed packet')
        if args.cmd=='ingest':result=ingest(args.source,args.run)
        else:
            with connect(args.run) as db:
                if args.cmd not in ('status','audit','report','inspect'):
                    guard(db,args.run)
                if args.cmd=='inspect':result=inspect(db,args.sheet,args.start,args.end)
                elif args.cmd=='raw-windows':result=raw_windows(db,args.budget,args.counter,args.rows,args.overlap)
                elif args.cmd=='normalize':
                    corpus=normalize(db,read_json(args.mapping));write_json(args.corpus_out,corpus)
                    result={**import_corpus(db,corpus),'corpus_path':str(Path(args.corpus_out).resolve())}
                elif args.cmd=='import':result=import_corpus(db,read_json(args.corpus))
                elif args.cmd=='plan':result=plan_local(db,args.budget,args.counter,args.rules_version,args.reserve)
                elif args.cmd=='next':result=claim_task(db,args.run,args.worker,args.lease,args.kind)
                elif args.cmd=='submit':result=submit(db,args.run,read_json(args.result))
                elif args.cmd=='requeue':requeue(db,args.task_id);result={'requeued':args.task_id}
                elif args.cmd=='reset-tasks':result=reset_tasks(db,args.kind)
                elif args.cmd=='cross':result=build_cross(db,args.max_pairs,args.posting_limit,args.similarity)
                elif args.cmd=='check-source':result={'valid':True,'source':guard(db,args.run)}
                elif args.cmd=='audit':result=audit(db)
                elif args.cmd=='status':
                    result=audit(db)
                    result['pending_record_count']=len(result.pop('pending_record_keys'))
                    result.pop('findings')
                    if result.get('cross_index'):
                        result['cross_index']['skipped_posting_count']=len(result['cross_index'].pop('skipped_postings'))
                elif args.cmd=='report':result=export_report(db,args.run,args.directory)
        if args.out:
            try:
                write_json(args.out,result)
            except OSError:
                if args.cmd=='next' and result.get('receipt'):
                    r=result['receipt']
                    with connect(args.run) as recovery:
                        recovery.execute("UPDATE tasks SET state='pending',claim=NULL,lease=NULL WHERE id=? AND claim=? AND state='running'",(r['task_id'],r['claim_token']))
                raise
            print(js({'output':str(Path(args.out).resolve())}))
        elif len(js(result).encode())>65536:
            raise ValueError('Output exceeds 64 KiB; use --out to retain the full result, then inspect a bounded window')
        else:print(js(result))
        return 0
    except (ValueError,KeyError,OSError,ImportError,json.JSONDecodeError) as exc:
        print(js({'error':str(exc),'command':args.cmd}),file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())
