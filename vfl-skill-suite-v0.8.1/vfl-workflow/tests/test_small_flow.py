"""Small-path integrity tests. Synthetic coverage declarations do not test AI accuracy."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_large_vfl import workbook, begin_whole_candidate_stage_v0530
from vfl_data import connect, get
from vfl_small import start, build, finish, COLUMNS, review_view, confirm_draft, show_records, index_status, index_page, show_structural_pending, save_candidate_ledger, save_candidate_decisions, save_findings_draft, plan_evidence
from render_html import validate

class SmallFlow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.run=self.root/'run'
    def tearDown(self):self.tmp.cleanup()
    def setup_run(self,n=12,extra=False):
        src=self.root/'in.xlsx';workbook(src,n,extra);start(src,self.run)
        m=json.loads((self.run/'mapping.draft.json').read_text());m['confirmed']=True;m['basis']='Fixture checked'
        m['sheet_discovery']['status']='已找到';m['regions'][0]['field_columns']={}
        p=self.run/'mapping.confirmed.json';p.write_text(json.dumps(m));return build(self.run,p)
    def answer(self):
        r=json.loads((self.run/'answer.json').read_text());r.update(status='complete',reviewed_all=True,scope_notes='Synthetic all records and relationships',conclusion='Protocol fixture',limitations=['Synthetic declaration; no actual semantic judgment'])
        r['checks']={k:'done' for k in r['checks']};r['global_check']='done';return r
    def save(self,r):
        p=self.run/'answer.json';p.write_text(json.dumps(r));return p
    def test_confirm_minimal_edits(self):
        src=self.root/'in.xlsx';workbook(src,4);start(src,self.run)
        edits=self.root/'edits.json';edits.write_text(json.dumps({'regions':{'0':{'row_overrides':{'1':{'kind':'auxiliary','reason':'Verified header'}}}}}))
        mp=confirm_draft(self.run,'Fixture confirmed',edits)
        m=json.loads(mp.read_text());self.assertTrue(m['confirmed']);self.assertEqual(m['regions'][0]['row_overrides']['1']['reason'],'Verified header')
        self.assertEqual(build(self.run,mp)['route'],'whole')
    def test_invalid_edits_rejected(self):
        src=self.root/'in.xlsx';workbook(src,4);start(src,self.run)
        edits=self.root/'edits.json';edits.write_text(json.dumps({'regions':{'999':{}}}))
        with self.assertRaises(ValueError):confirm_draft(self.run,'Evidence',edits)
    def test_expired_failed_submit_reclaims(self):
        self.setup_run();r=self.answer();r['checks']['conflict']='not_run'
        with self.assertRaises(ValueError):finish(self.run,self.save(r))
        with connect(self.run) as db:db.execute('UPDATE tasks SET lease=0');db.commit()
        r['checks']['conflict']='done';self.assertTrue(finish(self.run,self.save(r))['accepted'])
    def test_end_to_end_no_pre_review_lease_or_report(self):
        self.setup_run();self.assertFalse((self.run/'report').exists())
        with connect(self.run) as db:self.assertEqual(db.execute('SELECT state FROM tasks').fetchone()[0],'pending')
        result=finish(self.run,self.save(self.answer()));self.assertTrue(result['accepted']);self.assertTrue(result['declared_review_complete'])
        self.assertEqual(validate(self.run/'report/review.html')['records'],14)
    def test_default_answer_not_marked_complete(self):
        self.setup_run();r=finish(self.run,self.run/'answer.json');self.assertFalse(r['declared_review_complete']);self.assertEqual(r['status'],'blocked')
    def test_whole_index_first_and_source_records_remain_retrievable(self):
        self.setup_run()
        manifest=(self.run/'review.txt').read_text(encoding='utf-8')
        with connect(self.run) as db:p=json.loads(db.execute('SELECT packet FROM tasks').fetchone()[0])
        status=index_status(self.run,page_size=40)
        rows=[]
        for page in range(1,status['page_count']+1):
            rows.extend(index_page(self.run,page,page_size=40)['entries'])
        self.assertEqual({row[0] for row in rows},{r['record_key'] for r in p['records']+p['context_records']})
        self.assertTrue(all(len(row)==12 for row in rows))
        target=next(r for r in p['records'] if r.get('role')=='testpoint')
        ledger=self.run/'candidate-ledger.input.json'
        ledger.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[{'candidate_key':'C1','signal':'text_anomaly','record_keys':[target['record_key']],'trigger':'target lookup'}]}),encoding='utf-8')
        save_candidate_ledger(self.run,ledger)
        fetched=show_records(self.run,[target['record_key']])['records'][0]
        self.assertEqual(fetched['text'],target['text'])
        self.assertEqual(fetched['raw_id'],target['raw_id'])
        self.assertIn('search-records',manifest)
        self.assertIn('index-page',manifest)
    def test_no_budget_check_at_1000_rows(self):
        with patch('vfl_review.budget',side_effect=AssertionError('unexpected budget')):
            result=self.setup_run(997)
        self.assertEqual(result['metrics']['row_stats']['source_content_rows'],1000);self.assertEqual(result['route'],'whole')
    def test_large_return_parsed_without_plan(self):
        result=self.setup_run(998)
        self.assertEqual(result['route'],'large')
        self.assertEqual(result['row_stats']['source_content_rows'],1001)
        with connect(self.run) as db:self.assertIsNone(get(db,'review_plan'));self.assertIsNotNone(get(db,'record_digest'))
    def test_true_structural_unknown_still_blocks_complete(self):
        self.setup_run(extra=True);text=(self.run/'review.txt').read_text()
        self.assertNotIn('G7',text)  # G-only is a user-facing note, not model input.
        with connect(self.run) as db:p=json.loads(db.execute('SELECT packet FROM tasks').fetchone()[0])
        begin_whole_candidate_stage_v0530(self.run,p,[])
        pending=show_structural_pending(self.run)
        self.assertTrue(any('F8' in json.dumps(item,ensure_ascii=False) for item in pending['items']))  # Formula-related structural unknown remains unresolved.
        decisions=self.run/'candidate-decisions.input.json'
        decisions.write_text(json.dumps({'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[],'findings':[]}),encoding='utf-8')
        save_candidate_decisions(self.run,decisions)
        persist=self.run/'findings.persist.input.json'
        persist.write_text(json.dumps({'schema_version':'whole-findings-persist-input/1','record_identity':{}}),encoding='utf-8')
        save_findings_draft(self.run,persist);plan_evidence(self.run)
        self.assertFalse(finish(self.run,self.save(self.answer()))['declared_review_complete'])
    def test_fake_quote_rejected_and_retry(self):
        self.setup_run();r=self.answer()
        r['findings']=[{'type':'conflict','status':'suspected','record_keys':['R000003'],'reason':'fixture','evidence':[{'record_key':'R000003','quote':'does not occur'}]}]
        with self.assertRaises(ValueError):finish(self.run,self.save(r))
        r['findings'][0]['evidence'][0]['quote']='mode'
        self.assertTrue(finish(self.run,self.save(r))['accepted'])
    def test_both_sides_evidence_required(self):
        self.setup_run();r=self.answer();r['findings']=[{'type':'duplicate','status':'suspected','record_keys':['R000003','R000004'],'reason':'fixture','evidence':[{'record_key':'R000003','quote':'mode'}]}]
        with self.assertRaises(ValueError):finish(self.run,self.save(r))
    def test_bundle_tamper_rejected(self):
        self.setup_run();r=self.answer();(self.run/'review.txt').write_text('altered')
        with self.assertRaises(ValueError):finish(self.run,self.save(r))
    def test_explicit_review_declaration_required(self):
        self.setup_run();r=self.answer();r['reviewed_all']=False
        with self.assertRaises(ValueError):finish(self.run,self.save(r))
    def test_partial_preserves_actual_scope(self):
        self.setup_run();r=self.answer();r.update(status='partial',reviewed_all=False,reviewed_record_keys=['R000003'])
        self.assertFalse(finish(self.run,self.save(r))['declared_review_complete'])
    def test_layout_defers_only_paired_g(self):
        self.setup_run(extra=True);s=(self.run/'layout.txt').read_text()
        self.assertIn('layout-summary.txt',s)
        summary=(self.run/'layout-summary.txt').read_text()
        self.assertIn('高',summary) if False else self.assertIn('只核对 B–G',summary)
        self.assertIn('"text":"1+1"',s);self.assertIn('mode 字段在模式 3',s)
        self.assertNotIn('mode 字段在模式 0',s);self.assertIn('\"hidden\":\"1\"',s)
    def test_long_text_and_unicode_roundtrip(self):
        text='否定：不允许0\n制表\t引号" \\ </script> '+('长原文'*10000)
        p={'record_keys':['R1'],'records':[{'record_key':'R1','role':'testpoint','text':text,'fields':{'x':'V2'}}],'context_records':[]}
        out=review_view(p,[]);row=json.loads(next(x for x in out.splitlines() if x.startswith('["R')))
        self.assertEqual(row[4],text)
if __name__=='__main__':unittest.main()
