"""0.8.2 native default, handoff, feedback, cost and Excel location tests."""
import sqlite3, unittest, json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from openpyxl import load_workbook
import test_native_064 as h
from test_native_080 import submit
import test_memory_066 as memtest
from benchmark_recall_063 import build
import vfl_pacing as pacing
import vfl_throttle as throttle
from vfl_native import delivery
from vfl_timing import evaluate
from vfl_locator import locator
from vfl_execution import distribute
from render_html import adapt,render,validate
from demo_082 import generate


class Native(unittest.TestCase):
    setUp=h.Native.setUp
    step=memtest.Queue.step

    def start_default(self,*args):
        r=self.step(13000,'--source',self.src,*args)
        h.simulate(h.assignments(r)[0],'probe')
        return self.step(13000,'--source',self.src)

    def test_codeagent_auto(self):
        r=self.start_default()
        self.assertEqual((r['scope']['level'],r['delivery']),('light','sync'))

    def test_codeagent_individual_results(self):
        r=self.start_default('--delivery','auto','--background-results')
        self.assertEqual(r['delivery'],'async')

    def test_opencode_sync_override(self):
        self.host='opencode'
        r=self.start_default('--delivery','sync')
        self.assertEqual(r['delivery'],'sync')

    def test_early_refill_and_default(self):
        self.host='opencode'
        build(self.src,658)
        r=self.start_default('--parallel',3)
        self.assertEqual((r['scope']['level'],r['delivery']),('light','async'))
        self.assertIsNone(r['return_after_wave'])
        self.assertEqual(len(r['groups']),3)
        fail=h.execute(h.SCRIPT,'--run',self.run,'--host',self.host,'--resume-missing','--returned','1',check=False)
        self.assertIn('async_requires_completed_group_ids',fail.stdout)
        tasks=dict(zip(r['groups'],r['tasks']))
        first=list(tasks)
        while tasks:
            g=next(iter(tasks))
            path=tasks.pop(g)
            Path(h.read(path)['started']).write_text('START')
            submit({'tasks':[path]})
            r=self.step(13000,'--returned',g)
            if g==first[0]:
                self.assertEqual(r['action'],'delegate')
                self.assertEqual(set(r['active']),set(first[1:]))
            tasks.update(zip(r.get('groups',[]),r.get('tasks',[])))
        self.assertEqual(r['action'],'finished')
        stats=h.read(r['timing_path'])
        self.assertEqual(stats['channels']['review_R']['accepted_units'],676)
        self.assertEqual(stats['channels']['review_P']['accepted_units'],78)
        self.assertIsNone(stats['channels']['review_R']['prompt_tokens'])
        self.assertEqual(r['native']['sample_total'],0)


class Pacing(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(pacing.SCHEMA+throttle.SCHEMA+"""
          CREATE TABLE native_groups(group_id TEXT,phase,result,issued_ns,start_ns,end_ns,wave);
          CREATE TABLE work(id INTEGER PRIMARY KEY,batch,phase,ids,state DEFAULT 'ready',priority,ready_ns,attempt,token);
          CREATE TABLE native_tickets(group_id TEXT,token);
          CREATE TABLE batches(id,kind);
          INSERT INTO batches VALUES('b','pair');
        """)
        throttle.initialize(db,dict(parallel=20,start_cap=16))

    def add(self,num,duration,cap):
        db=self.db
        db.execute("INSERT INTO native_groups VALUES(?,'review','observed',0,1,?,?)",(num,int(duration*1e9),num))
        db.execute("INSERT INTO work VALUES(?,'b','review',?,'done',1000,0,0,?)",(num,json.dumps(['P']*100),num))
        db.execute("INSERT INTO native_tickets VALUES(?,?)",(num,num))
        db.execute("INSERT INTO pacing(wave,cap) VALUES(?,?)",(num,cap))

    def test_sizing(self):
        self.assertEqual([pacing.start_cap(n,'async') for n in (3,8,13,119)],[3,8,13,16])
        self.assertEqual(pacing.start_cap(119,'sync'),8)

    def test_ramp_and_limit(self):
        opt=dict(delivery='async',adaptive_cap=True,parallel=20)
        for i in range(12):throttle.observe(self.db,opt,[i],[],None)
        self.assertEqual(throttle.report(self.db)['current_cap'],20)
        throttle.observe(self.db,opt,[13],[13],70)
        self.assertEqual(throttle.report(self.db)['current_cap'],10)
        self.assertEqual(throttle.budget(self.db,opt,4)['slots'],0)

    def test_async_feedback(self):
        for i in range(4):self.add(i,300,12)
        for i in range(4,8):self.add(i,1000,16)
        self.assertEqual(pacing.async_feedback(self.db),'async_lower_throughput')
        self.assertEqual(throttle.report(self.db)['current_cap'],12)
        self.assertEqual(pacing.async_feedback(self.db),'async_hold')

    def test_dont_resplit_or_recombine(self):
        for i in range(3):self.add(i,2400,16)
        db=self.db
        ids=['P'+str(i) for i in range(101)]
        db.execute("INSERT INTO work VALUES(3,'b','review',?,'ready',2500,0,0,NULL)",(json.dumps(ids),))
        for _ in range(4):pacing.prioritize(db)
        groups=list(db.execute("SELECT ids FROM work WHERE state='ready' ORDER BY id"))
        self.assertEqual(len(groups),2)
        self.assertEqual([k for g in groups for k in json.loads(g[0])],ids)
        assigned=distribute([(3,'pair',200,50,False),(4,'pair',200,51,False)],
                  dict(packets=3,unbundled={3,4}),dict(context_tokens=4000,reserved_tokens=500),1,'review')
        self.assertEqual(len(assigned),1)

    def test_fixed_span_simulation(self):
        self.assertEqual(evaluate(2,[5,10,3,4]),12)
        self.assertRaises(ValueError,evaluate,0,[2])


class Report(unittest.TestCase):
    def test_guide(self):
        with TemporaryDirectory() as d:
            folder=Path(d)
            generate(folder)
            self.assertEqual(validate(folder/'review.html')['problem_count'],5)
            wb=load_workbook(folder/'VFL-locations.xlsx')
            sheet=wb.active
            self.assertEqual(sheet['F3'].hyperlink.location,"'DMA 控制'!G4")
            self.assertEqual(sheet['F4'].hyperlink.location,"'DMA 控制'!G39")
            self.assertEqual(sheet['F3'].hyperlink.target,'DMA-Review.xlsx')
            self.assertFalse(any(cell.data_type=='f' for row in sheet for cell in row))
            wb.close()
            self.assertIn('id="d-xlsx"',(folder/'review.html').read_text())

    def test_safe_location(self):
        with TemporaryDirectory() as d:
            folder=Path(d)
            out=folder/'review.html'
            data=dict(source={'original_path':"C:\\Folder\\A B.xlsx"},
                findings=[dict(type='conflict',reason='=1+1',source_refs=[dict(sheet="A'B",coordinate="G24")])])
            render(data,out)
            file=folder/'VFL-locations.xlsx'
            wb=load_workbook(file)
            self.assertEqual(wb.active['F3'].hyperlink.target,'A%20B.xlsx')
            self.assertEqual(wb.active['F3'].hyperlink.location,"'A''B'!G24")
            self.assertEqual(wb.active['D3'].data_type,'s')
            wb.close()
            file.write_bytes(b'preserve existing')
            render(data,out)
            self.assertEqual(file.read_bytes(),b'preserve existing')
            self.assertNotIn('id="d-xlsx"',out.read_text())
