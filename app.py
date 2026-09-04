"""AI食品配料表识别工具 - Streamlit Demo 优化版 v0.10.37

用途：上传配料表图片，调用 MiMo Vision API，展示识别结果
特性：适老化样式 + 语音播报 + 历史记录 + 健康档案 + 三端适配 + 评委快速模式
运行环境：Python 3.10+
依赖：pip install streamlit requests pillow
运行命令：streamlit run app.py
本地直达结果页（示例数据）：streamlit run app.py 后打开
  http://localhost:8501/?page=result&sample=1&device=mobile
"""

import logging
import os
import sys
from pathlib import Path

# 将项目根目录加入 sys.path，确保 Streamlit Cloud 运行 app.py 时能正确导入 pages/components/utils
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import streamlit as st
from dotenv import load_dotenv

from components import _preload_tts_voices
from components.navigation import render_navigation
from pages import (
    render_detail_page,
    render_health_profile_page,
    render_history_page,
    render_home_page,
    render_legal_consent,
    render_legal_pp,
    render_legal_ua,
    render_onboarding,
    render_result_page,
    render_scan_page,
)

from utils.constants import _BASE_DIR
from utils.helpers import detect_device_type, switch_page
from utils.history import show_history
from utils.sample_result import apply_deep_link
from utils.security import _safe

# ========== 日志配置 ==========
# 生产环境强制 INFO，DEBUG 模式已移除
_log_level = logging.INFO
logging.basicConfig(
    level=_log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ai-food-scanner")


# ========== X-Request-ID 透传（可观测性） ==========
import contextvars  # noqa: E402

_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default=""
)


class _RequestIdFilter(logging.Filter):
    """把当前请求 ID 附加到日志记录（无则空串）."""

    def filter(self, record: logging.LogRecord) -> bool:
        rid = _request_id_var.get()
        record.request_id = rid
        return True


def _install_request_id_filter():
    """安装日志 filter 到 root logger（幂等）."""
    for h in logging.getLogger().handlers:
        if any(isinstance(f, _RequestIdFilter) for f in h.filters):
            return
        h.addFilter(_RequestIdFilter())
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=_log_level,
            format="%(asctime)s [%(levelname)s] %(name)s [rid=%(request_id)s]: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )


# 本地优先使用项目根目录 .env（override=True）。
# 默认 load_dotenv() 不会覆盖已有 OS 环境变量；本机若残留过期/错误的
# MIMO_API_KEY（例如 IDE/其它工具注入的 tp-eyJ... JWT 形态），会把 .env 里
# 有效的 Token Plan 密钥盖掉，表现为 401 Invalid API Key。
# Streamlit Cloud 通常没有 .env，仍走 Secrets / 平台环境变量。
_env_file = _PROJECT_ROOT / ".env"
if _env_file.is_file():
    load_dotenv(_env_file, override=True)
else:
    load_dotenv()


# ========== 适老化样式 ==========


def inject_css():
    """注入 .streamlit/style.css 到页面."""
    css_path = os.path.join(_BASE_DIR, ".streamlit", "style.css")
    try:
        with open(css_path, encoding="utf-8") as f:
            css_content = f.read()
    except FileNotFoundError:
        css_content = ""
    if css_content:
        st.markdown(f"<style>{css_content}</style>", unsafe_allow_html=True)


# ========== 页面分发 ==========


def _dispatch_page(page: str):
    """根据当前页面名称分发到对应渲染函数."""
    if page == "home":
        render_home_page()
    elif page == "scan":
        render_scan_page()
    elif page == "result":
        render_result_page()
    elif page == "history":
        render_history_page()
    elif page == "detail":
        render_detail_page()
    elif page == "profile":
        render_health_profile_page()
    elif page == "legal_ua":
        render_legal_ua()
    elif page == "legal_pp":
        render_legal_pp()
    else:
        from utils.app_state import set_page

        set_page("home")
        st.rerun()


# ========== 评委快速模式 ==========


def _seed_demo_history_if_needed():
    """评委模式下若历史为空，写入 3 条差异明显的样例记录."""
    from utils.app_state import is_demo_history_seeded, set_demo_history_seeded

    if is_demo_history_seeded():
        return
    set_demo_history_seeded()
    from utils.history import (
        load_history,
        load_history_full,
        save_history,
        save_history_full,
    )

    if load_history():
        return
    now = "2026-07-13T12:00:00"
    samples = [
        {
            "timestamp": now,
            "product_name": "沂蒙公社山楂糕",
            "score": 88,
            "type": "food",
            "additives_count": 0,
            "engine": "MiMo",
        },
        {
            "timestamp": "2026-07-13T11:30:00",
            "product_name": "阿尔卑斯牛奶硬糖",
            "score": 62,
            "type": "food",
            "additives_count": 3,
            "engine": "MiMo",
        },
        {
            "timestamp": "2026-07-13T11:00:00",
            "product_name": "某品牌薯片（示例）",
            "score": 42,
            "type": "food",
            "additives_count": 5,
            "engine": "MiMo",
        },
    ]
    full_samples = [
        {
            **samples[0],
            "additives": [],
            "ingredients": ["鲜山楂", "低聚果糖", "浓缩苹果汁"],
            "advice": "配料简洁，按当前档案暂未发现高风险配料。",
        },
        {
            **samples[1],
            "additives": [
                {"name": "氢化植物油", "risk": "high", "category": "油脂"},
                {"name": "大豆磷脂", "risk": "low", "category": "乳化剂"},
                {"name": "乳酸", "risk": "low", "category": "酸度调节剂"},
            ],
            "ingredients": ["白砂糖", "葡萄糖浆", "植物油", "乳粉", "食用香精"],
            "advice": "含氢化植物油，脑梗/心血管人群建议少吃。",
        },
        {
            **samples[2],
            "additives": [
                {"name": "谷氨酸钠", "risk": "medium", "category": "增味剂"},
                {"name": "食用香精", "risk": "low", "category": "香精"},
                {"name": "柠檬酸", "risk": "low", "category": "酸度调节剂"},
                {"name": "抗氧化剂", "risk": "medium", "category": "抗氧化剂"},
                {"name": "日落黄", "risk": "high", "category": "着色剂"},
            ],
            "ingredients": ["马铃薯", "植物油", "食用盐", "味精", "香精"],
            "advice": "添加剂较多，建议咨询医生或选择更简单的零食。",
        },
    ]
    for record, full in zip(samples, full_samples):
        save_history(record)
        save_history_full(full)
    load_history.clear()
    load_history_full.clear()


def _apply_demo_mode():
    """检测 URL 参数 ?demo=1，为评委自动完成法律同意、引导并预填健康档案.

    普通用户访问仍走完整流程；评委模式仅通过 session_state 跳过，不删除任何页面。
    """
    from utils.app_state import (
        get_health_profile,
        is_demo_mode,
        set_demo_mode,
        set_health_profile,
        set_legal_agreed,
        set_onboarded,
        set_page,
        set_selected_model,
    )

    if is_demo_mode():
        return
    if st.query_params.get("demo") != "1":
        return
    set_demo_mode()
    set_legal_agreed()
    set_onboarded()
    set_page("home")
    profile = get_health_profile()
    profile.setdefault("name", "")
    profile.setdefault("age", 60)
    profile.setdefault("diseases", ["脑梗/心血管", "高血压"])
    profile.setdefault("allergens", [])
    profile.setdefault("drugs", [])
    set_health_profile(profile)
    # 保持与引导页一致的默认模型
    set_selected_model("mimo")
    # 评委模式注入样例历史，便于三步内体验完整流程
    _seed_demo_history_if_needed()


# ========== 主程序 ==========


def main():
    """主程序入口：页面配置、CSS、法律同意、引导、页面分发."""
    st.set_page_config(
        page_title="AI食品配料表识别",
        page_icon=":material/scan:",
        layout="wide",
        menu_items={
            "Get Help": None,
            "Report a bug": None,
            "About": None,
        },
    )
    # 移动端适配：允许缩放以满足 WCAG 视障可访问性，上限 5 倍
    st.markdown(
        '<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes">',
        unsafe_allow_html=True,
    )
    inject_css()
    _preload_tts_voices()

    # 可观测性：安装 request-id 日志 filter 并透传请求头
    try:
        from utils.metrics import set_sample_rate

        _install_request_id_filter()
        rid = str(st.context.headers.get("X-Request-ID", "") or "")[:64]
        if rid:
            _request_id_var.set(rid)
        if str(st.context.headers.get("X-Demo-Event", "") or "").lower() == "on":
            set_sample_rate(1)
        elif os.getenv("EVENTS_ENABLED", "").strip() != "":
            set_sample_rate(1)
    except Exception:
        pass

    # 检测设备类型并注入 CSS class，供 .device-mobile / .device-desktop 样式规则使用
    from utils.app_state import set_device_type

    device_type = detect_device_type()
    set_device_type(device_type)
    st.html(
        f"""
        <script>
        (function() {{
            try {{
                var d = document.body;
                d.classList.remove('device-mobile', 'device-desktop');
                d.classList.add('device-{device_type}');
            }} catch(e) {{}}
        }})();
        </script>
        """,
        unsafe_allow_javascript=True,
    )

    # 默认模型选择（仅首次缺失时初始化，保留用户已选值）
    from utils.app_state import init_selected_model

    init_selected_model("mimo")

    # 评委快速模式：URL ?demo=1 自动完成法律同意与引导
    _apply_demo_mode()

    # 深链：?page=result&sample=1 等（本地预览样式 / 直达结果页）
    apply_deep_link(st.session_state, st.query_params)

    # 首次访问：先法律同意，再触发 4 步引导
    from utils.app_state import get_page, is_legal_agreed, is_onboarded

    if not is_legal_agreed():
        render_legal_consent()
        return

    if not is_onboarded():
        render_onboarding()
        return

    # 默认首页
    page = get_page()

    # 根据设备类型渲染导航：移动端底部标签栏 / 桌面端侧边栏
    render_navigation(switch_page, _safe, show_history)

    _dispatch_page(page)

    st.markdown(
        "<div class='disclaimer-text' style='text-align:center;margin-top:24px;'>识别结果仅供参考，请以包装上的配料表为准</div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
