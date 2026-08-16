"""健康规则（Health Rules）：评分与警告引擎共享的领域规则.

历史问题：同一套阈值/取值/人群敏感逻辑在 utils/score.py、
services/health_warning_engine.py、components/nutrition_bars.py 三处重复
实现，改一处另两处漂移。本模块是规则的单一事实来源：

- get_nutrition_value：营养取值器（新旧结构兼容），三处调用方共用
- NUTRITION_SENSITIVITY / 阈值常量：人群→营养键映射与高阈值，评分与警告共用
- group_hits_warnings：添加剂 warnings 字段的解析与人群交集判断

本模块放 services 层：utils/score.py 与 services/health_warning_engine.py
均可按既有依赖方向（utils → services）引用。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional, Tuple

# ---------- 营养阈值常量（评分与警告共享，改一处全局生效） ----------

# 糖：g/100g 高糖阈值（国标高糖声称边界）
SUGAR_HIGH_G = 12.0
# 钠：NRV% 高钠阈值（>20 扣 25 分档）
SODIUM_HIGH_NRV = 20.0
# 反式脂肪：g/100g 阈值（>0.3 不符合"0"声称）
TRANS_FAT_HIGH_G = 0.3
# 饱和脂肪：>0 即提示（心血管人群敏感项）
SATURATED_FAT_PRESENT = 0.0

# 人群 → 敏感营养键（评分扣 4 分 / 警告强化提示共用同一映射）
# 键必须与 CONTEXT.md 人群标签一致
NUTRITION_SENSITIVITY = {
    "糖尿病": ("糖",),
    "高血压": ("钠",),
    "脑梗/心血管": ("饱和脂肪", "脂肪", "反式脂肪"),
}


def get_nutrition_value(nrv: Optional[dict], key: str) -> Tuple[Any, Optional[str]]:
    """从归一化营养结构取某指标的值，返回 (value, kind).

    kind:
    - 'nrv'：NRV% 数字（旧平铺格式或 {"nrv": x}）
    - 'g'：绝对含量 g/100g（{"g": x}）
    - None：无该指标数据

    兼容旧平铺 NRV 数字（{"钠": 20}）与新结构
    （{"钠": {"nrv": 20}} / {"糖": {"g": 12}}）。
    """
    if not isinstance(nrv, dict):
        return None, None
    v = nrv.get(key)
    if isinstance(v, dict):
        if "g" in v and isinstance(v["g"], (int, float)):
            return v["g"], "g"
        if "nrv" in v and isinstance(v["nrv"], (int, float)):
            return v["nrv"], "nrv"
        return None, None
    if isinstance(v, (int, float)):
        return v, "nrv"
    return None, None


def group_hits_warnings(warnings_str: Any, groups: Iterable[str]) -> Tuple[list, list]:
    """解析添加剂风险库 warnings 字段，返回命中的 (人群列表, 全部人群列表).

    warnings 字段格式：以 "/" 分隔的人群标签（如 "糖尿病/高血压"）。
    供评分（命中扣分）与警告引擎（命中生成提示）共用同一解析逻辑。
    未解析出任何人群时返回 ([], [])。
    """
    parsed = [w.strip() for w in str(warnings_str or "").split("/") if w and w.strip()]
    if not parsed:
        return [], []
    group_set = set(groups or [])
    hits = [g for g in parsed if g in group_set]
    return hits, parsed


def sensitivity_keys_for_group(group: str) -> Tuple[str, ...]:
    """返回某人群敏感的营养键列表（无则空元组）."""
    keys = NUTRITION_SENSITIVITY.get(group)
    if keys is None:
        return ()
    return tuple(keys)
