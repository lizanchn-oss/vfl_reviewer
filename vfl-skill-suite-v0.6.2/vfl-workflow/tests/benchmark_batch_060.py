"""Measure scheduling and validation with simulated acknowledgements. Never a semantic evaluation."""
import sys
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from time import monotonic
from contextlib import closing
import argparse
from openpyxl import Workbook

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vfl_batch as api
import vfl_batch_store as store
from vfl_packets import request, strict_loads, byte_limit
from vfl_excel import BASE
from vfl_data import js, connect, file_hash
from vfl_jobs import export_report


def experiment(rows, profile):
    with TemporaryDirectory() as tmp:
        source=Path(tmp)/'fixture.xlsx'
        run=Path(tmp)/'run'
        book=Workbook()
        sheet=book.active
        sheet.title='vmm_planner'
        for row in BASE:
            sheet.append(row)
        sheet.append([None,'FL_MAIN','接口功能'])
        for i in range(rows-3):
            obj=f'port_{i//40:04d}'
            text=f'if cfg=0 then {obj} '+('accept' if i%2 else 'reject')+' transaction; 检查返回数据'
            sheet.append([None,None,None,'FL_'+obj if i%40==0 else None,obj if i%40==0 else None,'TP_'+str(i),text])
        book.save(source)
        sha=file_hash(source)
        t=monotonic()
        assert store.prepare(run,source)['auto_core_layout_confirmed']
        with closing(connect(run)) as db:
            before=store.plan(db,run,profile)
            cfg=store.verify(db,run)
            t1=monotonic()
            seen=set()
            results={}
            # An independent, empty-issues protocol fixture for each message.
            while True:
                item=store.job(db,cfg)
                if not item:
                    break
                body=request(item['view'],item['id'],cfg['profile'])
                assert len(body['messages'])==2
                size=len(js(body).encode())
                assert size<=byte_limit(cfg['profile'])
                view=strict_loads(body['messages'][1]['content'])
                available={r[0] for r in view['records']}
                for u in view['units']:
                    assert set(u[1:])<=available and u[0] not in seen
                    seen.add(u[0])
                answer=dict(batch=item['id'],ok=[u[0] for u in view['units']],issues=[])
                store.submit(db,cfg,answer,'synthetic')
                reply=len(js(answer).encode())
                stats=results.setdefault(item['kind'],dict(jobs=0,max_body_bytes=0,max_ack_bytes=0,sum_body_bytes=0))
                stats['jobs']+=1
                stats['max_body_bytes']=max(stats['max_body_bytes'],size)
                stats['max_ack_bytes']=max(stats['max_ack_bytes'],reply)
                stats['sum_body_bytes']+=size
            t2=monotonic()
            out=run/'report'
            report=export_report(db,run,out)
            api.audit_files(db,out)
            assert not cfg['retrieval_limits'] or not report['declared_review_complete']
            with (out/'coverage.jsonl').open(encoding='utf-8') as f:
                assert sum(1 for line in f)==len(seen)
            after=store.status(db,cfg)
            assert after['all_scheduled_reviewed'] and len(seen)==cfg['local']+cfg['pair']
            assert sha==file_hash(source)
            return dict(rows=rows,profile=cfg['profile'],plan_seconds=round(t1-t,3),
                        validate_seconds=round(t2-t1,3),export_seconds=round(monotonic()-t2,3),
                        html_bytes=(out/'review.html').stat().st_size,jobs=results,
                        coverage=after['coverage'],retrieval_limits=cfg['retrieval_limits'],
                        unassigned_scheduled_pairs=cfg['pair']-after['coverage']['pair']['reviewed'],
                        source_unchanged=True,model_called=False,semantic_review=False)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rows',type=int,nargs='+',default=[3000,5000])
    p.add_argument('--profile',type=Path)
    args=p.parse_args()
    profile=json.loads(args.profile.read_text(encoding='utf-8')) if args.profile else {}
    for n in args.rows:
        print(js(experiment(n,profile)),flush=True)
