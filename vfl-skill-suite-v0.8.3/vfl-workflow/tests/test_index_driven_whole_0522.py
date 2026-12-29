"""v0.5.22: paginated index, compact parent context and batched answer updates."""
import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from openpyxl import load_workbook
from test_large_vfl import workbook, prepare_whole_findings_v0530, begin_whole_candidate_stage_v0530
from vfl_small import (start, build, search_records, show_records, index_status,
                       index_page, show_review_hints, show_mechanical_markers,
                       apply_answer_batch, save_candidate_ledger, save_candidate_decisions, save_findings_draft, plan_evidence)
from vfl_data import connect


class IndexDrivenWhole0522(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source.xlsx';self.run=self.root/'run'
        workbook(self.source,12)
        wb=load_workbook(self.source);ws=wb.active
        self.long_text='复位后检查 buffer read/write 行为；'+('中间验证条件与状态保持。'*40)+'特殊边界 tokenXYZ 必须保持禁止写入。'+('尾部稳定性检查。'*40)
        ws['G4']=self.long_text
        ws['G5']='复位后检查 buffer write response 与 ready handshake'
        wb.save(self.source)
        start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified B-G fixture')
        mapping['sheet_discovery']['status']='已找到'
        path=self.run/'mapping.confirmed.json';path.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,path)['route'],'whole')
        with connect(self.run) as db:
            self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.records={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.long_record=next(r for r in self.packet['records'] if r.get('text')==self.long_text)

    def test_review_txt_is_small_manifest_not_a_full_index_or_hint_dump(self):
        body=(self.run/'review.txt').read_text(encoding='utf-8')
        self.assertIn('index-status',body)
        self.assertIn('index-page',body)
        self.assertIn('whole-review-efficiency.md',body)
        self.assertNotIn(self.long_record['record_key'],body)
        self.assertNotIn(self.long_text,body)
        self.assertNotIn('tokenXYZ',body)
        self.assertNotIn('# Python机械标记',body)
        self.assertNotIn('# Python全局关联索引摘要',body)
        self.assertLess(len(body.encode('utf-8')),8000)
        metrics=json.loads((self.run/'small.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['review_input_mode'],'index_manifest_plus_paginated_index')
        self.assertFalse(metrics['full_record_bodies_in_initial_input'])
        self.assertFalse(metrics['candidate_hints_in_initial_input'])
        self.assertFalse(metrics['mechanical_markers_in_initial_input'])

    def test_index_pages_are_complete_non_overlapping_and_tracked(self):
        status=index_status(self.run,page_size=20)
        all_keys=[]
        for page in range(1,status['page_count']+1):
            result=index_page(self.run,page,page_size=20)
            self.assertEqual(result['page'],page)
            all_keys.extend(result['record_keys'])
        expected=[r['record_key'] for r in self.packet['records']+self.packet['context_records']]
        self.assertEqual(all_keys,expected)
        self.assertEqual(len(all_keys),len(set(all_keys)))
        metrics=json.loads((self.run/'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['index_unique_records_seen'],len(expected))
        self.assertEqual(metrics['index_coverage_ratio'],1.0)
        self.assertEqual(metrics['index_page_call_count'],status['page_count'])
        self.assertGreater(metrics['index_page_utf8_bytes_returned'],0)
        self.assertGreater(metrics['index_page_max_response_utf8_bytes'],0)

    def test_default_show_record_does_not_repeat_full_parent_text(self):
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C0001','signal':'text_anomaly','record_keys':[self.long_record['record_key']],'trigger':'长文本需核查'}])
        result=show_records(self.run,[self.long_record['record_key']])
        record=result['records'][0]
        self.assertEqual(record['text'],self.long_text)
        self.assertTrue(record['parent_chain'])
        self.assertTrue(all('text' not in parent for parent in record['parent_chain']))
        self.assertTrue(all('text_preview' in parent for parent in record['parent_chain']))
        metrics=json.loads((self.run/'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['parent_text_included_call_count'],0)
        self.assertGreater(metrics['full_text_utf8_bytes_returned'],0)

    def test_model_query_searches_full_local_text_and_returns_preview_only(self):
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C0001','signal':'text_anomaly','record_keys':[self.long_record['record_key']],'trigger':'长文本需核查'}])
        result=search_records(self.run,query='tokenXYZ')
        self.assertGreaterEqual(result['total_hits'],1)
        hit=next(x for x in result['results'] if x['record_key']==self.long_record['record_key'])
        self.assertNotIn('text',hit)
        self.assertTrue(hit['text_truncated'])
        fetched=show_records(self.run,[hit['record_key']])['records'][0]
        self.assertEqual(fetched['text'],self.long_text)
        self.assertEqual(fetched['source_refs'],self.long_record['source_refs'])

    def test_candidate_hints_and_mechanical_markers_are_deferred_commands(self):
        begin_whole_candidate_stage_v0530(self.run,self.packet,[])
        hints=show_review_hints(self.run)
        self.assertIn('hints',hints)
        markers=show_mechanical_markers(self.run,limit=10)
        self.assertIn('groups',markers)
        self.assertIn('group_count',markers)
        metrics=json.loads((self.run/'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['show_review_hints_call_count'],1)
        self.assertEqual(metrics['show_mechanical_markers_call_count'],1)

    def test_219_record_index_is_paginated_without_large_review_txt(self):
        source=self.root/'219.xlsx';run=self.root/'run219'
        workbook(source,219)
        start(source,run)
        mapping=json.loads((run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified 219 TP B-G fixture')
        mapping['sheet_discovery']['status']='已找到'
        mp=run/'mapping.confirmed.json';mp.write_text(json.dumps(mapping),encoding='utf-8')
        result=build(run,mp);self.assertEqual(result['route'],'whole')
        manifest=(run/'review.txt').read_bytes()
        self.assertLess(len(manifest),8000)
        status=index_status(run)
        self.assertEqual(status['page_size'],50)
        self.assertGreaterEqual(status['page_count'],4)
        seen=[]
        for page in range(1,status['page_count']+1):
            payload=index_page(run,page,page_size=50)
            self.assertLess(len(json.dumps(payload,ensure_ascii=False).encode('utf-8')),50000)
            seen.extend(payload['record_keys'])
        with connect(run) as db:
            packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        expected=[r['record_key'] for r in packet['records']+packet['context_records']]
        self.assertEqual(seen,expected)
        self.assertEqual(len(seen),len(set(seen)))
        metrics=json.loads((run/'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['index_coverage_ratio'],1.0)

    def test_apply_answer_batch_rejects_mutating_saved_participants(self):
        a,b=self.packet['records'][:2]
        prepare_whole_findings_v0530(self.run,self.packet,[{'finding_key':'F0001','type':'duplicate','status':'suspected','priority':'P2',
            'record_keys':[a['record_key'],b['record_key']],'context_record_keys':[],
            'reason':'两个测试点可能重复'}])
        plan_evidence(self.run)
        batch={'updates':[{'finding_key':'F0001','record_keys':[a['record_key']]}]}
        batch_path=self.run/'bad-batch.json';batch_path.write_text(json.dumps(batch),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'immutable or unsupported fields'):
            apply_answer_batch(self.run,batch_path)

    def test_apply_answer_batch_merges_multiple_findings_and_auto_checkpoints(self):
        a,b=self.packet['records'][:2]
        prepare_whole_findings_v0530(self.run,self.packet,[
            {'finding_key':'F0001','type':'duplicate','status':'suspected','priority':'P2',
             'record_keys':[a['record_key'],b['record_key']], 'context_record_keys':[],
             'reason':'两个测试点的验证意图可能重复'}])
        plan_evidence(self.run)
        patch={'updates':[{'finding_key':'F0001','reason':'两条记录针对相同对象和相同条件验证同一读写行为，未发现有效区分条件。',
            'evidence':[{'record_key':a['record_key'],'quote':a['text'][:12]},
                        {'record_key':b['record_key'],'quote':b['text'][:12]}]}]}
        patch_path=self.run/'answer.batch.input.json'
        patch_path.write_text(json.dumps(patch,ensure_ascii=False),encoding='utf-8')
        result=apply_answer_batch(self.run,patch_path)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        self.assertEqual(answer['findings'][0]['reason'],patch['updates'][0]['reason'])
        self.assertEqual(len(answer['findings'][0]['evidence']),2)
        self.assertTrue(result['checkpoint']['saved'])
        self.assertTrue((self.run/'evidence.draft.json').exists())
        metrics=json.loads((self.run/'answer-edit.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['batch_count'],1)
        self.assertEqual(metrics['automatic_checkpoint_count'],1)

    def test_findings_skeleton_reason_is_bounded(self):
        a=self.packet['records'][0]
        status=index_status(self.run)
        for page in range(1,status['page_count']+1):index_page(self.run,page)
        ledger=self.run/'candidate-ledger.input.json'
        ledger.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[{'candidate_key':'C1','signal':'possible_conflict','record_keys':[a['record_key']],'trigger':'risk'}]}),encoding='utf-8')
        save_candidate_ledger(self.run,ledger)
        decisions={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C1','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'conflict','status':'suspected','priority':'P2',
                'record_keys':[a['record_key']],'context_record_keys':[],'reason':'x'*161}]}
        path=self.run/'decisions.json';path.write_text(json.dumps(decisions),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'short hypothesis of at most 64 characters'):
            save_candidate_decisions(self.run,path)

    def test_cli_index_page_and_show_record(self):
        script=Path(__file__).resolve().parents[1]/'scripts'/'vfl_small.py'
        help_result=subprocess.run([sys.executable,str(script),'--help'],capture_output=True,text=True,check=False)
        self.assertEqual(help_result.returncode,0,help_result.stderr)
        self.assertIn('apply-answer-batch',help_result.stdout)
        self.assertIn('index-page',help_result.stdout)
        status=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'index-status'],capture_output=True,text=True,check=False)
        self.assertEqual(status.returncode,0,status.stderr)
        payload=json.loads(status.stdout)
        page=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'index-page','--page','1'],capture_output=True,text=True,check=False)
        self.assertEqual(page.returncode,0,page.stderr)
        page_data=json.loads(page.stdout)
        self.assertGreater(page_data['entry_count'],0)
        self.assertLessEqual(page_data['entry_count'],payload['page_size'])
        key=self.long_record['record_key']
        ledger_path=self.run/'candidate-ledger.input.json'
        ledger_path.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[
            {'candidate_key':'C1','signal':'text_anomaly','record_keys':[key],'trigger':'long text candidate'}]}),encoding='utf-8')
        saved_ledger=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'save-candidate-ledger','--input',str(ledger_path)],capture_output=True,text=True,check=False)
        self.assertEqual(saved_ledger.returncode,0,saved_ledger.stderr)
        shown=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'show-record','--record-key',key],capture_output=True,text=True,check=False)
        self.assertEqual(shown.returncode,0,shown.stderr)
        self.assertFalse(json.loads(shown.stdout)['parent_text_included'])


if __name__=='__main__':unittest.main()
