"""HealthWarningEngine 未确认配料标记测试."""

from services.health_warning_engine import HealthWarningEngine, HealthWarning
from services.additive_matcher import AdditiveMatcher


class _EmptyStandardRepo:
    def find_standard(self, name):
        return None

    def find_alias(self, name):
        return None


class _EmptyOverrideRepo:
    def find(self, name):
        return None


def _engine(conflicts=None, allergens=None):
    matcher = AdditiveMatcher(_EmptyStandardRepo(), _EmptyOverrideRepo())
    return HealthWarningEngine(
        matcher, conflicts=conflicts or [], allergens=allergens or []
    )


class TestDrugConflictUnconfirmedFlag:
    def test_conflict_from_unconfirmed_ingredient_is_flagged(self):
        """命中的配料若在 ingredients_unconfirmed 中，警告应标记 unconfirmed=True"""
        engine = _engine(
            conflicts=[
                {
                    "drug_id": "D001",
                    "drug_name": "华法林",
                    "food_keywords": ["西柚"],
                    "severity": "high",
                    "description": "可能增强药效",
                    "recommendation": "避免同服",
                }
            ]
        )
        result = {"ingredients": ["西柚"], "ingredients_unconfirmed": ["西柚"]}
        profile = {"drugs": [{"id": "D001", "name": "华法林"}]}

        warnings = engine._check_drug_conflicts(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is True

    def test_conflict_from_confirmed_ingredient_is_not_flagged(self):
        """命中的配料若不在 ingredients_unconfirmed 中，警告应为 unconfirmed=False"""
        engine = _engine(
            conflicts=[
                {
                    "drug_id": "D001",
                    "drug_name": "华法林",
                    "food_keywords": ["西柚"],
                    "severity": "high",
                    "description": "可能增强药效",
                    "recommendation": "避免同服",
                }
            ]
        )
        result = {"ingredients": ["西柚"], "ingredients_unconfirmed": []}
        profile = {"drugs": [{"id": "D001", "name": "华法林"}]}

        warnings = engine._check_drug_conflicts(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is False


class TestAllergenUnconfirmedFlag:
    def test_allergen_from_unconfirmed_ingredient_is_flagged(self):
        """过敏原命中若来自未确认配料，警告应标记 unconfirmed=True"""
        engine = _engine(allergens=[])
        result = {
            "ingredients": ["花生酱"],
            "additives": [],
            "ingredients_unconfirmed": ["花生酱"],
        }
        profile = {"allergens": [{"name": "花生", "examples": ["花生酱"]}]}

        warnings = engine._check_allergens(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is True

    def test_allergen_from_confirmed_ingredient_is_not_flagged(self):
        """过敏原命中若来自已确认配料，警告应为 unconfirmed=False"""
        engine = _engine(allergens=[])
        result = {
            "ingredients": ["花生酱"],
            "additives": [],
            "ingredients_unconfirmed": [],
        }
        profile = {"allergens": [{"name": "花生", "examples": ["花生酱"]}]}

        warnings = engine._check_allergens(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is False

    def test_one_confirmed_one_unconfirmed_allergen_is_not_flagged(self):
        """两个过敏原均命中，其中一个已确认、一个未确认：
        整体 unconfirmed 应为 False（存在确认匹配时不应被未确认匹配拖累可信度）"""
        engine = _engine(allergens=[])
        result = {
            "ingredients": ["花生酱", "牛奶"],
            "additives": [],
            "ingredients_unconfirmed": ["牛奶"],
        }
        profile = {
            "allergens": [
                {"name": "花生", "examples": ["花生酱"]},
                {"name": "牛奶", "examples": ["牛奶"]},
            ]
        }

        warnings = engine._check_allergens(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is False

    def test_both_allergens_unconfirmed_is_flagged(self):
        """两个过敏原均命中，且均来自未确认配料：整体 unconfirmed 应为 True"""
        engine = _engine(allergens=[])
        result = {
            "ingredients": ["花生酱", "牛奶"],
            "additives": [],
            "ingredients_unconfirmed": ["花生酱", "牛奶"],
        }
        profile = {
            "allergens": [
                {"name": "花生", "examples": ["花生酱"]},
                {"name": "牛奶", "examples": ["牛奶"]},
            ]
        }

        warnings = engine._check_allergens(result, profile)

        assert len(warnings) == 1
        assert warnings[0].unconfirmed is True


def test_health_warning_unconfirmed_defaults_to_false():
    """不显式传入 unconfirmed 时应默认为 False，保持旧调用方兼容"""
    w = HealthWarning(category="disease", severity="medium", title="t", description="d")
    assert w.unconfirmed is False


class TestNutritionRisks:
    """nutrition_nrv 营养风险警告测试"""

    def test_no_nutrition_returns_empty(self):
        """无 nutrition_nrv 时不应产生营养风险警告"""
        engine = _engine()
        result = {"ingredients": ["水"]}
        assert engine._check_nutrition_risks(result, {"groups": ["糖尿病"]}) == []

    def test_high_sugar_diabetes(self):
        """糖尿病人群 + 糖 >12g/100g 应提示"""
        engine = _engine()
        result = {"nutrition_nrv": {"糖": {"g": 15}}}
        warnings = engine._check_nutrition_risks(result, {"groups": ["糖尿病"]})
        assert any("糖分较高" in w.title for w in warnings)
        assert warnings[0].severity == "high"

    def test_high_sugar_no_diabetes_no_warning(self):
        """非糖尿病人群 + 高糖 不提示（人群不匹配）"""
        engine = _engine()
        result = {"nutrition_nrv": {"糖": {"g": 15}}}
        assert engine._check_nutrition_risks(result, {"groups": ["高血压"]}) == []

    def test_high_sodium_hypertension(self):
        """高血压人群 + 钠 NRV%>20 应提示"""
        engine = _engine()
        result = {"nutrition_nrv": {"钠": {"nrv": 30}}}
        warnings = engine._check_nutrition_risks(result, {"groups": ["高血压"]})
        assert any("钠含量较高" in w.title for w in warnings)

    def test_trans_fat_above_threshold_warns(self):
        """反式脂肪 >0.3g/100g 才提示（无需人群匹配），心血管人群加重"""
        engine = _engine()
        result = {"nutrition_nrv": {"反式脂肪": {"g": 1.2}}}
        w_general = engine._check_nutrition_risks(result, {"groups": []})
        assert any("反式脂肪" in w.title for w in w_general)
        w_cardio = engine._check_nutrition_risks(
            result, {"groups": ["脑梗/心血管"]}
        )
        assert w_cardio[0].severity == "high"

    def test_trans_fat_zero_claim_no_warning(self):
        """反式脂肪 ≤0.3g/100g（符合"0"声称）不提示"""
        engine = _engine()
        result = {"nutrition_nrv": {"反式脂肪": {"g": 0.2}}}
        assert engine._check_nutrition_risks(result, {"groups": []}) == []

    def test_saturated_fat_cardio_warns(self):
        """心血管人群 + 饱和脂肪>0 提示"""
        engine = _engine()
        result = {"nutrition_nrv": {"饱和脂肪": {"g": 5}}}
        warnings = engine._check_nutrition_risks(
            result, {"groups": ["脑梗/心血管"]}
        )
        assert any("饱和脂肪" in w.title for w in warnings)

    def test_analyze_includes_nutrition_risks(self):
        """analyze 应把营养风险警告纳入结果"""
        engine = _engine()
        result = {"nutrition_nrv": {"反式脂肪": {"g": 1.2}}}
        warnings = engine.analyze(result, {"groups": []})
        assert any("反式脂肪" in w.title for w in warnings)
