"""安全回归：确保所有 unsafe_allow_html 的动态插值都经过 _safe 转义."""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOW_STATIC_SNIPPETS = [
    "<style>",
    "css_content",
    "home-hero",
    "home-empty",
    "condition-card-wrapper",
    "mobile-bottom-nav",
    "sidebar-history-row-marker",
    "home-history-row-marker",
    "result-additive",
    "nrv-bar",
    "home-action-bar-marker",
    "scan-upload-marker",
    "result-card",
    "content-card",
]


def test_no_unsafe_dynamic_without_escape():
    # 仅检查：同一条 st.markdown(f\"...{var}...\") 且 var 为用户可控字段且未用 _safe 包裹
    risky_vars = [
        "product_name",
        "product",
        "ingredient",
        "ocr_text",
        "ocr",
        "additive",
        "advice",
        "allerg",
        "drug",
        "user",
        "input",
    ]
    safe_tokens = ["_safe", "html.escape", "css_content"]
    offenders = []
    for p in ROOT.rglob("*.py"):
        if ".venv" in str(p) or "__pycache__" in str(p) or "test_security" in str(p):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            if "unsafe_allow_html" not in line:
                continue
            # 取包含 unsafe 的完整逻辑块：向上找最近的 st.markdown / st.html / components.html
            block_start = max(0, i - 6)
            ctx = "\n".join(lines[block_start:i])
            # 若本块未用 f-string 插值，跳过
            if "{" not in ctx or ('f"' not in ctx and "f'" not in ctx):
                continue
            if any(t in ctx for t in safe_tokens):
                continue
            low = ctx.lower()
            if not any(v in low for v in risky_vars):
                continue
            # 白名单：纯 class 标记且变量为受控 status_class / bar_color
            if (
                "history-row-btn-marker" in ctx
                or "mobile-bottom-nav" in ctx
                or "status_class" in ctx
            ):
                # 受控枚举，非用户输入
                if not any(
                    r in low
                    for r in ["product_name", "ingredient", "ocr_text", "advice"]
                ):
                    continue
            offenders.append(
                f"{p.relative_to(ROOT)}:{i} -> {ctx[:160].replace(chr(10), '|')}"
            )
    assert not offenders, "发现未转义的动态 HTML 插值:\n" + "\n".join(offenders)


def test_safe_escapes_html():
    from utils.security import _safe

    assert _safe("<script>alert(1)</script>") == "&lt;script&gt;alert(1)&lt;/script&gt;"
    assert _safe("a & b") == "a &amp; b"
    assert _safe('"quote"') == "&quot;quote&quot;"
