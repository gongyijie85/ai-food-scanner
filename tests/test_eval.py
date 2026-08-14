"""评测工具纯函数测试（不调真实 API，CI 可跑）."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.eval_model import (
    DifficultyFeatures,
    classify_head_tail,
    compute_cer,
    compute_head_precision,
    difficulty_level,
    score_difficulty,
)


class _FakeMatcher:
    """模拟 AdditiveMatcher：在 LIBRARY 里的返回 matched."""

    LIBRARY = {"柠檬酸", "山梨酸钾", "苯甲酸钠"}

    def match(self, name):
        class _R:
            status = "rated" if name in self.LIBRARY else "unmatched"

        return _R()


class _EnumFakeMatcher:
    """模拟 matcher 返回枚举 status（匹配真实 MatchStatus 用法）."""

    class _Status:
        RATED = "rated"
        NOT_FOUND = "not_found"

    LIBRARY = {"苯甲酸钠"}

    def match(self, name):
        class _R:
            status = (
                self._Status.RATED
                if name in self.LIBRARY
                else self._Status.NOT_FOUND
            )

        return _R()


class TestScoreDifficulty:
    def test_empty_features_zero(self):
        assert score_difficulty(DifficultyFeatures()) == 0.0

    def test_text_len_linear_cap(self):
        # 60 字给满 30 分
        f = DifficultyFeatures(text_len=60)
        assert score_difficulty(f) == 30.0
        # 超过 60 字仍封顶 30
        f2 = DifficultyFeatures(text_len=120)
        assert score_difficulty(f2) == 30.0

    def test_components_sum(self):
        f = DifficultyFeatures(
            text_len=60, small_font_score=30, glare_score=20, skew_score=20
        )
        assert score_difficulty(f) == 100.0

    def test_non_features_zero(self):
        assert score_difficulty(None) == 0.0


class TestDifficultyLevel:
    def test_thresholds(self):
        assert difficulty_level(0) == "easy"
        assert difficulty_level(34) == "easy"
        assert difficulty_level(35) == "medium"
        assert difficulty_level(69) == "medium"
        assert difficulty_level(70) == "hard"
        assert difficulty_level(100) == "hard"


class TestComputeCer:
    def test_exact_match_zero(self):
        assert compute_cer("配料：水", "配料：水") == 0.0

    def test_empty_both_zero(self):
        assert compute_cer("", "") == 0.0

    def test_empty_gt_nonempty_pred_one(self):
        assert compute_cer("", "abc") == 1.0

    def test_one_char_diff(self):
        # "配料：水"（4字）vs "配料：开水"（5字）→ 1 处插入 / 4 字符 = 0.25
        assert compute_cer("配料：水", "配料：开水") == 0.25

    def test_full_mismatch(self):
        assert compute_cer("abcd", "wxyz") == 1.0


class TestClassifyHeadTail:
    def test_split_by_library(self):
        matcher = _FakeMatcher()
        result = classify_head_tail(["柠檬酸", "焦磷酸四钾"], matcher)
        assert result["head"] == ["柠檬酸"]
        assert result["tail"] == ["焦磷酸四钾"]
        assert result["head_n"] == 1
        assert result["tail_n"] == 1

    def test_none_matcher_all_tail(self):
        result = classify_head_tail(["柠檬酸"], None)
        assert result["tail_n"] == 1
        assert result["head_n"] == 0

    def test_empty_input(self):
        matcher = _FakeMatcher()
        result = classify_head_tail([], matcher)
        assert result["head_n"] == 0
        assert result["tail_n"] == 0

    def test_enum_status_matched_as_head(self):
        """枚举 status='rated' 应判定为在库（head）"""
        matcher = _EnumFakeMatcher()
        result = classify_head_tail(["苯甲酸钠", "焦磷酸四钾"], matcher)
        assert result["head"] == ["苯甲酸钠"]
        assert result["tail"] == ["焦磷酸四钾"]


class TestComputeHeadPrecision:
    """head_precision 为真 precision = TP / (TP + FP)，按识别出的在库项计."""

    def test_true_precision_counts_false_positive(self):
        # GT head=[柠檬酸]；预测 [柠檬酸, 山梨酸钾]（均在库）
        # pred_lib=[柠檬酸, 山梨酸钾]；TP=1、FP=1 → 0.5
        matcher = _FakeMatcher()
        assert (
            compute_head_precision(["柠檬酸"], ["柠檬酸", "山梨酸钾"], matcher)
            == 0.5
        )

    def test_ignores_predicted_out_of_library(self):
        # 预测含库外项（焦磷酸四钾），不进 head 精度分母
        matcher = _FakeMatcher()
        assert (
            compute_head_precision(["柠檬酸"], ["柠檬酸", "焦磷酸四钾"], matcher)
            == 1.0
        )

    def test_no_gt_head_returns_none(self):
        matcher = _FakeMatcher()
        assert compute_head_precision([], ["柠檬酸"], matcher) is None

    def test_no_pred_in_library_returns_none(self):
        matcher = _FakeMatcher()
        assert compute_head_precision(["柠檬酸"], ["焦磷酸四钾"], matcher) is None