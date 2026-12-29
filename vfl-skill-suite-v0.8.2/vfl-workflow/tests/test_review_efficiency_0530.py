"""v0.5.30: strict Whole stage isolation, lock transitions and preview segment handles."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from vfl_progress import enter_model_substage
from vfl_small import (start, build, index_status, index_page, save_candidate_ledger,
                       save_candidate_decisions, save_findings_draft, show_records,
                       search_records, plan_evidence, apply_answer_batch, check_answer, _active_model_substage)
from vfl_data import connect
from test_large_vfl import workbook


class ReviewEfficiency0530(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'source.xlsx';self.run=self.root/'run'
        workbook(self.source,12)
        wb=load_workbook(self.source);ws=wb.active
        self.long_text='复位后检查 buffer read/write 行为；'+('中间验证条件与状态保持。'*30)+'尾部关键状态 tokenXYZ 必须保持禁止写入。'
        ws['G4']=self.long_text
        wb.save(self.source)
        start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified B-G fixture')
        mapping['sheet_discovery']['status']='已找到'
        mp=self.run/'mapping.confirmed.json';mp.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,mp)['route'],'whole')
        with connect(self.run) as db:
            self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.available={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.long_record=next(r for r in self.packet['records'] if r.get('text')==self.long_text)
        self.short_record=next(r for r in self.packet['records'] if r.get('text') and len(r['text'])<=56)

    def _scan(self,page_size=50):
        status=index_status(self.run,page_size=page_size)
        self.index_entries=[]
        for page in range(1,status['page_count']+1):
            result=index_page(self.run,page,page_size=page_size)
            self.index_entries.extend(result['entries'])
        return status

    def _ledger(self,candidates=None):
        path=self.run/'candidate-ledger.input.json'
        path.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':candidates or []},ensure_ascii=False),encoding='utf-8')
        return save_candidate_ledger(self.run,path)

    def _decisions(self,record_key=None,status='suspected'):
        if record_key is None:record_key=self.long_record['record_key']
        path=self.run/'candidate-decisions.input.json'
        payload={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C0001','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'conflict','status':status,'priority':'P2',
                'record_keys':[record_key],'context_record_keys':[],'reason':'同一对象条件描述存在差异'}]}
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        return save_candidate_decisions(self.run,path)

    def _persist(self,record_key=None):
        if record_key is None:record_key=self.long_record['record_key']
        record=self.available[record_key]
        path=self.run/'findings.persist.input.json'
        payload={'schema_version':'whole-findings-persist-input/1','record_identity':{
            record_key:{k:record.get(k) for k in ('raw_id','role','parent_key','source_refs')}}}
        path.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        return save_findings_draft(self.run,path)

    def _to_43(self,record_key=None):
        self._scan();self._ledger([{'candidate_key':'C0001','signal':'possible_conflict',
            'record_keys':[record_key or self.long_record['record_key']],'trigger':'同一对象的条件描述存在差异'}])
        self._decisions(record_key)

    def test_agent_cannot_manually_jump_to_later_phase(self):
        with self.assertRaisesRegex(ValueError,'program-gated'):
            enter_model_substage(self.run,'4.2')
        self.assertEqual(_active_model_substage(self.run),'4.1')

    def test_41_rejects_semantic_and_evidence_fields(self):
        self._scan()
        path=self.run/'bad-ledger.json'
        path.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[
            {'candidate_key':'C1','signal':'possible_conflict','record_keys':[self.long_record['record_key']],
             'trigger':'risk','status':'suspected'}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'exactly candidate_key, signal, record_keys and trigger'):
            save_candidate_ledger(self.run,path)

    def test_41_requires_every_index_page_exactly_once_in_order(self):
        status=index_status(self.run,page_size=2)
        self.assertGreater(status['page_count'],1)
        index_page(self.run,1,page_size=2)
        path=self.run/'candidate-ledger.input.json'
        path.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'must read each page exactly once and in order'):
            save_candidate_ledger(self.run,path)
        for page in range(2,status['page_count']+1):index_page(self.run,page,page_size=2)
        result=save_candidate_ledger(self.run,path)
        self.assertEqual(result['phase_after'],'4.2')

    def test_41_blocks_full_text_search_and_show_record(self):
        with self.assertRaisesRegex(ValueError,'required phase: 4.2/4.4'):
            show_records(self.run,[self.long_record['record_key']])
        with self.assertRaisesRegex(ValueError,'required phase: 4.2'):
            search_records(self.run,query='tokenXYZ')

    def test_42_requires_one_terminal_decision_per_candidate(self):
        self._scan();self._ledger([{'candidate_key':'C0001','signal':'possible_conflict',
            'record_keys':[self.long_record['record_key']],'trigger':'风险信号'}])
        path=self.run/'bad-decisions.json'
        path.write_text(json.dumps({'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[],'findings':[]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'every candidate must receive exactly one terminal decision'):
            save_candidate_decisions(self.run,path)
        self._decisions()
        self.assertEqual(_active_model_substage(self.run),'4.3')
        with self.assertRaisesRegex(ValueError,'required phase: 4.2'):
            save_candidate_decisions(self.run,path)

    def test_43_accepts_identity_only_and_python_materializes_finding(self):
        self._to_43()
        bad=self.run/'bad-persist.json'
        bad.write_text(json.dumps({'schema_version':'whole-findings-persist-input/1','record_identity':{},'findings':[]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'only schema_version=whole-findings-persist-input/1 and record_identity'):
            save_findings_draft(self.run,bad)
        self._persist()
        draft=json.loads((self.run/'findings.draft.json').read_text(encoding='utf-8'))
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        self.assertEqual(draft['schema_version'],'whole-findings-draft/3')
        self.assertEqual(draft['findings'][0]['finding_key'],'F0001')
        self.assertEqual(answer['findings'][0]['priority'],'P2')
        self.assertEqual(_active_model_substage(self.run),'4.4')

    def test_44_semantic_fields_are_locked_and_plan_is_required(self):
        self._to_43();self._persist()
        with self.assertRaisesRegex(ValueError,'plan-evidence first'):
            apply_answer_batch(self.run,self.run/'missing-batch.json')
        plan_evidence(self.run)
        path=self.run/'bad-batch.json'
        path.write_text(json.dumps({'updates':[{'finding_key':'F0001','priority':'P1'}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'immutable or unsupported fields'):
            apply_answer_batch(self.run,path)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        answer['findings'][0]['priority']='P1'
        (self.run/'answer.json').write_text(json.dumps(answer),encoding='utf-8')
        good=self.run/'good-batch.json'
        good.write_text(json.dumps({'updates':[{'finding_key':'F0001','reason':'最终业务解释','evidence':[
            {'record_key':self.long_record['record_key'],'quote':self.long_text[:12]}]}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'semantic Finding skeleton differs'):
            apply_answer_batch(self.run,good)

    def test_check_answer_rejects_direct_edit_of_locked_finding(self):
        self._to_43();self._persist();plan_evidence(self.run)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        answer['findings'][0]['priority']='P1'
        (self.run/'answer.json').write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        result=check_answer(self.run,self.run/'answer.json')
        self.assertFalse(result['valid'])
        self.assertIn('semantic field',str(result['errors']))

    def test_44_show_record_is_restricted_to_evidence_plan(self):
        self._to_43();self._persist();plan_evidence(self.run)
        with self.assertRaisesRegex(ValueError,'restricted to plan-evidence'):
            show_records(self.run,[self.short_record['record_key']])

    def test_44_show_record_cannot_repeat_a_previously_read_record(self):
        self._to_43();self._persist();plan_evidence(self.run)
        self.assertIn(self.long_record['record_key'],json.loads((self.run/'evidence-plan.json').read_text(encoding='utf-8'))['show_record_required_keys'])
        show_records(self.run,[self.long_record['record_key']])
        with self.assertRaisesRegex(ValueError,'one-read per record'):
            show_records(self.run,[self.long_record['record_key']])

    def test_preview_segment_id_resolves_exact_text_without_model_counting(self):
        self._to_43();self._persist()
        # The stable handle is returned by index-page; no character arithmetic is needed.
        row=next(x for x in self.index_entries if x[0]==self.long_record['record_key'])
        self.assertEqual(row[11]['head'],f"{self.long_record['record_key']}::head")
        segment_id=row[11]['head']
        plan_evidence(self.run,index_preview_sufficient=[self.long_record['record_key']])
        batch=self.run/'segment-batch.json'
        batch.write_text(json.dumps({'updates':[{'finding_key':'F0001','reason':'使用预览片段形成最终解释',
            'evidence':[{'record_key':self.long_record['record_key'],'segment_id':segment_id}]}]}),encoding='utf-8')
        apply_answer_batch(self.run,batch)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        self.assertEqual(answer['findings'][0]['evidence'][0]['quote'],self.long_text[:40])

    def test_preview_segment_requires_preview_sufficient_and_rejects_forged_handle(self):
        self._to_43();self._persist();plan_evidence(self.run)
        batch=self.run/'bad-segment.json'
        batch.write_text(json.dumps({'updates':[{'finding_key':'F0001','reason':'test','evidence':[
            {'record_key':self.long_record['record_key'],'segment_id':'R000000::head'}]}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'unknown_preview_segment_id'):
            apply_answer_batch(self.run,batch)

    def test_show_record_is_one_read_per_record_in_42(self):
        self._scan();self._ledger([{'candidate_key':'C0001','signal':'text_anomaly',
            'record_keys':[self.long_record['record_key']],'trigger':'长文本存在异常'}])
        show_records(self.run,[self.long_record['record_key']])
        with self.assertRaisesRegex(ValueError,'one-read only'):
            show_records(self.run,[self.long_record['record_key']])

    def test_cli_and_schemas_expose_v0530_contracts(self):
        script=Path(__file__).resolve().parents[1]/'scripts'/'vfl_small.py'
        result=subprocess.run([sys.executable,str(script),'--help'],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        for name in ('save-candidate-ledger','save-candidate-decisions','save-findings-draft'):
            self.assertIn(name,result.stdout)
        self.assertNotIn('--repair-identities',result.stdout)
        schema_dir=Path(__file__).resolve().parents[1]/'schemas'
        for name in ('whole-candidate-ledger-input.schema.json','whole-candidate-decisions-input.schema.json','whole-findings-persist-input.schema.json'):
            self.assertTrue(json.loads((schema_dir/name).read_text(encoding='utf-8'))['additionalProperties'] is False)


if __name__=='__main__':unittest.main()
