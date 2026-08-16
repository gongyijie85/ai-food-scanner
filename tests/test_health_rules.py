"""健康规则（Health Rules）共享模块测试.

覆盖：营养取值器新旧结构兼容、阈值常量与评分/警告一致性、
warnings 人群交集判断边界。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.health_rules import (
    NUTRITION_SENSITIVITY,
    SATURATED_FAT_PRESENT,
    SODIUM_HIGH_NRV,
    SUGAR_HIGH_G,
    TRANS_FAT_HIGH_G,
    get_nutrition_value,
    group_hits_warnings,
    sensitivity_keys_for_group,
)


class TestGetNutritionValue:
    """取值器：新旧结构兼容."""

    def test_flat_number_is_nrv(self):
        assert get_nutrition_value({"钠": 20}, "钠") == (20, "nrv")

    def test_dict_g(self):
        assert get_nutrition_value({"糖": {"g": 12.5}}, "糖") == (12.5, "g")

    def test_dict_nrv(self):
        assert get_nutrition_value({"钠": {"nrv": 30}}, "钠") == (30, "nrv")

    def test_missing_key(self):
        assert get_nutrition_value({"钠": 20}, "糖") == (None, None)

    def test_non_dict_input(self):
        assert get_nutrition_value(None, "钠") == (None, None)
        assert get_nutrition_value("x", "钠") == (None, None)

    def test_bad_value_types(self):
        assert get_nutrition_value({"钠": {"nrv": "高"}}, "钠") == (None, None)
        assert get_nutrition_value({"钠": "很多"}, "钠") == (None, None)


class TestGroupHitsWarnings:
    """warnings 字段解析与人群交集."""

    def test_empty_warnings(self):
        hits, parsed = group_hits_warnings("", ["糖尿病"])
        assert hits == []
        assert parsed == []

    def test_none_warnings(self):
        hits, parsed = group_hits_warnings(None, ["糖尿病"])
        assert hits == []
        assert parsed == []

    def test_slash_separated_hit(self):
        hits, parsed = group_hits_warnings("糖尿病/高血压", ["高血压"])
        assert hits == ["高血压"]
        assert parsed == ["糖尿病", "高血压"]

    def test_no_intersection(self):
        hits, parsed = group_hits_warnings("糖尿病/高血压", ["减脂"])
        assert hits == []
        assert parsed == ["糖尿病", "高血压"]

    def test_multi_group_intersection(self):
        hits, parsed = group_hits_warnings("糖尿病/高血压", ["高血压", "糖尿病"])
        assert hits == ["糖尿病", "高血压"]

    def test_whitespace_trimmed(self):
        hits, parsed = group_hits_warnings(" 糖尿病 / 高血压 ", ["糖尿病"])
        assert hits == ["糖尿病"]
        assert parsed == ["糖尿病", "高血压"]


class TestSensitivityAndThresholds:
    """人群敏感映射与阈值常量."""

    def test_sensitivity_map_shape(self):
        assert NUTRITION_SENSITIVITY["糖尿病"] == ("糖",)
        assert NUTRITION_SENSITIVITY["高血压"] == ("钠",)
        assert "饱和脂肪" in NUTRITION_SENSITIVITY["脑梗/心血管"]
        assert "脂肪" in NUTRITION_SENSITIVITY["脑梗/心血管"]
        assert "反式脂肪" in NUTRITION_SENSITIVITY["脑梗/心血管"]

    def test_sensitivity_keys_for_group(self):
        assert sensitivity_keys_for_group("糖尿病") == ("糖",)
        assert sensitivity_keys_for_group("不存在的人群") == ()
        assert sensitivity_keys_for_group(None) == ()

    def test_thresholds_are_positive_numbers(self):
        assert SUGAR_HIGH_G == 12.0
        assert SODIUM_HIGH_NRV == 20.0
        assert TRANS_FAT_HIGH_G == 0.3
        assert SATURATED_FAT_PRESENT == 0.0

    def test_thresholds_match_scoring_tiers(self):
        """评分分档与常量一致：>12 糖扣 25、>20 钠扣 25、>0.3 反式扣 25."""
        from utils.score import (
            _tier_deduct_sugar_g,
            compute_score_from_nutrition,
        )

        # 糖：常量边界直接套评分分档
        assert _tier_deduct_sugar_g(SUGAR_HIGH_G + 0.1) == 25
        # 钠：>20 扣 25
        assert compute_score_from_nutrition({"钠": {"nrv": SODIUM_HIGH_NRV + 1}}) == 75
        # 反式：>0.3 扣 25
        assert (
            compute_score_from_nutrition({"反式脂肪": {"g": TRANS_FAT_HIGH_G + 0.1}})
            == 75
        )
        # 边界值本身不扣：糖 12 扣 8 档、反式 0.3 不扣
        assert _tier_deduct_sugar_g(SUGAR_HIGH_G) == 8
        assert (
            compute_score_from_nutrition({"反式脂肪": {"g": TRANS_FAT_HIGH_G}}) == 100
        )

    def test_thresholds_match_warning_engine(self):
        """警告引擎与常量一致：糖 >12 提示、钠 >20 提示、反式 >0.3 提示."""
        from services.health_warning_engine import HealthWarningEngine

        class _FakeMatcher:
            def __init__(self):
                self.override_repo = None

            def match(self, name):
                return None

        engine = HealthWarningEngine(_FakeMatcher())

        # 糖：12.1g 触发糖尿病人群警告，12.0g 不触发
        hits = engine._check_nutrition_risks(
            {"nutrition_nrv": {"糖": {"g": SUGAR_HIGH_G + 0.1}}},
            {"groups": ["糖尿病"]},
        )
        assert any("糖" in h.title for h in hits)
        hits0 = engine._check_nutrition_risks(
            {"nutrition_nrv": {"糖": {"g": SUGAR_HIGH_G}}},
            {"groups": ["糖尿病"]},
        )
        assert not any("糖" in h.title for h in hits0)

        # 反式：0.31g 触发（任意人群 medium），0.3g 不触发
        hits_t = engine._check_nutrition_risks(
            {"nutrition_nrv": {"反式脂肪": {"g": TRANS_FAT_HIGH_G + 0.01}}},
            {},
        )
        assert any("反式脂肪" in h.title for h in hits_t)
        hits_t0 = engine._check_nutrition_risks(
            {"nutrition_nrv": {"反式脂肪": {"g": TRANS_FAT_HIGH_G}}},
            {},
        )
        assert not any("反式脂肪" in h.title for h in hits_t0)

    def test_shared_getter_equivalence(self):
        """三个调用方同一取值逻辑：score 与 hwe 从同一 getter 读数."""
        from components.nutrition_bars import _get_metric
        from utils.score import _get_nutrition_value

        nrv = {"钠": {"nrv": 20}, "糖": {"g": 12}, "脂肪": 10}
        for key in ("钠", "糖", "脂肪"):
            a = get_nutrition_value(nrv, key)
            b = _get_nutrition_value(nrv, key)
            c = _get_metric(nrv, key)
            assert a == b == c
