from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from test_batch_060 import fixture
import vfl_opencode as oc
from vfl_batch import Failure,writer_lock

ROOT=Path(__file__).resolve().parents[2]


def fake_exe(path):
    src=Path(__file__).with_name('fake_opencode_061.py')
    if os.name=='nt':
        exe=path/'opencode.cmd'
        exe.write_text('@"'+sys.executable+'" -B "'+str(src)+'" %*\r\n')
    else:
        exe=path/'opencode'
        exe.write_bytes(b'#!/usr/bin/env python3\n'+src.read_bytes())
        exe.chmod(0o755)
    return exe


class Protocol(unittest.TestCase):
    def test_reject_mixed_events(self):
        with self.assertRaisesRegex(Failure,'mixed_session'):
            oc.events('{"type":"text","sessionID":"s","part":{"sessionID":"e","text":"{}"}}')

    def test_reject_missing_session(self):
        with self.assertRaisesRegex(Failure,'missing_session'):
            oc.events('{"type":"text","part":{"text":"{}"}}')

    def test_strict_model_selection(self):
        for value in [None,'default','--foo/test','int/model;whoami','int/a && b']:
            with self.assertRaises(Failure):
                oc.model_id(value)


class OpenCode(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='VFL space ')
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.exe=fake_exe(self.root)
        self.run=self.root/'r'
        self.src=self.root/'源文件.xlsx'
        fixture(self.src)
        self.env={**os.environ,'VFL_API_KEY':'PRIVATE_KEY','VFL_OPENCODE_MODEL':'internal/test'}
        self.env.pop('VFL_WORKER_ACTIVE',None)
        self.install()
        self.script=self.root/'.opencode/skills/vfl-workflow/scripts/vfl_opencode.py'

    def install(self,mode='',want=0):
        proc=subprocess.run([sys.executable,'-B',str(ROOT/'install_opencode.py'),'--project','.',
                             '--exe',str(self.exe)],cwd=self.root,capture_output=True,env={**self.env,'FAKE_MODE':mode})
        self.assertEqual(proc.returncode,want,proc.stderr[:300])

    def command(self,kind='review',mode='',error=None,more=(),env=None):
        args=[sys.executable,'-B',str(self.script),kind,'--exe',str(self.exe)]
        if kind=='review':
            args+=['--source',str(self.src),'--run',str(self.run),'--limit','0']
        proc=subprocess.run(args+list(more),cwd=self.root,env={**self.env,'FAKE_MODE':mode,**(env or {})},
                            capture_output=True,timeout=25)
        self.assertNotIn(b'PRIVATE_',proc.stdout+proc.stderr)
        self.assertEqual(proc.returncode,2 if error else 0,proc.stderr[:400]+proc.stdout[:250])
        reply=json.loads(proc.stdout)
        self.assertEqual(reply.get('stop'),error,reply)
        return reply

    def test_doctor_and_probe(self):
        self.assertEqual(self.command('doctor')['model_calls'],0)
        self.assertFalse(self.command('probe')['workbook_read'])
        self.assertFalse(self.run.exists())

    def test_install_no_overwrite(self):
        self.install(want=1)
        self.assertTrue(self.script.exists())

    def test_version_two(self):
        self.command('doctor','v2','install_project_worker_v2')
        shutil.copyfile(ROOT/'vfl-workflow/assets/worker-v2.md',self.root/oc.WORKER)
        self.assertTrue(self.command(mode='v2')['all_scheduled_reviewed'])

    def test_nested_invoke_blocked(self):
        self.command('probe',error='nested_worker_forbidden',env={'VFL_WORKER_ACTIVE':'1'})

    def test_probe_stops_before_sheet_data(self):
        for mode,err in [('same','session_reused'),('bad','probe_mismatch'),('failed','cli_exit_3'),
                         ('noise','cli_not_jsonl'),('fallback','worker_not_selected'),('no-format','cli_flags_not_supported')]:
            reply=self.command(mode=mode,error=err)
            self.assertEqual(reply['usage']['attempts'],0)
            self.assertEqual(reply['batches']['pending'],2)
            self.assertFalse(reply['declared_review_complete'])

    def test_model_required(self):
        self.command(error='set_approved_provider_and_model',env={'VFL_OPENCODE_MODEL':''})
        self.assertFalse(self.run.exists())

    def test_timeout(self):
        (self.root/'p.json').write_text('{"timeout":1}')
        result=self.command(mode='timeout',error='cli_timeout',more=['--profile','p.json'])
        self.assertEqual(result['stage'],'probe')

    def test_stop_on_tools(self):
        self.command(mode='tool',error='unexpected_tool')

    def test_stop_on_invalid_reply(self):
        reply=self.command(mode='missing',error='invalid_response')
        self.assertEqual(reply['calls'],2)
        self.assertEqual(reply['batches']['pending'],2)

    def test_reuse_session_across_resume(self):
        self.command(mode='same-work',more=['--limit','1'])
        reply=self.command(mode='same-work',error='session_reused')
        self.assertEqual(reply['batches']['done'],1)

    def test_lock(self):
        with writer_lock(self.run):
            self.command(error='writer_busy_or_lock_unavailable')

    def test_split(self):
        result=self.command(mode='length')
        self.assertTrue(result['all_scheduled_reviewed'])
        self.assertGreaterEqual(result['batches']['split'],1)

    def test_bad_header_no_model(self):
        fixture(self.src,modify=lambda s:s.__setitem__('C2','bad header'))
        self.command(error='layout_needs_confirmation')
        self.assertFalse((self.run/'batch-plan.json').exists())

    def test_interrupt_resume(self):
        first=self.command(more=['--limit','1'])
        self.assertEqual(first['batches'],{'done':1,'pending':1})
        self.command(error='different_model_or_mode_use_new_run',more=['--model','internal/other'])
        self.command(mode='exit-work',error='cli_exit_4')
        final=self.command()
        self.assertTrue(final['all_scheduled_reviewed'])
        self.assertEqual(final['calls'],1)
        self.assertEqual(self.command()['calls'],0)
        rows=(self.run/'report'/'cli-sessions.jsonl').read_text().splitlines()
        self.assertEqual(len(rows),8)
        self.assertEqual(len({json.loads(r)['hash'] for r in rows}),8)
        self.assertTrue(all(b'PRIVATE_REASONING' not in f.read_bytes() and b'PRIVATE_KEY' not in f.read_bytes()
                            for f in self.run.rglob('*') if f.is_file()))
        with sqlite3.connect(self.run/'state.sqlite3') as db:
            self.assertEqual(db.execute("SELECT DISTINCT origin FROM batches").fetchall(),[('opencode',)])
