"""v0.5.21: index-first Whole input with model-driven on-demand record retrieval."""
import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from openpyxl import load_workbook
from test_large_vfl import workbook, begin_whole_candidate_stage_v0530
from vfl_small import start, build, search_records, show_records
from vfl_data import connect


class IndexDrivenWhole0521(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source.xlsx';self.run=self.root/'run'
        workbook(self.source,10)
        wb=load_workbook(self.source);ws=wb.active
        self.long_text='复位后检查 buffer read/write 行为；'+('中间验证条件与状态保持。'*40)+'特殊边界 tokenXYZ 必须保持禁止写入。'+('尾部稳定性检查。'*40)
        ws['G4']=self.long_text
        ws['G5']='复位后检查 buffer write response 与 ready handshake'
        wb.save(self.source)
        state=start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified B-G fixture')
        mapping['sheet_discovery']['status']='已找到'
        path=self.run/'mapping.confirmed.json';path.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,path)['route'],'whole')
        with connect(self.run) as db:
            self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.records={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.long_record=next(r for r in self.packet['records'] if r.get('text')==self.long_text)
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C1','signal':'text_anomaly',
            'record_keys':[self.long_record['record_key']],'trigger':'long record candidate'}])

    def test_initial_prompt_is_inventory_not_full_record_corpus(self):
        body=(self.run/'review.txt').read_text(encoding='utf-8')
        self.assertIn('# record_index manifest',body)
        self.assertIn('index-status',body)
        self.assertIn('index-page',body)
        self.assertIn('search-records',body)
        self.assertNotIn(self.long_record['record_key'],body)
        self.assertNotIn(self.long_record['raw_id'],body)
        self.assertNotIn('tokenXYZ',body)
        self.assertNotIn(self.long_text,body)
        metrics=json.loads((self.run/'small.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['review_input_mode'],'index_manifest_plus_paginated_index')
        self.assertFalse(metrics['full_record_bodies_in_initial_input'])
        self.assertEqual(metrics['review_index_entry_count'],len(self.packet['records'])+len(self.packet['context_records']))

    def test_model_query_searches_full_local_text_and_returns_preview_only(self):
        result=search_records(self.run,query='tokenXYZ')
        self.assertGreaterEqual(result['total_hits'],1)
        hit=next(x for x in result['results'] if x['record_key']==self.long_record['record_key'])
        self.assertNotIn('text',hit)
        self.assertTrue(hit['text_truncated'])
        fetched=show_records(self.run,[hit['record_key']])['records'][0]
        self.assertEqual(fetched['text'],self.long_text)
        self.assertEqual(fetched['source_refs'],self.long_record['source_refs'])
        self.assertTrue(all('text' not in p for p in fetched['parent_chain']))

    def test_chinese_english_mixed_query_and_parent_filter(self):
        result=search_records(self.run,query='buffer 复位')
        keys={x['record_key'] for x in result['results']}
        self.assertIn(self.long_record['record_key'],keys)
        parent=self.long_record['parent_key']
        children=search_records(self.run,parent_key=parent,role='testpoint',limit=50)
        self.assertTrue(all(x['parent_key']==parent and x['role']=='testpoint' for x in children['results']))

    def test_related_to_uses_existing_abcd_candidate_index(self):
        full=json.loads((self.run/'whole_candidates.json').read_text(encoding='utf-8'))
        self.assertTrue(full['candidates'])
        first=full['candidates'][0]
        result=search_records(self.run,related_to=[first['record_keys'][0]])
        keys={x['record_key'] for x in result['results']}
        self.assertIn(first['record_keys'][1],keys)
        self.assertTrue(any(x.get('candidate_links') for x in result['results']))

    def test_retrieval_metrics_count_search_and_full_text_reads(self):
        search_records(self.run,query='tokenXYZ')
        show_records(self.run,[self.long_record['record_key']])
        metrics=json.loads((self.run/'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['search_call_count'],1)
        self.assertEqual(metrics['show_record_call_count'],1)
        self.assertIn(self.long_record['record_key'],metrics['unique_full_text_record_keys'])
        self.assertGreater(metrics['full_text_chars_returned'],len(self.long_text)-1)

    def test_search_records_cli_returns_machine_readable_results(self):
        script=Path(__file__).resolve().parents[1]/'scripts'/'vfl_small.py'
        run=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'search-records','--query','tokenXYZ'],capture_output=True,text=True,check=False)
        self.assertEqual(run.returncode,0,run.stderr)
        payload=json.loads(run.stdout)
        self.assertGreater(payload['total_hits'],0)
        self.assertTrue(payload['results'])
        self.assertNotIn('text',payload['results'][0])


if __name__=='__main__':unittest.main()
