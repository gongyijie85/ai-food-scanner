"""会话状态（Session State）访问器：类型化读写 + 键常量.

页面与组件不再直接触碰 st.session_state 字符串键；本模块是可注入的
（默认 st.session_state，测试可传 dict 假容器），使页面逻辑可脱离
Streamlit 测试。

职责边界：
- 本模块只管领域状态（当前页、法律同意、引导进度、健康档案、最近识别
  结果、模型选择等 15 个键）
- Widget 键（tts_rate / scan_upload_key / history_filter_band_v3 /
  hp_drugs / result_correct_remove_names 等）与动态键
  （guide_seen_{page}、expand_key）属于 Streamlit UI 标识，仍内联在
  组件渲染处，不收编
- components/state.py 是「空态/错误态 UI 组件」，与本模块无关
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, MutableMapping, Optional


def _session(session: Optional[MutableMapping[str, Any]] = None):
    """返回会话容器：显式传入的（测试用 dict）或默认 st.session_state."""
    if session is not None:
        return session
    import streamlit as st

    return st.session_state


# ---------- 页面导航 ----------


def get_page(session=None) -> str:
    return str(_session(session).get("page", "home"))


def set_page(page: str, session=None) -> None:
    _session(session)["page"] = page


def get_prev_page(session=None) -> str:
    return str(_session(session).get("prev_page", "home"))


def set_prev_page(page: str, session=None) -> None:
    _session(session)["prev_page"] = page


# ---------- 法律/引导门 ----------


def is_legal_agreed(session=None) -> bool:
    return bool(_session(session).get("legal_agreed", False))


def set_legal_agreed(value: bool = True, session=None) -> None:
    _session(session)["legal_agreed"] = value


def is_onboarded(session=None) -> bool:
    return bool(_session(session).get("onboarded", False))


def set_onboarded(value: bool = True, session=None) -> None:
    _session(session)["onboarded"] = value


# ---------- 引导进度 ----------


def get_onboarding_step(session=None) -> int:
    return int(_session(session).get("onboarding_step", 1))


def set_onboarding_step(step: int, session=None) -> None:
    _session(session)["onboarding_step"] = step


def get_onboarding_groups(session=None) -> list:
    return list(_session(session).get("onboarding_groups", ["脑梗/心血管", "高血压"]))


def has_onboarding_groups(session=None) -> bool:
    """人群选择键是否已设置（区分「缺失」与「用户清空」）."""
    return "onboarding_groups" in _session(session)


def set_onboarding_groups(groups: list, session=None) -> None:
    _session(session)["onboarding_groups"] = list(groups)


# ---------- 健康档案（单档案；user_profile 已并入） ----------


def get_health_profile(session=None) -> Dict[str, Any]:
    """返回健康档案（缺省结构）。"""
    s = _session(session)
    if not isinstance(s.get("health_profile"), dict):
        s["health_profile"] = {}
    return s["health_profile"]


def set_health_profile(profile: Dict[str, Any], session=None) -> None:
    _session(session)["health_profile"] = profile


def get_health_groups(session=None) -> list:
    """返回人群标签（diseases），供识别与评分使用."""
    return list(get_health_profile(session).get("diseases", []) or [])


# ---------- 识别结果 / 扫描失败 ----------


def get_last_result(session=None) -> Optional[Dict[str, Any]]:
    return _session(session).get("last_result")


def set_last_result(result: Optional[Dict[str, Any]], session=None) -> None:
    _session(session)["last_result"] = result


def get_scan_fail_kind(session=None) -> Optional[str]:
    return _session(session).get("scan_fail_kind")


def set_scan_fail_kind(kind: Optional[str], session=None) -> None:
    if kind:
        _session(session)["scan_fail_kind"] = kind
    else:
        _session(session).pop("scan_fail_kind", None)


def clear_scan_fail_kind(session=None) -> None:
    """清除扫描失败分类（等效 set_scan_fail_kind(None)）."""
    _session(session).pop("scan_fail_kind", None)


# ---------- 历史详情导航 ----------


def get_selected_history_index(session=None) -> int:
    return int(_session(session).get("selected_history_index", -1))


def set_selected_history_index(idx: int, session=None) -> None:
    _session(session)["selected_history_index"] = idx


def get_detail_fallback_record(session=None) -> dict:
    return _session(session).get("detail_fallback_record", {}) or {}


def set_detail_fallback_record(item: dict, session=None) -> None:
    _session(session)["detail_fallback_record"] = item


# ---------- 模型 / 设备 ----------


def get_selected_model(session=None) -> str:
    return str(_session(session).get("selected_model", "mimo"))


def set_selected_model(model: str, session=None) -> None:
    _session(session)["selected_model"] = model


def init_selected_model(default: str = "mimo", session=None) -> None:
    """仅在键缺失时初始化模型选择（保留用户已选值）."""
    _session(session).setdefault("selected_model", default)


def get_device_type(session=None) -> str:
    return _session(session).get("device_type")


def set_device_type(device_type: str, session=None) -> None:
    _session(session)["device_type"] = device_type


# ---------- 演示模式 ----------


def is_demo_mode(session=None) -> bool:
    return bool(_session(session).get("demo_mode", False))


def set_demo_mode(value: bool = True, session=None) -> None:
    _session(session)["demo_mode"] = value


def is_demo_history_seeded(session=None) -> bool:
    return bool(_session(session).get("demo_history_seeded", False))


def set_demo_history_seeded(value: bool = True, session=None) -> None:
    _session(session)["demo_history_seeded"] = value


# ---------- 深链 ----------


def is_url_deep_link_applied(session=None) -> bool:
    return bool(_session(session).get("_url_deep_link_applied", False))


def set_url_deep_link_applied(session=None) -> None:
    _session(session)["_url_deep_link_applied"] = True


# ---------- 分享 ----------


def get_last_share_summary(session=None) -> Optional[str]:
    return _session(session).get("last_share_summary")


def set_last_share_summary(summary: str, session=None) -> None:
    _session(session)["last_share_summary"] = summary


# ---------- 历史会话隔离 ----------


def get_history_session_id(session=None) -> str:
    """返回当前浏览器会话的稳定标识（首次生成并缓存）."""
    s = _session(session)
    sid = s.get("history_session_id")
    if not sid:
        sid = uuid.uuid4().hex[:12]
        s["history_session_id"] = sid
    return str(sid)


# ---------- 扫描限流 ----------


def get_last_scan_ts(session=None) -> float:
    return float(_session(session).get("_last_scan_ts", 0) or 0)


def set_last_scan_ts(ts: float, session=None) -> None:
    _session(session)["_last_scan_ts"] = float(ts)


# ---------- 档案页清空触发（跨 rerun 一次性信号） ----------


def pop_hp_clear_trigger(session=None) -> bool:
    return bool(_session(session).pop("_hp_clear_trigger", False))


def set_hp_clear_trigger(session=None) -> None:
    _session(session)["_hp_clear_trigger"] = True
