"""v0.5.9 deterministic layout fast path and bounded Whole A/B/C/D hints."""
import json, tempfile, unittest
from pathlib import Path
from openpyxl import Workbook
from vfl_data import connect
from vfl_small import start, confirm_draft, build, show_review_hints
from test_large_vfl import begin_whole_candidate_stage_v0530
from vfl_index import discover
from vfl_review import whole_global_hints
from render_html import adapt


def row(k,text,version='V1'):
    return {'record_key':k,'role':'testpoint','role_status':'confirmed','raw_id':k,'text':text,
            'fields':{'version':{'raw_value':version}},'source_refs':[{'sheet':'vmm_planner','coordinate':'G5'}]}

class WholeHint059(unittest.TestCase):
    def test_four_lane_compact_hints_and_cap(self):
        rs={'A':row('A','cache_req accepts request when ready'),
            'B':row('B','cache_req accepts request when ready'),
            'C':row('C','当 ready=1 时，mem_rsp 返回有效数据'),
            'D':row('D','当 ready=1 时，mem_rsp 返回无效数据'),
            'E':row('E','pipe_alpha request accepted by scoreboard'),
            'F':row('F','scoreboard request accepted in pipe_alpha')}
        full=discover(rs)
        self.assertIn('A',full['statistics']['by_path'])
        hints=whole_global_hints(rs,full,max_candidates=2)
        self.assertEqual(hints['shown'],2)
        self.assertEqual(hints['omitted_candidates'],len(full['candidates'])-2)
        self.assertTrue(all(len(x['record_keys'])==2 for x in hints['candidates']))
        self.assertTrue(all('text' not in x for x in hints['candidates']))
    def test_end_to_end_whole_index_and_user_note_report(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);src=root/'fixture.xlsx';run=root/'run';w=Workbook();s=w.active;s.title='vmm_planner'
            s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
            s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
            s['B3']='FL_0';s['D3']='FL_0_0';s['C4']='func1.6';s['E5']='可选分组备注'
            s['F6']='TP1';s['G6']='cache_req accepts request when ready'
            s['F7']='TP2';s['G7']='cache_req accepts request when ready'
            w.save(src)
            start(src,run)
            summary=(run/'layout-summary.txt').read_text()
            self.assertIn('optional_user_note_cells',summary)
            self.assertNotIn('可选分组备注',summary)  # avoid model reinterpreting the note
            mp=confirm_draft(run,'Confirmed expected B/C D/E F/G')
            result=build(run,mp)
            self.assertEqual(result['route'],'whole')
            hint=json.loads((run/'whole_candidates.json').read_text())
            self.assertGreaterEqual(hint['statistics']['by_path']['A'],1)
            content=(run/'review.txt').read_text()
            self.assertNotIn('whole-global-hints/1',content)
            with connect(run) as db:packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
            begin_whole_candidate_stage_v0530(run,packet,[])
            hints=show_review_hints(run)['hints']
            self.assertIn('whole-global-hints/1',hints.get('schema',''))
            self.assertIn('paths',json.dumps(hints,ensure_ascii=False))
            with connect(run) as db:
                from vfl_data import load_records
                records=list(load_records(db).values())
                a=db.execute('SELECT category,reason FROM audit WHERE cell_key LIKE ?',('%C4',)).fetchone()
                # source key contains full source identity; validate via all auxiliary audit rows
                audits=[(x['category'],x['reason']) for x in db.execute("SELECT category,reason FROM audit WHERE category='auxiliary'")]
                self.assertTrue(any('待用户确认' in reason for _,reason in audits))
            source_audit=[{'sheet':'vmm_planner','category':'auxiliary','reason':'待用户确认：C/E 单侧内容',
                           'data':{'coordinate':'C4','value':'func1.6'}}]
            report=adapt({'records':records,'source_audit':source_audit})
            problems=[p for p in report['problems'] if p['category']=='待用户确认']
            # Explicit C4 note plus missing paired descriptions are all P3,
            # and none requires an Agent semantic finding.
            self.assertGreaterEqual(len(problems),1)
            self.assertTrue(any(x['sources'][0]['coordinate']=='C4' for x in problems))
            self.assertTrue(all(x['priority']=='P3' and x['status']=='pending' for x in problems))
