"""v0.5.30 regression: identity mapping is the only 4.3 model input; no post-save repair."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'tests'))
from test_large_vfl import workbook, begin_whole_candidate_stage_v0530
from vfl_small import start, build, save_candidate_decisions, save_findings_draft, plan_evidence
from vfl_data import connect

class ReviewEfficiency0529(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source.xlsx';self.run=self.root/'run'
        workbook(self.source,8)
        from openpyxl import load_workbook
        wb=load_workbook(self.source);ws=wb.active
        self.text_a='检查 buffer response；'+('中间握手条件与状态保持。'*6)+'UNIQUE_MIDDLE_ONLY_529'+('中间握手条件与状态保持。'*6)+'尾部状态 token_A。'
        self.text_b='检查 buffer request；'+('中间握手条件与状态保持。'*12)+'尾部状态 token_B。'
        ws['G4']=self.text_a;ws['G5']=self.text_b;wb.save(self.source)
        start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified standard B-G fixture');mapping['sheet_discovery']['status']='已找到'
        mp=self.run/'mapping.confirmed.json';mp.write_text(json.dumps(mapping,ensure_ascii=False),encoding='utf-8')
        self.assertEqual(build(self.run,mp)['route'],'whole')
        with connect(self.run) as db:self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.available={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.a=next(r for r in self.packet['records'] if r.get('text')==self.text_a)
        self.b=next(r for r in self.packet['records'] if r.get('text')==self.text_b)

    def _to_43(self):
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C0001','signal':'possible_conflict',
            'record_keys':[self.a['record_key']],'trigger':'同一接口行为描述可能存在差异'}])
        path=self.run/'candidate-decisions.input.json'
        payload={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C0001','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'conflict','status':'suspected','priority':'P2',
                'record_keys':[self.a['record_key']],'context_record_keys':[],'reason':'同一接口行为描述存在差异'}]}
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        save_candidate_decisions(self.run,path)

    def _identity_input(self,record):
        item={k:record.get(k) for k in ('raw_id','role','parent_key','source_refs')}
        path=self.run/'findings.persist.input.json'
        path.write_text(json.dumps({'schema_version':'whole-findings-persist-input/1',
            'record_identity':{record['record_key']:item}},ensure_ascii=False),encoding='utf-8')
        return path

    def test_wrong_raw_id_binding_is_rejected_before_skeleton_persistence(self):
        self._to_43();path=self._identity_input(self.a)
        payload=json.loads(path.read_text(encoding='utf-8'))
        payload['record_identity'][self.a['record_key']]['raw_id']=self.b['raw_id']
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'record_identity_mismatch'):
            save_findings_draft(self.run,path)
        self.assertFalse((self.run/'findings.draft.json').exists())
        path=self._identity_input(self.a)
        result=save_findings_draft(self.run,path)
        self.assertTrue(result['saved']);self.assertEqual(result['identity_binding_validated_count'],1)

    def test_persisted_skeleton_has_no_identity_repair_path(self):
        self._to_43();save_findings_draft(self.run,self._identity_input(self.a))
        with self.assertRaisesRegex(ValueError,'required phase: 4.3'):
            save_findings_draft(self.run,self._identity_input(self.b))
        draft=json.loads((self.run/'findings.draft.json').read_text(encoding='utf-8'))
        self.assertEqual(draft['findings'][0]['record_keys'],[self.a['record_key']])
        self.assertFalse((self.run/'findings-draft-repairs.jsonl').exists())

    def test_plan_evidence_rejects_draft_participant_divergence(self):
        self._to_43();save_findings_draft(self.run,self._identity_input(self.a))
        path=self.run/'findings.draft.json';draft=json.loads(path.read_text(encoding='utf-8'))
        draft['findings'][0]['record_keys']=[self.b['record_key']]
        path.write_text(json.dumps(draft,ensure_ascii=False),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'record_identity|candidate-decisions|participant'):
            plan_evidence(self.run)

    def test_cli_exposes_new_stage_commands_and_no_repair_flag(self):
        script=ROOT/'scripts'/'vfl_small.py'
        result=subprocess.run([sys.executable,str(script),'--help'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        for name in ('save-candidate-ledger','save-candidate-decisions','save-findings-draft'):
            self.assertIn(name,result.stdout)
        help_result=subprocess.run([sys.executable,str(script),'--run',str(self.run),'save-findings-draft','--help'],capture_output=True,text=True)
        self.assertEqual(help_result.returncode,0,help_result.stderr)
        self.assertNotIn('--repair-identities',help_result.stdout)

if __name__=='__main__':unittest.main()
