"""v0.5.17: deterministic pending reminders, no semantic guessing or rerouting."""
import json
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook
from vfl_small import start, build
from vfl_data import connect
from vfl_jobs import export_report
from render_html import adapt, validate


class StructuralPending0517(unittest.TestCase):
    def test_no_confirmed_descendants_and_missing_pairs_are_pending_not_errors(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            wb = Workbook(); s = wb.active; s.title = 'vmm_planner'
            s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
            s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
            # A true empty branch, with ID-only B and D.
            s['B3'] = 'FL_EMPTY_L1'; s['D4'] = 'FL_EMPTY_L2'
            # A branch with 1 confirmed TP and another L2 without confirmed TP.
            s['B7'] = 'FL_ACTIVE';s['C7']='Feature description'
            s['D8'] = 'FL_WITH_TP';s['E8']='valid subfeature description'
            s['F9'] = 'TP_F_ONLY'
            s['D10'] = 'FL_NO_TP';s['E10']='run a test after reset'  # looks test-like, still L2
            # Standalone C/E/G notes have no corresponding ID on the same row.
            s['C11'] = 'func9.1';s['E12'] = 'only a reader label';s['G13'] = 'Testpoint description, ID omitted'
            # H+ must not affect pending report, model input, route, or counts.
            s['H200']='an excluded column with a large data row';s['Z10']='ignored H+ content'
            source=td/'case.xlsx'; run=td/'run'; wb.save(source)
            state=start(source,run)
            self.assertTrue(state['auto_core_layout_confirmed'])
            result=build(run,state['auto_core_mapping'])
            self.assertEqual(result['route'],'whole')
            material=(run/'review.txt').read_text(encoding='utf-8')
            self.assertNotIn('func9.1',material)
            self.assertNotIn('only a reader label',material)
            self.assertNotIn('ID omitted',material)
            self.assertNotIn('an excluded column',material)
            self.assertIn('由Python在最终HTML中统一提示',material)
            with connect(run) as db:
                report_files=export_report(db,run,run/'report')
            report=json.loads(Path(report_files['json']).read_text(encoding='utf-8'))
            model=adapt(report)
            by_id={r['raw_id']:r for r in model['views']['records'] if r.get('raw_id')}
            self.assertEqual(model['testpoint_count'],1)
            self.assertEqual(by_id['TP_F_ONLY']['role'],'testpoint')
            self.assertEqual(by_id['TP_F_ONLY']['text'],'')
            self.assertEqual(by_id['FL_NO_TP']['role'],'feature')
            self.assertEqual(by_id['FL_NO_TP']['text'],'run a test after reset')
            self.assertEqual(by_id['TP_F_ONLY']['parent_key'],by_id['FL_WITH_TP']['record_key'])
            parents={r['raw_id']:r for r in model['views']['hierarchy'] if r['role']=='feature'}
            self.assertEqual(parents['FL_EMPTY_L1']['descendant_confirmed_testpoints'],0)
            self.assertEqual(parents['FL_EMPTY_L2']['descendant_confirmed_testpoints'],0)
            self.assertEqual(parents['FL_ACTIVE']['descendant_confirmed_testpoints'],1)
            self.assertEqual(parents['FL_WITH_TP']['descendant_confirmed_testpoints'],1)
            self.assertEqual(parents['FL_NO_TP']['descendant_confirmed_testpoints'],0)
            pending=[p for p in model['problems'] if p['category']=='待用户确认']
            self.assertEqual(len(pending),9)  # B3,D4,F9 plus 3 no-TP plus 3 single-sided notes
            self.assertTrue(all(p['priority']=='P3' and p['status']=='pending' for p in pending))
            # All pending items point to the ID/author-note source, not H+.
            starts={p['title']:p['sources'][0]['coordinate'] for p in pending}
            self.assertEqual(starts['一级 Feature 缺少配对描述（待确认）'],'B3')
            self.assertEqual(starts['二级 Feature 缺少配对描述（待确认）'],'D4')
            self.assertEqual(starts['Testpoint 缺少配对描述（待确认）'],'F9')
            self.assertFalse(any(p['category']=='结构问题' for p in model['problems']))
            self.assertEqual(validate(run/'report/review.html')['status'],'passed')
            self.assertTrue(any(x['coordinate']=='H200' for x in model['sheet_view']['cells']))

    def test_no_tp_is_fact_not_semantic_error(self):
        from render_html import adapt
        f={'record_key':'f','role':'feature','level':2,'raw_id':'FL_run_reset',
           'text':'run a test after reset','source_refs':[{'sheet':'Sheet1','coordinate':'D10'},
                                                        {'sheet':'Sheet1','coordinate':'E10'}],
           'text_source_refs':[{'sheet':'Sheet1','coordinate':'E10'}],
           'role_status':'confirmed'}
        model=adapt({'records':[f],'review_findings':[]})
        no_tp=[p for p in model['problems'] if '暂无已确认下属' in p['title']]
        self.assertEqual(len(no_tp),1)
        self.assertEqual(no_tp[0]['sources'][0]['coordinate'],'D10')
        self.assertEqual((no_tp[0]['category'],no_tp[0]['priority'],no_tp[0]['status']),
                         ('待用户确认','P3','pending'))
        self.assertEqual(model['views']['findings'],[])
        self.assertNotIn('描述看起来像',no_tp[0]['reason'])

if __name__=='__main__': unittest.main()
