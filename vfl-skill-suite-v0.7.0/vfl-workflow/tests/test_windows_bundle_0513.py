"""Windows LF/CRLF bundle regression tests (run on Linux and Windows)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_large_vfl import workbook
from vfl_small import start, build, finish


class WindowsBundleIntegrity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.run = self.root / 'run'

    def prepare_build(self):
        src = self.root / 'source.xlsx'
        workbook(src, 12)
        start(src, self.run)
        mapping = json.loads((self.run / 'mapping.draft.json').read_text(encoding='utf-8'))
        mapping['confirmed'] = True
        mapping['basis'] = 'Checked fixture B-G'
        mapping['sheet_discovery']['status'] = '已找到'
        path = self.run / 'mapping.confirmed.json'
        path.write_text(json.dumps(mapping, ensure_ascii=False), encoding='utf-8')
        result = build(self.run, path)
        self.assertEqual(result['route'], 'whole')
        return result

    def complete_answer(self):
        result = json.loads((self.run / 'answer.json').read_text(encoding='utf-8'))
        result.update(status='complete', reviewed_all=True,
                      scope_notes='Synthetic test declaration', conclusion='Fixture only',
                      limitations=['No semantic review performed in this unit test'])
        result['checks'] = {key: 'done' for key in result['checks']}
        result['global_check'] = 'done'
        answer = self.run / 'answer.json'
        answer.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        return answer

    def test_review_bundle_bytes_match_hash_metrics_and_lf(self):
        self.prepare_build()
        raw = (self.run / 'review.txt').read_bytes()
        meta = json.loads((self.run / 'small.meta.json').read_text(encoding='utf-8'))
        metrics = json.loads((self.run / 'small.metrics.json').read_text(encoding='utf-8'))
        self.assertTrue(raw.endswith(b'\n'))
        self.assertIn(b'\n', raw)
        self.assertNotIn(b'\r\n', raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta['bundle_id'])
        self.assertEqual(len(raw), metrics['review_input_utf8_bytes'])
        self.assertTrue(finish(self.run, self.complete_answer())['accepted'])

    def test_simulated_windows_text_translation_cannot_mutate_review_bundle(self):
        """Previously, Windows Path.write_text converted review.txt LF to CRLF.

        This mock reproduces that behavior on Linux. The old implementation
        fails finish(), while the byte-write implementation passes unchanged.
        """
        original = Path.write_text
        intercepted = []

        def windows_like_write(path, content, *args, **kwargs):
            if path.name == 'review.txt':
                intercepted.append(str(path))
                encoding = kwargs.get('encoding') or 'utf-8'
                # Simulate Windows newline conversion if text mode is used.
                data = content.encode(encoding).replace(b'\n', b'\r\n')
                path.write_bytes(data)
                return len(content)
            return original(path, content, *args, **kwargs)

        with patch.object(Path, 'write_text', autospec=True, side_effect=windows_like_write):
            self.prepare_build()
        self.assertEqual(intercepted, [], 'review.txt must not be written in text mode')
        self.assertNotIn(b'\r\n', (self.run / 'review.txt').read_bytes())
        self.assertTrue(finish(self.run, self.complete_answer())['accepted'])

    def test_crlf_edit_is_still_rejected_as_tampering(self):
        self.prepare_build()
        file = self.run / 'review.txt'
        raw = file.read_bytes()
        file.write_bytes(raw.replace(b'\n', b'\r\n'))
        with self.assertRaisesRegex(ValueError, 'bundle mismatch'):
            finish(self.run, self.complete_answer())

    def test_unicode_and_embedded_newline_remain_exactly_preserved(self):
        from vfl_small import review_view
        text = '中文测试点\nNAN/INF条件;\t制表符 «引号»'
        payload = {'record_keys': ['R1'],
                   'records': [{'record_key': 'R1', 'role': 'testpoint', 'text': text}],
                   'context_records': []}
        content = review_view(payload, [])
        file = self.root / 'review.txt'
        raw = content.encode('utf-8')
        file.write_bytes(raw)
        self.assertEqual(file.read_bytes(), raw)
        self.assertIn('中文测试点'.encode('utf-8'), raw)
        self.assertNotIn(b'\r\n', raw)
        record = next(json.loads(line) for line in content.splitlines() if line.startswith('["R1"'))
        self.assertEqual(record[4], text)


if __name__ == '__main__':
    unittest.main()
