"""轻量可观测：进程内计数 + 事件日志（JSON Lines）.

设计约束（验证期 Demo）：
- 无外部依赖（不引 Sentry/OpenTelemetry），用文件 + 内存计数即可回答
  "fallback 率 / 识别失败率 / 耗时分布" 这类迭代问题
- 事件写入 data/events.log（可被 cron 聚合，也兼容 Streamlit Cloud 共享文件系统）
- 统计函数在无 Streamlit 上下文可测（纯 Python），埋点由调用方用 track_* 包装
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict

logger = logging.getLogger("ai-food-scanner")

# 进程内计数器（线程安全）
_COUNTERS: Dict[str, int] = {}
_LOCK = threading.Lock()

# 事件文件（与 utils.data 同目录，利用既有 _DATA_DIR 语义）
_DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
)

# 控制埋点采样：公开 Demo 默认关闭，避免无谓写盘与隐私负担
# 可通过环境变量 EVENTS_ENABLED=1 或 X-Demo-Event: on（验证期）打开
_set_sample_rate = 0


def _init_sample_rate() -> None:
    if os.getenv("EVENTS_ENABLED", "").strip() in ("1", "on", "true"):
        global _set_sample_rate
        _set_sample_rate = 1


_init_sample_rate()


def set_sample_rate(rate: int) -> None:
    """设置采样率（0-100 或 0/1 语义由调用方约定），主要供测试与生产开关."""
    global _set_sample_rate
    _set_sample_rate = max(0, min(100, int(rate)))


def get_sample_rate() -> int:
    return _set_sample_rate


def incr(name: str, value: int = 1) -> None:
    """进程内计数（线程安全），如 incr("recognize.success") / incr("fallback.total") ."""
    with _LOCK:
        _COUNTERS[name] = _COUNTERS.get(name, 0) + value


def get_count(name: str) -> int:
    with _LOCK:
        return _COUNTERS.get(name, 0)


def reset() -> None:
    """重置全部计数（测试辅助）."""
    with _LOCK:
        _COUNTERS.clear()
        _TIMING_STATS.clear()


def snapshot() -> Dict[str, int]:
    with _LOCK:
        return dict(_COUNTERS)


def ring(name: str, elapsed: float, unit: str = "s") -> None:
    """耗时直方图桶（轻量近似），如 ring("recognize.latency", 12.3)。"""
    with _LOCK:
        key = f"{name}.bucket"
        if elapsed < 2:
            bucket = "lt2s"
        elif elapsed < 5:
            bucket = "2-5s"
        elif elapsed < 15:
            bucket = "5-15s"
        elif elapsed < 30:
            bucket = "15-30s"
        elif elapsed < 60:
            bucket = "30-60s"
        else:
            bucket = "gt60s"
        stats = _TIMING_STATS.setdefault(key, {"buckets": {}, "total": 0.0, "n": 0})
        stats["buckets"][bucket] = stats["buckets"].get(bucket, 0) + 1
        stats["total"] += elapsed
        stats["n"] += 1


_TIMING_STATS: Dict[str, Any] = {}


def timing_stats() -> Dict[str, Any]:
    with _LOCK:
        return dict(_TIMING_STATS)


def track_event(name: str, props: Dict[str, Any] | None = None) -> None:
    """写入一条 JSON Line 事件；采样率 0 时不写盘."""
    if _set_sample_rate <= 0:
        return
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
        with open(os.path.join(_DATA_DIR, "events.log"), "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        "event": name,
                        **(props or {}),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        # 写失败不阻断主流程
        pass


@dataclass
class Timer:
    """上下文计时器：with Timer("recognize") as t: ...；t.elapsed 秒."""

    name: str
    start: float = field(default_factory=time.time)
    elapsed: float = 0.0

    def __enter__(self):
        self.start = time.time()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.elapsed = time.time() - self.start
        incr(f"{self.name}.total")
        ring(self.name, self.elapsed)
        return False
