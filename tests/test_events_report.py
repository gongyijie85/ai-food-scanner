"""事件报告聚合纯函数测试."""

import datetime

from scripts.report_events import aggregate_records, filter_by_days, load_records


def _rec(event, ts="2026-09-05T10:00:00+0800", **extra):
    return {"ts": ts, "event": event, **extra}


def test_aggregate_success_and_fail():
    records = [
        _rec("recognize", outcome="success", elapsed=3.2, score=80),
        _rec("recognize", outcome="fail", kind="network", elapsed=30.1),
        _rec("fallback"),
        _rec("recognize", outcome="success", elapsed=1.1),
    ]
    agg = aggregate_records(records)
    assert agg["success"] == 2
    assert agg["fail"] == 1
    assert agg["fallback_total"] == 1
    assert agg["success_rate"] == 2 / 3
    assert agg["fail_by_kind"] == {"network": 1}
    assert agg["elapsed_avg"] == round((3.2 + 30.1 + 1.1) / 3, 1)
    assert agg["elapsed_buckets"]["2-5s"] == 1
    assert agg["elapsed_buckets"]["30-60s"] == 1
    assert agg["elapsed_buckets"]["lt2s"] == 1


def test_aggregate_empty():
    agg = aggregate_records([])
    assert agg["total"] == 0
    assert agg["success_rate"] is None


def test_filter_by_days_and_by_day():
    today = datetime.date.today().isoformat()
    records = [
        _rec("recognize", ts=today + "T10:00:00", outcome="success"),
        _rec("recognize", ts="2020-01-01T10:00:00", outcome="fail", kind="auth"),
    ]
    filtered = filter_by_days(records, 1)
    assert len(filtered) == 1
    agg = aggregate_records(records)
    assert today in agg["by_day"]
    assert agg["by_day"][today]["success"] == 1


def test_load_records_skips_corrupt(tmp_path):
    p = tmp_path / "events.log"
    p.write_text(
        '{"ts":"a","event":"recognize"}\nnot-json\n{"bad": 1}\n', encoding="utf-8"
    )
    recs = load_records(p)
    assert len(recs) == 1
    assert recs[0]["event"] == "recognize"
