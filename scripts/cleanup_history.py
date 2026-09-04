"""历史记录过期清理：删除 7 天未修改的会话文件（Streamlit Cloud 磁盘回收）。"""

from __future__ import annotations

import os
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TTL_S = 7 * 24 * 3600


def cleanup(ttl_s: int = TTL_S) -> int:
    if not DATA_DIR.exists():
        return 0
    now = time.time()
    removed = 0
    for p in DATA_DIR.glob("history_*.json"):
        try:
            if now - p.stat().st_mtime > ttl_s:
                p.unlink()
                removed += 1
                # 同步删除锁文件
                lock = Path(str(p) + ".lock")
                if lock.exists():
                    try:
                        lock.unlink()
                    except OSError:
                        pass
        except OSError:
            continue
    return removed


if __name__ == "__main__":
    n = cleanup()
    print(f"cleaned {n} stale history files")
