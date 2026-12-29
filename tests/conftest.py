"""全局测试夹具：每条测试前清空识别缓存，避免去重缓存污染."""

import pytest


@pytest.fixture(autouse=True)
def _clear_recognize_cache():
    try:
        from utils.api import clear_recognize_cache

        clear_recognize_cache()
    except Exception:
        pass
    try:
        from utils.metrics import reset

        reset()
    except Exception:
        pass
    yield
    try:
        from utils.api import clear_recognize_cache

        clear_recognize_cache()
    except Exception:
        pass
