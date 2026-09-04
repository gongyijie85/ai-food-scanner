"""事件日志聚合报告：识别成功率 / 失败分类 / fallback 率 / 耗时分布.

用法：
    python scripts/report_events.py            # 汇总 data/events.log
    python scripts/report_events.py --days 30  # 只统计最近 30 天

聚合函数 aggregate_records(records) 为纯函数，供 tests/test_events_report.py 验证。
事件来源：utils.metrics.track_event（EVENTS_ENABLED=1 或 X-Demo-Event: on 时写入）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
_EVENTS_PATH = _DATA_DIR / "events.log"


def load_records(path: Path | None = None) -> List[Dict[str, Any]]:
    """读取 events.log 为 dict 列表；逐行解析，损坏行跳过."""
    p = path or _EVENTS_PATH
    if not p.exists():
        return []
    records = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                # 仅保留带 event 字段的事件行（其余为噪音）
                if isinstance(rec, dict) and rec.get("event"):
                    records.append(rec)
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return records


def aggregate_records(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """聚合事件记录，返回报告 dict（无外部依赖）.

    - total / by_event: 全量与分事件计数
    - recognize.success/fail: 识别结果数
    - fail_by_kind: 失败分类分布
    - fallback_total: 主→备切换次数
    - success_rate: 成功率（0-1，无样本时 None）
    - elapsed_avg: 平均耗时（秒，含成功与失败）
    - elapsed_buckets: {lt2s,2-5s,5-15s,15-30s,30-60s,gt60s}
    - by_day: {YYYY-MM-DD: {recognize, success, fail, fallback}}
    """
    by_event: Dict[str, int] = defaultdict(int)
    fail_by_kind: Dict[str, int] = defaultdict(int)
    success = fail = fallback_total = 0
    elapsed_sum = 0.0
    elapsed_n = 0
    buckets = defaultdict(int)
    by_day: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for rec in records:
        event = str(rec.get("event", ""))
        by_event[event] += 1
        day = str(rec.get("ts", ""))[:10]
        by_day[day]["events"] += 1

        el = rec.get("elapsed")
        try:
            el = float(el)
        except (TypeError, ValueError):
            el = None
        if el is not None and el >= 0:
            elapsed_sum += el
            elapsed_n += 1
            if el < 2:
                buckets["lt2s"] += 1
            elif el < 5:
                buckets["2-5s"] += 1
            elif el < 15:
                buckets["5-15s"] += 1
            elif el < 30:
                buckets["15-30s"] += 1
            elif el < 60:
                buckets["30-60s"] += 1
            else:
                buckets["gt60s"] += 1

        if event == "recognize":
            by_day[day]["recognize"] += 1
            if rec.get("outcome") == "success":
                success += 1
                by_day[day]["success"] += 1
            else:
                fail = fail + 1
                by_day[day]["fail"] += 1
                kind = str(rec.get("kind", "generic"))
                fail_by_kind[kind] += 1
        elif event == "fallback":
            fallback_total += 1
            by_day[day]["fallback"] += 1

    total = success + fail
    return {
        "total": sum(by_event.values()),
        "by_event": dict(by_event),
        "success": success,
        "fail": fail,
        "fail_by_kind": dict(fail_by_kind),
        "fallback_total": fallback_total,
        "success_rate": (success / total) if total else None,
        "elapsed_count": elapsed_n,
        "elapsed_avg": (round(elapsed_sum / elapsed_n, 1) if elapsed_n else None),
        "elapsed_buckets": dict(buckets),
        "by_day": {k: dict(v) for k, v in sorted(by_day.items())},
    }


def render_report(agg: Dict[str, Any]) -> str:
    """把聚合结果渲染成人类可读文本（无依赖表格）."""
    lines: List[str] = []
    lines.append("=== 识别事件报告 ===")
    lines.append(f"事件总数: {agg['total']}")
    lines.append(f"识别成功: {agg['success']}  失败: {agg['fail']}")
    if agg["success_rate"] is not None:
        lines.append(f"成功率: {agg['success_rate'] * 100:.1f}%")
    else:
        lines.append("成功率: 暂无样本")
    if agg["fail_by_kind"]:
        lines.append(
            "失败分类: "
            + ", ".join(f"{k}={v}" for k, v in sorted(agg["fail_by_kind"].items()))
        )
    lines.append(f"主→备切换(fallback): {agg['fallback_total']}")
    if agg["elapsed_avg"] is not None:
        lines.append(f"平均耗时: {agg['elapsed_avg']}s (样本 {agg['elapsed_count']})")
    lines.append(
        "耗时分布: "
        + ", ".join(f"{k}={v}" for k, v in agg.get("elapsed_buckets", {}).items())
        or "耗时分布: 无"
    )

    lines.append("\n按日明细 (日期 / 识别 / 成功 / 失败 / fallback):")
    if agg["by_day"]:
        for day, d in agg["by_day"].items():
            lines.append(
                f"{day}  {d.get('recognize', 0):>3}  {d.get('success', 0):>4}  "
                f"{d.get('fail', 0):>4}  {d.get('fallback', 0):>4}"
            )
    else:
        lines.append("  (无)")
    return "\n".join(lines)


def filter_by_days(records: List[Dict[str, Any]], days: int) -> List[Dict[str, Any]]:
    """只保留最近 days 天的事件（按 ts 前 10 位日期比较）."""
    if not days:
        return records
    import datetime

    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    return [r for r in records if str(r.get("ts", ""))[:10] >= cutoff]


def main() -> int:
    parser = argparse.ArgumentParser(description="events.log 聚合报告")
    parser.add_argument("--days", type=int, default=0, help="只统计最近 N 天（0=全部）")
    parser.add_argument("--file", type=str, default=None, help="指定 events.log 路径")
    args = parser.parse_args()

    path = Path(args.file) if args.file else _EVENTS_PATH
    records = load_records(path)
    records = filter_by_days(records, args.days)
    if not records:
        print(
            f"无事件记录（path={path}）。埋点需 EVENTS_ENABLED=1 或 X-Demo-Event: on 开启。"
        )
        return 0
    agg = aggregate_records(records)
    print(render_report(agg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
