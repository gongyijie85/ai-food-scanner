"""扫描上传页渲染（摄像头 + 相册双入口）."""

import streamlit as st
from PIL import Image

from components import render_top_nav
from components.scan_guide import render_scan_fail_block, render_scan_guide_block
from components.user_guide import render_user_guide
from utils.api import MODEL_NAME, recognize
from utils.helpers import switch_page
from utils.history import add_history, load_history
from utils.security import _safe


def _scan_common_setup():
    """扫描页通用前置：读取档案、上传组件 key.

    API 密钥不在此处读取：识别管道 recognize() 内部取 key，缺失时返回
    error_kind="auth"，页面按已有 fail block 渲染（ADR-0002：页面不接触
    传输函数）。
    """
    from utils.app_state import get_health_groups

    groups = get_health_groups()

    if "scan_upload_key" not in st.session_state:
        st.session_state["scan_upload_key"] = 0
    key_prefix = st.session_state["scan_upload_key"]
    uploader_key = f"scan_uploader_{key_prefix}"
    # 第二张（可选）营养成分表上传器独立 key，避免与主上传器互相干扰
    nutrition_key = f"scan_nutrition_uploader_{key_prefix}"
    return groups, uploader_key, nutrition_key


SCAN_COOLDOWN_S = 10


def _scan_validate_and_recognize(uploaded, groups, nutrition_uploaded=None):
    """校验图片并调用 API 识别，成功后跳转结果页.

    nutrition_uploaded 为可选第二张营养成分表图片；未提供时仅按单张配料表识别。
    API 密钥缺失由 recognize() 返回 error_kind="auth" 处理（页面渲染 fail block）。
    """
    import time as _time

    from utils.app_state import get_last_scan_ts, set_last_scan_ts

    # 限流：10s 内重复点击直接拦截，避免刷 API 额度
    now = _time.time()
    last = get_last_scan_ts()
    if last and now - last < SCAN_COOLDOWN_S:
        wait = int(SCAN_COOLDOWN_S - (now - last) + 1)
        st.warning(f"操作太频繁，请 {wait} 秒后再试（避免重复扣费）")
        st.stop()
    set_last_scan_ts(now)

    if uploaded.size > 5 * 1024 * 1024:
        st.error("图片超过 5MB，请选择更小的图片或截图后重试")
        st.stop()
    if nutrition_uploaded is not None and nutrition_uploaded.size > 5 * 1024 * 1024:
        st.error("第二张图片超过 5MB，请选择更小的图片或截图后重试")
        st.stop()
    try:
        uploaded.seek(0)
        Image.open(uploaded).verify()
        uploaded.seek(0)
        if nutrition_uploaded is not None:
            nutrition_uploaded.seek(0)
            Image.open(nutrition_uploaded).verify()
            nutrition_uploaded.seek(0)
    except Exception:
        st.error("文件格式似乎不是有效图片，请重新上传 jpg/png")
        st.stop()
    # 识别管道（Recognition Pipeline）：页面只调一个入口，副作用留在本页
    stage_labels = {
        "upload": "① 正在上传图片...",
        "analyze": "② 正在分析配料表...",
        "fallback": "主服务不可用，正在切换备用识别服务…",
        "score": "③ 正在计算评分...",
        "done": "识别完成",
    }
    from utils.app_state import get_selected_model

    selected_model = get_selected_model()
    with st.status("正在识别配料表...", expanded=True) as status:

        def _on_stage(stage: str):
            label = stage_labels.get(stage)
            if label:
                state = "complete" if stage == "done" else "running"
                status.update(label=label, state=state)

        images = [uploaded]
        if nutrition_uploaded is not None:
            images.append(nutrition_uploaded)
        outcome = recognize(
            images,
            groups,
            on_stage=_on_stage,
            prefer_primary="agnes" if selected_model == "agnes" else "",
        )

        from utils.app_state import (
            clear_scan_fail_kind,
            set_last_result,
            set_scan_fail_kind,
        )

        if outcome.result:
            set_last_result(outcome.result)
            add_history(outcome.result, default_engine=MODEL_NAME)
            st.session_state["scan_upload_key"] += 1
            clear_scan_fail_kind()
            switch_page("result")
        else:
            status.update(label="识别失败", state="error")
            set_scan_fail_kind(outcome.error_kind or "network")
            st.rerun()


def _render_recent_scans():
    """渲染最近识别的小卡片列表."""
    history = load_history()
    if not history:
        return

    st.markdown(
        "<div class='result-card-title' style='margin:20px 0 14px 0;'>"
        "📷 最近拍过的商品</div>",
        unsafe_allow_html=True,
    )
    st.markdown("<div class='scan-recent-list'>", unsafe_allow_html=True)
    cols = st.columns(min(len(history[:3]), 3))
    for idx, item in enumerate(history[:3]):
        score = item.get("score", 0)
        name = _safe(item.get("product_name", "未知"))
        emoji = "🥛" if "牛奶" in name else ("🍪" if "饼干" in name else "🍜")
        short_name = name[:6] + "..." if len(name) > 6 else name
        with cols[idx]:
            if st.button(
                f"{emoji}\n{short_name}\n{score}分",
                key=f"scan_recent_{idx}",
                width="stretch",
            ):
                from utils.app_state import (
                    set_detail_fallback_record,
                    set_selected_history_index,
                )

                set_selected_history_index(idx)
                set_detail_fallback_record(item)
                switch_page("detail")
    st.markdown("</div>", unsafe_allow_html=True)


def render_scan_page():
    """扫描上传页：统一图片上传入口 + 拍得清引导."""
    render_top_nav("扫描识别", back_target="home")
    render_user_guide("scan")

    groups, uploader_key, nutrition_key = _scan_common_setup()

    # 失败恢复：按 auth/network/json 等分类展示（密钥问题勿说成拍糊）
    from utils.app_state import get_scan_fail_kind

    fail_kind = get_scan_fail_kind()
    _fail_ok = (
        "json",
        "network",
        "format",
        "oversize",
        "auth",
        "busy",
        "parse",
        "generic",
    )
    if fail_kind:
        kind = fail_kind if fail_kind in _fail_ok else "generic"
        render_scan_fail_block(kind)
        if kind == "auth":
            dismiss = "知道了，去更新密钥"
        elif kind in ("network", "busy"):
            dismiss = "知道了，稍后重试"
        else:
            dismiss = "知道了，我重新拍"
        if st.button(dismiss, key="scan_fail_dismiss", width="stretch"):
            from utils.app_state import clear_scan_fail_kind

            clear_scan_fail_kind()
            st.rerun()
    else:
        render_scan_guide_block(show_compare=True)

    st.markdown(
        "<p class='scan-upload-label'>选择或拍摄配料表照片</p>",
        unsafe_allow_html=True,
    )
    st.markdown("<div class='scan-upload-marker'></div>", unsafe_allow_html=True)
    # 统一图片上传入口：手机端自动支持拍照或相册，桌面端为文件选择
    uploaded_file = st.file_uploader(
        "选择配料表图片",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=False,
        label_visibility="collapsed",
        key=uploader_key,
    )

    if uploaded_file is not None:
        try:
            uploaded_file.seek(0)
            Image.open(uploaded_file).verify()
            uploaded_file.seek(0)
        except Exception:
            render_scan_fail_block("format")
            st.stop()

        if uploaded_file.size > 5 * 1024 * 1024:
            render_scan_fail_block("oversize")
            st.stop()

        st.markdown(
            f"<div class='scan-preview-info'>已选择："
            f"{_safe(getattr(uploaded_file, 'name', '未命名'))} · "
            f"{uploaded_file.size / 1024:.0f}KB · 请确认是「配料表」那一面</div>",
            unsafe_allow_html=True,
        )
        st.image(uploaded_file, width="stretch")

        # 可选第二张：营养成分表（不选也能识别，nutrition 数据缺失时不影响主流程）
        st.markdown(
            "<p class='scan-upload-label scan-upload-label-optional'>"
            "（可选）再拍一张营养成分表，分析更准</p>",
            unsafe_allow_html=True,
        )
        nutrition_file = st.file_uploader(
            "选择营养成分表图片（可选）",
            type=["jpg", "jpeg", "png"],
            accept_multiple_files=False,
            label_visibility="collapsed",
            key=nutrition_key,
        )
        if nutrition_file is not None:
            try:
                nutrition_file.seek(0)
                Image.open(nutrition_file).verify()
                nutrition_file.seek(0)
            except Exception:
                render_scan_fail_block("format")
                st.stop()
            if nutrition_file.size > 5 * 1024 * 1024:
                render_scan_fail_block("oversize")
                st.stop()
            st.image(nutrition_file, width="stretch")

        col1, col2 = st.columns(2)
        with col1:
            if st.button("重新选择", key="scan_retake", width="stretch"):
                from utils.app_state import clear_scan_fail_kind

                st.session_state["scan_upload_key"] += 1
                clear_scan_fail_kind()
                st.rerun()
        with col2:
            if st.button(
                "开始识别", type="primary", key="scan_confirm", width="stretch"
            ):
                from utils.app_state import clear_scan_fail_kind

                clear_scan_fail_kind()
                _scan_validate_and_recognize(
                    uploaded_file, groups, nutrition_uploaded=nutrition_file
                )

    # 最近识别
    _render_recent_scans()
