"""Normal paths must work for small workbooks and rendered evidence must survive."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from test_large_vfl import workbook
from vfl_data import connect, get
from vfl_excel import prepare, main as excel_main
from vfl_templates import receipt, report_template
from render_html import adapt, render, validate, main as render_main


class StandardFlow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()

    def test_small_table_default_entry(self):
        source=self.root/'small.xlsx';workbook(source,count=3);run=self.root/'run'
        prepare(source,run)
        m=json.loads((run/'mapping.draft.json').read_text())
        self.assertFalse(m['confirmed']);self.assertEqual(m['sheet_discovery']['all_sheets'],['vmm_planner'])
        self.assertEqual(excel_main(['--run',str(run),'parse','--mapping',str(run/'mapping.draft.json')]),2)
        m['confirmed']=True;m['basis']='Verified source header and region';m['sheet_discovery']['status']='已找到'
        m['regions'][0]['field_columns']={}
        path=run/'confirmed.json';path.write_text(json.dumps(m))
        self.assertEqual(excel_main(['--run',str(run),'parse','--mapping',str(path)]),0)
        report=json.loads((run/'report/review.json').read_text())
        self.assertEqual(report['testpoint_count'],3);self.assertFalse(report['declared_review_complete'])
        model=adapt(report);self.assertEqual(model['views']['overview'][0]['sheet_discovery']['status'],'已找到')
        self.assertEqual(validate(run/'report/review.html')['records'],5)
        self.assertEqual(excel_main(['--run',str(run),'export','--directory',str(run/'export')]),0)
        html_source = json.loads((run/'export/review.json').read_text())
        self.assertIn('source_sheet_cells', html_source)
        raw_cells = {(c['sheet'], c['coordinate']): c for c in html_source['source_sheet_cells']}
        self.assertIn(('vmm_planner','A1'), raw_cells)  # Header: not limited to TP audit.
        self.assertIn(('vmm_planner','G4'), raw_cells)
        self.assertTrue(adapt(html_source)['sheet_view']['complete'])

    def test_discovery_scans_hidden_shifted_and_all_rows(self):
        from openpyxl import Workbook
        w=Workbook();w.active.title='说明';w.active['A1']='无标准布局'
        s=w.create_sheet('隐藏特性');s.sheet_state='hidden'
        s['C1200']='Feature description';s['E1200']='Subfeature description';s['G1200']='Testpoint description'
        w.save(self.root/'s.xlsx');prepare(self.root/'s.xlsx',self.root/'run')
        d=json.loads((self.root/'run/sheet_discovery.json').read_text())
        self.assertEqual(d['status'],'尚未确认');self.assertEqual(d['candidates'][1]['candidate_header_rows'],[1200])
        self.assertEqual(d['candidates'][1]['hidden_state'],'hidden')

    def test_report_template_not_passed(self):
        model=adapt(report_template());self.assertEqual(model['review_status'],'not_run');self.assertIsNone(model['testpoint_count'])
        out=self.root/'empty.html';render(report_template(),out);self.assertEqual(validate(out)['records'],0)

    def test_receipt_template_does_not_assert_review(self):
        r=receipt({'receipt':{'task_id':'x'},'packet':{'kind':'local','record_keys':['a','b']}})
        self.assertEqual(r['status'],'blocked');self.assertEqual(r['reviewed_record_keys'],[])
        self.assertEqual([x['status'] for x in r['object_extraction']],['unknown','unknown'])

    def test_contract_aliases_evidence_and_extras(self):
        data={'nodes':[{'record_key':'f','role':'feature','level':1,'text':'root','parent_key':None}],
              'testpoints':[{'record_key':'t','role':'testpoint','role_status':'confirmed','parent_key':'f','raw_id':'T',
                             'text':'</script><img src=x onerror=alert(1)>','source_refs':[{'sheet':'表','coordinate':'G4'}]}],
              'review_findings':[{'type':'conflict','record_keys':['t'],'status':'suspected','priority':'P1',
                                  'conditions_comparison':[{'mode':'V1','detail':'条件细节'}],'questions':['待确认问题']}],
              'findings':[{'type':'raw prior evidence'}],'project_extra':{'detail':'不可丢失'}}
        model=adapt(data);self.assertFalse(model['raw_findings']);self.assertEqual(model['views']['hierarchy'][0]['descendant_confirmed_testpoints'],1)
        self.assertEqual(model['views']['findings'][0]['display_sources'][0]['coordinate'],'G4')
        self.assertIn('project_extra',model['views']['additional'][0]);self.assertIn('findings',model['views']['additional'][0])
        out=self.root/'report.html';render(data,out)
        embedded=re.search(r'id="data">(.*?)</script>',out.read_text(),re.S)[1]
        self.assertNotIn('</script>',embedded);self.assertEqual(json.loads(embedded)['original'],data)
        self.assertEqual(validate(out)['findings'],1)

    def test_duplicate_record_cannot_override_source(self):
        with self.assertRaises(ValueError):adapt({'records':[{'record_key':'a'},{'record_key':'a'}]})
        with self.assertRaises(ValueError):adapt({'nodes':[{'record_key':'a','text':'one'}],'testpoints':[{'record_key':'a','text':'two'}]})

    def test_report_refuses_overwrite_input(self):
        p=self.root/'data.json';p.write_text('{}')
        self.assertEqual(render_main([str(p),str(p)]),2);self.assertEqual(p.read_text(),'{}')

    def test_cli_template_help(self):
        script=Path(__file__).parents[1]/'scripts/vfl_templates.py';out=self.root/'proposal.json'
        result=subprocess.run([sys.executable,str(script),'report','--out',str(out)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(out.read_text())['review_summary']['status'],'not_run')

if __name__=='__main__':unittest.main()
