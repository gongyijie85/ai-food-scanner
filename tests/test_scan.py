"""扫描页相关单元测试

覆盖：统一图片上传入口的校验与识别路径
"""

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pages.scan import _scan_validate_and_recognize


class FakeUploadedFile:
    """模拟 Streamlit UploadedFile 对象."""

    def __init__(self, name, size, content=b"fake image bytes"):
        self.name = name
        self.size = size
        self._buffer = io.BytesIO(content)

    def seek(self, pos):
        self._buffer.seek(pos)

    def read(self, size=-1):
        return self._buffer.read(size)


class StopTriggered(Exception):
    """模拟 Streamlit st.stop() 中断脚本执行."""


class _FakeStatus:
    """模拟 st.status 上下文管理器."""

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def update(self, *a, **kw):
        pass

    def write(self, *a, **kw):
        pass


class TestUnifiedUploadValidation:
    """测试统一上传入口的校验与识别路径."""

    def _patch_stop(self, monkeypatch):
        """把 st.stop 替换为抛出 StopTriggered，方便测试断言."""
        monkeypatch.setattr(
            "pages.scan.st.stop", lambda: (_ for _ in ()).throw(StopTriggered())
        )

    def test_oversize_file_shows_error_and_stops(self, monkeypatch):
        """超过 5MB 时提示并停止，不继续识别."""
        errors = []
        monkeypatch.setattr("pages.scan.st.error", errors.append)
        self._patch_stop(monkeypatch)

        oversized = FakeUploadedFile("big.jpg", 6 * 1024 * 1024)
        with pytest.raises(StopTriggered):
            _scan_validate_and_recognize(oversized, [])

        assert any("5MB" in msg for msg in errors)

    def test_missing_api_key_flows_to_auth_fail_kind(self, monkeypatch):
        """无 API key 不再提前 st.stop：识别管道返回 auth kind，页面渲染 fail block.

        ADR-0002 后密钥检查收进 recognize()，页面不再接触传输函数；
        页面按 outcome.error_kind="auth" 展示既有 fail block 文案。
        """
        called = {"recognize": 0}

        def _fake_recognize(images, groups, **kwargs):
            called["recognize"] += 1
            return type("Outcome", (), {"result": None, "error_kind": "auth"})()

        monkeypatch.setattr("pages.scan.recognize", _fake_recognize)
        monkeypatch.setattr("pages.scan.st.rerun", lambda: None)
        monkeypatch.setattr("pages.scan.st.status", lambda *a, **kw: _FakeStatus())
        monkeypatch.setattr("pages.scan.add_history", lambda *a, **kw: None)
        monkeypatch.setattr("pages.scan.switch_page", lambda *a, **kw: None)
        monkeypatch.setattr("pages.scan.st.session_state", {"scan_upload_key": 0})

        uploaded = FakeUploadedFile("test.jpg", 1024)
        # 图片校验需要真实图片：直接构造有效字节绕过（recognize 被替换，不真正编码）
        _scan_validate_and_recognize(uploaded, [])

        assert called["recognize"] == 1
