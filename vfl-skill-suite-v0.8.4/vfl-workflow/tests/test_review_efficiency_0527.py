"""v0.5.28: hard gates against recurring Whole-review reasoning waste."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
WHOLE=(ROOT/'references/whole-review-efficiency.md').read_text(encoding='utf-8')
SMALL=(ROOT/'references/small-review.md').read_text(encoding='utf-8')
WORKER=(ROOT.parent/'vfl-reviewer/references/review-worker.md').read_text(encoding='utf-8')
MAIN=(ROOT/'SKILL.md').read_text(encoding='utf-8')
class ReviewEfficiency0527(unittest.TestCase):
    def test_hard_gate_precedes_review_phases(self):
        self.assertLess(WHOLE.index('## v0.5.30 最高优先级'),WHOLE.index('## 4.1 索引级初筛'))
    def test_raw_dump_column_inference_is_forbidden(self):
        for x in ('绝对禁止**从原始文本 dump','不得提出或比较','source_refs','不得自行重建布局'):
            self.assertIn(x,WHOLE)
    def test_marker_must_precede_any_manual_counting(self):
        for x in ('先调用一次 `show-mechanical-markers`','不得先从索引/原文手工数出重复组','不得在 marker 后再次确认'):
            self.assertIn(x,WHOLE)
    def test_fast_exclusions_are_one_pass(self):
        for x in ('一次匹配、立即 IGNORE','不得为这些明确排除项启动','不得在 IGNORE 后重新讨论'):
            self.assertIn(x,WHOLE)
    def test_pollution_mapping_reconstruction_is_forbidden(self):
        for x in ('字符级映射','禁止为了“确认规律”继续逐词试算','rt→realtime'):
            self.assertIn(x,WHOLE)
    def test_reason_id_schema_is_prevented_by_field_ownership(self):
        for x in ('reason` 只写业务判断','不在 `reason` 中裸列','参与方 ID 放入 `record_keys`','避免 `id_only_in_reason`'):
            self.assertIn(x,WHOLE+'\n'+WORKER)
    def test_one_lookup_and_no_second_semantic_review(self):
        for x in ('`ONE_LOOKUP` 只允许一次定向读取','4.4 只负责证据整理','不重新审查已锁定 finding 的业务结论'):
            self.assertIn(x,WHOLE)
    def test_model_entrypoints_synchronized(self):
        for doc in (SMALL,WORKER,MAIN):
            self.assertIn('v0.5.30',doc)
            self.assertIn('禁止',doc)
if __name__=='__main__': unittest.main()
