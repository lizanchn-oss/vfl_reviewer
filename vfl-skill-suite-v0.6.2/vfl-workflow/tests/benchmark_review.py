#!/usr/bin/env python3
"""Reproducible planning benchmark; synthetic receipts DO NOT measure semantic review."""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from openpyxl import Workbook
from vfl_data import ingest,connect,normalize,import_corpus,get,load_records,write_json
from vfl_jobs import claim_task,submit,audit,measure
from vfl_review import plan,topics,PROFILE
from vfl_templates import receipt


def run(count):
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);w=Workbook();s=w.active;s.title='vmm_planner'
        s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
        s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
        s.append([None,'FL_MAIN','接口功能评审'])
        for i in range(count):
            obj=f'port_{i//80:03d}'
            if i%80==0:s.append([None,None,None,'FL_'+obj,obj+' 字段合法性'])
            s.append([None,None,None,None,None,'TP_'+str(i),obj+' 字段允许值 0、2；验证配置与返回值一致'])
        source=root/'input.xlsx';w.save(source);start=time.perf_counter();run_dir=root/'run';ingest(source,run_dir)
        with connect(run_dir) as db:
            m={'source_sha256':get(db,'source')['sha256'],'confirmed':True,'basis':'Synthetic verified template',
                'regions':[{'sheet':'vmm_planner','start_row':1,'end_row':s.max_row,
                    'columns':{'l1_id':'B','l1_text':'C','l2_id':'D','l2_text':'E','tp_id':'F','tp_text':'G'},
                    'field_columns':{},'row_overrides':{'1':{'kind':'auxiliary','reason':'tool header'},'2':{'kind':'auxiliary','reason':'description header'}}}]}
            import_corpus(db,normalize(db,m));profile={**PROFILE,'max_topic_records':128}
            result=plan(db,profile)
            initial=dict(result['tasks']);seen=[];max_payload=0
            kind='whole' if result['mode']=='whole' else 'branch'
            while True:
                e=claim_task(db,run_dir,'synthetic',kind=kind)
                if not e.get('packet'):break
                p=e['packet'];seen+=p['record_keys']
                # Benchmark-only observation; never a Whole request-length gate.
                observed=p['budget']['payload_units']
                if observed is None: observed=measure(p,'utf8-bytes')
                max_payload=max(max_payload,observed)
                r=receipt(e);r.update(status='complete',reviewed_record_keys=p['record_keys'],conclusion='Synthetic protocol receipt',
                    limitations=['NOT model review'],scope_notes='Protocol benchmark',checks={k:'done' for k in p['review_checks']})
                if kind=='whole':r['global_check']='done'
                else:
                    r['relation_gaps']=[]
                    for item,ext in zip(p['records'],r['object_extraction']):
                        import re
                        match=re.search(r'port_\d+',item['text'])
                        ext.update(status='done' if match else 'no_object',reason='Synthetic annotation')
                        if match:r['objects'].append({'record_key':item['record_key'],'name':match[0],'quote':match[0]})
                submit(db,run_dir,r)
            assert len(seen)==len(set(seen))==len(load_records(db))
            if kind=='branch':topics(db)
            return {'testpoints':count,'physical_rows':s.max_row,'mode':result['mode'],'initial_tasks':initial,
                'all_tasks':audit(db)['tasks'],'unique_primary_records':len(set(seen)),
                'maximum_initial_payload_bytes':max_payload,'budget_bytes_estimate':result['budget'],'profile':profile,
                'topic_groups':(get(db,'topic_index') or {}).get('group_count',0),
                'oversized_groups':len((get(db,'topic_index') or {}).get('oversized_groups',[])),
                'legacy_cross_pair_tasks':db.execute("SELECT count(*) FROM tasks WHERE kind='cross'").fetchone()[0],
                'seconds':round(time.perf_counter()-start,3),
                'note':'Synthetic planning and receipt protocol only; topic reviews not executed; no model quality or token savings measured.'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--rows',type=int,nargs='+',default=[240,3200]);p.add_argument('--out',required=True);a=p.parse_args()
    results=[run(n) for n in a.rows];write_json(a.out,results);print(json.dumps(results,ensure_ascii=False,indent=2))
