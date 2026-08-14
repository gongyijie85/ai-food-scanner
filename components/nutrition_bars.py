"""营养成分可视化条组件（ADR-0001 适配）."""

import streamlit as st

from utils.security import _safe


def _get_metric(nrv: dict, key: str):
    """从归一化结构取某指标，返回 (数值, kind). kind='nrv'|'g'|None."""
    val = nrv.get(key)
    if isinstance(val, dict):
        if "g" in val and isinstance(val["g"], (int, float)):
            return val["g"], "g"
        if "nrv" in val and isinstance(val["nrv"], (int, float)):
            return val["nrv"], "nrv"
        return None, None
    if isinstance(val, (int, float)):
        return val, "nrv"
    return None, None


def render_nutrition_bars(result):
    """营养成分可视化条（钠/糖/脂肪等）.

    仅当识别结果中包含 nutrition_nrv 字段时显示，否则跳过。
    展示口径统一为"每100克"：钠/脂肪显示 NRV%，糖/反式脂肪/饱和脂肪显示 g/100g。
    """
    nrv = result.get("nutrition_nrv") or result.get("nutrition")
    if not nrv or not isinstance(nrv, dict):
        return
    # 营养参考分（独立展示，不推翻添加剂主结论）
    nutrition_score = result.get("nutrition_score")
    if isinstance(nutrition_score, (int, float)):
        score_html = (
            f"<span class='nrv-score-pill'>营养参考 {int(nutrition_score)} 分</span>"
        )
    else:
        score_html = ""
    # 指标展示顺序与单位：钠/脂肪=NRV%，糖/反式脂肪/饱和脂肪=g/100g
    metric_specs = [
        ("钠", "nrv"),
        ("糖", "g"),
        ("脂肪", "nrv"),
        ("反式脂肪", "g"),
        ("饱和脂肪", "g"),
    ]
    items = []  # (显示名, 数值, kind, 单位后缀)
    for key, pref_kind in metric_specs:
        val, kind = _get_metric(nrv, key)
        if val is None or val < 0:
            continue
        items.append((key, val, kind))
    if not items:
        return
    st.markdown(
        f"<div class='result-card'><div class='result-card-title'>📊 营养成分 {score_html}</div>",
        unsafe_allow_html=True,
    )
    for name, val, kind in items:
        if kind == "nrv":
            pct = val
            pct_clamped = max(0, min(100, pct))
            if pct < 5:
                bar_color = "#43A047"
                level_text = "低"
            elif pct <= 20:
                bar_color = "#FF9800"
                level_text = "中"
            else:
                bar_color = "#E53935"
                level_text = "高"
            bar_width = pct_clamped
            value_text = f"{pct:.0f}%"
            caption = (
                f"<div class='nrv-bar-caption'>占每日推荐摄入量 "
                f"<strong style='color:{bar_color};'>{pct:.0f}%</strong></div>"
            )
        else:
            # g/100g：糖<5 低 / 5-15 中 / >15 高；反式脂肪/饱和脂肪分级
            if name == "反式脂肪":
                # 国标"0"声称阈值 0.3g/100g
                if val <= 0.3:
                    bar_color = "#43A047"
                    level_text = "符合0标准"
                elif val <= 2:
                    bar_color = "#FF9800"
                    level_text = "中"
                else:
                    bar_color = "#E53935"
                    level_text = "高"
            elif name == "饱和脂肪":
                if val <= 1.5:
                    bar_color = "#43A047"
                    level_text = "低"
                elif val <= 5:
                    bar_color = "#FF9800"
                    level_text = "中"
                else:
                    bar_color = "#E53935"
                    level_text = "高"
            else:  # 糖
                if val < 5:
                    bar_color = "#43A047"
                    level_text = "低"
                elif val <= 15:
                    bar_color = "#FF9800"
                    level_text = "中"
                else:
                    bar_color = "#E53935"
                    level_text = "高"
            bar_width = max(2, min(100, val * 5))
            value_text = f"{val:.1f}g"
            caption = (
                f"<div class='nrv-bar-caption'>每100克含 "
                f"<strong style='color:{bar_color};'>{val:.1f} 克</strong></div>"
            )
        st.markdown(
            f"<div class='nrv-bar-wrap'>"
            f"<div class='nrv-bar-label'>"
            f"<span class='nrv-bar-name'>{_safe(name)} <small>({level_text})</small></span>"
            f"<span class='nrv-bar-value' style='color:{bar_color};'>{value_text}</span>"
            f"</div>"
            f"<div class='nrv-bar-track'>"
            f"<div class='nrv-bar-fill' style='width:{min(100, bar_width):.0f}%;background:{bar_color};'></div>"
            f"</div>"
            f"{caption}"
            f"</div>",
            unsafe_allow_html=True,
        )
    st.markdown("</div>", unsafe_allow_html=True)