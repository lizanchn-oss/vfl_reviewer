"""Concurrency, native volume selection, and live progress observations."""
import json
import os
from pathlib import Path
import sqlite3
import time
import unittest
import test_native_064 as harness
from test_native_064 import read, simulate, assignments, execute, SCRIPT
from benchmark_recall_063 import build
from vfl_parallel import distribute, waves
from openpyxl import load_workbook


class Dispatch(unittest.TestCase):
    setUp=harness.Native.setUp
    step=harness.Native.step
    ready=harness.Native.ready

    def start(self,n,**options):
        build(self.src,n-3)
        self.ready()
        args=[value for k,v in options.items() for value in ('--'+k,str(v))]
        return self.step('--source',self.src,*args)

    def test_200_actual_rows_ignore_format_and_h(self):
        build(self.src,197)
        w=load_workbook(self.src)
        w.active['F9000'].number_format='0.00'
        w.active['H9001']='outside'
        w.save(self.src)
        self.ready()
        r=self.step('--source',self.src)
        self.assertEqual((r['rows'],r['total'],r['dispatch']['calls']),(200,4,8))
        self.assertEqual(r['dispatch']['mode'],'parallel_required')
        self.assertEqual(len(assignments(r)),8)
        self.assertEqual(len(r['task_args']),8)
        self.assertIn('200 行',r['user_update'])
        self.assertIn('8 组',r['user_update'])
        self.assertEqual(self.step('--status')['native']['original_batches'],8)

    def test_300_both_hosts(self):
        r=self.start(300)
        self.assertEqual((r['total'],r['dispatch']['wait_after_launching']),(6,8))
        self.assertEqual(len(assignments(r)),8)
        self.assertEqual(len({f['batch'] for f in assignments(r)}),8)
        for task in r['tasks']:
            data=read(task)
            self.assertEqual(len(data['files']),1)
            self.assertTrue(data['started'].endswith('started.txt'))
        self.host='opencode'
        self.run=self.root/'new'
        o=self.start(300)
        self.assertEqual(o['dispatch'],r['dispatch'])
        self.assertEqual(len(o['tasks']),8)

    def test_explicit_profile_and_parallel(self):
        profile=SCRIPT.parents[1]/'assets/glm-200k-16k.json'
        r=self.start(300,parallel=2,profile=profile)
        self.assertEqual((r['sizing'],r['total'],len(r['tasks'])),('explicit',13,2))

    def test_singleton_and_parallel_limit(self):
        opts=dict(sizing='small',parallel=3,packets=3)
        p=dict(context_tokens=16000,reserved_tokens=4000)
        jobs=[(i,'pair',3000) for i in range(10)]
        assigned=distribute(jobs,opts,p,remaining=10)
        self.assertEqual(len(assigned),8)
        self.assertEqual(len(set(assigned.values())),3)
        self.assertEqual(len(distribute([(0,'local',9000),(1,'pair',9000),(2,'pair',9000),(3,'pair',9000)],opts,p)),3)
        self.assertEqual(len(distribute(jobs,opts,p,audit=True)),3)

    def test_live_file_activity_never_submits(self):
        r=self.start(200,parallel=2)
        def status():
            return self.step('--progress')
        self.assertEqual([g['state'] for g in status()['groups']],['waiting','waiting'])
        task=read(r['tasks'][0])
        Path(task['started']).write_text('START')
        self.assertEqual(status()['groups'][0]['state'],'started')
        f=task['files'][0]
        simulate(dict(f,checkpoints=f['checkpoints'][:1]),'review')
        self.assertEqual(status()['groups'][0]['state'],'partial')
        simulate(dict(f,checkpoints=f['checkpoints'][1:]),'review')
        self.assertEqual(status()['groups'][0]['state'],'written')
        self.assertEqual(self.step('--status')['live']['done'],0)
        out=execute(SCRIPT,'--run',self.run,'--watch','1')
        self.assertGreaterEqual(len(out.stdout.splitlines()),2)
        self.assertEqual(status()['done'],0)
        todo=self.step('--returned',r['groups'][0])
        self.assertEqual(todo['done'],0)
        self.assertEqual(todo['action'],'delegate')
        self.assertEqual(len(todo['active']),1)
        self.assertNotIn(r['groups'][0],status()['active'])

    def test_progress_before_run_and_probe(self):
        self.assertEqual(self.step('--progress')['action'],'not_started')
        self.assertFalse(self.run.exists())
        r=self.step('--probe')
        self.assertEqual(self.step('--progress')['written'],0)
        simulate(assignments(r)[0],'probe')
        self.assertEqual(self.step('--progress')['written'],1)
        self.assertFalse(self.run.exists())
        self.assertEqual(self.step('--watch','0',fail=True)['action'],'stop')

    def test_serial_detected_not_assumed(self):
        self.ready()
        r=self.step('--source',self.src)
        for task in r['tasks']:
            spec=read(task)
            Path(spec['started']).write_text('START')
            time.sleep(0.01)
            for k in spec['files']:
                simulate(k,'review')
        audit=self.step()
        self.assertEqual(audit['previous_timing'],'no_overlap')
        self.assertIn('warning',audit['dispatch'])
        self.assertIn('未观察到',audit['user_update'])
        for k in assignments(audit):
            simulate(k,'audit')
        end=self.step()
        self.assertEqual(end['native']['timing']['unknown'],1)
        self.assertEqual(end['native']['timing']['no_overlap'],1)
        self.assertEqual(end['native']['timing']['overlap'],0)
        self.assertTrue((self.run/'report/native-waves.jsonl').is_file())

    def test_partial_overlaps(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.execute('create table native_groups(wave,phase,group_id,start_ns,end_ns,result)')
        for i,(a,b) in enumerate([(1,7),(4,10),(9,15)]):
            db.execute("insert into native_groups values(1,'review',?,?,?,'observed')",(i,a,b))
        self.assertEqual(next(waves(db))['timing'],'partial')

    def test_preview_matches_auto(self):
        r=self.start(300)
        text=execute(SCRIPT.with_name('vfl_preview.py'),'--source',self.src,'--level','deep').stdout
        info=json.loads(next(x[x.index('{'):] for x in text.splitlines() if 'Default native estimate' in x))
        self.assertEqual(info['planned_batches'],r['total'])
        self.assertEqual(info['first_wave_groups'],len(r['tasks']))
        self.assertEqual(info['waves'],2)
