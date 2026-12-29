"""v0.5.18: ensure the model-facing fast loop and diagnostic contract are real."""
import json
import tempfile
import unittest
from pathlib import Path
from test_large_vfl import workbook
from vfl_data import connect
from vfl_small import start, build, check_answer
from vfl_progress import snapshot, _load

ROOT = Path(__file__).resolve().parents[2]


class WholeEfficiency0518(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.run = self.path / 'run'
        self.src = self.path / 'source.xlsx'
        workbook(self.src, 8)
        start(self.src, self.run)
        m = json.loads((self.run / 'mapping.draft.json').read_text(encoding='utf-8'))
        m.update(confirmed=True, basis='Verified standard B-G fixture')
        m['sheet_discovery']['status'] = '已找到'
        path = self.run / 'mapping.json'
        path.write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(build(self.run, path)['route'], 'whole')
        with connect(self.run) as db:
            self.packet = json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])

    def answer(self):
        answer=json.loads((self.run/'answer.json').read_text(encoding='utf-8'))
        answer.update(status='complete',reviewed_all=True,reviewed_record_keys=[],
                      checks={'duplicate':'done','conflict':'done','historical_remnant':'done'},
                      global_check='done',scope_notes='All confirmed core records reviewed',
                      conclusion='Synthetic complete fixture; not an LLM review',limitations=[],findings=[])
        return answer

    def store(self,answer):
        target=self.run/'answer.json'
        target.write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
        return target

    def test_review_payload_prioritizes_preflight_and_no_validator_reverse_engineering(self):
        view=(self.run/'review.txt').read_text(encoding='utf-8')
        header=view.split('\n# record_index manifest')[0]
        self.assertIn('第一版答案写好后立即 check-answer',header)
        self.assertIn('save-findings-draft',header)
        self.assertIn('checkpoint-evidence',header)
        self.assertIn('show-record',header)
        self.assertIn('不要脑内重算',header)
        self.assertIn('不研究 hint 为什么入选/缺席',header)
        self.assertIn('save-candidate-ledger成功自动进入4.2',header)
        self.assertIn('自动进入4.4',header)
        self.assertIn('B–G',header)
        self.assertNotIn('H2=',header)
        self.assertTrue((self.run/'whole_candidates.json').exists())

    def test_bad_quote_gives_fix_hint_without_task_submission(self):
        r=self.answer()
        record=self.packet['records'][0]
        r['findings']=[{'type':'duplicate','status':'suspected','priority':'P2',
            'record_keys':[record['record_key']], 'reason':'synthetic finding',
            'evidence':[{'record_key':record['record_key'],'quote':'definitely_not_in_source_123456'}]}]
        out=check_answer(self.run,self.store(r))
        self.assertFalse(out['valid'])
        issue=next(e for e in out['errors'] if e['code']=='quote_not_found')
        self.assertEqual(issue['record_key'],record['record_key'])
        self.assertIn('raw_id',issue['fix_hint'])
        self.assertIn('不读脚本源码',out['next_action'])
        self.assertFalse((self.run/'small.receipt.json').exists())
        with connect(self.run) as db:
            self.assertEqual(db.execute("SELECT state FROM tasks WHERE kind='whole'").fetchone()['state'],'pending')
        stages=snapshot(_load(self.run))['stages']
        self.assertEqual(stages[3]['substages'][-1]['program_auto_count'],1)
        self.assertEqual(stages[3]['preflight_count'],1)

    def test_valid_draft_says_finish_not_manual_preverification(self):
        out=check_answer(self.run,self.store(self.answer()))
        self.assertTrue(out['valid'])
        self.assertEqual(out['errors'],[])
        self.assertIn('finish',out['next_action'])
        self.assertFalse((self.run/'small.receipt.json').exists())

    def test_missing_evidence_never_recommends_dropping_participants(self):
        r=self.answer()
        record=self.packet['records'][0]
        r['findings']=[{'type':'conflict','status':'suspected','priority':'P2',
            'record_keys':[record['record_key']], 'reason':'synthetic reason','evidence':[]}]
        out=check_answer(self.run,self.store(r))
        self.assertFalse(out['valid'])
        code={e['code']:e['fix_hint'] for e in out['errors']}
        self.assertIn('evidence_missing',code)
        self.assertIn('补充真实来源',code['evidence_missing'])

    def test_authoritative_procedure_loaded_by_main_skill(self):
        main=(ROOT/'vfl-workflow/SKILL.md').read_text(encoding='utf-8')
        guide=(ROOT/'vfl-workflow/references/small-review.md').read_text(encoding='utf-8')
        core=(ROOT/'vfl-workflow/references/whole-review-efficiency.md').read_text(encoding='utf-8')
        worker=(ROOT/'vfl-reviewer/references/review-worker.md').read_text(encoding='utf-8')
        for value in [main,guide,core,worker]:
            self.assertIn('check-answer',value)
        self.assertIn('whole-review-efficiency.md',main)
        self.assertIn('不等于跳过业务审查',core)
        self.assertIn('禁止把“一次预检/finish 就通过”当作目标',core)
        self.assertIn('whole-review-efficiency.md',worker)
        self.assertIn('不等于跳过业务审查',core)
        self.assertIn('禁止把“一次预检/finish 就通过”当作目标',core)


if __name__=='__main__':
    unittest.main()
