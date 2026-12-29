"""Synthetic scale check. Does not execute or measure model semantic review."""
import argparse
import json
import tempfile
import time
from pathlib import Path
from test_large_vfl import workbook, mapping, receipt
from vfl_data import ingest, connect, normalize, import_corpus
from vfl_jobs import plan_local, claim_task, submit, measure, audit, export_report, build_cross


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rows',type=int,default=3200)
    args=p.parse_args();times={}
    with tempfile.TemporaryDirectory(prefix='vfl-benchmark-') as temp:
        root=Path(temp);src=root/'input.xlsx';run=root/'run'
        t=time.perf_counter();workbook(src,args.rows);times['fixture_creation']=time.perf_counter()-t
        t=time.perf_counter();ingest(src,run);times['ingest']=time.perf_counter()-t
        with connect(run) as db:
            t=time.perf_counter();import_corpus(db,normalize(db,mapping(db,args.rows)));times['normalize_import']=time.perf_counter()-t
            t=time.perf_counter();plan_local(db,20000,'utf8-bytes','benchmark');times['plan']=time.perf_counter()-t
            seen=set();count=0;max_size=0;t=time.perf_counter()
            while True:
                e=claim_task(db,run,'synthetic',kind='local')
                if not e.get('packet'):break
                keys=set(e['packet']['record_keys']);assert not keys&seen;seen.update(keys)
                size=measure(e,'utf8-bytes');assert size<=20000;max_size=max(max_size,size)
                submit(db,run,receipt(e));count+=1
            times['synthetic_local_receipts']=time.perf_counter()-t
            a=audit(db);assert a['testpoint_count']==args.rows and len(seen)==args.rows+2
            assert a['unknown_or_unaudited_cells']==0
            t=time.perf_counter();cross=build_cross(db,max_pairs=100,posting_limit=100);times['cross_index']=time.perf_counter()-t
            t=time.perf_counter();out=export_report(db,run,root/'report');times['report']=time.perf_counter()-t
            exported=json.loads(Path(out['json']).read_text());assert len(exported['records'])==args.rows+2
            print(json.dumps({'synthetic_testpoints':args.rows,'source_rows':args.rows+3,'records':len(seen),'local_tasks':count,
               'max_export_bytes':max_size,'budget_bytes':20000,'unknown_cells':a['unknown_or_unaudited_cells'],
               'cross_pairs':cross['candidate_pairs'],'skipped_postings':len(cross['skipped_postings']),
               'timings_seconds':{k:round(v,3) for k,v in times.items()},
               'limit':'Synthetic protocol receipts only. No model semantic accuracy or runtime measured.'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
