"""v0.5.28: enforce minimal-sufficient-evidence stopping and mechanical delegation."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT.parent
WHOLE = (ROOT / "references/whole-review-efficiency.md").read_text(encoding="utf-8")
SMALL = (ROOT / "references/small-review.md").read_text(encoding="utf-8")
WORKER = (SUITE / "vfl-reviewer/references/review-worker.md").read_text(encoding="utf-8")
MAIN = (ROOT / "SKILL.md").read_text(encoding="utf-8")

class ReviewEfficiency0526(unittest.TestCase):
    def test_runtime_decision_card_is_front_loaded(self):
        self.assertLess(WHOLE.index("## 执行时只看这一张效率决策卡"), WHOLE.index("## 4.1 索引级初筛"))
        for token in ("运行时优先约束", "最小充分证据规则", "裁决后不回看", "机械校验委托"):
            self.assertIn(token, WHOLE)

    def test_pollution_analysis_stops_without_full_reverse_mapping(self):
        for token in ("不要求还原完整映射表", "少量代表性异常词", "停止扩展样本", "不是单个笔误"):
            self.assertIn(token, WHOLE)

    def test_manual_counting_and_row_offset_reconstruction_are_forbidden(self):
        for token in ("禁止手数字符/空格/行号", "跨来源对齐 offset", "字符计数", "行号偏移计算"):
            self.assertIn(token, WHOLE)

    def test_authoritative_source_responsibilities_are_explicit(self):
        for token in ("索引页负责索引身份/`source_refs`", "`show-record` 负责请求记录正文", "Python 标记负责机械事实", "`check-answer` 负责引文合法性"):
            self.assertIn(token, WHOLE)

    def test_lock_reopen_requires_new_evidence_and_changed_premise(self):
        self.assertIn("仅实质新证据允许重开候选", WORKER)
        self.assertIn("被改变的前提", WHOLE)
        self.assertIn("无实质新证据不得重开", SMALL)

    def test_model_facing_entrypoints_reference_efficiency_card(self):
        self.assertIn("效率决策卡", WORKER)
        self.assertIn("Whole v0.5.30 阶段隔离", SMALL)
        self.assertIn("Whole v0.5.30 阶段隔离", MAIN)

    def test_version_is_current_in_active_skill_files(self):
        self.assertIn("集合版本：0.5.30", MAIN)
        self.assertIn("v0.5.30", WHOLE.splitlines()[0])

if __name__ == "__main__":
    unittest.main()
