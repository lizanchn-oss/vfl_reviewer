"""v0.5.16: duplicate Feature IDs are report facts, not a model inference task."""
import json
import tempfile
import unittest
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from openpyxl import Workbook
from render_html import adapt, render, validate
from vfl_small import start, build
from vfl_data import connect
from vfl_jobs import export_report
from vfl_review import whole_hints


def feature(key, level, raw_id, id_cell, description=''):
    desc_cell=('C' if level==1 else 'E')+id_cell[1:]
    refs=[{'sheet':'Sheet1','coordinate':id_cell}]
    if description:refs.append({'sheet':'Sheet1','coordinate':desc_cell})
    return {'record_key':key,'role':'feature','level':level,'raw_id':raw_id,
            'text':description,'source_refs':refs,
            'text_source_refs':[refs[-1]] if description else []}


class DuplicateFeatureReport0516(unittest.TestCase):
    def test_same_level_duplicate_is_direct_p2_report_with_exact_id_locations(self):
        f1=feature('f1',2,'FL_mem','D5','description one')
        f2=feature('f2',2,'FL_mem','D30','description two')
        model=adapt({'records':[f1,f2], 'review_findings':[]})
        probs=[p for p in model['problems'] if p['category']=='重复ID']
        self.assertEqual(len(probs),1)
        p=probs[0]
        self.assertEqual((p['title'],p['priority'],p['status']),('二级 Feature ID 重复','P2','confirmed'))
        self.assertEqual(p['record_keys'],['f1','f2'])
        self.assertEqual([x['coordinate'] for x in p['sources'][:2]],['D5','D30'])
        self.assertEqual(model['duplicate_id_groups'],1)
        self.assertIn('不据此断定业务内容重复',p['reason'])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'report.html';render({'records':[f1,f2],'review_findings':[]},path)
            self.assertEqual(validate(path)['status'],'passed')

    def test_same_id_different_level_is_not_same_level_duplicate_and_tp_unchanged(self):
        f1=feature('f1',1,'FL_mem','B5')
        f2=feature('f2',2,'FL_mem','D30')
        t1={'record_key':'t1','role':'testpoint','raw_id':'TP_DUP','text':'one','source_refs':[{'sheet':'Sheet1','coordinate':'F31'}]}
        t2={'record_key':'t2','role':'testpoint','raw_id':'TP_DUP','text':'two','source_refs':[{'sheet':'Sheet1','coordinate':'F32'}]}
        model=adapt({'records':[f1,f2,t1,t2]})
        self.assertEqual(len([p for p in model['problems'] if p['category']=='重复ID']),1)
        self.assertEqual(model['duplicate_id_groups'],1)

    def test_model_hints_exclude_feature_id_repetitions_and_keep_tp_hints(self):
        rs={'f1':feature('f1',2,'FL_mem','D5'),
            'f2':feature('f2',2,'FL_mem','D30'),
            't1':{'role':'testpoint','raw_id':'TP','text':'one'},
            't2':{'role':'testpoint','raw_id':'TP','text':'two'}}
        hints=whole_hints(rs,list(rs))
        ids=[g['raw_id'] for g in hints['groups'] if g['reason']=='same_id']
        self.assertNotIn('FL_mem',ids)
        self.assertIn('TP',ids)

    def test_duplicate_finding_from_model_is_not_double_counted(self):
        f1=feature('f1',2,'FL_mem','D5');f2=feature('f2',2,'FL_mem','D30')
        found={'type':'duplicate_id','record_keys':['f1','f2'],'reason':'model says the same ID'}
        model=adapt({'records':[f1,f2],'review_findings':[found]})
        matching=[p for p in model['problems'] if p['category']=='重复ID']
        self.assertEqual(len(matching),1)
        self.assertEqual(matching[0]['title'],'二级 Feature ID 重复')

    def test_real_xlsx_tree_and_c_only_func_notes_are_not_feature_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            tmp=Path(temp);wb=Workbook();s=wb.active;s.title='Sheet1'
            s.append(['hvp plan memsys','feature','skip','feature','skip','feature','skip'])
            s.append(['plan',None,'Feature discrption特性描述',None,'Subfeature discrption子特性描述',None,'Testpoint description测试点说明'])
            s['B3']='FL_ROOT';s['D4']='FL_mem';s['E4']='first';s['C4']='func9.1'
            s['F5']='TP1';s['G5']='test buffer read'
            s['D8']='FL_mem';s['E8']='second';s['C8']='func9.1'
            s['F9']='TP2';s['G9']='test buffer write'
            src=tmp/'source.xlsx';run=tmp/'run';wb.save(src)
            state=start(src,run)
            self.assertTrue(state['auto_core_layout_confirmed'])
            outcome=build(run,state['auto_core_mapping']);self.assertEqual(outcome['route'],'whole')
            content=(run/'review.txt').read_text(encoding='utf-8')
            self.assertNotIn('func9.1',content)
            with connect(run) as db:
                out=export_report(db,run,run/'report')
            report=json.loads(Path(out['json']).read_text(encoding='utf-8'))
            model=adapt(report)
            repeats=[p for p in model['problems'] if p['category']=='重复ID']
            self.assertEqual(len(repeats),1)
            self.assertEqual([p['coordinate'] for p in repeats[0]['sources'][:2]],['D4','D8'])
            notes=[p for p in model['problems'] if p['category']=='待用户确认']
            # Both func9.1 author notes remain; an empty root-feature description
            # is now additionally shown as deterministic P3 pending.
            self.assertEqual(len([p for p in notes if any(x['coordinate'] in ('C4','C8') for x in p['sources'])]),2)
            self.assertTrue(any('配对描述' in p['title'] for p in notes))
            self.assertEqual(validate(run/'report/review.html')['status'],'passed')

if __name__=='__main__':unittest.main()
