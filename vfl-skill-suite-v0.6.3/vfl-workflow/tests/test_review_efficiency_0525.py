"""v0.5.25: reduce answer-schema rework, redundant reads and low-value reasoning."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
from test_large_vfl import workbook, prepare_whole_findings_v0530
from vfl_small import (start, build, plan_evidence, save_candidate_ledger, save_candidate_decisions,
                       index_status, index_page, check_answer, FINDINGS_SKELETON_REASON_MAX_CHARS)
from vfl_data import connect
from vfl_jobs import validate_result_body
from vfl_templates import receipt


class ReviewEfficiency0525(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source.xlsx'
        workbook(self.source, 8)
        from openpyxl import load_workbook
        wb = load_workbook(self.source)
        ws = wb.active
        self.long_a = '复位后检查 buffer read/write 行为；' + ('中间验证条件与状态保持。' * 18) + '尾部关键状态 token_A 保持禁止写入。'
        self.long_b = '复位后检查 buffer response 行为；' + ('中间握手条件与状态保持。' * 18) + '尾部关键状态 token_B 保持禁止写入。'
        self.short_text = '复位后检查 buffer ready 状态'
        ws['G4'] = self.long_a
        ws['G5'] = self.long_b
        ws['G6'] = self.short_text
        wb.save(self.source)
        self.run = self.root / 'run'
        start(self.source, self.run)
        mapping = json.loads((self.run / 'mapping.draft.json').read_text(encoding='utf-8'))
        mapping.update(confirmed=True, basis='Verified B-G fixture')
        mapping['sheet_discovery']['status'] = '已找到'
        mapping_path = self.run / 'mapping.confirmed.json'
        mapping_path.write_text(json.dumps(mapping, ensure_ascii=False), encoding='utf-8')
        self.assertEqual(build(self.run, mapping_path)['route'], 'whole')
        self.manifest = (self.run / 'review.txt').read_text(encoding='utf-8')
        with connect(self.run) as db:
            self.packet = json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        self.available = {r['record_key']: r for r in self.packet['records'] + self.packet['context_records']}
        self.long_a_record = next(r for r in self.packet['records'] if r.get('text') == self.long_a)
        self.long_b_record = next(r for r in self.packet['records'] if r.get('text') == self.long_b)
        self.short_record = next(r for r in self.packet['records'] if r.get('text') == self.short_text)
        self.parent_key = self.long_a_record.get('parent_key')

    def _enter_44_with_findings(self):
        findings = [
            {'finding_key': 'F0001', 'type': 'conflict', 'status': 'suspected', 'priority': 'P2',
             'record_keys': [self.long_a_record['record_key'], self.long_b_record['record_key']],
             'context_record_keys': [self.parent_key] if self.parent_key else [],
             'reason': '同一对象的响应行为描述存在差异'},
            {'finding_key': 'F0002', 'type': 'mismatch', 'status': 'pending_review', 'priority': 'P3',
             'record_keys': [self.long_a_record['record_key'], self.short_record['record_key']],
             'context_record_keys': [self.long_b_record['record_key']],
             'reason': '相同主记录在另一条发现中作为背景'}
        ]
        prepare_whole_findings_v0530(self.run,self.packet,findings)

    def test_plan_evidence_can_skip_full_text_when_visible_index_fragment_is_sufficient(self):
        self._enter_44_with_findings()
        plan = plan_evidence(self.run, batch_size=1,
                             index_preview_sufficient=[self.long_b_record['record_key']])
        self.assertEqual(plan['show_record_required_keys'], [self.long_a_record['record_key']])
        self.assertEqual(plan['show_record_batches'], [[self.long_a_record['record_key']]])
        self.assertEqual(plan['index_preview_sufficient_record_keys'], [self.long_b_record['record_key']])
        skipped = next(x for x in plan['primary_records'] if x['record_key'] == self.long_b_record['record_key'])
        self.assertEqual(skipped['evidence_source'], 'visible_index_preview_fragment')
        self.assertFalse(skipped['show_record_required'])
        self.assertTrue(skipped['final_check_answer_must_validate_exact_source_substring'])
        metrics = json.loads((self.run / 'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['evidence_plan_index_preview_sufficient_count'], 1)

    def test_preview_sufficient_requires_primary_record_and_nonempty_source(self):
        self._enter_44_with_findings()
        with self.assertRaisesRegex(ValueError, 'Unknown index-preview-sufficient'):
            plan_evidence(self.run, index_preview_sufficient=['R999999'])
        with self.assertRaisesRegex(ValueError, 'must be primary'):
            plan_evidence(self.run, index_preview_sufficient=[self.parent_key])

    def test_skeleton_reason_is_short_and_hard_bounded(self):
        self.assertEqual(FINDINGS_SKELETON_REASON_MAX_CHARS, 64)
        record = self.long_a_record['record_key']
        status=index_status(self.run)
        for page in range(1,status['page_count']+1):index_page(self.run,page)
        ledger=self.run/'candidate-ledger.input.json'
        ledger.write_text(json.dumps({'schema_version':'whole-candidate-ledger-input/1','candidates':[
            {'candidate_key':'C1','signal':'possible_conflict','record_keys':[record],'trigger':'risk'}]}),encoding='utf-8')
        save_candidate_ledger(self.run,ledger)
        decisions={'schema_version':'whole-candidate-decisions-input/1','additional_candidates':[],
            'decisions':[{'candidate_key':'C1','disposition':'REPORT','finding_key':'F0001'}],
            'findings':[{'finding_key':'F0001','type':'conflict','status':'suspected','priority':'P2',
                'record_keys':[record],'context_record_keys':[],'reason':'x'*65}]}
        path=self.run/'decisions.json';path.write_text(json.dumps(decisions),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'short hypothesis of at most 64 characters'):
            save_candidate_decisions(self.run,path)
        decisions['findings'][0]['reason']='x'*64
        path.write_text(json.dumps(decisions),encoding='utf-8')
        self.assertTrue(save_candidate_decisions(self.run,path)['saved'])

    def test_generated_manifest_contains_fast_exclusion_and_preview_rules(self):
        for token in ('noraml/normal', 'MANGER/MANAGER', 'saw', 'realtime', 'MULTI_screen',
                      'preview_segment_ids', '--index-preview-sufficient',
                      'limitations必须是JSON字符串数组', '不为单字段修改创建RUN内临时脚本',
                      '4.1只产出候选清单'):
            self.assertIn(token, self.manifest)

    def test_limitations_is_an_array_and_validator_error_is_actionable(self):
        packet = {'kind': 'structure', 'record_keys': [], 'primary_rows': []}
        invalid = {'status': 'blocked', 'limitations': '未完成原因', 'reviewed_record_keys': []}
        with self.assertRaisesRegex(ValueError, 'limitations must be a JSON array of strings'):
            validate_result_body(packet, invalid)
        valid = {'status': 'blocked', 'limitations': [], 'reviewed_record_keys': [], 'reviewed_rows': [], 'findings': []}
        self.assertIsNone(validate_result_body(packet, valid))

    def test_whole_preflight_returns_specific_limitations_fix_hint_without_record_reads(self):
        answer_path = self.run / 'answer.json'
        answer = json.loads(answer_path.read_text(encoding='utf-8'))
        answer.update(status='complete', reviewed_all=True, reviewed_record_keys=[],
                      checks={'duplicate': 'done', 'conflict': 'done', 'historical_remnant': 'done'},
                      global_check='done', scope_notes='All confirmed B-G records reviewed',
                      conclusion='Synthetic complete fixture', limitations='没有限制', findings=[])
        answer_path.write_text(json.dumps(answer, ensure_ascii=False), encoding='utf-8')
        result = check_answer(self.run, answer_path)
        self.assertFalse(result['valid'])
        issue = next(x for x in result['errors'] if x['code'] == 'validation_error')
        self.assertIn('JSON 数组', issue['fix_hint'])
        self.assertIn('不要补读 records', result['next_action'])

    def test_receipt_template_and_worker_contract_keep_limitations_as_array(self):
        result = receipt({'receipt': {'task_id': 'synthetic'},
                          'packet': {'kind': 'branch', 'record_keys': ['R1']}})
        self.assertIsInstance(result['limitations'], list)
        worker = (SUITE / 'vfl-reviewer/references/review-worker.md').read_text(encoding='utf-8')
        self.assertIn('`limitations` 必须是 JSON 字符串数组', worker)
        self.assertIn('没有限制必须写', worker)
        self.assertIn('limitations": []', worker)

    def test_temporary_script_policy_and_cli_option_are_documented(self):
        routing = (SUITE / 'vfl-workflow/references/script-routing.md').read_text(encoding='utf-8')
        whole = (SUITE / 'vfl-workflow/references/whole-review-efficiency.md').read_text(encoding='utf-8')
        self.assertIn('不要为一次性字段修改创建临时 Python 文件', whole)
        self.assertIn('系统临时目录', whole)
        self.assertIn('`text_truncated=true` 只表示有省略', whole)
        self.assertIn('不自动构成全文读取理由', whole)
        self.assertIn('PowerShell', routing)
        script = ROOT / 'scripts' / 'vfl_small.py'
        help_result = subprocess.run([sys.executable, str(script), '--run', str(self.run), 'plan-evidence', '--help'],
                                     capture_output=True, text=True)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('--index-preview-sufficient', help_result.stdout)


if __name__ == '__main__':
    unittest.main()
