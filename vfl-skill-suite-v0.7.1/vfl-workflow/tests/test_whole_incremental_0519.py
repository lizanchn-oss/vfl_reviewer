"""v0.5.19: bounded 4.3, durable findings, targeted source lookup and evidence checkpoints."""
import json
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from openpyxl import load_workbook
from test_large_vfl import workbook, prepare_whole_findings_v0530, begin_whole_candidate_stage_v0530
from vfl_data import connect, load_records
from vfl_small import (start, build, show_records, save_candidate_decisions, save_findings_draft, plan_evidence,
                       checkpoint_evidence, check_quotes, whole_tp_duplicate_markers, show_mechanical_markers)
from vfl_progress import snapshot, _load
from render_html import adapt, render, validate

ROOT=Path(__file__).resolve().parents[1]


class WholeIncremental0519(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.source=self.root/'fixture.xlsx';self.run=self.root/'run'
        workbook(self.source,8)
        wb=load_workbook(self.source);ws=wb.active
        # Two TP rows share a literal ID but have different descriptions and parent path.
        ws['F5']='TP_0';ws['G5']='mode 字段在模式 1 下验证合法值 0、2'
        wb.save(self.source)
        result=start(self.source,self.run)
        mapping=json.loads((self.run/'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True,basis='Verified standard B-G fixture')
        mapping['sheet_discovery']['status']='已找到'
        mp=self.run/'mapping.json';mp.write_text(json.dumps(mapping),encoding='utf-8')
        self.assertEqual(build(self.run,mp)['route'],'whole')
        with connect(self.run) as db:
            self.packet=json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.records={r['record_key']:r for r in self.packet['records']+self.packet['context_records']}
        self.dupes=[r for r in self.packet['records'] if r.get('role')=='testpoint' and r.get('raw_id')=='TP_0']
        self.assertEqual(len(self.dupes),2)

    def test_unbounded_mechanical_markers_are_deferred_to_a_dedicated_command(self):
        text=(self.run/'review.txt').read_text(encoding='utf-8')
        self.assertIn('show-mechanical-markers',text)
        self.assertNotIn('# Python机械标记',text)
        self.assertNotIn('TP_0',text)
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C1','signal':'possible_duplicate',
            'record_keys':[r['record_key'] for r in self.dupes],'trigger':'重复Testpoint ID'}])
        marker=show_mechanical_markers(self.run,limit=10)
        self.assertEqual(marker['group_count'],1)
        group=marker['groups'][0]
        self.assertEqual(group['record_keys'],[r['record_key'] for r in self.dupes])
        self.assertFalse(group['same_text_exact'])
        self.assertEqual(group['text_comparison_status'],'different')
        self.assertTrue(all(m['source_refs'] for m in group['members']))
        self.assertTrue(all('text_present' in m for m in group['members']))

    def test_exact_text_comparison_handles_missing_and_literal_whitespace(self):
        base={'role':'testpoint','raw_id':'DUP','parent_key':'P','source_refs':[]}
        same=whole_tp_duplicate_markers([{**base,'record_key':'a','text':'x  y'},
                                         {**base,'record_key':'b','text':'x  y'}])[0]
        self.assertTrue(same['same_text_exact'])
        different=whole_tp_duplicate_markers([{**base,'record_key':'a','text':'x  y'},
                                              {**base,'record_key':'b','text':'x y'}])[0]
        self.assertFalse(different['same_text_exact'])
        incomplete=whole_tp_duplicate_markers([{**base,'record_key':'a','text':'x'},
                                               {**base,'record_key':'b','text':''}])[0]
        self.assertIsNone(incomplete['same_text_exact'])
        self.assertEqual(incomplete['text_comparison_status'],'incomplete')
        # Distinct literal IDs are not merged by trimming or case folding.
        groups=whole_tp_duplicate_markers([{**base,'record_key':'a','raw_id':'DUP','text':'x'},
                                           {**base,'record_key':'b','raw_id':' DUP ','text':'x'},
                                           {**base,'record_key':'c','raw_id':'dup','text':'x'}])
        self.assertEqual(groups,[])
        many=[]
        for i in range(12):
            many.extend([{**base,'record_key':f'a{i}','raw_id':f'ID{i}','text':f'text {i}'},
                         {**base,'record_key':f'b{i}','raw_id':f'ID{i}','text':f'text {i} changed'}])
        self.assertEqual(len(whole_tp_duplicate_markers(many)),12)

    def test_show_record_returns_exact_source_and_parent_chain(self):
        target=self.dupes[0]
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C1','signal':'possible_duplicate',
            'record_keys':[target['record_key']],'trigger':'重复ID成员需核查'}])
        result=show_records(self.run,[target['record_key']])
        record=result['records'][0]
        self.assertEqual(record['text'],target['text'])
        self.assertEqual(record['raw_id'],target['raw_id'])
        self.assertTrue(record['source_refs'])
        self.assertTrue(record['parent_chain'])
        self.assertTrue(all('text' not in p for p in record['parent_chain']))
        self.assertIn('B–G',result['note'])

    def _draft(self):
        a,b=self.dupes
        return [{'finding_key':'F0001','type':'duplicate','status':'suspected','priority':'P2',
            'record_keys':[a['record_key'],b['record_key']],
            'reason':'相同测试点标识在不同描述下复用，需结合父级和适用条件判断',
            'context_record_keys':[]}]

    def test_findings_draft_persists_and_auto_transitions_43_to_44(self):
        result=prepare_whole_findings_v0530(self.run,self.packet,self._draft())
        self.assertTrue(result['saved'])
        self.assertEqual(result['phase_before'],'4.3')
        self.assertEqual(result['phase_after'],'4.4')
        self.assertEqual(result['phase_transition_source'],'program_auto')
        saved=json.loads((self.run/'findings.draft.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['finding_count'],1)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        self.assertEqual(answer['findings'][0]['finding_key'],'F0001')
        self.assertEqual(answer['findings'][0]['evidence'],[])
        phase=_load(self.run)['stages'][3]['attempts'][-1]['substages']
        self.assertEqual([x['phase'] for x in phase],['4.1','4.2','4.3','4.4'])
        self.assertEqual(phase[3]['source'],'program_auto')
        self.assertIsNotNone(phase[2]['ended_epoch'])
        self.assertIsNone(phase[3]['ended_epoch'])

    def test_findings_draft_rejects_unknown_record_keys(self):
        a=self.dupes[0]
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C1','signal':'possible_conflict',
            'record_keys':[a['record_key']],'trigger':'candidate'}])
        path=self.run/'bad-decisions.json'
        payload={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C1','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'duplicate','status':'suspected','priority':'P2',
                'record_keys':['R999999'],'context_record_keys':[],'reason':'invalid participant'}]}
        path.write_text(json.dumps(payload),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'record_keys must be a non-empty array of available record keys'):
            save_candidate_decisions(self.run,path)

    def test_evidence_checkpoints_save_two_batches_without_final_validation(self):
        prepare_whole_findings_v0530(self.run,self.packet,self._draft())
        plan_evidence(self.run)
        answer_path=self.run/'answer.json'
        answer=json.loads(answer_path.read_text(encoding='utf-8'))
        a,b=self.dupes
        answer['findings'][0]['evidence']=[{'record_key':a['record_key'],'quote':a['text'][:12]}]
        answer_path.write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        first=checkpoint_evidence(self.run,answer_path)
        self.assertEqual(first['batch'],1);self.assertEqual(first['evidence_count'],1)
        answer['findings'][0]['evidence'].append({'record_key':b['record_key'],'quote':b['text'][:12]})
        answer_path.write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        second=checkpoint_evidence(self.run,answer_path)
        self.assertEqual(second['batch'],2);self.assertEqual(second['evidence_count'],2)
        saved=json.loads((self.run/'evidence.draft.json').read_text(encoding='utf-8'))
        self.assertEqual(len(saved['checkpoints']),2)
        self.assertEqual(len(saved['latest'][0]['evidence']),2)

    def test_batch_quote_check_is_exact_and_read_only(self):
        a,b=self.dupes
        path=self.run/'quotes.json'
        path.write_text(json.dumps({'quotes':[
            {'finding_key':'F0001','record_key':a['record_key'],'quote':a['text'][:10]},
            {'finding_key':'F0001','record_key':b['record_key'],'quote':'not in source'}]},ensure_ascii=False),encoding='utf-8')
        result=check_quotes(self.run,path)
        self.assertFalse(result['valid'])
        self.assertEqual(result['checked_count'],2)
        self.assertEqual(result['errors'][0]['record_key'],b['record_key'])
        self.assertFalse((self.run/'small.receipt.json').exists())
        self.assertIn('NOT submitted',result['submission'])

    def test_html_tp_duplicate_group_shows_exact_text_comparison_and_source_members(self):
        with connect(self.run) as db:
            records=list(load_records(db).values())
        model=adapt({'records':records,'review_findings':[]})
        probs=[p for p in model['problems'] if p['category']=='重复ID' and p['raw_type'].startswith('重复ID（Testpoint')]
        self.assertEqual(len(probs),1)
        p=probs[0]
        self.assertFalse(p['raw']['same_text_exact'])
        self.assertEqual(p['raw']['text_comparison_status'],'different')
        self.assertIn('描述存在差异',p['reason'])
        self.assertEqual(len(p['record_keys']),2)
        self.assertTrue({'F4','F5'}.issubset({x['coordinate'] for x in p['sources']}))
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'report.html';render({'records':records,'review_findings':[]},out)
            self.assertEqual(validate(out)['status'],'passed')
            html=out.read_text(encoding='utf-8')
            self.assertIn('展开原文与判断依据',html)
            self.assertIn('compareRecord',html)

    def test_new_finding_cannot_be_appended_after_decisions_are_locked(self):
        prepare_whole_findings_v0530(self.run,self.packet,self._draft())
        answer_path=self.run/'answer.json';answer=json.loads(answer_path.read_text(encoding='utf-8'))
        a=self.dupes[0]
        answer['findings'][0]['evidence']=[{'record_key':a['record_key'],'quote':a['text'][:10]}]
        answer_path.write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        checkpoint_evidence(self.run,answer_path)
        with self.assertRaisesRegex(ValueError,'required phase: 4.2'):
            save_candidate_decisions(self.run,self.run/'new-decisions.json')
        self.assertEqual(len(json.loads(answer_path.read_text(encoding='utf-8'))['findings']),1)

    def test_cli_exposes_record_lookup_draft_save_and_quote_check(self):
        script=ROOT/'scripts'/'vfl_small.py'
        key=self.dupes[0]['record_key']
        begin_whole_candidate_stage_v0530(self.run,self.packet,[{'candidate_key':'C1','signal':'possible_conflict',
            'record_keys':[key],'trigger':'candidate'}])
        lookup=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'show-record','--record-key',key],capture_output=True,text=True,timeout=20)
        self.assertEqual(lookup.returncode,0,lookup.stderr)
        self.assertEqual(json.loads(lookup.stdout)['records'][0]['record_key'],key)
        decisions={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C1','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'duplicate','status':'suspected','priority':'P2',
                'record_keys':[key],'context_record_keys':[],'reason':'duplicate candidate'}]}
        decision_path=self.run/'candidate-decisions.input.json'
        decision_path.write_text(json.dumps(decisions,ensure_ascii=False),encoding='utf-8')
        saved=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'save-candidate-decisions','--input',str(decision_path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(saved.returncode,0,saved.stderr)
        rec=next(r for r in self.packet['records']+self.packet['context_records'] if r['record_key']==key)
        persist={'schema_version':'whole-findings-persist-input/1','record_identity':{key:{k:rec.get(k) for k in ('raw_id','role','parent_key','source_refs')}}}
        persist_path=self.run/'findings.persist.input.json';persist_path.write_text(json.dumps(persist,ensure_ascii=False),encoding='utf-8')
        saved=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'save-findings-draft','--input',str(persist_path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(saved.returncode,0,saved.stderr)
        plan_evidence(self.run)
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        answer['findings'][0]['evidence']=[{'record_key':key,'quote':rec['text'][:10]}]
        (self.run/'answer.json').write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        checkpoint=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'checkpoint-evidence'],capture_output=True,text=True,timeout=20)
        self.assertEqual(checkpoint.returncode,0,checkpoint.stderr)
        quotes_path=self.run/'quotes.json'
        quotes_path.write_text(json.dumps({'quotes':[{'record_key':key,'quote':rec['text'][:10]}]}),encoding='utf-8')
        checked=subprocess.run([sys.executable,str(script),'--run',str(self.run),
            'check-quotes','--quotes',str(quotes_path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(checked.returncode,0,checked.stderr)
        self.assertTrue(json.loads(checked.stdout)['valid'])


if __name__=='__main__':unittest.main()
