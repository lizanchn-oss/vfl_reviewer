"""Whole evidence and progress observability: tests use synthetic answers, NOT AI judgments."""
import json
import tempfile
import time
import subprocess
import sys
import unittest
from pathlib import Path
from test_large_vfl import workbook
from vfl_data import connect
from vfl_small import start, build, check_answer, finish
from vfl_progress import enter_model_substage, snapshot, _load


class WholePreflight(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.run=self.root/'run';self.source=self.root/'fixture.xlsx'
        workbook(self.source,8)
        from openpyxl import load_workbook
        book=load_workbook(self.source);book.active['G11']=None;book.save(self.source)
        res=start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Fixture standard layout verified')
        mapping['sheet_discovery']['status']='已找到';mapping['regions'][0]['field_columns']={}
        mp=self.run/'confirmed.json';mp.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,mp)['route'],'whole')
        with connect(self.run) as db:
            self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.ids={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.with_id=next(r for r in self.ids.values() if r.get('raw_id') and r['role']=='testpoint' and not r.get('text'))
        self.second=next(r for r in self.ids.values() if r.get('raw_id') and r['record_key']!=self.with_id['record_key'] and r['role']=='testpoint')

    def answer(self):
        r=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        r.update(status='complete',reviewed_all=True,
            checks={'duplicate':'done','conflict':'done','historical_remnant':'done'},
            global_check='done',scope_notes='Synthetic protocol coverage',
            conclusion='Synthetic contract test only',limitations=['No semantic review occurred'])
        return r

    def store(self,r):
        p=self.run/'answer.json';p.write_text(json.dumps(r,ensure_ascii=False),encoding='utf-8');return p

    def test_raw_id_quote_for_blank_description_and_strict_match(self):
        r=self.answer(); a=self.with_id
        # Even if sample text exists, raw_id quote must be permitted for identity evidence.
        r['findings']=[{'type':'missing_description','priority':'P3','status':'pending_review',
            'record_keys':[a['record_key']],'reason':'Fixture',
            'evidence':[{'record_key':a['record_key'],'field':'raw_id','quote':a['raw_id']}]}]
        self.assertTrue(check_answer(self.run,self.store(r))['valid'])
        wrong=json.loads(json.dumps(r));wrong['findings'][0]['evidence'][0]['quote']=a['raw_id'][:-1]
        result=check_answer(self.run,self.store(wrong))
        self.assertFalse(result['valid']);self.assertIn('quote_not_found',[e['code'] for e in result['errors']])
        self.assertTrue(finish(self.run,self.store(r))['accepted'])

    def test_missing_quote_preflight_multiple_errors_and_no_receipt(self):
        r=self.answer();a,b=self.with_id,self.second
        r['findings']=[{'type':'duplicate','status':'suspected','priority':'P2',
            'record_keys':[a['record_key'],b['record_key']],
            'reason':'Synthetic',
            'evidence':[{'record_key':a['record_key'],'quote':'NOT-IN-TEXT'}]}]
        before=(self.run/'state.sqlite3').read_bytes()
        result=check_answer(self.run,self.store(r))
        self.assertFalse(result['valid'])
        self.assertGreaterEqual(result['error_count'],2)
        self.assertFalse((self.run/'small.receipt.json').exists())
        with connect(self.run) as db:
            self.assertEqual(db.execute("SELECT state FROM tasks WHERE kind='whole'").fetchone()['state'],'pending')
        # preflight reads DB without touching task state; strict byte identity tested separately.
        self.assertEqual(before,(self.run/'state.sqlite3').read_bytes())
        phase=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(phase['preflight_count'],1)
        self.assertEqual(phase['preflight_failed_count'],1)
        self.assertIn('步骤4内部细分',(self.run/'progress.html').read_text(encoding='utf-8'))

    def test_reason_only_id_prohibited_and_context_explicit(self):
        r=self.answer();a,b=self.with_id,self.second
        r['findings']=[{'type':'duplicate','status':'suspected','priority':'P2',
            'record_keys':[a['record_key']],
            'reason':'Suspected relation with '+b['raw_id'],
            'evidence':[{'record_key':a['record_key'],'field':'raw_id','quote':a['raw_id']}]}]
        result=check_answer(self.run,self.store(r))
        self.assertFalse(result['valid'])
        self.assertIn('id_only_in_reason',[e['code'] for e in result['errors']])
        r['findings'][0]['context_record_keys']=[b['record_key']]
        self.assertTrue(check_answer(self.run,self.store(r))['valid'])
        r['findings'][0]['context_record_keys']=[]
        r['findings'][0]['record_keys'].append(b['record_key'])
        r['findings'][0]['evidence'].append({'record_key':b['record_key'],'field':'raw_id','quote':b['raw_id']})
        self.assertTrue(check_answer(self.run,self.store(r))['valid'])

    def test_preflight_and_finish_same_rules(self):
        r=self.answer();r['checks']['conflict']='not_run'
        self.assertFalse(check_answer(self.run,self.store(r))['valid'])
        with self.assertRaises(ValueError):finish(self.run,self.store(r))
        r['checks']['conflict']='done'
        self.assertTrue(check_answer(self.run,self.store(r))['valid'])
        self.assertTrue(finish(self.run,self.store(r))['accepted'])

    def test_cli_preflight_exit_code_and_readonly_tasks(self):
        a=self.with_id;r=self.answer()
        r['findings']=[{'type':'missing_description','priority':'P3','status':'pending_review',
            'record_keys':[a['record_key']],'reason':'Synthetic',
            'evidence':[{'record_key':a['record_key'],'quote':'invented'}]}]
        command=[sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/vfl_small.py'),
            '--run',str(self.run),'check-answer','--answer',str(self.run/'answer.json')]
        self.store(r);result=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertFalse(json.loads(result.stdout)['valid'])
        r['findings'][0]['evidence'][0].update(field='raw_id',quote=a['raw_id'])
        self.store(r);result=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)['valid'])
        with connect(self.run) as db:
            self.assertEqual(db.execute("SELECT state FROM tasks WHERE kind='whole'").fetchone()['state'],'pending')
        self.assertFalse((self.run/'small.receipt.json').exists())

    def test_model_substages_events_retry_and_unclassified(self):
        s=snapshot(_load(self.run))['stages'][3]
        self.assertEqual(len(s['substages']),5)
        self.assertEqual(s['substages'][0]['event_count'],1)
        self.assertEqual(s['substages'][0]['program_auto_count'],1)
        time.sleep(0.004)
        enter_model_substage(self.run,'4.1');time.sleep(0.005)
        enter_model_substage(self.run,'4.2',source='program_auto');time.sleep(0.005)
        with self.assertRaisesRegex(ValueError,'backward'):
            enter_model_substage(self.run,'4.1')
        enter_model_substage(self.run,'4.4',source='program_auto');time.sleep(0.005)
        enter_model_substage(self.run,'4.5',source='program_auto')
        s=snapshot(_load(self.run))['stages'][3]
        self.assertGreater(s['substages'][0]['duration_seconds'],0)
        self.assertLess(s['substage_unclassified_seconds'],0.025)
        self.assertEqual(s['substages'][2]['event_count'],0)
        self.assertEqual(len(s['attempts'][-1]['substages']),4)
        self.assertEqual(s['substage_event_gaps'],['4.3'])
        self.assertIn('sub-unclassified',(self.run/'progress.html').read_text(encoding='utf-8'))
        self.assertTrue(finish(self.run,self.store(self.answer()))['accepted'])
        stage=snapshot(_load(self.run))['stages'][3]
        self.assertIsNone(stage['substages'][3]['active_start_epoch'])
        self.assertLessEqual(sum(x['duration_seconds'] for x in stage['substages']),stage['duration_seconds']+0.025)


if __name__=='__main__':unittest.main()
