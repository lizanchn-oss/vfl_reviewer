"""Standard tree layout: ancestor IDs are written only at branch starts.

These tests check deterministic parsing, not AI judgment or new L3 semantics.
"""
import json
import tempfile
import unittest
from pathlib import Path
from openpyxl import Workbook
from vfl_data import connect, normalize, import_corpus
from vfl_excel import prepare


class TreeInheritance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make_source(self, orphan=False):
        f = self.root / 'tree.xlsx'
        wb = Workbook(); s = wb.active; s.title = 'vmm_planner'
        s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
        s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
        s['A3']='mem VFL'; s['A4']='全局备注（不据此创建Feature）'
        s['B5']='FL_A'; s['D5']='FL_A_1';s['F5']='TP_1';s['G5']='第一项'
        s['D6']='FL_A_2';s['F6']='TP_2'  # optional G absent
        s['F7']='TP_3';s['G7']='继承 D6'
        s['D8']='FL_A_3';s['F8']='TP_4';s['G8']='继承B5'
        s['D15']='FL_A_4';s['F15']='TP_5';s['G15']='继承B5'
        s['D20']='FL_A_5';s['F20']='TP_6';s['G20']='继承B5'
        s['A21']='A列补充内容，不打断层级';s['F22']='TP_7';s['G22']='继承 D20'
        if orphan:
            s['C25']='func1.6'  # optional author-supplied annotation
            s['E26']='此处标记第六种场景'
            s['F27']='TP_MARK';s['G27']='仍继承FL_A_5'
        s['B30']='FL_B'; s['D30']='FL_B_1';s['F30']='TP_8';s['G30']='切到B30'
        s['F31']='TP_9';s['G31']='继承 D30'
        s['G32']='只有描述：角色待判定'
        wb.save(f)
        return f

    def parse(self, orphan=False):
        run = self.root / 'run'; prepare(self.make_source(orphan), run)
        m = json.loads((run / 'mapping.draft.json').read_text(encoding='utf-8'))
        m['confirmed'] = True;m['basis'] = 'Checked actual B/C D/E F/G two-row baseline'
        m['sheet_discovery']['status'] = '已找到'
        with connect(run) as db:
            corpus = normalize(db,m)
            import_corpus(db,corpus)
        return corpus

    def test_parent_inherits_through_blank_ancestors_and_switches_at_B30(self):
        r = self.parse()['records']; by_id = {x['raw_id']: x for x in r if x.get('raw_id')}
        for name in ['FL_A_1','FL_A_2','FL_A_3','FL_A_4','FL_A_5']:
            self.assertEqual(by_id[name]['parent_key'],by_id['FL_A']['record_key'])
        for tp,l2 in [('TP_1','FL_A_1'),('TP_2','FL_A_2'),('TP_3','FL_A_2'),
                      ('TP_4','FL_A_3'),('TP_5','FL_A_4'),('TP_6','FL_A_5'),('TP_7','FL_A_5'),
                      ('TP_8','FL_B_1'),('TP_9','FL_B_1')]:
            self.assertEqual(by_id[tp]['parent_key'],by_id[l2]['record_key'])
            self.assertEqual(by_id[tp]['parent_status'],'confirmed')
        self.assertEqual(by_id['FL_B_1']['parent_key'],by_id['FL_B']['record_key'])
        self.assertNotEqual(by_id['FL_A']['record_key'],by_id['FL_B']['record_key'])

    def test_A_is_auxiliary_optional_description_is_kept_and_G_only_pending(self):
        corpus=self.parse()
        by_id={x['raw_id']: x for x in corpus['records'] if x.get('raw_id')}
        self.assertEqual(by_id['FL_A']['text'],'')  # C is optional
        self.assertEqual(by_id['FL_A_2']['text'],'')  # E is optional
        self.assertEqual(by_id['TP_2']['text'],'')  # G is optional
        self.assertEqual(by_id['TP_2']['role'],'testpoint')
        self.assertEqual(len([r for r in corpus['records'] if r['role']=='testpoint']),9)
        audits={a['coordinate']:a for a in corpus['cell_audit']}
        for key in ['A3','A4','A21']:
            self.assertEqual(audits[key]['category'],'auxiliary')
        self.assertEqual(audits['G32']['category'],'auxiliary')
        self.assertIn('待用户确认',audits['G32']['reason'])

    def test_C_only_label_does_not_invent_feature(self):
        corpus=self.parse(orphan=True)
        self.assertEqual([r.get('raw_id') for r in corpus['records'] if r['role']=='feature' and r['level']==1],['FL_A','FL_B'])
        audits={a['coordinate']:a for a in corpus['cell_audit']}
        self.assertEqual(audits['C25']['category'],'auxiliary')
        self.assertIn('待用户确认',audits['C25']['reason'])
        self.assertEqual(audits['E26']['category'],'auxiliary')
        self.assertEqual(next(r for r in corpus['records'] if r.get('raw_id')=='TP_MARK')['parent_status'],'confirmed')
        by_id={r['raw_id']:r for r in corpus['records'] if r.get('raw_id')}
        self.assertEqual(by_id['FL_B_1']['parent_status'],'confirmed')


if __name__ == '__main__': unittest.main()
