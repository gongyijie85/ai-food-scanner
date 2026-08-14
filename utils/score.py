"""评分与添加剂判定工具（客户端本地匹配层）。"""

from services.additive_matcher import (
    _is_blocklisted,
    is_supplement_excipient,
    MatchStatus,
)
from utils.data import (
    get_additive_matcher,
    load_health_data,
)

# 评分公式常量（A=绿/B=黄/C=红）
SCORE_PENALTY = {"A": 0, "B": 8, "C": 25}

# C 级添加剂密度惩罚：当 C 级数量 >=3 时额外扣分
C_LEVEL_DENSITY_PENALTY = 5
C_LEVEL_DENSITY_THRESHOLD = 3

# 模块级单一实例，避免每次评分都重复加载 GB 2760 数据
_MATCHER = get_additive_matcher()


def normalize_additive(name):
    """查 GB 2760 风险库返回 (level, ins_no, note)，未匹配默认 B 兜底."""
    return _MATCHER.classify(name)


def compute_score_from_additives(additives, health_groups=None):
    """按添加剂风险等级 + 特殊人群敏感性算分.
    公式: 100 - 红×25 - 黄×8 - 特殊人群命中额外扣 4 - C级密度扣分.
    """
    if not additives:
        return 100
    score = 100
    health_set = set(health_groups or [])
    c_level_count = 0
    for a in additives:
        if not isinstance(a, dict):
            continue
        name = a.get("name", "")
        match = _MATCHER.match(name)
        # 未识别项不参与评分，避免未知配料拉低总分
        if match.status == MatchStatus.UNMATCHED or match.level == "":
            continue
        score -= SCORE_PENALTY.get(match.level, 0)
        if match.level == "C":
            c_level_count += 1
        # 特殊人群敏感性（如糖尿病/高血压 + 命中 warnings）
        risk = _MATCHER.override_repo.find(match.canonical_name)
        if risk and risk.warnings:
            if any(w in health_set for w in risk.warnings.split("/")):
                score -= 4
    # C 级密度惩罚：高风险添加剂过多时额外扣分
    if c_level_count >= C_LEVEL_DENSITY_THRESHOLD:
        score -= C_LEVEL_DENSITY_PENALTY
    return max(0, min(100, score))


def _get_nutrition_value(nrv_dict: dict, key: str):
    """从归一化结构取某指标的值，返回 (value, kind).

    kind:
    - 'nrv'：NRV% 数字（旧平铺格式或 {"nrv": x}）
    - 'g'：绝对含量 g/100g（{"g": x}）
    - None：无该指标数据
    兼容旧平铺 NRV 数字（{"钠": 20}），新结构用 {"钠": {"nrv": 20}} / {"糖": {"g": 12}}。
    """
    v = nrv_dict.get(key)
    if isinstance(v, dict):
        if "g" in v and isinstance(v["g"], (int, float)):
            return v["g"], "g"
        if "nrv" in v and isinstance(v["nrv"], (int, float)):
            return v["nrv"], "nrv"
        return None, None
    if isinstance(v, (int, float)):
        return v, "nrv"
    return None, None


def _tier_deduct_nrv(val) -> int:
    """按 NRV% 分档扣分：<5 不扣、5-20 扣 8、>20 扣 25."""
    if val > 20:
        return 25
    if val >= 5:
        return 8
    return 0


def _tier_deduct_sodium_g(g) -> int:
    """钠 g/100g → 等价 NRV% = g*1000/2000*100 = g*50，再套分档."""
    return _tier_deduct_nrv(g * 50)


def _tier_deduct_fat_g(g) -> int:
    """脂肪 g/100g → 等价 NRV%（脂肪 NRV=60g/日）."""
    return _tier_deduct_nrv(g / 60 * 100)


def _tier_deduct_sugar_g(g) -> int:
    """糖 g/100g 分档（国标低糖阈值）：<5 不扣、5-12 扣 8、>12 扣 25."""
    if g > 12:
        return 25
    if g >= 5:
        return 8
    return 0


def compute_score_from_nutrition(nutrition_nrv, health_groups=None):
    """按营养成分计算营养评分（ADR-0001 混合口径）.

    nutrition_nrv 支持两种结构：
    - 新结构：{"钠": {"nrv": 20}, "糖": {"g": 12}, "脂肪": {"nrv": 10},
               "反式脂肪": {"g": 0.2}, "饱和脂肪": {"g": 5}}
    - 旧结构（向后兼容）：{"钠": 20, "糖": 35, "脂肪": 10}（平铺 NRV%）

    规则（分级扣分）：
    - 钠/脂肪：NRV%<5 不扣、5-20 扣 8、>20 扣 25；无 NRV 时用 g/100g 换算等价 NRV
    - 糖：g/100g<5 不扣、5-12 扣 8、>12 扣 25
    - 反式脂肪：>0.3g/100g 扣 25（≤0.3 符合"0"声称不扣）
    - 特殊人群额外扣 4：糖尿病→糖、高血压→钠、脑梗/心血管→饱和脂肪+脂肪+反式脂肪
    缺失字段不参与（不扣分），返回 0-100。
    """
    if not nutrition_nrv or not isinstance(nutrition_nrv, dict):
        return 100
    score = 100
    health_set = set(health_groups or [])

    # 钠：NRV% 优先，否则 g/100g 换算
    na_v, na_k = _get_nutrition_value(nutrition_nrv, "钠")
    if na_k == "nrv":
        score -= _tier_deduct_nrv(na_v)
    elif na_k == "g":
        score -= _tier_deduct_sodium_g(na_v)

    # 脂肪：NRV% 优先，否则 g/100g 换算
    fat_v, fat_k = _get_nutrition_value(nutrition_nrv, "脂肪")
    if fat_k == "nrv":
        score -= _tier_deduct_nrv(fat_v)
    elif fat_k == "g":
        score -= _tier_deduct_fat_g(fat_v)

    # 糖：g/100g 优先，无 g 则按 NRV%（旧数据兼容）
    sugar_v, sugar_k = _get_nutrition_value(nutrition_nrv, "糖")
    if sugar_k == "g":
        score -= _tier_deduct_sugar_g(sugar_v)
    elif sugar_k == "nrv":
        score -= _tier_deduct_nrv(sugar_v)

    # 反式脂肪：g/100g 0.3 阈值；旧数据按 >0 扣
    trans_v, trans_k = _get_nutrition_value(nutrition_nrv, "反式脂肪")
    if trans_k == "g":
        if trans_v > 0.3:
            score -= 25
    elif trans_k == "nrv" and trans_v > 0:
        score -= 25

    # 特殊人群敏感性
    sens = {
        "糖尿病": "糖",
        "高血压": "钠",
        "脑梗/心血管": ("饱和脂肪", "脂肪", "反式脂肪"),
    }
    for group, keys in sens.items():
        if group not in health_set:
            continue
        klist = keys if isinstance(keys, tuple) else (keys,)
        for k in klist:
            v, _ = _get_nutrition_value(nutrition_nrv, k)
            if isinstance(v, (int, float)) and v > 0:
                score -= 4
                break
    return max(0, min(100, score))


def enrich_additive_levels(additives):
    """按 GB 2760 库为添加剂列表填充 level/status 等匹配字段（原地增强）.

    返回：增强后的添加剂列表（未匹配项保留原样），便于链式调用。
    """
    if not isinstance(additives, list):
        return additives
    for a in additives:
        if not (isinstance(a, dict) and a.get("name")):
            continue
        # 必须写入 status，否则 UI 默认 pending → 误显示「待确认」
        m = _MATCHER.match(a["name"])
        a["level"] = m.level
        a["status"] = m.status.value
        a["canonical_name"] = m.canonical_name
        a["cns"] = m.cns
        a["function"] = m.function
        if m.ins and not a.get("code"):
            a["code"] = m.ins
        if m.ins:
            a["ins"] = m.ins
        if m.note:
            a["note"] = m.note
    return additives


# 保留从 services.additive_matcher 导入的别名，兼容现有测试和调用方
__all__ = [
    "compute_score_from_additives",
    "compute_score_from_nutrition",
    "enrich_additive_levels",
    "normalize_additive",
    "_is_blocklisted",
    "is_supplement_excipient",
    "SCORE_PENALTY",
    "C_LEVEL_DENSITY_PENALTY",
    "C_LEVEL_DENSITY_THRESHOLD",
]
