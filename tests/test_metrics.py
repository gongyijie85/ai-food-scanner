"""可观测埋点测试：计数 / 耗时桶 / 事件文件写盘与采样开关."""

import os
import tempfile

from utils import metrics


def test_incr_and_snapshot():
    metrics.reset()
    metrics.incr("recognize.success", 1)
    metrics.incr("recognize.fail", 2)
    snap = metrics.snapshot()
    assert snap["recognize.success"] == 1
    assert snap["recognize.fail"] == 2
    metrics.incr("recognize.success", 3)
    assert metrics.get_count("recognize.success") == 4


def test_timer_buckets():
    import time

    with metrics.Timer("unit.recognize"):
        time.sleep(0.01)
    stats = metrics.timing_stats().get("unit.recognize.bucket")
    assert stats is not None
    assert stats["n"] >= 1
    assert stats["total"] > 0


def test_track_event_sampled_off_on():
    from utils import metrics as m

    with tempfile.TemporaryDirectory() as tmp:
        orig_dir = m._DATA_DIR
        orig_rate = m.get_sample_rate()
        m._DATA_DIR = tmp
        path = os.path.join(tmp, "events.log")
        # 默认采样关闭
        m.set_sample_rate(0)
        m.track_event("recognize", {"outcome": "success"})
        assert not os.path.exists(path)
        # 打开采样
        m.set_sample_rate(1)
        m.track_event("recognize", {"outcome": "success", "score": 80})
        assert os.path.exists(path)
        content = open(path, encoding="utf-8").read()
        assert '"event": "recognize"' in content
        assert '"score": 80' in content
        m._DATA_DIR = orig_dir
        m.set_sample_rate(orig_rate)
