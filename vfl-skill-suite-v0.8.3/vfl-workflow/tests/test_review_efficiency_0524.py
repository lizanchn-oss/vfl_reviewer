"""v0.5.24: enforce one-pass adjudication and evidence/mechanical-fact discipline in model-facing instructions."""
import json
import tempfile
import unittest
from pathlib import Path
from openpyxl import load_workbook

from test_large_vfl import workbook
from vfl_small import start, build

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT.parent


class ReviewEfficiency0524(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.xlsx"
        self.run = self.root / "run"
        workbook(self.source, 8)
        wb = load_workbook(self.source)
        ws = wb.active
        ws["G4"] = "测试 0、2 的覆盖范围"
        ws["G5"] = "测试 0、1、2 的覆盖范围"
        wb.save(self.source)
        start(self.source, self.run)
        mapping = json.loads((self.run / "mapping.draft.json").read_text(encoding="utf-8"))
        mapping.update(confirmed=True, basis="Verified B-G fixture")
        mapping["sheet_discovery"]["status"] = "已找到"
        mapping_path = self.run / "mapping.confirmed.json"
        mapping_path.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(build(self.run, mapping_path)["route"], "whole")
        self.manifest = (self.run / "review.txt").read_text(encoding="utf-8")

    def test_generated_manifest_contains_single_pass_decision_lock(self):
        for token in ("【单次裁决】", "REPORT/PENDING/IGNORE/ONE_LOOKUP", "不是CLI命令或answer.json字段", "LOCKED", "无新证据不得在 definite/suspected"):
            self.assertIn(token, self.manifest)

    def test_generated_manifest_forbids_quote_rechecks_and_mechanical_revalidation(self):
        for token in ("text_truncated=false", "不为quote单独show-record", "不得手数字符/空格/换行", "不回原Excel逐组核验", "H+绝对不读取"):
            self.assertIn(token, self.manifest)

    def test_reference_rules_cover_known_fast_exclusions_and_schema_boundary(self):
        whole = (SUITE / "vfl-workflow/references/whole-review-efficiency.md").read_text(encoding="utf-8")
        consistency = (SUITE / "vfl-reviewer/references/consistency-review.md").read_text(encoding="utf-8")
        for token in ("测试 0、2", "手工数引文字符", "show-mechanical-markers", "此前未见", "ONE_LOOKUP"):
            self.assertIn(token, whole)
        for token in ("测试 0、2", "Schema 纪律", "不存在 `type` 的闭合枚举", "不得通过 Tab 数量"):
            self.assertIn(token, consistency)


if __name__ == "__main__":
    unittest.main()
