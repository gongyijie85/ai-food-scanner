"""结果分析（Result Analysis）：从识别结果 + 健康档案生成警告与呈现契约.

唯一入口：analyze_result(result, health_profile) -> (warnings, ResultPresentation)。
live 结果页与历史详情回放共用同一入口，保证两者口径一致。

内部完成引擎接线（AdditiveMatcher + conflicts + allergens 数据加载 +
HealthWarningEngine 构造），页面不再知道引擎构造依赖。
本模块不触碰 Streamlit（纯函数），依赖经参数注入，可直接 dict 测试。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from services.health_warning_engine import HealthWarning, HealthWarningEngine
from utils.data import get_additive_matcher, load_health_data
from utils.result_presentation import ResultPresentation, build_result_presentation


def _build_engine_profile(health_profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """把会话健康档案转成 HealthWarningEngine 需要的档案形状.

    过滤空值，减少引擎无效计算。
    """
    hp = health_profile if isinstance(health_profile, dict) else {}
    profile = {
        "groups": hp.get("diseases", []) or [],
        "drugs": hp.get("drugs", []) or [],
        "allergens": hp.get("allergens", []) or [],
    }
    return {k: v for k, v in profile.items() if v}


def _build_engine() -> HealthWarningEngine:
    """构造警告引擎（数据经 utils.data 的缓存仓库加载）."""
    matcher = get_additive_matcher()
    health_data = load_health_data()
    return HealthWarningEngine(
        matcher,
        conflicts=health_data.get("conflicts", []),
        allergens=health_data.get("allergens", []),
    )


def analyze_result(
    result: Optional[Dict[str, Any]],
    health_profile: Optional[Dict[str, Any]] = None,
) -> Tuple[Sequence[HealthWarning], ResultPresentation]:
    """结果分析唯一入口：返回 (warnings, presentation).

    参数：
        result: 识别结果 dict（Scan Result / 历史快照）
        health_profile: 健康档案（{diseases, drugs, allergens}；可省略）

    返回：
        warnings: 按严重级别排序的 HealthWarning 列表
        presentation: 呈现契约（状态文案 / 语音脚本 / 行动句）

    live 结果页与历史详情回放共用本入口，保证两者口径一致。
    """
    data = result if isinstance(result, dict) else {}

    profile = _build_engine_profile(health_profile)
    warnings: Sequence[HealthWarning] = []
    if profile:
        engine = _build_engine()
        warnings = engine.analyze(data, profile)

    presentation = build_result_presentation(data, warnings=warnings)
    return warnings, presentation
