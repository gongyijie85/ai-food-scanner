"""展示层纯函数：短产品名、友好时间、状态文案（不依赖 Streamlit）。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, List, Sequence, Tuple


def short_product_name(name: str, max_len: int = 22) -> str:
    """适老化短标题：去掉前导英文品牌、品类括号，过长截断。"""
    if not name or not isinstance(name, str):
        return "未知产品"
    s = name.strip()
    if not s:
        return "未知产品"

    # 去掉开头连续英文/数字品牌段（保留紧跟的中文）
    s = re.sub(
        r"^[A-Za-z][A-Za-z0-9\s\.\+\-&']{0,48}(?=[\u4e00-\u9fff])",
        "",
        s,
    ).strip()
    # 去掉末尾品类标注，如 (膨化食品)
    s = re.sub(
        r"[（(][^）)]*(食品|膨化|饮料|糖果|零食|保健)[^）)]*[）)]\s*$",
        "",
        s,
    ).strip()
    # 压缩空白
    s = re.sub(r"\s+", " ", s)
    if not s:
        s = name.strip()
    if len(s) > max_len:
        return s[: max_len - 1].rstrip() + "…"
    return s


def format_scan_time(ts: str) -> str:
    """把 ISO 时间转成『2026年7月27日 01:27』，失败则尽量可读。"""
    if not ts or not isinstance(ts, str):
        return "未知时间"
    raw = ts.strip()
    if not raw:
        return "未知时间"
    candidates = [
        raw,
        raw.replace("Z", "+00:00"),
        raw[:19],
    ]
    for c in candidates:
        try:
            if "T" in c or re.match(r"\d{4}-\d{2}-\d{2}", c):
                dt = datetime.fromisoformat(c.replace("Z", ""))
                return (
                    f"{dt.year}年{dt.month}月{dt.day}日 {dt.hour:02d}:{dt.minute:02d}"
                )
        except ValueError:
            continue
    # 已是日期前缀
    if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
        return raw[:10]
    return raw[:16]


def _additive_status_str(item: Any) -> str:
    if not isinstance(item, dict):
        return ""
    status = item.get("status")
    if hasattr(status, "value"):
        return str(status.value or "").lower()
    return str(status or "").lower()


def is_attention_additive(item: Any) -> bool:
    """是否默认展示在「需要留意」列表（非较友好 A 级）。"""
    if not isinstance(item, dict):
        return True
    status = _additive_status_str(item)
    if status in ("unmatched", "pending_rating"):
        return True
    level = str(item.get("level", "") or "").upper()
    if level == "A":
        return False
    # B/C/空 level：默认需要人看一眼
    return True


def split_additives_by_attention(
    additives: Sequence[Any] | None,
) -> Tuple[List[Any], List[Any]]:
    """拆成 (需要留意, 较友好)， internally 仍按风险大致排序。"""
    attention: List[Any] = []
    friendly: List[Any] = []
    for a in additives or []:
        if is_attention_additive(a):
            attention.append(a)
        else:
            friendly.append(a)

    def _risk_key(x: Any) -> int:
        if not isinstance(x, dict):
            return 1
        level = str(x.get("level", "") or "").upper()
        status = _additive_status_str(x)
        if level == "C":
            return 0
        if status == "unmatched" or level == "B" or status == "pending_rating":
            return 1
        if level == "A":
            return 3
        return 2

    attention = sorted(attention, key=_risk_key)
    friendly = sorted(friendly, key=lambda x: str((x or {}).get("name", "")))
    return attention, friendly


def history_band_for_score(score: int) -> Tuple[str, str, str]:
    """历史列表状态（遗留：仅有分数时的弱回退）→ (css_class, 文案, 色值).

    新记录优先用 history_band_for_item / needs_attention 字段。
    """
    try:
        s = int(score)
    except (TypeError, ValueError):
        s = 0
    if s >= 80:
        return "safe", "暂无高关注", "#43A047"
    if s >= 60:
        return "caution", "有关注项", "#FF9800"
    return "danger", "需重点看", "#E53935"


def history_needs_attention(score: int) -> bool:
    """遗留：分数 < 80 视为有关注项；新代码请用 item 的 needs_attention."""
    try:
        return int(score) < 80
    except (TypeError, ValueError):
        return True


def history_item_needs_attention(item: Any) -> bool:
    """摘要记录是否「有关注项」：优先 needs_attention 字段，否则弱回退分数."""
    if not isinstance(item, dict):
        return True
    if "needs_attention" in item:
        return bool(item.get("needs_attention"))
    return history_needs_attention(item.get("score", 0))


def history_band_for_item(item: Any) -> Tuple[str, str, str]:
    """历史/首页列表状态，不以「XX 分」叙事."""
    if not isinstance(item, dict):
        return "caution", "有关注项", "#FF9800"
    tone = str(item.get("attention_tone") or "").lower()
    if tone == "danger":
        return "danger", "需重点看", "#E53935"
    if tone == "safe" or (
        "needs_attention" in item and not item.get("needs_attention")
    ):
        return "safe", "暂无高关注", "#43A047"
    if "needs_attention" in item and item.get("needs_attention"):
        return "caution", "有关注项", "#FF9800"
    return history_band_for_score(item.get("score", 0))


def filter_history_entries(
    history: Sequence[Any] | None,
    *,
    search: str = "",
    band: str = "全部",
) -> List[Tuple[int, Any]]:
    """按搜索与档位筛选历史，返回 [(原下标, item), ...].

    band: 全部 | 要注意 | 较省心（文案兼容旧 UI；语义=有关注项 / 暂无高关注）
    """
    q = (search or "").strip().lower()
    band = (band or "全部").strip()
    out: List[Tuple[int, Any]] = []
    for idx, item in enumerate(history or []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("product_name", "") or "")
        if q and q not in name.lower():
            continue
        needs = history_item_needs_attention(item)
        if band in ("要注意", "有关注项") and not needs:
            continue
        if band in ("较省心", "暂无高关注") and needs:
            continue
        out.append((idx, item))
    return out


def build_history_row_label(
    name: str,
    status_text: str,
    additives_count: int,
    ts: str,
    *,
    tone: str = "",
    max_name_len: int | None = None,
    type_tag: str = "",
    include_emoji: bool = True,
    count_suffix: str = "种添加剂",
    safe_func=None,
) -> str:
    """构造历史行整行按钮的纯文本标签（无分数主叙事）.

    首页（home.py）/ 历史页（history.py）/ 侧边栏（show_history）共用，
    统一 emoji 状态映射与模板，避免三处漂移。

    参数：
        name: 产品名
        status_text: history_band_for_item 返回的状态文案（如「暂无高关注」）
        additives_count: 添加剂数量
        ts: 时间显示串
        tone: history_band_for_item 返回的 tone（safe/caution/danger），
              优先决定 emoji；缺省时按 status_text 文案推断（旧调用兼容）
        max_name_len: 可选，产品名截断长度（如历史页 18）
        type_tag: 可选，类型标签（如「保健食品」），有值则拼在名字后
        include_emoji: 是否前置状态 emoji（侧边栏用 marker 上色，可关）
        count_suffix: 数量后缀（历史页/首页「种添加剂」，侧边栏「种」）
        safe_func: 可选转义函数（如 utils.security._safe），默认不转义
    """
    if tone == "safe":
        status_emoji = "🟢"
    elif tone == "danger":
        status_emoji = "🔴"
    elif tone == "caution":
        status_emoji = "🟠"
    elif status_text in ("较省心", "暂无高关注"):
        status_emoji = "🟢"
    elif status_text in ("建议少吃", "需重点看"):
        status_emoji = "🔴"
    else:
        status_emoji = "🟠"
    display_name = name
    if max_name_len:
        display_name = short_product_name(name, max_len=max_name_len)
    if safe_func is not None:
        display_name = safe_func(display_name)
    if type_tag:
        display_name = f"{display_name} [{type_tag}]"
    prefix = f"{status_emoji} " if include_emoji else ""
    return (
        f"{prefix}{display_name}\n"
        f"{status_text} · {additives_count}{count_suffix} · {ts}"
    )
