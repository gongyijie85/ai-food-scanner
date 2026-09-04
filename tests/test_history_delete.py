import tempfile


def test_history_store_atomic_and_delete():
    from utils.history import HistoryStore, _load_list
    import utils.history as hist_mod

    with tempfile.TemporaryDirectory() as tmp:
        orig = hist_mod._DATA_DIR
        hist_mod._DATA_DIR = tmp
        _load_list.clear()

        store = HistoryStore(session_id="test123")
        assert store.load_summary() == []
        store.save_summary({"product_name": "A", "score": 80})
        store.save_summary({"product_name": "B", "score": 90})
        assert len(store.load_summary()) == 2
        ok = store.delete_at(0)
        assert ok
        remaining = store.load_summary()
        assert len(remaining) == 1
        assert remaining[0]["product_name"] == "A"

        store.clear_all()
        assert store.load_summary() == []

        hist_mod._DATA_DIR = orig
        _load_list.clear()
