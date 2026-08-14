"""扫描上传页渲染（摄像头 + 相册双入口）."""

import os

import streamlit as st
from PIL import Image

from components import render_top_nav
from components.scan_guide import render_scan_fail_block, render_scan_guide_block
from components.user_guide import render_user_guide
from utils.api import (
    AGNES_API_URL,
    AGNES_MODEL_NAME,
    MODEL_NAME,
    build_system_prompt,
    call_api,
    call_api_with_fallback,
    encode_image_to_base64,
    get_api_key,
    get_last_api_error,
    normalize_model_output,
    parse_result,
)
from utils.helpers import switch_page
from utils.history import add_history, load_history
from utils.security import _safe


def _scan_common_setup():
    """扫描页通用前置：读取档案、API key、上传组件 key."""
    profile = st.session_state.get("health_profile", {})
    groups = profile.get("diseases", [])
    api_key = get_api_key()

    if "scan_upload_key" not in st.session_state:
        st.session_state["scan_upload_key"] = 0
    key_prefix = st.session_state["scan_upload_key"]
    uploader_key = f"scan_uploader_{key_prefix}"
    # 第二张（可选）营养成分表上传器独立 key，避免与主上传器互相干扰
    nutrition_key = f"scan_nutrition_uploader_{key_prefix}"
    return groups, api_key, uploader_key, nutrition_key


def _scan_validate_and_recognize(uploaded, api_key, groups, nutrition_uploaded=None):
    """校验图片并调用 API 识别，成功后跳转结果页.

    nutrition_uploaded 为可选第二张营养成分表图片；未提供时仅按单张配料表识别。
    """
    if not api_key:
        st.error("API 密钥未配置，请联系管理员")
        st.stop()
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
    with st.status("正在识别配料表...", expanded=True) as status:
        status.write("① 正在上传图片...")
        img_b64 = encode_image_to_base64(uploaded)
        # 可选第二张：有则一并编码，无则返回空列表（单图兼容）
        nutrition_b64_list = []
        if nutrition_uploaded is not None:
            nutrition_b64_list = [encode_image_to_base64(nutrition_uploaded)]
        orig_kb = uploaded.size / 1024
        b64_kb = len(img_b64) * 0.75 / 1024
        status.update(
            label=f"上传完成：{orig_kb:.0f}KB → {b64_kb:.0f}KB",
            state="running",
        )
        status.write("② 正在分析配料表...")
        sys_prompt = build_system_prompt(groups)
        agnes_key = os.getenv("AGNES_API_KEY", "")
        selected_model = st.session_state.get("selected_model", "mimo")
        if selected_model == "agnes" and agnes_key:
            raw = call_api(
                agnes_key,
                [img_b64, *nutrition_b64_list],
                sys_prompt,
                url=AGNES_API_URL,
                model=AGNES_MODEL_NAME,
            )
        else:
            raw = call_api_with_fallback(
                api_key,
                [img_b64, *nutrition_b64_list],
                sys_prompt,
                agnes_key=agnes_key,
            )
        result = None
        if raw:
            status.update(label="③ 正在计算评分...", state="running")
            normalized = normalize_model_output(raw)
            result = parse_result(normalized, health_groups=groups)

        if result:
            status.update(label="识别完成", state="complete")
            st.session_state["last_result"] = result
            add_history(result, default_engine=MODEL_NAME)
            st.session_state["scan_upload_key"] += 1
            st.session_state.pop("scan_fail_kind", None)
            switch_page("result")
        else:
            status.update(label="识别失败", state="error")
            # 优先按 API 错误分类（auth/network），勿把密钥问题说成「拍糊了」
            api_code = (get_last_api_error() or {}).get("code")
            if api_code in ("auth", "network", "busy", "parse"):
                kind = api_code
            elif raw:
                kind = "json"
            else:
                kind = "network"
            st.session_state["scan_fail_kind"] = kind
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
                st.session_state["selected_history_index"] = idx
                st.session_state["detail_fallback_record"] = item
                switch_page("detail")
    st.markdown("</div>", unsafe_allow_html=True)


def render_scan_page():
    """扫描上传页：统一图片上传入口 + 拍得清引导."""
    render_top_nav("扫描识别", back_target="home")
    render_user_guide("scan")

    groups, api_key, uploader_key, nutrition_key = _scan_common_setup()

    # 失败恢复：按 auth/network/json 等分类展示（密钥问题勿说成拍糊）
    fail_kind = st.session_state.get("scan_fail_kind")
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
            st.session_state.pop("scan_fail_kind", None)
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
                st.session_state["scan_upload_key"] += 1
                st.session_state.pop("scan_fail_kind", None)
                st.rerun()
        with col2:
            if st.button(
                "开始识别", type="primary", key="scan_confirm", width="stretch"
            ):
                st.session_state.pop("scan_fail_kind", None)
                _scan_validate_and_recognize(
                    uploaded_file, api_key, groups, nutrition_uploaded=nutrition_file
                )

    # 最近识别
    _render_recent_scans()
