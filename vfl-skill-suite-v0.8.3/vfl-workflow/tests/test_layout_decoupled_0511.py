"""v0.5.11: core mapping does not depend on ambiguous, ID-less G notes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from vfl_small import start, build, confirm_draft
from vfl_data import connect, load_records
from vfl_jobs import export_report
from render_html import adapt
from vfl_progress import _load, snapshot


class LayoutDecoupled0511(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.run = self.root / 'run'
        self.source = self.root / 'source.xlsx'

    def make(self, formula=False):
        wb = Workbook()
        sh = wb.active
        sh.title = 'Sheet1'
        sh.append(['hvp plan memsys', 'feature', 'skip', 'feature', 'skip', 'feature', 'skip'])
        sh.append(['plan', None, 'Feature discrption特性描述', None,
                   'Subfeature discrption子特性描述', None,
                   'Testpoint description测试点说明'])
        sh['A4'] = 'mem VFL'  # Normal title, outside the formal tree
        sh['B5'] = 'FL_A'
        sh['D5'] = 'FL_A_1'
        sh['F6'] = 'TP_1';sh['G6'] = '正常的测试点'
        sh['C7'] = 'func1.6'
        sh['E8'] = '仅为阅读方便添加的标志'
        sh['G13'] = '如果插值结果是NAN或者INF，clip会把4x4kill掉吗'
        sh['D15'] = 'FL_A_2'
        sh['F16'] = 'TP_2';sh['G16'] = '正常检查'
        sh['B30'] = 'FL_B';sh['D30'] = 'FL_B_1'
        sh['F31'] = 'TP_3';sh['G31'] = '继承B30'
        sh['G224'] = '对读写buffer进行cross'
        sh['F230'] = 'TP_4';sh['G230'] = '最后一个有效测试点'
        sh['H13'] = '忽略此数据';sh['K224'] = '不存在的版本'
        if formula: sh['F100'] = '=1+2'
        wb.save(self.source)

    def test_two_g_notes_never_block_auto_and_html_has_both(self):
        self.make()
        first = start(self.source, self.run)
        self.assertTrue(first['auto_core_layout_confirmed'])
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'], 'completed')
        summary = (self.run/'layout-summary.txt').read_text(encoding='utf8')
        self.assertIn('g_only_pending_rows', summary)
        self.assertIn('G13', summary)
        self.assertIn('G224', summary)
        self.assertNotIn('G_without_F', summary)
        built = build(self.run, first['auto_core_mapping'])
        self.assertEqual(built['route'], 'whole')
        model_text = (self.run/'review.txt').read_text(encoding='utf8')
        for excluded in ('如果插值结果是NAN或者INF', '对读写buffer进行cross', '忽略此数据', '不存在的版本'):
            self.assertNotIn(excluded, model_text)
        with connect(self.run) as db:
            records = list(load_records(db).values())
            self.assertEqual(len([r for r in records if r['role']=='testpoint']),4)
            t3 = next(r for r in records if r.get('raw_id')=='TP_3')
            l2 = next(r for r in records if r.get('raw_id')=='FL_B_1')
            self.assertEqual(t3['parent_key'], l2['record_key'])
            report = export_report(db, self.run, self.run/'report')
        data = json.loads(Path(report['json']).read_text(encoding='utf8'))
        self.assertEqual(data['pending_g_only_count'], 2)
        self.assertEqual({r['coordinate'] for r in data['pending_g_only_descriptions']}, {'G13','G224'})
        pending = [r for r in data['source_audit'] if (r['data'].get('coordinate') in ('G13','G224'))]
        self.assertEqual(len(pending), 2)
        self.assertTrue(all(r['category']=='auxiliary' and r['reason'].startswith('待用户确认：') for r in pending))
        adapted = adapt(data)
        issues = [p for p in adapted['views']['issues'] if p.get('coordinate') in ('G13','G224')]
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(p['type']=='待用户确认' and p['priority']=='P3' for p in issues))
        linked = [p for p in adapted['problems'] if p['category']=='待用户确认' and
                  any(x['coordinate'] in ('G13','G224') for x in p['sources'])]
        self.assertEqual(len(linked), 2)
        self.assertTrue(all(p['priority']=='P3' and p['status']=='pending' for p in linked))
        self.assertIn('未自动计入', data['scope_notice'])
        self.assertEqual(data['testpoint_count'], 4)

    def test_user_explicitly_confirms_g_only_independent_tp(self):
        self.make();start(self.source, self.run)
        edits = self.root/'edits.json'
        edits.write_text(json.dumps({'regions': {'0': {'row_overrides': {
            '13': {'kind': 'independent_testpoint', 'reason': '用户确认G13是独立测试点，尚未填写F列名称'}
        }}}}, ensure_ascii=False), encoding='utf8')
        mapping = confirm_draft(self.run, '用户确认13行角色', edits)
        built = build(self.run, mapping)
        self.assertEqual(built['route'], 'whole')
        with connect(self.run) as db:
            records = list(load_records(db).values())
            t13 = [r for r in records if r['role']=='testpoint' and r['text'].startswith('如果插值结果')]
            self.assertEqual(len(t13), 1)
            self.assertIsNone(t13[0]['raw_id'])
            report=export_report(db,self.run,self.run/'report')
        self.assertEqual(json.loads(Path(report['json']).read_text())['pending_g_only_count'], 1)

    def test_real_structural_formula_still_blocks_auto(self):
        self.make(formula=True)
        first = start(self.source, self.run)
        self.assertFalse(first['auto_core_layout_confirmed'])
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'], 'running')
        self.assertIn('structural_formula', (self.run/'layout-summary.txt').read_text())


if __name__=='__main__':
    unittest.main()
