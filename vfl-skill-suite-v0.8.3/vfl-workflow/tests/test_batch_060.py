"""Production batch CLI core, with isolated local fixtures. No external service."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from openpyxl import Workbook
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vfl_batch as api
import vfl_batch_store as store
from vfl_packets import strict_loads, settings, byte_limit, validate
from vfl_data import connect, js, load_records, file_hash
from vfl_excel import BASE
from vfl_jobs import export_report
from vfl_index import relation, symbols
from render_html import validate as verify_html


def fixture(path, n=5, modify=None):
    w=Workbook()
    s=w.active
    s.title='vmm_planner'
    for row in BASE:
        s.append(row)
    s.append(['PRIVATE_A','FL_A','控制器','FL_B','总线访问'])
    for i in range(n):
        s.append([None,None,None,None,None,'TP_'+str(i),'当 MODE=1 时，DMA_CTRL 允许写入' if i==0
                  else '当 MODE=1 时，DMA_CTRL 禁止写入' if i==n-1 else f'检查通道 {i} 的字段', 'PRIVATE_H'])
    if modify:
        modify(s)
    w.save(path)


def receipt(job):
    return dict(batch=job['id'],ok=[u[0] for u in job['view']['units']],issues=[])


def service(body,p):
    view=json.loads(body['messages'][1]['content'])
    content=js(dict(batch=view['batch'],ok=[x[0] for x in view['units']],issues=[]))
    return {'choices':[dict(message={'content':content},finish_reason='stop')],
            'usage':dict(prompt_tokens=500,completion_tokens=50)}


class BatchTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)

    def build(self,name='a',n=5,modify=None,profile=None,reuse=None):
        self.run=self.root/name
        self.src=self.root/(name+'.xlsx')
        fixture(self.src,n,modify)
        h=file_hash(self.src)
        result=store.prepare(self.run,self.src)
        self.assertTrue(result['auto_core_layout_confirmed'])
        self.db=connect(self.run)
        self.addCleanup(self.db.close)
        self.status=store.plan(self.db,self.run,dict(model='test-deploy',**(profile or {})),reuse=reuse)
        self.cfg=store.verify(self.db,self.run)
        self.assertEqual(h,file_hash(self.src))
        return self.run

    def test_header_scope_and_inheritance(self):
        self.assertEqual(BASE[1][2],'Feature discrption特性描述')
        self.assertEqual(BASE[1][4],'Subfeature discrption子特性描述')
        def alter(s):
            s['F5']=None
            s['G5']='G_ONLY'
            s['G6']=None
            s['C6']='C_ONLY'
            s.row_dimensions[7].hidden=True
        self.build(modify=alter)
        records=list(load_records(self.db).values())
        self.assertEqual(len(records),6)
        self.assertEqual(records[2]['raw_id'],'TP_0')
        self.assertTrue(all(r['parent_key']==records[1]['record_key'] for r in records[2:]))
        self.assertEqual(records[3]['text'],'')
        for row in self.db.execute("SELECT payload FROM batches"):
            for token in ['G_ONLY','C_ONLY','PRIVATE_H','PRIVATE_A']:
                self.assertNotIn(token,row[0])

    def test_reject_wrong_header(self):
        path=self.root/'wrong.xlsx'
        fixture(path,modify=lambda s:s.__setitem__('C2','Feature description特性描述'))
        result=store.prepare(self.root/'wrong',path)
        self.assertFalse(result['auto_core_layout_confirmed'])
        self.assertTrue(any(r.get('coordinate')=='C2' for r in result['blockers']))

    def test_no_bypass_replay_local_repair(self):
        self.build()
        one=api.export_job(self.db,self.run,self.cfg)
        self.assertEqual(api.export_job(self.db,self.run,self.cfg),one)
        self.assertLessEqual(Path(one['file']).stat().st_size,byte_limit(self.cfg['profile']))
        a=store.job(self.db,self.cfg)
        valid=receipt(a)
        for bad in [dict(valid,ok=[]),dict(valid,reviewed_all=True),dict(valid,batch='fake'),
                    dict(valid,ok=valid['ok']*2)]:
            with self.assertRaises(ValueError):
                store.submit(self.db,self.cfg,bad)
        self.assertFalse(export_report(self.db,self.run,self.run/'report')['declared_review_complete'])
        self.assertTrue(store.submit(self.db,self.cfg,valid)['accepted'])
        self.assertTrue(store.submit(self.db,self.cfg,valid)['idempotent'])
        with self.assertRaises(ValueError):
            store.submit(self.db,self.cfg,dict(valid,ok=[]))

    def test_pair_requires_two_sides(self):
        self.build()
        store.submit(self.db,self.cfg,receipt(store.job(self.db,self.cfg)))
        job=store.job(self.db,self.cfg)
        self.assertEqual(job['kind'],'pair')
        u,a,b=job['view']['units'][0]
        answer=receipt(job)
        answer['ok'].remove(u)
        f=dict(unit=u,type='conflict',status='definite',refs=[a],reason='同条件下要求相反')
        answer['issues']=[f]
        with self.assertRaises(ValueError):
            store.submit(self.db,self.cfg,answer)
        f['refs']=[a,b]
        store.submit(self.db,self.cfg,answer)
        out=self.run/'report'
        export_report(self.db,self.run,out)
        data=json.loads((out/'review.json').read_text(encoding='utf-8'))
        self.assertTrue(data['rules_integrity']['valid'])
        self.assertEqual(len(data['findings'][0]['evidence']),2)
        self.assertEqual(verify_html(out/'review.html')['findings'],1)
        self.assertIn('PRIVATE_H',(out/'review.json').read_text(encoding='utf-8'))

    def test_id_is_not_evidence(self):
        self.build(modify=lambda s:s.__setitem__('G4',None))
        j=store.job(self.db,self.cfg)
        ans=receipt(j)
        key=ans['ok'].pop(2)
        ans['issues']=[dict(unit=key,type='conflict',status='definite',refs=[key,'R000004'],reason='x')]
        with self.assertRaisesRegex(ValueError,'ID alone'):
            store.submit(self.db,self.cfg,ans)

    def test_far_pair_covered_after_split(self):
        self.build(n=122,profile=dict(local_items=4,pair_items=3,input_bytes=4096))
        unit=self.db.execute("select id from links where a='R000003' and b='R000124'").fetchone()[0]
        for row in self.db.execute('select id,payload from batches where kind="pair"'):
            if unit in row['payload']:
                item=store.job(self.db,self.cfg,row['id'])
                if item['units']>1:
                    store.split(self.db,self.cfg,row['id'])
                break
        seen=[]
        for row in self.db.execute("select payload,bytes from batches where state='pending'"):
            self.assertLessEqual(row['bytes'],4096)
            view=json.loads(row['payload'])
            for x in view['units']:
                seen.append(x[0])
                self.assertLessEqual(set(x[1:]),{r[0] for r in view['records']})
        self.assertEqual(seen.count(unit),1)
        self.assertEqual(len(seen),len(set(seen)))
        self.assertEqual(len(seen),self.cfg['local']+self.cfg['pair'])

    def test_oversize_single(self):
        self.build(modify=lambda s:s.__setitem__('G4','超长'*3000),profile=dict(input_bytes=4000))
        self.assertGreater(self.status['coverage']['local']['blocked'],0)
        self.assertFalse(self.status['all_scheduled_reviewed'])

    def test_fresh_context_limit_and_resume(self):
        self.build(profile=dict(local_items=3))
        requests=[]
        def fake(body,p):
            self.assertEqual([m['role'] for m in body['messages']],['system','user'])
            requests.append(body)
            return service(body,p)
        first=api.run_api(self.db,self.run,self.cfg,1,fake)
        self.assertFalse(first['all_scheduled_reviewed'])
        final=api.run_api(self.db,self.run,self.cfg,0,fake)
        self.assertTrue(final['all_scheduled_reviewed'])
        self.assertEqual(len(requests),final['usage']['attempts'])
        self.assertEqual(len(set(js(b) for b in requests)),len(requests))
        out=self.run/'report'
        export_report(self.db,self.run,out)
        api.audit_files(self.db,out)
        self.assertEqual(len((out/'coverage.jsonl').read_text().splitlines()),self.cfg['local']+self.cfg['pair'])

    def test_truncation_and_block_retry(self):
        self.build()
        def truncated(body,p):
            return {'choices':[{'finish_reason':'length'}]}
        first=api.run_api(self.db,self.run,self.cfg,1,truncated)
        self.assertEqual(first['batches']['split'],1)
        second=api.run_api(self.db,self.run,self.cfg,0,service)
        self.assertTrue(second['all_scheduled_reviewed'])
        export_report(self.db,self.run,self.run/'report')

    def test_invalid_response_is_not_accepted(self):
        self.build(profile=dict(retries=0))
        answer=api.run_api(self.db,self.run,self.cfg,0,lambda b,p:{})
        self.assertEqual(answer['stop'],'invalid_response')
        self.assertEqual(answer['coverage']['local']['reviewed'],0)
        with self.assertRaises(ValueError):
            strict_loads('{"ok":[],"ok":[]}')

    def test_reuse_unchanged_and_parent_changed(self):
        a=self.build()
        api.run_api(self.db,self.run,self.cfg,0,service)
        self.build('identical',reuse=a)
        self.assertTrue(self.status['all_scheduled_reviewed'])
        self.build('changed',modify=lambda s:s.__setitem__('E3','新作用域'),reuse=a)
        self.assertEqual(self.status['coverage']['pair']['reused'],0)
        self.assertEqual(self.status['coverage']['local']['reused'],0)

    def test_guard(self):
        self.build()
        self.src.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            store.verify(self.db,self.run)

    def test_conditions(self):
        self.assertEqual(relation({'text':'if mode=1, when reset=1, DMA allow write'},
                                  {'text':'if mode=1, when reset=0, DMA forbid write'}),'unknown')
        self.assertFalse(symbols('does not'))
        self.assertEqual(relation({'text':'if mode=1, accept write'},
                                  {'text':'if mode=0x1, reject write'}),'unknown')

    def test_endpoint_and_profile(self):
        with patch.dict(os.environ,{'VFL_API_URL':'http://example.invalid/v1/chat/completions'}):
            with self.assertRaisesRegex(api.Failure,'use_https'):
                api.call_api({},settings({}))
        with self.assertRaises(ValueError):
            settings({'api_key':'never'})
        with self.assertRaises(ValueError):
            settings({'context_tokens':1024})

    def test_multiple_overflows_stop_without_dropping_records(self):
        self.build(n=12,profile=dict(local_items=2))
        outcome=api.run_api(self.db,self.run,self.cfg,0,lambda b,p: {'choices':[{'finish_reason':'length'}]})
        self.assertEqual(outcome['stop'],'repeated_length_check_service_limits')
        self.assertEqual(outcome['calls'],3)
        self.assertTrue(api.run_api(self.db,self.run,self.cfg,0,service)['all_scheduled_reviewed'])

    def test_missing_leaf_prevents_certification(self):
        self.build()
        self.db.execute("DELETE FROM batches WHERE kind='local'")
        self.db.commit()
        with self.assertRaisesRegex(ValueError,'incomplete'):
            export_report(self.db,self.run,self.run/'report')

    def test_file_and_api_receipts_do_not_double_count(self):
        self.build()
        job=store.job(self.db,self.cfg)
        store.submit(self.db,self.cfg,receipt(job),'file')
        summary=api.run_api(self.db,self.run,self.cfg,0,service)
        self.assertEqual(summary['coverage']['local']['reviewed'],self.cfg['local'])
        self.assertEqual(summary['calls'],self.status['batches']['pending']-1)

    def test_cross_sheet_and_hidden_sheet(self):
        def alter(s):
            t=s.parent.create_sheet('other')
            t.sheet_state='hidden'
            for row in BASE:
                t.append(row)
            t.append([None,'AF','another','sub','new','TP_0','当 MODE=1 时，DMA_CTRL 禁止写入'])
        self.build(modify=alter)
        self.assertEqual(self.cfg['local'],10)
        self.assertIsNotNone(self.db.execute("SELECT id FROM links WHERE a='R000003' AND b='R000010'").fetchone())
