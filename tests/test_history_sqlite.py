"""SQLite 历史后端测试：与 JSON 后端接口对齐（存储后端可插拔）."""

import tempfile

from utils.history import SqliteHistoryStore


def _make(sqlite_path):
    return SqliteHistoryStore(session_id="sess-1", db_path=sqlite_path)


def test_sqlite_save_load_and_order():
    with tempfile.TemporaryDirectory() as tmp:
        store = _make(tmp + "/h.db")
        assert store.load_summary() == []
        store.save_summary({"product_name": "A", "score": 80})
        store.save_summary({"product_name": "B", "score": 90})
        items = store.load_summary()
        assert [i["product_name"] for i in items] == ["B", "A"]


def test_sqlite_truncate_to_50():
    with tempfile.TemporaryDirectory() as tmp:
        store = _make(tmp + "/h.db")
        for i in range(60):
            store.save_summary({"product_name": f"P{i}", "score": i})
        items = store.load_summary()
        assert len(items) == 50
        assert items[0]["product_name"] == "P59"


def test_sqlite_delete_at_and_clear_all():
    with tempfile.TemporaryDirectory() as tmp:
        store = _make(tmp + "/h.db")
        for i, n in enumerate(["A", "B", "C"]):
            store.save_summary({"product_name": n})
            store.save_full({"product_name": n})
        assert len(store.load_summary()) == 3
        # 删最新的一条（index 0 = C）
        assert store.delete_at(0)
        assert [i["product_name"] for i in store.load_summary()] == ["B", "A"]
        assert [i["product_name"] for i in store.load_full()] == ["B", "A"]
        # 删除越界返回 False
        assert not store.delete_at(99)
        # 清空
        store.clear_all()
        assert store.load_summary() == []
        assert store.load_full() == []


def test_sqlite_add_history_both_channels():
    with tempfile.TemporaryDirectory() as tmp:
        store = _make(tmp + "/h.db")
        result = {
            "type": "food",
            "product_name": "示例",
            "score": 85,
            "additives": [{"name": "碳酸氢钠", "level": "A"}],
        }
        store.add(result, default_engine="MiMo")
        summary = store.load_summary()
        full = store.load_full()
        assert len(summary) == 1 and len(full) == 1
        assert summary[0]["product_name"] == "示例"
        assert summary[0]["engine"] == "MiMo"


def test_sqlite_isolated_by_session():
    with tempfile.TemporaryDirectory() as tmp:
        db = tmp + "/h.db"
        s1 = SqliteHistoryStore(session_id="u1", db_path=db)
        s2 = SqliteHistoryStore(session_id="u2", db_path=db)
        s1.save_summary({"product_name": "U1产物"})
        s2.save_summary({"product_name": "U2产物"})
        assert [i["product_name"] for i in s1.load_summary()] == ["U1产物"]
        assert [i["product_name"] for i in s2.load_summary()] == ["U2产物"]
