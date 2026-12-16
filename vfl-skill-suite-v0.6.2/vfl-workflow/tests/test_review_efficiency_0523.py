"""v0.5.23: strict answer diagnostics, deduplicated evidence planning and CLI coverage."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from vfl_small import (start, build, inspect_answer, check_answer, plan_evidence, finish,
                       show_records, _read_json_file,
                       DuplicateJSONKeyError)
from vfl_data import connect
from test_large_vfl import workbook, prepare_whole_findings_v0530


class ReviewEfficiency0523(unittest.TestCase):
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
        db = connect(self.run)
        try:
            self.packet = json.loads(db.execute("SELECT packet FROM tasks WHERE kind='whole'").fetchone()['packet'])
        finally:
            db.close()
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

    def test_duplicate_json_keys_are_reported_with_effective_top_level_values(self):
        answer_path = self.run / 'answer.json'
        body = answer_path.read_text(encoding='utf-8').rstrip()
        self.assertTrue(body.endswith('}'))
        body = body[:-1] + ', "reviewed_all": true, "status": "complete"}\n'
        answer_path.write_text(body, encoding='utf-8')

        inspected = inspect_answer(self.run, answer_path)
        self.assertTrue(inspected['parse_ok'])
        self.assertEqual(inspected['duplicate_key_count'], 2)
        effective = inspected['effective_summary']['effective_top_level_values']
        self.assertTrue(effective['reviewed_all'])
        self.assertEqual(effective['status'], 'complete')
        self.assertTrue(any(x['json_path'] == '$/reviewed_all' for x in inspected['duplicate_keys']))

        checked = check_answer(self.run, answer_path)
        self.assertFalse(checked['valid'])
        self.assertEqual({x['code'] for x in checked['errors']}, {'duplicate_json_key'})
        self.assertIn('inspect-answer', checked['next_action'])
        self.assertIn('Python独占写入', checked['next_action'])
        self.assertEqual(checked['answer_inspection']['effective_top_level_values']['status'], 'complete')
        metrics = json.loads((self.run / 'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics.get('show_record_call_count', 0), 0)
        with self.assertRaisesRegex(DuplicateJSONKeyError, 'Duplicate JSON object key'):
            finish(self.run, answer_path)
        db = connect(self.run)
        try:
            state = db.execute("SELECT state FROM tasks WHERE kind='whole'").fetchone()['state']
        finally:
            db.close()
        self.assertNotEqual(state, 'complete')
        self.assertFalse((self.run / 'small.receipt.json').exists())

    def test_non_object_json_root_is_rejected_without_record_reads(self):
        answer_path = self.run / 'answer.json'
        answer_path.write_text('[{"status":"blocked"}]', encoding='utf-8')
        inspected = inspect_answer(self.run, answer_path)
        self.assertEqual(inspected['effective_summary']['top_level_type'], 'list')
        checked = check_answer(self.run, answer_path)
        self.assertEqual(checked['errors'][0]['code'], 'invalid_answer_root')
        self.assertIn('JSON object', checked['next_action'])
        metrics = json.loads((self.run / 'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics.get('show_record_call_count', 0), 0)

    def test_nested_duplicate_keys_are_rejected_by_strict_loader(self):
        path = self.root / 'nested.json'
        path.write_text('{"findings":[{"finding_key":"F1","status":"definite","status":"suspected"}]}', encoding='utf-8')
        with self.assertRaises(DuplicateJSONKeyError) as caught:
            _read_json_file(path)
        self.assertEqual(caught.exception.duplicates[0]['json_path'], '$/findings/0/status')
        self.assertEqual(caught.exception.parsed['findings'][0]['status'], 'suspected')

    def test_invalid_json_diagnostic_has_line_and_column(self):
        answer_path = self.run / 'answer.json'
        answer_path.write_text('{\n  "status": "blocked",\n  "reviewed_all": false,,\n}', encoding='utf-8')
        inspected = inspect_answer(self.run, answer_path)
        self.assertFalse(inspected['parse_ok'])
        self.assertGreaterEqual(inspected['parse_error']['line'], 1)
        self.assertGreaterEqual(inspected['parse_error']['column'], 1)
        checked = check_answer(self.run, answer_path)
        self.assertEqual(checked['errors'][0]['code'], 'invalid_json')

    def test_evidence_plan_deduplicates_primary_keys_and_batches_only_unread_long_text(self):
        self._enter_44_with_findings()
        plan = plan_evidence(self.run, batch_size=1)
        self.assertEqual(plan['finding_count'], 2)
        self.assertEqual(plan['primary_unique_count'], 3)
        self.assertEqual(plan['context_unique_count'], 1)
        self.assertEqual(plan['show_record_required_count'], 2)
        self.assertEqual(len(plan['show_record_batches']), 2)
        self.assertEqual(plan['show_record_batches'][0], [self.long_a_record['record_key']])
        self.assertEqual(plan['show_record_batches'][1], [self.long_b_record['record_key']])
        short = next(x for x in plan['primary_records'] if x['record_key'] == self.short_record['record_key'])
        self.assertEqual(short['evidence_source'], 'full_text_in_index')
        self.assertTrue(short['source_available_in_index_page'])
        self.assertNotIn('source_text', short)  # do not echo a short text already present in index pages
        # long_b is primary in F0001, so it cannot be demoted to context by F0002.
        self.assertEqual([x['record_key'] for x in plan['context_records']], [self.parent_key] if self.parent_key else [])

        show_records(self.run, [self.long_a_record['record_key']])
        updated = plan_evidence(self.run, batch_size=1)
        self.assertEqual(updated['show_record_required_count'], 1)
        self.assertEqual(updated['show_record_required_keys'], [self.long_b_record['record_key']])
        self.assertIn(self.long_a_record['record_key'], updated['already_retrieved_primary_record_keys'])
        metrics = json.loads((self.run / 'retrieval.metrics.json').read_text(encoding='utf-8'))
        self.assertEqual(metrics['evidence_plan_call_count'], 2)
        self.assertEqual(metrics['evidence_plan_primary_unique_count'], 3)
        self.assertEqual(metrics['evidence_plan_show_record_required_count'], 1)
        self.assertEqual(metrics['evidence_plan_show_record_batch_count'], 1)

    def test_plan_evidence_requires_saved_findings_and_phase_44(self):
        with self.assertRaisesRegex(ValueError, 'only after the findings skeleton'):
            plan_evidence(self.run)
        self._enter_44_with_findings()
        self.assertTrue((self.run / 'evidence-plan.json').exists() is False)

    def test_cli_exposes_new_commands(self):
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'vfl_small.py'
        result = subprocess.run([sys.executable, str(script), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('inspect-answer', result.stdout)
        self.assertIn('plan-evidence', result.stdout)


if __name__ == '__main__':
    unittest.main()
