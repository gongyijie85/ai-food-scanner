"""
核心函数单元测试
覆盖：normalize_additive, compute_score_from_additives, parse_result
"""

import json
import os
import sys
import threading

import pytest
import streamlit as st

# 添加项目根目录到路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from repositories.additive_risk import CsvAdditiveRiskRepository
from services.additive_matcher import AdditiveMatcher, MatchStatus
from services.health_warning_engine import HealthWarningEngine
from utils.api import (
    _generate_advice,
    encode_image_to_base64,
    normalize_model_output,
    parse_result,
)
from utils.data import (
    get_additive_matcher,
    get_additive_override_repository,
    get_additive_risk_repository,
)
from utils.helpers import detect_device_type
from utils.score import (
    C_LEVEL_DENSITY_PENALTY,
    _is_blocklisted,
    compute_score_from_additives,
    compute_score_from_nutrition,
    enrich_additive_levels,
    normalize_additive,
)


class TestNormalizeAdditive:
    """测试 normalize_additive 函数"""

    def test_empty_name(self):
        """空名称应返回 level='B'（默认）"""
        level, ins, note = normalize_additive("")
        assert level == "B"

    def test_none_name(self):
        """None 名称应返回 level='B'（默认）"""
        level, ins, note = normalize_additive(None)
        assert level == "B"

    def test_supplement_excipient(self):
        """保健品辅料应返回 level='A'"""
        level, ins, note = normalize_additive("鱼油")
        assert level == "A"
        assert "不纳入添加剂评分" in note

    def test_unknown_additive(self):
        """未匹配的添加剂应返回 level='B'（默认）"""
        level, ins, note = normalize_additive("某种未知物质")
        assert level == "B"
        assert "未识别" in note

    def test_blocklisted_basic_ingredient(self):
        """黑名单基础配料应返回 level='A'，避免误扣分"""
        level, ins, note = normalize_additive("白砂糖")
        assert level == "A"
        assert "普通食品配料" in note

    def test_blocklisted_water(self):
        """水应返回 level='A'"""
        level, ins, note = normalize_additive("水")
        assert level == "A"

    def test_synonym_vitamin_c(self):
        """维生素C 俗名应映射到 抗坏血酸 并返回 A 级"""
        level, ins, note = normalize_additive("维生素 C")
        assert level == "A"
        assert "未在 GB 2760" not in note
        assert "维生素C" in note or "抗坏血酸" in note

    def test_synonym_baking_soda(self):
        """小苏打 俗名应映射到 碳酸氢钠 并返回 A 级"""
        level, ins, note = normalize_additive("小苏打")
        assert level == "A"
        assert "未在 GB 2760" not in note

    def test_synonym_msg(self):
        """味精 俗名应映射到 谷氨酸钠"""
        level, ins, note = normalize_additive("味精")
        assert level == "A"
        assert "未在 GB 2760" not in note


class TestComputeScoreFromAdditives:
    """测试 compute_score_from_additives 函数"""

    def test_empty_list(self):
        """空列表应返回 100 分"""
        score = compute_score_from_additives([])
        assert score == 100

    def test_all_a_level(self):
        """全部 A 等级应不扣分"""
        additives = [
            {"name": "鱼油"},  # 保健品辅料，level=A
            {"name": "明胶"},  # 保健品辅料，level=A
        ]
        score = compute_score_from_additives(additives)
        assert score == 100

    def test_b_level_penalty(self):
        """B 等级应扣 8 分"""
        additives = [{"name": "丙二醇"}]  # 标准库与 CSV 均为 B 级
        score = compute_score_from_additives(additives)
        assert score == 92  # 100 - 8

    def test_mixed_levels(self):
        """混合等级应累加扣分"""
        additives = [
            {"name": "鱼油"},  # A，不扣分
            {"name": "丙二醇"},  # B，扣 8 分
        ]
        score = compute_score_from_additives(additives)
        assert score == 92  # 100 - 8

    def test_c_level_density_penalty(self):
        """C 级添加剂超过阈值应额外扣分"""
        # 构造 3 个 C 级添加剂（TBHQ 通过别名映射到标准库中的 特丁基对苯二酚）
        additives = [
            {"name": "TBHQ"},
            {"name": "特丁基对苯二酚"},
            {"name": "亚硝酸钠"},
        ]
        score = compute_score_from_additives(additives)
        expected = 100 - 25 * 3 - C_LEVEL_DENSITY_PENALTY
        assert score == max(0, expected)

    def test_blocklisted_not_penalized(self):
        """黑名单基础配料不应扣分"""
        additives = [
            {"name": "水"},
            {"name": "食用盐"},
            {"name": "白砂糖"},
        ]
        score = compute_score_from_additives(additives)
        assert score == 100

    def test_unmatched_not_penalized(self):
        """未在 GB 2760 命中的名称不应扣分"""
        additives = [
            {"name": "某种未知物质"},
            {"name": "另一个未收录名称"},
        ]
        score = compute_score_from_additives(additives)
        assert score == 100

    def test_unmatched_mixed_with_b_level(self):
        """未命中项与 B 级项混合时，未命中项不影响 B 级扣分"""
        additives = [
            {"name": "某种未知物质"},  # UNMATCHED，不扣分
            {"name": "丙二醇"},  # B 级，扣 8 分
        ]
        score = compute_score_from_additives(additives)
        assert score == 92


class TestParseResult:
    """测试 parse_result 函数"""

    def test_valid_json(self):
        """合法 JSON 应正确解析"""
        raw = '{"product_name": "测试产品", "score": 85, "additives": []}'
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        assert result["product_name"] == "测试产品"

    def test_json_with_markdown_code_block(self):
        """带 markdown code block 的 JSON 应正确解析（fence 剥离在归一化层）"""
        raw = '```json\n{"product_name": "测试", "score": 90}\n```'
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        assert result["product_name"] == "测试"

    def test_english_product_name_translation(self):
        """纯英文 product_name 应翻译为'该产品'（英文名兜底在归一化层）"""
        raw = '{"product_name": "Test Product", "score": 80}'
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        assert result["product_name"] == "该产品"

    def test_invalid_json_returns_none(self):
        """JSON 解析失败应返回 None"""
        raw = "这不是 JSON"
        result = parse_result(normalize_model_output(raw))
        assert result is None

    def test_advice_template_fallback(self):
        """advice 为空或含禁用词时应使用本地模板兜底"""
        raw = '{"type": "food", "product_name": "测试", "additives": [], "advice": ""}'
        result = parse_result(raw, health_groups=["糖尿病"])
        assert "糖尿病" in result["advice"]
        assert "请咨询" in result["advice"]

    def test_advice_template_forbidden_words(self):
        """advice 含医学疗效词时应被模板替换"""
        raw = '{"type": "food", "product_name": "测试", "additives": [], "advice": "本品可降三高"}'
        result = parse_result(raw, health_groups=["高血压"])
        assert "降三高" not in result["advice"]
        assert "高血压" in result["advice"]

    def test_additive_status_rated_not_pending(self):
        """山梨酸钾应写入 rated + B，UI 不应显示待确认"""
        raw = (
            '{"type":"food","product_name":"测试",'
            '"additives":[{"name":"山梨酸钾"}],"advice":"适量"}'
        )
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        a = result["additives"][0]
        assert a["level"] == "B"
        assert a["status"] == "rated"
        assert a.get("note")


class TestComputeScoreFromNutrition:
    """测试 compute_score_from_nutrition 营养评分函数"""

    def test_empty_returns_100(self):
        """空/非 dict 应返回 100"""
        assert compute_score_from_nutrition({}) == 100
        assert compute_score_from_nutrition(None) == 100
        assert compute_score_from_nutrition("x") == 100

    def test_low_values_full_score(self):
        """钠/糖/脂肪 NRV% 均 <5 时满分"""
        nrv = {"钠": 3, "糖": 4, "脂肪": 2}
        assert compute_score_from_nutrition(nrv) == 100

    def test_mid_values_deduct_8(self):
        """钠 NRV% 5-20 各扣 8"""
        score = compute_score_from_nutrition({"钠": 10})
        assert score == 92

    def test_high_values_deduct_25(self):
        """钠 NRV% >20 扣 25"""
        score = compute_score_from_nutrition({"钠": 30})
        assert score == 75

    def test_trans_fat_deduct(self):
        """反式脂肪 >0 即扣 25"""
        score = compute_score_from_nutrition({"反式脂肪": 5})
        assert score == 75

    def test_missing_fields_skipped(self):
        """缺失字段不参与（不扣分）"""
        assert compute_score_from_nutrition({"钠": 30}) == 75

    def test_diabetes_sugar_sensitivity(self):
        """糖尿病人群 + 糖>0 额外扣 4"""
        score = compute_score_from_nutrition({"糖": 30}, health_groups=["糖尿病"])
        assert score == 71  # 100 - 25(糖>20) - 4(糖尿病)

    def test_hypertension_sodium_sensitivity(self):
        """高血压人群 + 钠>0 额外扣 4"""
        score = compute_score_from_nutrition({"钠": 30}, health_groups=["高血压"])
        assert score == 71

    def test_combined_deductions_clamped_bottom(self):
        """多项超标叠加后取 0-100 下限"""
        nrv = {"钠": 30, "糖": 30, "脂肪": 30, "反式脂肪": 5}
        score = compute_score_from_nutrition(nrv, health_groups=["糖尿病", "高血压"])
        # 100 - 25*4(四项) - 4*2(两组) = 100-100-8 = -8 → 0
        assert score == 0

    def test_new_structure_g_sugar_thresholds(self):
        """新结构：糖按 g/100g 分档（<5 不扣、5-12 扣8、>12 扣25）"""
        assert compute_score_from_nutrition({"糖": {"g": 4}}) == 100
        assert compute_score_from_nutrition({"糖": {"g": 10}}) == 92
        assert compute_score_from_nutrition({"糖": {"g": 15}}) == 75

    def test_new_structure_trans_fat_03_threshold(self):
        """新结构：反式脂肪 ≤0.3g/100g 不扣，>0.3 扣 25"""
        assert compute_score_from_nutrition({"反式脂肪": {"g": 0.2}}) == 100
        assert compute_score_from_nutrition({"反式脂肪": {"g": 1.2}}) == 75

    def test_new_structure_nrv_and_g_mixed(self):
        """新结构：钠/脂肪用 nrv，糖用 g，混合扣分"""
        nrv = {
            "钠": {"nrv": 30},  # -25
            "糖": {"g": 15},  # -25
            "脂肪": {"nrv": 10},  # -8
        }
        assert compute_score_from_nutrition(nrv) == 42

    def test_new_structure_sodium_g_conversion(self):
        """新结构：钠仅有 g/100g 时换算等价 NRV（2000mg/日）"""
        # 600mg/100g → 等价 NRV = 30% → 扣 25
        assert compute_score_from_nutrition({"钠": {"g": 0.6}}) == 75

    def test_new_structure_saturated_fat_cardio(self):
        """新结构：心血管人群 + 饱和脂肪>0 额外扣 4"""
        nrv = {"饱和脂肪": {"g": 5}}
        score = compute_score_from_nutrition(nrv, health_groups=["脑梗/心血管"])
        assert score == 96  # 100 - 4(心血管敏感)

    def test_new_structure_all_clean_full_score(self):
        """新结构：糖<5g、反式脂肪≤0.3g、钠/脂肪 NRV<5 → 满分"""
        nrv = {
            "钠": {"nrv": 3},
            "糖": {"g": 4},
            "脂肪": {"nrv": 2},
            "反式脂肪": {"g": 0.2},
        }
        assert compute_score_from_nutrition(nrv) == 100


class TestNutritionNormalizeAndFusion:
    """测试 nutrition_nrv 归一化与 parse_result 评分融合"""

    def test_normalize_aliases(self):
        """能量/蛋白质/碳水化合物等别名应被过滤，只留钠/糖/脂肪"""
        data = normalize_model_output(
            '{"type":"food","product_name":"测试","ocr_text":"配料：水",'
            '"ingredients":["水"],"additives":[],'
            '"nutrition_nrv":{"能量":500,"蛋白质":5,"脂肪":10,"碳水化合物":600}}'
        )
        import json

        parsed = json.loads(data)
        # 归一化阶段只清洗字段，不产出 nutrition_score / 不融合 score
        # 脂肪以平铺数字输入 → 视为 NRV%，新结构含 basis
        assert parsed["nutrition_nrv"] == {
            "basis": "per_100g",
            "脂肪": {"nrv": 10},
        }

    def test_normalize_new_structure_g_and_nrv(self):
        """新结构：钠/脂肪给 nrv，糖/反式脂肪/饱和脂肪给 g"""
        data = normalize_model_output(
            '{"type":"food","product_name":"测试","additives":[],'
            '"nutrition_nrv":{"basis":"per_100g","钠":{"nrv":20},'
            '"糖":{"g":12},"反式脂肪":{"g":0.2},"饱和脂肪":{"g":5}}}'
        )
        import json

        parsed = json.loads(data)
        nrv = parsed["nutrition_nrv"]
        assert nrv["钠"] == {"nrv": 20}
        assert nrv["糖"] == {"g": 12}
        assert nrv["反式脂肪"] == {"g": 0.2}
        assert nrv["饱和脂肪"] == {"g": 5}

    def test_normalize_per_serving_conversion(self):
        """per_serving 标签应换算成每100g：糖 30g/份→3.6g/100g"""
        data = normalize_model_output(
            '{"type":"food","product_name":"测试","additives":[],'
            '"nutrition_nrv":{"basis":"per_serving","serving_size":30,'
            '"糖":{"g":36},"钠":{"nrv":20}}}'
        )
        import json

        parsed = json.loads(data)
        nrv = parsed["nutrition_nrv"]
        assert nrv["basis"] == "per_serving"
        assert nrv["serving_size"] == 30
        # 36g/30g → 换算成每100g = 120g，超出 0-100 上限被丢弃
        assert "糖" not in nrv
        assert nrv["钠"] == {"nrv": 20}

    def test_parse_result_fusion_takes_lower(self):
        """parse_result 应取添加剂分与营养分较低者融合"""
        # 添加剂为空 → 添加剂分 100；脂肪 NRV% 10 → 营养分 92；取 min=92
        raw = (
            '{"type":"food","product_name":"测试","ocr_text":"配料：水",'
            '"ingredients":["水"],"additives":[],'
            '"nutrition_nrv":{"钠":3,"糖":4,"脂肪":10}}'
        )
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        assert result["nutrition_score"] == 92
        assert result["score"] == 92  # min(100, 92)

    def test_parse_result_no_nutrition_unchanged(self):
        """无 nutrition_nrv 时 score 不受影响"""
        raw = '{"type":"food","product_name":"测试","additives":[]}'
        result = parse_result(normalize_model_output(raw))
        assert result is not None
        assert result["score"] == 100
        assert "nutrition_score" not in result


class TestEnrichAdditiveLevels:
    """测试 enrich_additive_levels 函数"""

    def test_known_additive_filled(self):
        """山梨酸钾应填充 level/status/canonical_name 等字段"""
        additives = [{"name": "山梨酸钾"}]
        out = enrich_additive_levels(additives)
        assert out is additives  # 原地增强，返回同一列表
        assert additives[0]["level"] == "B"
        assert additives[0]["status"] == "rated"
        assert additives[0].get("canonical_name")

    def test_non_dict_item_skipped(self):
        """非 dict 项应被跳过而不报错"""
        additives = ["山梨酸钾", {"name": "柠檬酸"}]
        out = enrich_additive_levels(additives)
        assert out[0] == "山梨酸钾"
        assert out[1]["level"] != "" or "level" in out[1]

    def test_non_list_returns_as_is(self):
        """非 list 输入应原样返回"""
        assert enrich_additive_levels(None) is None
        assert enrich_additive_levels({}) == {}


class TestNormalizeModelOutput:
    """测试 normalize_model_output 函数"""

    def test_strip_markdown_code_block(self):
        """应去掉 Markdown 代码块标记"""
        raw = '```json\n{"type": "food", "product_name": "测试", "additives": []}\n```'
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["type"] == "food"
        assert data["product_name"] == "测试"

    def test_ensure_additives_is_list(self):
        """additives 非 list 时应强制为空 list"""
        raw = '{"type": "food", "product_name": "测试", "additives": "无"}'
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["additives"] == []

    def test_english_product_name_fallback(self):
        """纯英文 product_name 应替换为「该产品」"""
        raw = '{"type": "food", "product_name": "Pure English", "additives": []}'
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["product_name"] == "该产品"

    def test_model_score_is_removed(self):
        """模型自带 score / level 应被删除"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "score": 95,
                "additives": [{"name": "山梨酸钾", "level": "A", "score": 95}],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert "score" not in data
        assert "level" not in data["additives"][0]

    def test_invalid_json_returns_raw(self):
        """非法 JSON 应原样返回"""
        raw = "这不是 JSON"
        out = normalize_model_output(raw)
        assert out == raw

    def test_blocklisted_additive_filtered(self):
        """黑名单基础配料应从 additives 中过滤"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "additives": [
                    {"name": "水"},
                    {"name": "白砂糖"},
                    {"name": "山梨酸钾"},
                ],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert len(data["additives"]) == 1
        assert data["additives"][0]["name"] == "山梨酸钾"

    def test_empty_and_abnormal_additive_filtered(self):
        """空名称、过短、过长条目应被过滤"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "additives": [
                    {"name": ""},
                    {"name": "a"},
                    {"name": "x" * 35},
                    {"name": "山梨酸钾"},
                ],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert len(data["additives"]) == 1
        assert data["additives"][0]["name"] == "山梨酸钾"

    def test_ai_inferred_additive_not_in_ocr(self):
        """additives 中未在 ocr_text 出现的项应被标记 ai_inferred=True"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "ocr_text": "配料：山楂、低聚果糖、浓缩苹果汁。",
                "additives": [
                    {"name": "山梨糖醇"},
                    {"name": "低聚果糖"},
                ],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["additives"][0].get("ai_inferred") is True
        assert data["additives"][1].get("ai_inferred") is False

    def test_ai_inferred_ignores_parentheses(self):
        """ocr_text 校验时应忽略添加剂名称中的括号补充说明"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "ocr_text": "配料：山梨酸钾、柠檬酸。",
                "additives": [{"name": "山梨酸钾（E202）"}],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["additives"][0].get("ai_inferred") is False

    def test_recover_ingredients_from_ocr_when_empty(self):
        """ingredients 为空时应从 ocr_text 切分恢复，避免「配料没找到」"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "山楂糕",
                "ocr_text": "配料：山楂、低聚果糖、浓缩苹果汁。",
                "ingredients": [],
                "additives": [],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["ingredients"] == ["山楂", "低聚果糖", "浓缩苹果汁"]
        assert data.get("ingredients_recovered_from_ocr") is True

    def test_keep_existing_ingredients_without_recover(self):
        """已有 ingredients 时不覆盖"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "ocr_text": "配料：A、B、C。",
                "ingredients": ["仅此一项"],
                "additives": [],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["ingredients"] == ["仅此一项"]
        assert not data.get("ingredients_recovered_from_ocr")

    def test_nested_parens_ingredient_split(self):
        """嵌套括号内的逗号不切断复合配料"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "鳕鱼肠",
                "ocr_text": "配料表：鱼糜(海水鱼肉,鳕鱼肉,白砂糖)(≥68%),食用淀粉,水。",
                "ingredients": [],
                "additives": [],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert any(str(x).startswith("鱼糜") for x in data["ingredients"])
        assert "食用淀粉" in data["ingredients"]

    def test_harvest_nested_additives_without_substring_false_positive(self):
        """从复合配料中补捞添加剂，且不把山梨酸钾误拆成山梨酸"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "鳕鱼肠",
                "ocr_text": (
                    "配料表：鱼糜(海水鱼肉,鳕鱼肉,山梨糖醇,三聚磷酸钠,焦磷酸钠)(≥68%),"
                    "食用淀粉,山梨酸钾。"
                ),
                "ingredients": [],
                "additives": [{"name": "山梨酸钾"}],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        names = [a["name"] for a in data["additives"]]
        assert "山梨酸钾" in names
        assert "三聚磷酸钠" in names
        assert "焦磷酸钠" in names
        assert "山梨糖醇" in names
        assert "山梨酸" not in names

    def test_ingredients_unconfirmed_marks_items_not_in_ocr(self):
        """ingredients 中未在 ocr_text 出现的项应被收集到 ingredients_unconfirmed"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "ocr_text": "配料：山楂、低聚果糖、浓缩苹果汁。",
                "ingredients": ["山楂", "低聚果糖", "浓缩苹果汁", "白砂糖"],
                "additives": [],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["ingredients_unconfirmed"] == ["白砂糖"]

    def test_ingredients_unconfirmed_empty_when_all_present(self):
        """全部 ingredients 均在 ocr_text 中出现时，ingredients_unconfirmed 应为空列表"""
        raw = json.dumps(
            {
                "type": "food",
                "product_name": "测试",
                "ocr_text": "配料：山楂、低聚果糖。",
                "ingredients": ["山楂", "低聚果糖"],
                "additives": [],
            }
        )
        out = normalize_model_output(raw)
        data = json.loads(out)
        assert data["ingredients_unconfirmed"] == []


class TestIsBlocklisted:
    """测试 _is_blocklisted 辅助函数"""

    def test_water_is_blocklisted(self):
        assert _is_blocklisted("水") is True

    def test_sugar_is_blocklisted(self):
        assert _is_blocklisted("白砂糖") is True

    def test_additive_not_blocklisted(self):
        assert _is_blocklisted("山梨酸钾") is False


class TestGenerateAdvice:
    """测试 _generate_advice 辅助函数"""

    def test_default_advice(self):
        advice = _generate_advice([])
        assert advice == "普通人群可适量食用，建议保持均衡饮食。"

    def test_diabetes_advice(self):
        advice = _generate_advice(["糖尿病"])
        assert "糖尿病" in advice

    def test_multiple_groups(self):
        advice = _generate_advice(["糖尿病", "高血压"])
        assert "糖尿病" in advice
        assert "高血压" in advice


class TestImageEncoding:
    """测试图片压缩与 base64 编码"""

    def test_encode_image_keeps_under_2mb(self):
        """压缩后 base64 应不超过 2MB"""
        test_path = os.path.join(os.path.dirname(__file__), "..", "test_label.jpg")
        if not os.path.exists(test_path):
            pytest.skip("test_label.jpg 不存在，跳过图片压缩测试")
        with open(test_path, "rb") as f:
            b64 = encode_image_to_base64(f)
        assert b64
        assert len(b64) <= 2 * 1024 * 1024


class TestDetectDeviceType:
    """测试 detect_device_type 函数（通过 monkeypatch 模拟请求上下文）"""

    def test_url_param_forces_desktop(self, monkeypatch):
        """URL 参数 device=desktop 应返回 desktop"""
        monkeypatch.setattr(st, "query_params", {"device": "desktop"})
        monkeypatch.setattr(st, "session_state", {})
        assert detect_device_type() == "desktop"

    def test_url_param_forces_mobile(self, monkeypatch):
        """URL 参数 device=mobile 应返回 mobile"""
        monkeypatch.setattr(st, "query_params", {"device": "mobile"})
        monkeypatch.setattr(st, "session_state", {})
        assert detect_device_type() == "mobile"

    def test_session_state_cache(self, monkeypatch):
        """session_state 缓存应优先于 User-Agent"""
        monkeypatch.setattr(st, "query_params", {})
        monkeypatch.setattr(st, "session_state", {"device_type": "desktop"})
        assert detect_device_type() == "desktop"

    def test_mobile_user_agent(self, monkeypatch):
        """手机 User-Agent 应返回 mobile"""
        monkeypatch.setattr(st, "query_params", {})
        monkeypatch.setattr(st, "session_state", {})
        monkeypatch.setattr(
            st,
            "context",
            type(
                "Ctx",
                (),
                {
                    "headers": {
                        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"
                    }
                },
            )(),
        )
        assert detect_device_type() == "mobile"

    def test_desktop_user_agent(self, monkeypatch):
        """桌面 User-Agent 应返回 desktop"""
        monkeypatch.setattr(st, "query_params", {})
        monkeypatch.setattr(st, "session_state", {})
        monkeypatch.setattr(
            st,
            "context",
            type(
                "Ctx",
                (),
                {
                    "headers": {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                    }
                },
            )(),
        )
        assert detect_device_type() == "desktop"

    def test_default_is_mobile(self, monkeypatch):
        """无任何信息时默认返回 mobile"""
        monkeypatch.setattr(st, "query_params", {})
        monkeypatch.setattr(st, "session_state", {})
        assert detect_device_type() == "mobile"

    def test_invalid_url_param_falls_through(self, monkeypatch):
        """非法 URL 参数应继续按 User-Agent 判断"""
        monkeypatch.setattr(st, "query_params", {"device": "tablet"})
        monkeypatch.setattr(st, "session_state", {})
        monkeypatch.setattr(
            st,
            "context",
            type(
                "Ctx",
                (),
                {
                    "headers": {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                    }
                },
            )(),
        )
        assert detect_device_type() == "desktop"


class TestDataLoading:
    """测试数据加载函数"""

    def test_load_drug_food_conflicts(self):
        """应成功加载药物-食物冲突数据"""
        from utils.data import _CONFLICTS_PATH, _load_json

        conflicts = _load_json(_CONFLICTS_PATH).get("conflicts", [])
        assert isinstance(conflicts, list)


class TestBuildSystemPrompt:
    """測試 build_system_prompt 的關鍵約束是否穩定存在"""

    def test_prompt_requires_json_only(self):
        """提示詞應要求純 JSON 輸出"""
        from utils.api import build_system_prompt

        prompt = build_system_prompt([])
        assert "純 JSON" in prompt or "不要 Markdown" in prompt

    def test_prompt_forbids_basic_ingredients_in_additives(self):
        """提示詞應禁止把基礎配料列入 additives"""
        from utils.api import build_system_prompt

        prompt = build_system_prompt([])
        assert "白砂糖" in prompt
        assert "食用盐" in prompt

    def test_prompt_has_output_examples(self):
        """提示詞應包含輸出示例"""
        from utils.api import build_system_prompt

        prompt = build_system_prompt([])
        assert '"type":"food"' in prompt
        assert '"type":"supplement"' in prompt

    def test_prompt_requires_no_model_level_or_score(self):
        """提示詞應要求模型不要輸出 level/score"""
        from utils.api import build_system_prompt

        prompt = build_system_prompt([])
        assert "不要输出 level" in prompt
        assert "不要给 score" in prompt


class TestCallApiWithFallback:
    """測試 call_api_with_fallback 的降級邏輯"""

    def test_mimo_success_no_fallback(self, monkeypatch):
        """MiMo 成功時不應調用 Agnes"""
        from utils.api import call_api_with_fallback

        call_count = {"mimo": 0, "agnes": 0}

        def mock_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kwargs
        ):
            if url and "agnes" in url:
                call_count["agnes"] += 1
                return "agnes_result"
            call_count["mimo"] += 1
            return "mimo_result"

        monkeypatch.setattr("utils.api.call_api", mock_call_api)
        result = call_api_with_fallback(
            "mimo_key", "img", "prompt", agnes_key="agnes_key"
        )
        assert result == "mimo_result"
        assert call_count["mimo"] == 1
        assert call_count["agnes"] == 0

    def test_mimo_fail_fallback_to_agnes(self, monkeypatch):
        """MiMo 失敗時應降級到 Agnes"""
        from utils.api import call_api_with_fallback

        call_count = {"mimo": 0, "agnes": 0}

        def mock_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kwargs
        ):
            if url and "agnes" in url:
                call_count["agnes"] += 1
                return "agnes_result"
            call_count["mimo"] += 1
            return None  # MiMo 失敗

        monkeypatch.setattr("utils.api.call_api", mock_call_api)
        monkeypatch.setattr("streamlit.toast", lambda *a, **kw: None)
        result = call_api_with_fallback(
            "mimo_key", "img", "prompt", agnes_key="agnes_key"
        )
        assert result == "agnes_result"
        assert call_count["mimo"] == 1
        assert call_count["agnes"] == 1

    def test_mimo_fail_no_agnes_key_returns_none(self, monkeypatch):
        """MiMo 失敗且無 Agnes key 時應返回 None"""
        from utils.api import call_api_with_fallback

        def mock_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kwargs
        ):
            return None

        monkeypatch.setattr("utils.api.call_api", mock_call_api)
        monkeypatch.setattr("streamlit.error", lambda *a, **kw: None)
        result = call_api_with_fallback("mimo_key", "img", "prompt", agnes_key="")
        assert result is None

    def test_mimo_fail_agnes_also_fail_returns_none(self, monkeypatch):
        """MiMo 和 Agnes 都失敗時應返回 None"""
        from utils.api import ApiError, call_api_with_fallback

        def mock_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kwargs
        ):
            raise ApiError("network", "down")

        monkeypatch.setattr("utils.api.call_api", mock_call_api)
        monkeypatch.setattr("streamlit.error", lambda *a, **kw: None)
        result = call_api_with_fallback(
            "mimo_key", "img", "prompt", agnes_key="agnes_key"
        )
        assert result is None


class TestCallApiPayload:
    """回归测试：max_tokens 过低会导致模型响应被截断为空内容.

    v1.5.0（2026-06-25）已定位过一次同样的问题：1024 太小导致
    finish_reason=length，模型返回空内容或半截 JSON，当时修复为 4096。
    之后被"性能优化"悄悄改回 2048，在生产环境重新触发了同一个 bug
    （耗时 103s、status=200、响应长度=0）。这里锁定一个下限，防止再次回归。
    """

    def test_max_tokens_is_high_enough_to_avoid_truncation(self, monkeypatch):
        """请求体中的 max_tokens 不应低于 4096，避免长 JSON 响应被截断为空"""
        from utils.api import call_api

        captured = {}

        class _FakeResp:
            status_code = 200

            def json(self):
                return {"choices": [{"message": {"content": "{}"}}]}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["payload"] = json
            return _FakeResp()

        monkeypatch.setattr("requests.post", fake_post)
        call_api("fake_key", "fake_base64", "fake_system_prompt")

        assert captured["payload"]["max_tokens"] >= 4096


class TestCallApiAgnesAuthHeader:
    """回归测试：Agnes 与 MiMo 使用不同的鉴权请求头.

    据 https://www.agnes-ai.com/zh-Hans/docs/agnes-25-flash（2026-07-30 核实）：
    Agnes 当前正确的 base URL 是 apihub.agnes-ai.com（而非 api.agnes-ai.com），
    模型名是 agnes-2.5-flash（而非 agnes-20-flash），且鉴权头必须是
    `Authorization: Bearer <key>`，不是 MiMo 用的 `api-key: <key>`。
    此前代码对两个 provider 使用同一套 `api-key` 请求头，导致 Agnes 侧
    永远拿到"未提供令牌"而 404/401，使备用降级完全失效。
    """

    def test_agnes_url_uses_bearer_auth_header(self, monkeypatch):
        """请求 AGNES_API_URL 时应使用 Authorization: Bearer，而非 api-key"""
        from utils.api import AGNES_API_URL, AGNES_MODEL_NAME, call_api

        captured = {}

        class _FakeResp:
            status_code = 200

            def json(self):
                return {"choices": [{"message": {"content": "{}"}}]}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["headers"] = headers
            return _FakeResp()

        monkeypatch.setattr("requests.post", fake_post)
        call_api(
            "fake_agnes_key",
            "fake_base64",
            "fake_system_prompt",
            url=AGNES_API_URL,
            model=AGNES_MODEL_NAME,
        )

        assert captured["headers"].get("Authorization") == "Bearer fake_agnes_key"
        assert "api-key" not in captured["headers"]

    def test_mimo_url_still_uses_api_key_header(self, monkeypatch):
        """默认 MiMo 请求应保持使用 api-key 请求头（不应被 Agnes 修复误改）"""
        from utils.api import call_api

        captured = {}

        class _FakeResp:
            status_code = 200

            def json(self):
                return {"choices": [{"message": {"content": "{}"}}]}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["headers"] = headers
            return _FakeResp()

        monkeypatch.setattr("requests.post", fake_post)
        call_api("fake_mimo_key", "fake_base64", "fake_system_prompt")

        assert captured["headers"].get("api-key") == "fake_mimo_key"
        assert "Authorization" not in captured["headers"]


class TestRecognize:
    """识别管道 seam 级测试：注入假传输适配器（monkeypatch utils.api.call_api）.

    覆盖：成功管道、MiMo→Agnes 降级、各错误 kind、on_stage 进度回调。
    """

    _RAW_JSON = '{"type":"food","product_name":"测试饼干","ingredients":["小麦粉"],"additives":[],"ocr_text":"配料：小麦粉。"}'

    @staticmethod
    def _fake_image():
        """生成一张 64x64 的真实 JPEG（内存字节流）."""
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (64, 64), (255, 0, 0)).save(buf, format="JPEG")
        buf.seek(0)
        return buf

    def test_success_returns_parsed_result(self, monkeypatch):
        """假传输返回合法 JSON → 返回解析后的 Scan Result，error_kind=None."""
        from utils.api import recognize

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            return self._RAW_JSON

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        outcome = recognize([self._fake_image()])
        assert outcome.error_kind is None
        assert outcome.result is not None
        assert outcome.result["product_name"] == "测试饼干"
        assert outcome.result["type"] == "food"

    def test_fallback_to_agnes_on_mimo_failure(self, monkeypatch):
        """MiMo 失败（抛 ApiError network）→ 降级 Agnes 成功."""
        from utils.api import ApiError, recognize

        calls = []

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            calls.append((url, model))
            if url and "agnes" in url:
                return self._RAW_JSON
            raise ApiError("network", "down")

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        monkeypatch.setenv("AGNES_API_KEY", "agnes_key")
        outcome = recognize([self._fake_image()])
        assert outcome.error_kind is None
        assert outcome.result is not None
        assert any("agnes" in (u or "") for u, _ in calls)

    def test_auth_failure_kind(self, monkeypatch):
        """传输抛 ApiError(auth) → error_kind='auth'，result=None."""
        from utils.api import ApiError, recognize

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            raise ApiError("auth", "bad key")

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        outcome = recognize([self._fake_image()])
        assert outcome.result is None
        assert outcome.error_kind == "auth"

    def test_json_parse_failure_kind(self, monkeypatch):
        """传输返回非 JSON → error_kind='json'."""
        from utils.api import recognize

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            return "这不是 JSON"

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        outcome = recognize([self._fake_image()])
        assert outcome.result is None
        assert outcome.error_kind == "json"

    def test_on_stage_callback_sequence(self, monkeypatch):
        """on_stage 收到 upload→analyze→score→done 顺序回调."""
        from utils.api import recognize

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            return self._RAW_JSON

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        stages = []
        outcome = recognize([self._fake_image()], on_stage=stages.append)
        assert outcome.result is not None
        assert stages == ["upload", "analyze", "score", "done"]

    def test_two_images_passed_as_list(self, monkeypatch):
        """配料表 + 营养成分表两张图 → 传输层收到 2 元素列表."""
        from utils.api import recognize

        captured = {}

        def fake_call_api(
            api_key, image_b64, system_prompt, url=None, model=None, **kw
        ):
            captured["images"] = image_b64
            return self._RAW_JSON

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "test_key")
        outcome = recognize([self._fake_image(), self._fake_image()])
        assert outcome.result is not None
        assert len(captured["images"]) == 2

    def test_missing_api_key_returns_auth(self, monkeypatch):
        """无 API key → error_kind='auth'，不触碰传输层."""
        from utils.api import recognize

        called = {"n": 0}

        def fake_call_api(*a, **kw):
            called["n"] += 1
            return self._RAW_JSON

        monkeypatch.setattr("utils.api.call_api", fake_call_api)
        monkeypatch.setattr("utils.api.get_api_key", lambda: "")
        outcome = recognize([self._fake_image()])
        assert outcome.result is None
        assert outcome.error_kind == "auth"
        assert called["n"] == 0


class TestAdditiveRiskRepository:
    """测试应用自定义风险覆盖表（CSV）仓库"""

    def _repo(self):
        from utils.data import _GB2760_RISK_PATH

        return CsvAdditiveRiskRepository(_GB2760_RISK_PATH)

    def test_exact_match(self):
        """精确匹配应返回风险信息"""
        repo = self._repo()
        risk = repo.find("山梨酸钾")
        assert risk is not None
        assert risk.level == "B"

    def test_missing_additive_returns_none(self):
        """不存在的添加剂应返回 None"""
        repo = self._repo()
        assert repo.find("根本不存在的添加剂名字") is None


class TestAdditiveMatcher:
    """测试添加剂分类器"""

    def _matcher(self):
        return AdditiveMatcher(
            get_additive_risk_repository(), get_additive_override_repository()
        )

    def test_blocklisted_basic_ingredient(self):
        """黑名单基础配料应返回 A 级"""
        level, _, note = self._matcher().classify("白砂糖")
        assert level == "A"
        assert "普通食品配料" in note

    def test_supplement_excipient(self):
        """保健品辅料应返回 A 级"""
        level, _, note = self._matcher().classify("鱼油")
        assert level == "A"
        assert "辅料" in note

    def test_known_c_level_additive(self):
        """已知 C 级添加剂应返回 C 级"""
        level, _, _ = self._matcher().classify("特丁基对苯二酚")
        assert level == "C"

    def test_unknown_returns_b(self):
        """未匹配名称默认 B 级"""
        level, _, _ = self._matcher().classify("某种未知合成物")
        assert level == "B"

    def test_get_additive_matcher_shared_instance(self):
        """get_additive_matcher() 多次调用应返回同一缓存实例"""
        assert get_additive_matcher() is get_additive_matcher()

    def test_unknown_match_returns_unmatched_and_empty_level(self):
        """match() 对未匹配项应返回 UNMATCHED 和空 level"""
        result = self._matcher().match("某种未知合成物")
        assert result.status == MatchStatus.UNMATCHED
        assert result.level == ""
        assert "核对包装" in result.note

    def test_cleaned_parentheses_match(self):
        """带括号残留的名称清洗后应命中标准库"""
        result = self._matcher().match("柠檬酸（E330）")
        assert result.status == MatchStatus.RATED
        assert result.level == "A"
        assert result.canonical_name == "柠檬酸"

    def test_explicit_alias_to_phospholipid(self):
        """大豆磷脂/大豆卵磷脂应通过显式别名命中磷脂；卵磷脂因保健品辅料优先返回 A."""
        matcher = self._matcher()
        # 卵磷脂先命中保健品辅料白名单，不走别名逻辑
        lecithin = matcher.match("卵磷脂")
        assert lecithin.level == "A"
        assert "辅料" in lecithin.note
        # 大豆磷脂、大豆卵磷脂通过显式别名命中磷脂标准名
        for alias in ["大豆磷脂", "大豆卵磷脂"]:
            result = matcher.match(alias)
            assert result.canonical_name == "磷脂", f"{alias} 未命中磷脂"
            assert result.status == MatchStatus.PENDING_RATING

    def test_alias_tbhq_resolves_to_standard(self):
        """TBHQ 应通过别名命中标准库中的 特丁基对苯二酚，并返回 C 级"""
        matcher = self._matcher()
        result = matcher.match("TBHQ")
        assert result.status == MatchStatus.RATED
        assert result.canonical_name == "特丁基对苯二酚"
        assert result.level == "C"


class TestHealthWarningEngine:
    """测试健康风险提示引擎"""

    def _engine(self):
        from utils.data import load_health_data

        matcher = AdditiveMatcher(
            get_additive_risk_repository(), get_additive_override_repository()
        )
        health_data = load_health_data()
        return HealthWarningEngine(
            matcher,
            conflicts=health_data.get("conflicts", []),
            allergens=health_data.get("allergens", []),
        )

    def test_drug_conflict_aspirin_alcohol(self):
        """阿司匹林 + 酒精应产生药物冲突警告"""
        engine = self._engine()
        result = {
            "ingredients": ["白酒", "水", "食用香精"],
            "additives": [],
        }
        profile = {
            "drugs": [{"id": "D051", "name": "阿司匹林"}],
        }
        warnings = engine.analyze(result, profile)
        assert any(w.category == "drug_conflict" for w in warnings)

    def test_allergen_milk(self):
        """牛奶过敏 + 配料含牛奶应产生过敏原警告"""
        engine = self._engine()
        result = {
            "ingredients": ["牛奶", "白砂糖"],
            "additives": [],
        }
        profile = {
            "allergens": [{"name": "乳及乳制品", "examples": ["牛奶"]}],
        }
        warnings = engine.analyze(result, profile)
        assert any(w.category == "allergen" for w in warnings)

    def test_ingredient_risk_hydrogenated_oil(self):
        """氢化植物油应产生原料风险警告（已降级为 medium）"""
        engine = self._engine()
        result = {
            "ingredients": ["氢化植物油", "白砂糖"],
            "additives": [],
        }
        warnings = engine.analyze(result, {})
        assert any(
            w.category == "ingredient_risk"
            and w.severity == "medium"
            and "反式脂肪" in w.description
            for w in warnings
        )

    def test_ingredient_risk_chronic_kidney(self):
        """磷酸盐/钾盐应对肾病人群给出提示"""
        engine = self._engine()
        result = {
            "ingredients": ["水", "焦磷酸钠", "三聚磷酸钠"],
            "additives": [],
        }
        profile = {"groups": ["肾病"]}
        warnings = engine.analyze(result, profile)
        assert any(
            w.category == "ingredient_risk"
            and "肾病" in w.description
            and "磷酸盐" in w.description
            for w in warnings
        )

    def test_no_profile_no_warnings(self):
        """无健康档案且无风险配料时应返回空列表"""
        engine = self._engine()
        result = {
            "ingredients": ["水", "小麦粉"],
            "additives": [],
        }
        warnings = engine.analyze(result, {})
        assert warnings == []


class TestSqliteThreadSafety:
    """测试 SQLite 只读连接可在非创建线程使用（Streamlit Cloud 多线程场景）。"""

    def test_normalize_additive_from_other_thread(self):
        """从不同线程调用 normalize_additive 不应触发 sqlite3.ProgrammingError。"""
        from utils.score import normalize_additive

        container = {}

        def worker():
            container["result"] = normalize_additive("山梨酸钾")

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        assert "result" in container
        level, ins, note = container["result"]
        assert level == "B"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
