#!/usr/bin/env python3
"""Whole packet byte proxy comparison. Not a model token or semantic-quality benchmark."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'scripts'),str(Path(__file__).resolve().parent)]
from test_large_vfl import workbook,mapping
from vfl_data import ingest,connect,normalize,import_corpus,read_json,write_json
from vfl_review import PROFILE,plan,unpack_whole_record
from vfl_jobs import measure


def bench(count):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);source=root/'sample.xlsx';workbook(source,count)
        run=root/'run';ingest(source,run)
        with connect(run) as db:
            import_corpus(db,normalize(db,mapping(db,count)))
            st=plan(db,{**PROFILE,'context_limit':1000000},'whole')
            task=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()[0])
            baseline={k:v for k,v in task.items() if k not in
                      ('record_field_defaults','source_refs_encoding','review_hints')}
            baseline['records']=[unpack_whole_record(r) for r in baseline['records']]
            baseline['context_records']=[unpack_whole_record(r) for r in baseline['context_records']]
            new_units=measure(task,'utf8-bytes');old_units=measure(baseline,'utf8-bytes')
            return {'testpoints':count,'source_content_rows':st['row_stats']['source_content_rows'],
                    'mode':st['mode'],'records':len(task['records']),
                    'old_equivalent_payload_bytes':old_units,'compact_payload_bytes':new_units,
                    'saved_bytes':old_units-new_units,'saved_percent':round((old_units-new_units)*100/old_units,2),
                    'historical_v052_budget_reference_bytes':132800-1024,
                    'old_fits_historical_v052_proxy':old_units<=132800-2048,
                    'new_fits_historical_v052_proxy':new_units<=132800-2048,
                    'hint_groups_found':task['review_hints']['groups_found'],
                    'hint_groups_listed':len(task['review_hints']['groups']),
                    'note':'Baseline reconstructed from identical input using lossless inverse. UTF-8 bytes only. v0.5.3 does not enforce budget on Whole; old proxy limit is historical reference, not a gate.'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--rows',nargs='+',type=int,default=[240,470]);p.add_argument('--out',required=True)
    a=p.parse_args();res=[bench(n) for n in a.rows];write_json(a.out,res);print(json.dumps(res,ensure_ascii=False,indent=2))
