"""v0.5.12: diagnostic reasons and harmless A-title merged cells."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook, load_workbook
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from vfl_small import start
from vfl_progress import _load, snapshot


class LayoutRejectReasons0512(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.base=Path(t.name);self.source=self.base/'input.xlsx';self.run=self.base/'run'
        w=Workbook();s=w.active;s.title='Sheet1'
        s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
        s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
        s['A4']='mem VFL'
        s['B5']='FL_MEM';s['D6']='FL_CHILD'
        s['F7']='TP_1';s['G7']='测试缓存行为'
        s['G13']='无 ID 的测试点说明'
        s['F20']='TP_2';s['G20']='正常测试点'
        s['H7']='H+ ignored';s['Z7']='metadata ignored'
        w.save(self.source)

    def modify(self,fn):
        w=load_workbook(self.source);fn(w.active);w.save(self.source)

    def result(self):
        r=start(self.source,self.run)
        summary=(self.run/'layout-summary.txt').read_text(encoding='utf-8')
        payload=json.loads(summary.splitlines()[1])
        self.assertEqual(payload['auto_core_layout_reject_reasons'],r['auto_core_layout_reject_reasons'])
        self.assertNotIn('metadata ignored', summary)
        self.assertNotIn('H+ ignored', summary)
        return r,payload

    def test_a_title_merges_do_not_block_auto_confirmation(self):
        self.modify(lambda s:s.merge_cells('A4:E4'))
        r,p=self.result()
        self.assertTrue(r['auto_core_layout_confirmed'])
        self.assertEqual(r['auto_core_layout_reject_reasons'],[])
        self.assertIn({'sheet':'Sheet1','range':'A4:E4','kind':'auxiliary_a_title'},p['nonblocking_core_merge_examples'])
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'],'completed')

    def test_title_merged_across_all_core_columns_is_safe_if_no_core_data(self):
        self.modify(lambda s:s.merge_cells('A4:Z4'))
        r,p=self.result()
        self.assertTrue(r['auto_core_layout_confirmed'])
        self.assertTrue(any(x['kind']=='auxiliary_a_title' for x in p['nonblocking_core_merge_examples']))

    def test_core_f_g_horizontal_merge_must_explain_exact_range(self):
        self.modify(lambda s:s.merge_cells('F10:G10'))
        r,p=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertIn('core_merge_ambiguous',[x['code'] for x in r['auto_core_layout_reject_reasons']])
        issue=next(x for x in r['auto_core_layout_reject_reasons'] if x['code']=='core_merge_ambiguous')
        self.assertEqual(issue['range'],'F10:G10')
        self.assertEqual(issue['core_intersection'],'F10:G10')
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'],'running')

    def test_title_merge_is_not_safe_if_actual_core_content_on_same_row(self):
        self.modify(lambda s:(s.__setitem__('F4','TP_A'),s.__setitem__('G4','real TP'),s.merge_cells('A4:E4')))
        r,p=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertEqual([x['code'] for x in r['auto_core_layout_reject_reasons']],['core_merge_ambiguous'])
        self.assertEqual(r['auto_core_layout_reject_reasons'][0]['range'],'A4:E4')

    def test_multiline_title_merge_is_not_assumed_safe(self):
        self.modify(lambda s:s.merge_cells('A4:E5'))
        r,_=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertTrue(any(x['code']=='core_merge_ambiguous' for x in r['auto_core_layout_reject_reasons']))

    def test_merges_outside_region_and_h_plus_only_are_ignored(self):
        self.modify(lambda s:(s.merge_cells('A300:E300'),s.merge_cells('H4:Z4')))
        r,_=self.result()
        self.assertTrue(r['auto_core_layout_confirmed'])
        self.assertEqual(r['auto_core_layout_reject_reasons'],[])

    def test_formula_diagnostic(self):
        self.modify(lambda s:s.__setitem__('F12','=1+2'))
        r,_=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertTrue(any(x['code']=='core_formula' and x['coordinate']=='F12' for x in r['auto_core_layout_reject_reasons']))

    def test_header_diagnostic_has_actual_coordinate(self):
        self.modify(lambda s:s.__setitem__('B1','Feature changed'))
        r,_=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertTrue(any(x['code'] in ('no_core_region','header_mismatch') for x in r['auto_core_layout_reject_reasons']))

    def test_diagnostic_capped_with_total_counts_visible(self):
        self.modify(lambda s:[s.__setitem__(f'F{n}', '=1+2') for n in range(40,71)])
        r,p=self.result()
        self.assertFalse(r['auto_core_layout_confirmed'])
        self.assertEqual(r['auto_core_layout_reject_reason_count'],31)
        self.assertEqual(r['auto_core_layout_reject_reason_counts']['core_formula'],31)
        self.assertEqual(len(r['auto_core_layout_reject_reasons']),24)
        self.assertEqual(p['auto_core_layout_reject_reason_count'],31)

    def test_vertical_parent_merge_stays_safe(self):
        self.modify(lambda s:s.merge_cells('B5:B19'))
        r,p=self.result()
        self.assertTrue(r['auto_core_layout_confirmed'])
        self.assertIn({'sheet':'Sheet1','range':'B5:B19','kind':'vertical_parent_or_description'},p['nonblocking_core_merge_examples'])


if __name__=='__main__':unittest.main()
