"""v0.5.10 column firewall: H+ is raw-display-only, never VFL Review input."""
import hashlib
import json
import tempfile
import sys
import unittest
from pathlib import Path
from openpyxl import Workbook
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from vfl_data import connect, normalize, import_corpus
from vfl_small import start, build, confirm_draft
from vfl_excel import main as excel_main
from vfl_progress import snapshot, _load
from vfl_jobs import export_report

class ReviewColumnScope0510(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.src=self.base/'input.xlsx';self.run=self.base/'run'

    def make(self, variant=False, g_only=False):
        wb=Workbook();ws=wb.active;ws.title='vmm_planner'
        ws.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip','FAKE_VERSION'])
        ws.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明','H_测试类型不匹配'])
        ws['A3']='标题';ws['B4']='FL_CORE';ws['D4']='FL_CHILD'
        ws['F5']='TP_A';ws['G5']='当 mode=0 时 write 有效'
        ws['F6']='TP_B';ws['G6']='当 mode=0 时 write 无效'
        ws['C7']='func1.6';ws['E8']='人工辅助标志'
        # Contradictory H+ metadata must be fully ignored, even across a huge H-only tail.
        ws['H5']='INTERNAL_H_SECRET_'+('B' if variant else 'A')
        ws['I6']='Do not compare this H+ mode';ws['Z5']='HIDDEN_Z_SENTINEL';ws['AA1000']='H+ONLY_1000'
        ws['J7']='=1+2';ws['H6']='V3' if variant else 'V1'
        ws.column_dimensions['H'].hidden=True
        if g_only: ws['G9']='G-only continuation requiring focused mapping'
        wb.save(self.src)

    def test_standard_fast_path_excludes_all_h_later_and_preserves_raw(self):
        self.make();hash_before=hashlib.sha256(self.src.read_bytes()).hexdigest()
        started=start(self.src,self.run)
        self.assertTrue(started['auto_core_layout_confirmed'])
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'],'completed')
        layout=(self.run/'layout.txt').read_text();summary=(self.run/'layout-summary.txt').read_text()
        self.assertNotIn('HIDDEN_Z_SENTINEL',layout+summary)
        self.assertNotIn('INTERNAL_H_SECRET',layout+summary)
        self.assertNotIn('FAKE_VERSION',layout+summary)
        self.assertNotIn('extra_column_headers',summary)
        mapping=json.loads((self.run/'mapping.confirmed.json').read_text())
        self.assertEqual(mapping['regions'][0]['field_columns'],{})
        self.assertLessEqual(mapping['regions'][0]['end_row'],8)
        result=build(self.run,started['auto_core_mapping'])
        self.assertEqual(result['route'],'whole')
        self.assertEqual(result['metrics']['row_stats']['source_content_rows'],8)
        body=(self.run/'review.txt').read_text()
        for forbidden in ('HIDDEN_Z_SENTINEL','INTERNAL_H_SECRET','H+ONLY_1000','Do not compare this H+ mode', 'FAKE_VERSION'):
            self.assertNotIn(forbidden,body)
        with connect(self.run) as db:
            from vfl_data import load_records
            records=list(load_records(db).values())
            self.assertTrue(all(not x.get('fields') for x in records))
            self.assertEqual(db.execute('SELECT count(*) FROM audit a JOIN cells c ON a.cell_key=c.key WHERE c.col>=8').fetchone()[0],0)
            report=export_report(db,self.run,self.run/'report')
        data=json.loads(Path(report['json']).read_text())
        original={x['coordinate']:x['value'] for x in data['source_sheet_cells']}
        self.assertEqual(original['Z5'],'HIDDEN_Z_SENTINEL')
        self.assertEqual(original['AA1000'],'H+ONLY_1000')
        self.assertFalse(any(x['data']['coordinate'].startswith(('H','I','J','Z','AA')) for x in data['source_audit']))
        self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(),hash_before)
        self.assertIn('review.html',report['html'])

    def test_h_plus_variations_never_affect_review_hints_or_records(self):
        stats=[]
        for variant in (False,True):
            self.run=self.base/('run_'+str(variant))
            self.make(variant=variant)
            start(self.src,self.run)
            build(self.run,self.run/'mapping.confirmed.json')
            with connect(self.run) as db:
                from vfl_data import load_records
                r=list(load_records(db).values())
                p=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()[0])
            stats.append(([(x['raw_id'],x['text']) for x in r],p['review_hints']['shown']))
        self.assertEqual(stats[0],stats[1])

    def test_vertical_merged_parent_is_still_fast_path(self):
        self.make()
        from openpyxl import load_workbook
        w=load_workbook(self.src);s=w.active;s.merge_cells('B4:B8');w.save(self.src)
        result=start(self.src,self.run)
        self.assertTrue(result['auto_core_layout_confirmed'])
        self.assertEqual(build(self.run,result['auto_core_mapping'])['route'],'whole')

    def test_H_field_mapping_is_rejected_not_requested(self):
        self.make();start(self.src,self.run)
        edit=self.base/'edits.json';edit.write_text(json.dumps({'regions':{'0':{'field_columns':{'version':'H'}}}}))
        with self.assertRaisesRegex(ValueError,'field_columns'):
            confirm_draft(self.run,'core only',edit)
        mapping=json.loads((self.run/'mapping.draft.json').read_text())
        mapping['confirmed']=True;mapping['basis']='core only';mapping['regions'][0]['field_columns']={'version':'H'}
        with connect(self.run) as db:
            with self.assertRaisesRegex(ValueError,'field_columns'):
                normalize(db,mapping)

    def test_G_only_auto_confirms_mapping_and_preserves_user_note_in_html(self):
        self.make(g_only=True);out=start(self.src,self.run)
        self.assertTrue(out['auto_core_layout_confirmed'])
        summary=(self.run/'layout-summary.txt').read_text()
        self.assertIn('g_only_pending_rows',summary)
        self.assertIn('G9',summary)
        self.assertNotIn('G_without_F',summary)
        self.assertNotIn('HIDDEN_Z_SENTINEL',summary)
        self.assertEqual(snapshot(_load(self.run))['stages'][1]['status'],'completed')
        build(self.run,out['auto_core_mapping'])
        body=(self.run/'review.txt').read_text()
        self.assertNotIn('G-only continuation requiring focused mapping',body)
        with connect(self.run) as db:
            from vfl_data import load_records
            records=list(load_records(db).values())
            self.assertEqual(len([r for r in records if r['role']=='testpoint']),2)
            report=export_report(db,self.run,self.run/'report')
        data=json.loads(Path(report['json']).read_text(encoding='utf-8'))
        self.assertEqual(data['pending_g_only_count'],1)
        self.assertEqual(data['pending_g_only_descriptions'][0]['coordinate'],'G9')
        self.assertTrue(any(a['data']['coordinate']=='G9' and a['category']=='auxiliary'
                            and '待用户确认' in a['reason'] for a in data['source_audit']))
        html=Path(report['html']).read_text(encoding='utf-8')
        self.assertIn('无 ID 的测试点说明（待确认）',html)
        # A focused inspect command still limits material to A–G.
        dest=self.base/'inspect.json'
        self.assertEqual(excel_main(['--run',str(self.run),'inspect','--sheet','vmm_planner','--start','1','--end','9','--out',str(dest)]),0)
        self.assertTrue(all(c['column']<=7 for c in json.loads(dest.read_text())['cells']))

if __name__=='__main__':unittest.main()
