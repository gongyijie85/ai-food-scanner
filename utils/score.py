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
    "enrich_additive_levels",
    "normalize_additive",
    "_is_blocklisted",
    "is_supplement_excipient",
    "SCORE_PENALTY",
    "C_LEVEL_DENSITY_PENALTY",
    "C_LEVEL_DENSITY_THRESHOLD",
]
