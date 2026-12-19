"""Report presentation: categories, source-sheet jump data, no review-rule mutation."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from render_html import adapt, render, validate


def fixture():
    return {
        'source': {'file_name': 'example.xlsx'},
        'sheets': [{'name': 'vmm_planner', 'max_row': 9, 'max_col': 7, 'state': 'visible'}],
        'source_sheet_cells': [
            {'sheet': 'vmm_planner', 'coordinate': 'F3', 'row': 3, 'column': 6, 'value': 'TP1'},
            {'sheet': 'vmm_planner', 'coordinate': 'G3', 'row': 3, 'column': 7, 'value': 'write enabled'},
            {'sheet': 'vmm_planner', 'coordinate': 'F4', 'row': 4, 'column': 6, 'value': 'TP2'},
            {'sheet': 'vmm_planner', 'coordinate': 'G4', 'row': 4, 'column': 7, 'value': 'write disabled'},
        ],
        'records': [
            {'record_key': 'r1', 'role': 'testpoint', 'role_status': 'confirmed', 'raw_id': 'TP1',
             'text': 'write enabled', 'source_refs': [{'sheet': 'vmm_planner', 'coordinate': 'F3'}, {'sheet': 'vmm_planner', 'coordinate': 'G3'}],
             'text_source_refs': [{'sheet': 'vmm_planner', 'coordinate': 'G3'}]},
            {'record_key': 'r2', 'role': 'testpoint', 'role_status': 'confirmed', 'raw_id': 'TP2',
             'text': 'write disabled', 'source_refs': [{'sheet': 'vmm_planner', 'coordinate': 'F4'}, {'sheet': 'vmm_planner', 'coordinate': 'G4'}],
             'text_source_refs': [{'sheet': 'vmm_planner', 'coordinate': 'G4'}]},
        ],
        'review_findings': [
            {'type': 'conflict', 'status': 'definite', 'priority': 'P1', 'record_keys': ['r1', 'r2'],
             'reason': '同一条件下的写允许状态互相矛盾', 'evidence': [
                 {'record_key': 'r1', 'quote': 'write enabled'},
                 {'record_key': 'r2', 'quote': 'write disabled'}]},
            {'type': 'duplicate', 'status': 'suspected', 'priority': 'P2', 'record_keys': ['r1'],
             'reason': '似乎重复', 'evidence': []},
        ],
        'issues': [{'type': '结构问题', 'status': 'unknown', 'sheet': 'vmm_planner', 'coordinate': 'F8',
                    'reason': '缺少可追溯父级'}],
        'review_summary': {'status': 'incomplete'},
    }


class HtmlReportUiTest(unittest.TestCase):
    def test_priority_category_certainty_and_evidence_locations(self):
        model = adapt(fixture())
        p = model['problems'][0]
        self.assertEqual((p['category'], p['priority'], p['status']), ('描述矛盾', 'P1', 'confirmed'))
        self.assertEqual([x['coordinate'] for x in p['sources'][:2]], ['G3', 'G4'])
        self.assertEqual(model['problem_counts']['by_status']['suspected'], 1)
        self.assertEqual(model['problem_counts']['by_status']['pending'], 1)
        self.assertEqual(len(model['sheet_view']['cells']), 4)

    def test_blank_cell_is_a_valid_jump_target(self):
        data = fixture()
        data['issues'][0]['coordinate'] = 'F8'  # empty cell within workbook
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.html'
            render(data, path)
            self.assertEqual(validate(path)['status'], 'passed')
            html = path.read_text()
            self.assertIn('原始 VFL 表格', html)
            self.assertIn('jumpSource', html)
            self.assertNotIn('http://', html)

    def test_legacy_audit_only_report_is_marked_partial(self):
        data = fixture(); data.pop('source_sheet_cells')
        data['source_audit'] = [{'sheet': 'vmm_planner', 'row': 3, 'data': {
            'coordinate': 'G3', 'column': 7, 'value': 'write enabled'}}]
        self.assertFalse(adapt(data)['sheet_view']['complete'])

    def test_script_termination_is_escaped(self):
        data = fixture(); data['records'][0]['text'] += '</script><img src=x onerror=alert(1)>'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.html'; render(data, path)
            html = path.read_text()
            self.assertEqual(html.count('</script>'), 2)  # data and client script only
            self.assertIn('\\u003c/script\\u003e', html)

if __name__ == '__main__': unittest.main()
