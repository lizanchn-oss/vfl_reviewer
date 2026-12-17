from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from test_batch_060 import fixture
from test_opencode_061 import ROOT
from vfl_data import file_hash


def install(root):
    src=Path(__file__).with_name('fake_acp_062.py')
    if os.name=='nt':
        exe=root/'opencode.cmd'
        exe.write_text('@"'+sys.executable+'" -B "'+str(src)+'" %*\r\n')
    else:
        exe=root/'opencode'
        exe.write_bytes(b'#!/usr/bin/env python3\n'+src.read_bytes())
        exe.chmod(0o755)
    subprocess.run([sys.executable,'-B',str(ROOT/'install_opencode.py'),'--project','.',
                    '--exe',str(exe)],cwd=root,capture_output=True,check=True)
    wf=root/'.opencode/skills/vfl-workflow'
    return [sys.executable,'-B',str(wf/'scripts/vfl_opencode.py'),'review','--exe',str(exe),
            '--model','internal/test','--run','run','--source','source.xlsx']


class Acp(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='vfl test ')
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.cmd=install(self.root)
        source=self.root/'source.xlsx'
        fixture(source,9)
        self.sha=file_hash(source)
        (self.root/'small.json').write_text('{"local_items":2,"pair_items":4,"context_tokens":200000,"reserved_tokens":40000,"timeout":2}')
        self.run=self.root/'run'

    def invoke(self,mode='',stop=None,limit=0,turns=6):
        cmd=self.cmd+['--limit',str(limit),'--turns',str(turns)]
        if not self.run.exists():
            cmd+=['--profile','small.json']
        proc=subprocess.run(cmd,cwd=self.root,env={**os.environ,'VFL_API_KEY':'PRIVATE_KEY','ACP_TEST':mode},
                            capture_output=True,timeout=25)
        self.assertNotIn(b'PRIVATE_',proc.stderr+proc.stdout)
        reply=json.loads(proc.stdout)
        self.assertEqual(reply.get('stop'),stop,reply)
        self.assertEqual(proc.returncode,2 if stop else 0)
        self.assertEqual(file_hash(self.root/'source.xlsx'),self.sha)
        return reply

    def log(self):
        return [json.loads(line) for line in (self.run/'report'/'acp-turns.jsonl').read_text().splitlines()]

    def test_ledger_and_rotation(self):
        r=self.invoke(turns=3)
        self.assertTrue(r['all_scheduled_reviewed'])
        self.assertEqual(r['worker_processes'],1)
        self.assertTrue(r['semantic_probe'])
        self.assertEqual(r['acp']['sample_done'],2)
        self.assertEqual(r['acp']['differences'],0)
        logs=self.log()
        self.assertEqual(max(x['turn'] for x in logs),3)
        self.assertTrue(any(x['reason']=='turn_limit' for x in logs))
        self.assertEqual(r['process_prompts'],len(logs))
        self.assertEqual(r['sessions_started'],len(set(x['session_hash'] for x in logs)))
        for h in {x['session_hash'] for x in logs}:
            self.assertEqual(len({x['kind'] for x in logs if x['session_hash']==h}),1)
        self.assertTrue(all(b'PRIVATE_REASONING' not in f.read_bytes() and b'PRIVATE_KEY' not in f.read_bytes()
                            for f in self.run.rglob('*') if f.is_file()))

    def test_semantic_gate(self):
        r=self.invoke('all-ok','semantic_probe_failed')
        self.assertEqual(r['calls'],0)
        self.assertFalse(r['all_scheduled_reviewed'])

    def test_no_model_change(self):
        self.invoke('wrong-model','acp_model_or_worker_mismatch')

    def test_mid_session_drift(self):
        self.invoke('drift','acp_model_or_worker_mismatch')

    def test_broken_worker(self):
        self.invoke('timeout','acp_timeout')

    def test_no_external_requests(self):
        self.invoke('permission','acp_client_request_denied')

    def test_no_tool_calls(self):
        self.invoke('tool','unexpected_tool')

    def test_no_cross_session(self):
        self.invoke('wrong-session','mixed_session')

    def test_duplicate_sessions(self):
        self.invoke('reuse','session_reused')

    def test_no_usage(self):
        self.assertTrue(self.invoke('no-usage')['all_scheduled_reviewed'])
        self.assertTrue(all(x['estimate']>0 and x['used'] is None for x in self.log()))

    def test_context(self):
        r=self.invoke('context')
        self.assertTrue(r['all_scheduled_reviewed'])
        self.assertNotIn('split',r['batches'])
        logs=self.log()
        self.assertEqual(logs[3]['batch'],logs[4]['batch'])
        self.assertNotEqual(logs[3]['session_hash'],logs[4]['session_hash'])

    def test_saturated(self):
        r=self.invoke('saturated')
        self.assertEqual(r['acp']['review_sessions'],r['calls'])
        self.assertTrue(any(x['reason']=='budget' for x in self.log()))

    def test_split_fresh(self):
        r=self.invoke('length')
        self.assertEqual(r['batches']['split'],1)
        self.assertTrue(r['all_scheduled_reviewed'])

    def test_invalid_fresh_retry(self):
        r=self.invoke('missing')
        self.assertTrue(r['all_scheduled_reviewed'])
        self.assertEqual(r['calls'],r['batches']['done']+1)
        self.assertTrue(any(x['reason']=='invalid_receipt' for x in self.log()))

    def test_disagree(self):
        r=self.invoke('disagree')
        self.assertGreater(r['acp']['differences'],0)
        self.assertFalse(r['declared_review_complete'])
        audit=json.loads((self.run/'report/rechecks.jsonl').read_text().splitlines()[0])
        report=json.loads((self.run/'report/review.json').read_text(encoding='utf-8'))
        self.assertEqual(len(report['disagreements']),r['acp']['differences'])
        self.assertTrue(report['disagreements'][0]['sources'])
        self.assertTrue(audit['differences'])
        self.assertFalse(audit['original']['issues'])
        self.assertTrue(audit['answer']['issues'])

    def test_acp_only_no_fallback(self):
        self.cmd+=['--transport','acp']
        reply=self.invoke('closed','acp_closed')
        self.assertEqual(reply['calls'],0)

    def test_isolated_turns(self):
        r=self.invoke(turns=1)
        self.assertEqual(r['acp']['review_sessions'],r['calls'])

    def test_resume(self):
        r=self.invoke(limit=2)
        self.assertEqual(r['batches']['done'],2)
        r=self.invoke(limit=r['batches']['pending'])
        self.assertTrue(r['all_scheduled_reviewed'])
        self.assertFalse(r['declared_review_complete'])
        self.assertEqual(r['acp']['sample_done'],0)
        r=self.invoke()
        self.assertEqual(r['calls'],0)
        self.assertEqual(r['acp']['sample_done'],2)
        with sqlite3.connect(self.run/'state.sqlite3') as db:
            self.assertEqual(db.execute("SELECT count(*) FROM calls").fetchone()[0],r['batches']['done'])
