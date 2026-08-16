import os
from pathlib import Path

from playwright.sync_api import sync_playwright

# 冒烟测试使用无效 key，专门验证本地 UI/校验路径，不消耗真实 API 额度
os.environ.setdefault("MIMO_API_KEY", "dummy-key-for-smoke-test")

REPO_ROOT = Path(__file__).resolve().parent
ARTIFACTS_DIR = REPO_ROOT / "smoke_artifacts"
ARTIFACTS_DIR.mkdir(exist_ok=True)

# 注：历史记录现按浏览器会话隔离存储（data/history_<session_id>.json），
# 冒烟测试不再手工写入共享的 data/history.json / history_full.json（那两个文件
# 已不被 utils/history.py 读取）。?demo=1 演示模式会在会话首次访问时自动通过
# app.py 的 _seed_demo_history_if_needed() 写入样例历史，因此下方直接依赖该
# 样例数据进行断言即可。


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})

        # 首页
        page.goto("http://localhost:8503/?demo=1")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(ARTIFACTS_DIR / "smoke_home.png"), full_page=True)

        # 检查首页"拍配料表"主按钮可见且尺寸合理（文案曾为「拍照识别」，已随首页改版更新）
        scan_btn = page.get_by_role("button", name="拍配料表").first
        box = scan_btn.bounding_box()
        print("scan button box:", box)
        assert box, "首页应存在拍配料表主按钮"
        assert (
            box["width"] >= 100 and box["height"] >= 48
        ), "拍配料表主按钮应满足适老化最小尺寸"

        # 检查首页没有异常超大按钮（跳过导航和已知大按钮）
        skip_texts = {
            "拍配料表",
            "健康档案",
            "查看全部历史记录",
            "首页",
            "历史",
            "扫描",
            "拍配料表 · 再扫一个",
        }
        for b in page.locator("button").all():
            txt = b.inner_text().replace("\n", " ")
            if txt and txt not in skip_texts:
                bbox = b.bounding_box()
                if bbox and bbox["width"] > 250 and bbox["height"] > 150:
                    raise AssertionError(f"发现异常大按钮: {txt} {bbox}")

        # 历史页：通过导航按钮进入（URL page 参数不被 app 处理）
        page.get_by_role("button", name="历史").first.click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(ARTIFACTS_DIR / "smoke_history.png"), full_page=True)

        # 检查历史页有 3 条可点击行且没有单独的“查看”文字按钮
        buttons = page.locator("button").all()
        labels = [b.inner_text().replace("\n", " ") for b in buttons]
        print("history buttons:", labels[:20])
        assert "查看" not in labels, "应移除单独的查看按钮"
        # 历史记录卡片以 HTML 渲染，检查页面文本中可见产品名
        # （?demo=1 演示模式会自动播种样例历史，见 app.py 的
        # _seed_demo_history_if_needed()，这里断言其中一条样例产品名）
        page_text = page.locator("body").inner_text()
        assert "沂蒙公社山楂糕" in page_text, "应显示演示模式样例历史记录"

        # 历史记录列表为整行可点击按钮（无单独的"查看详情"按钮，
        # 见 pages/history.py 的 render_history_page），点击已断言
        # 存在的样例产品行进入详情页
        page.get_by_role("button", name="沂蒙公社山楂糕").first.click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(ARTIFACTS_DIR / "smoke_detail.png"), full_page=True)
        assert page.get_by_text("产品详情").first.is_visible()

        # 扫描页：回归四类场景（清晰图/模糊图/非图片/接口失败）
        page.get_by_role("button", name="扫描").first.click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(ARTIFACTS_DIR / "smoke_scan.png"), full_page=True)

        # 辅助函数：直接操作隐藏 input 上传文件并返回可见的错误文本列表.
        # 格式/超限错误现渲染为自定义 scan-fail-card（role=alert，见
        # components/scan_guide.py），stAlertContentError 仅是历史兼容来源，
        # 两者都收集，避免断言与 UI 改版再次脱节。
        def _upload_and_errors(file_path: str):
            # 若已有上传文件，先点击重新选择
            reselect = page.get_by_role("button", name="重新选择")
            if reselect.count() > 0:
                reselect.first.click()
                page.wait_for_timeout(800)
            file_input = page.locator("input[type='file']").first
            file_input.set_input_files(file_path)
            # 等待 Streamlit 完成上传与重新渲染
            page.wait_for_timeout(2500)
            texts = [
                el.inner_text()
                for el in page.locator("[data-testid='stAlertContentError']").all()
            ]
            texts += [
                el.inner_text()
                for el in page.locator(".scan-fail-card").all()
            ]
            return texts

        # 1) 清晰配料表图片：应成功出现预览，无格式错误
        errors = _upload_and_errors(str(REPO_ROOT / "test_label.jpg"))
        assert not any(
            "格式" in e or "有效图片" in e for e in errors
        ), f"清晰图不应报格式错误: {errors}"
        assert page.locator("img").count() > 0, "清晰图上传后应显示预览"
        page.screenshot(
            path=str(ARTIFACTS_DIR / "smoke_scan_clear.png"), full_page=True
        )

        # 2) 模糊图片：同样应被接受（仅在识别阶段可能失败）
        errors = _upload_and_errors(str(REPO_ROOT / "test_label_blur.jpg"))
        assert not any(
            "格式" in e or "有效图片" in e for e in errors
        ), f"模糊图不应报格式错误: {errors}"
        page.screenshot(path=str(ARTIFACTS_DIR / "smoke_scan_blur.png"), full_page=True)

        # 3) 非图片文件（伪 jpg 内容）：应在上传后即时提示格式错误
        # 文案现为「文件好像不是有效图片 · 请重新选择 jpg 或 png 图片」
        errors = _upload_and_errors(str(REPO_ROOT / "invalid.jpg"))
        lowered = [e.lower() for e in errors]
        assert any(
            "格式" in e or "有效图片" in e or "jpg" in e or "png" in e
            for e in lowered
        ), f"非图片文件应提示格式错误: {errors}"
        page.screenshot(
            path=str(ARTIFACTS_DIR / "smoke_scan_non_image.png"), full_page=True
        )

        # 4) 接口失败：上传有效图片并点击识别，因 key 无效应给出明确不可用提示
        errors = _upload_and_errors(str(REPO_ROOT / "test_label.jpg"))
        assert not any(
            "格式" in e or "有效图片" in e for e in errors
        ), f"接口失败场景不应报格式错误: {errors}"
        page.get_by_role("button", name="开始识别").first.click()
        page.wait_for_timeout(5000)
        page.screenshot(
            path=str(ARTIFACTS_DIR / "smoke_scan_api_fail.png"), full_page=True
        )
        body_text = page.locator("body").inner_text()
        assert "识别失败" in body_text, f"接口失败应给出明确提示: {body_text[:500]}"

        browser.close()
        print("smoke test passed")


if __name__ == "__main__":
    main()
