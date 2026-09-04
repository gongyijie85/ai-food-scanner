"""历史记录本地 JSON 持久化工具.

按浏览器会话隔离：每个会话拥有独立的 history_<session_id>.json /
history_full_<session_id>.json 文件，避免 Streamlit Cloud 等多用户共享部署下
不同用户看到彼此的识别历史。

内部实现收敛为 HistoryStore 类（封装路径拼接、@st.cache_data 缓存与最近 N 条
截断，summary/full 双通道共用一套读写逻辑）；对外公开函数签名保持不变，
委托给模块级 HistoryStore 实例，调用方无需改动。
"""

import json
import os
from datetime import datetime

import streamlit as st
from filelock import FileLock, Timeout

from utils.data import _DATA_DIR

# 最多保留最近 50 条（超出自动删除最旧的）
_HISTORY_MAX = 50
_HISTORY_FULL_MAX = 50

# 双通道标识：summary = 摘要记录，full = 完整快照
_CHANNELS = ("summary", "full")


def _get_session_id() -> str:
    """获取当前浏览器会话的稳定标识，用于隔离每个会话的历史记录文件."""
    from utils.app_state import get_history_session_id

    return get_history_session_id()


def _channel_path(name: str, session_id: str) -> str:
    """返回指定会话指定通道的 JSON 文件路径（沿用既有命名，历史数据不丢失）."""
    prefix = "history" if name == "summary" else "history_full"
    return os.path.join(_DATA_DIR, f"{prefix}_{session_id}.json")


@st.cache_data(ttl=300)
def _load_list(name: str, session_id: str):
    """读取指定会话指定通道的 JSON 列表，缺失/损坏返回空列表."""
    try:
        with open(_channel_path(name, session_id), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []


class HistoryBase:
    """双通道历史存储基类：共享 add / recent 逻辑，子类实现读写（JSON/SQLite）."""

    def recent(self, n: int = 3):
        """返回最近 n 条摘要记录."""
        return self.load_summary()[:n]

    def add(self, result, default_engine="未知"):
        """识别成功后保存一条摘要记录 + 完整快照（隐私保护，不存图片）."""
        from utils.result_presentation import build_result_presentation

        pres = build_result_presentation(result if isinstance(result, dict) else {})
        needs = pres.tone in ("caution", "danger") or pres.recognition_state in (
            "partial",
            "unconfirmed",
        )
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "product_name": result.get("product_name", "未知"),
            "score": result.get("score", 0),
            "type": str(result.get("type", "food")),
            "additives_count": len(result.get("additives", [])),
            "engine": result.get("engine", default_engine),
            "needs_attention": needs,
            "attention_tone": pres.tone,
            "recognition_state": pres.recognition_state,
        }
        self.save_summary(record)
        self.save_full(result)

    def clear(self):
        """清除双通道全部缓存（JSON 实现清 st.cache；SQLite 实现无 op）."""
        _load_list.clear()


class HistoryStore(HistoryBase):
    """按会话隔离的双通道历史存储（summary 摘要 + full 完整快照）.JSON 后端.

    session_id 固定传入时读写固定会话；为 None 时代表「当前浏览器会话」，
    每次操作实时解析，便于测试中切换会话。
    """

    def __init__(self, session_id: str | None = None):
        self._fixed_session_id = session_id

    def _sid(self) -> str:
        return (
            self._fixed_session_id
            if self._fixed_session_id is not None
            else _get_session_id()
        )

    def load_summary(self):
        """读取本会话的摘要历史记录，返回 list[dict]."""
        return _load_list("summary", self._sid())

    def load_full(self):
        """读取本会话的完整历史快照."""
        return _load_list("full", self._sid())

    def save_summary(self, record):
        """追加一条摘要记录，保留最近 _HISTORY_MAX 条（写入失败静默忽略）."""
        self._save_channel("summary", record, _HISTORY_MAX)

    def save_full(self, result):
        """保存一条完整快照，保留最近 _HISTORY_FULL_MAX 条（写入失败静默忽略）."""
        self._save_channel("full", result, _HISTORY_FULL_MAX)

    def _save_channel(self, name: str, item, max_items: int):
        """追加 item 到指定通道并截断到最近 max_items 条，随后清除本会话缓存."""
        path = _channel_path(name, self._sid())
        lock = FileLock(f"{path}.lock", timeout=5)
        try:
            with lock:
                items = _load_list(name, self._sid())
                items = [item] + list(items)
                items = items[:max_items]
                os.makedirs(_DATA_DIR, exist_ok=True)  # 兜底确保 data 目录存在
                # 原子写入：先写临时文件再替换
                tmp = f"{path}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(items, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            # 写入后清除本会话缓存，确保展示侧立即刷新
            _load_list.clear(name, self._sid())
        except (OSError, Timeout):
            # 写入失败不阻断主流程；超时视为并发竞争，静默忽略
            pass

    def delete_at(self, index: int) -> bool:
        """删除指定索引的记录（summary + full 联动），返回是否成功."""
        for name in ("summary", "full"):
            path = _channel_path(name, self._sid())
            lock = FileLock(f"{path}.lock", timeout=5)
            try:
                with lock:
                    items = _load_list(name, self._sid())
                    if 0 <= index < len(items):
                        items.pop(index)
                        os.makedirs(_DATA_DIR, exist_ok=True)
                        tmp = f"{path}.tmp"
                        with open(tmp, "w", encoding="utf-8") as f:
                            json.dump(items, f, ensure_ascii=False, indent=2)
                        os.replace(tmp, path)
                _load_list.clear(name, self._sid())
            except (OSError, Timeout):
                return False
        return True

    def clear_all(self) -> None:
        """清空本会话全部历史（双通道文件+缓存）."""
        for name in ("summary", "full"):
            path = _channel_path(name, self._sid())
            lock = FileLock(f"{path}.lock", timeout=5)
            try:
                with lock:
                    if os.path.exists(path):
                        os.remove(path)
                _load_list.clear(name, self._sid())
            except (OSError, Timeout):
                pass
        _load_list.clear()

    def clear(self):
        """清除双通道全部缓存（供 app.py 演示模式重置；行为等同旧版 .clear()）."""
        _load_list.clear()


class SqliteHistoryStore(HistoryBase):
    """按会话隔离的双通道历史存储（summary 摘要 + full 完整快照）.SQLite 后端.

    与 JSON 后端接口一致（load_*/save_*/delete_at/clear_all/recent/add），
    使用 data/history.db（受 .gitignore data/*.db 保护）；事务保证原子性，
    无全量 JSON 重写，适合多线程/多进程并发写入场景。
    """

    _CHANNEL_TABLES = {"summary": "history_summary", "full": "history_full"}

    def __init__(self, session_id: str | None = None, db_path: str | None = None):
        self._fixed_session_id = session_id
        self._db_path = db_path or os.path.join(_DATA_DIR, "history.db")

    def _sid(self) -> str:
        return (
            self._fixed_session_id
            if self._fixed_session_id is not None
            else _get_session_id()
        )

    def _connect(self):
        import sqlite3

        os.makedirs(_DATA_DIR, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=5)
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _ensure_tables(self, conn) -> None:
        for table in self._CHANNEL_TABLES.values():
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "session TEXT NOT NULL,"
                "payload TEXT NOT NULL,"
                "ts TEXT NOT NULL)"
            )
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_session ON {table}(session, id)"
            )

    def load_summary(self):
        """读取本会话的摘要历史记录，返回 list[dict]."""
        return self._load_channel("summary")

    def load_full(self):
        """读取本会话的完整历史快照."""
        return self._load_channel("full")

    def _load_channel(self, name: str) -> list:
        table = self._CHANNEL_TABLES[name]
        conn = self._connect()
        try:
            self._ensure_tables(conn)
            rows = conn.execute(
                f"SELECT payload FROM {table} WHERE session=? ORDER BY id DESC LIMIT ?",
                (self._sid(), 50),
            ).fetchall()
            out = []
            for (payload,) in rows:
                try:
                    item = json.loads(payload)
                    if isinstance(item, dict):
                        out.append(item)
                except json.JSONDecodeError:
                    continue
            return out
        except Exception:
            return []
        finally:
            conn.close()

    def save_summary(self, record):
        self._save_channel("summary", record, _HISTORY_MAX)

    def save_full(self, result):
        self._save_channel("full", result, _HISTORY_FULL_MAX)

    def _save_channel(self, name: str, item, max_items: int):
        table = self._CHANNEL_TABLES[name]
        conn = self._connect()
        try:
            self._ensure_tables(conn)
            ts = datetime.now().isoformat(timespec="seconds")
            payload = json.dumps(item, ensure_ascii=False)
            conn.execute(
                f"INSERT INTO {table} (session, payload, ts) VALUES (?, ?, ?)",
                (self._sid(), payload, ts),
            )
            # 截断：仅保留最近 max_items 条（按 id 逆序）
            conn.execute(
                f"DELETE FROM {table} WHERE session=? AND id NOT IN ("
                f"SELECT id FROM {table} WHERE session=? ORDER BY id DESC LIMIT ?)",
                (self._sid(), self._sid(), max_items),
            )
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()

    def delete_at(self, index: int) -> bool:
        """删除指定索引的记录（summary + full 联动），返回是否成功."""
        ok = True
        for name in ("summary", "full"):
            table = self._CHANNEL_TABLES[name]
            conn = self._connect()
            try:
                self._ensure_tables(conn)
                rows = conn.execute(
                    f"SELECT id FROM {table} WHERE session=? ORDER BY id DESC LIMIT 1 OFFSET ?",
                    (self._sid(), index),
                ).fetchone()
                if rows:
                    conn.execute(
                        f"DELETE FROM {table} WHERE session=? AND id=?",
                        (self._sid(), rows[0]),
                    )
                    conn.commit()
                else:
                    ok = False
            except Exception:
                ok = False
            finally:
                conn.close()
        return ok

    def clear_all(self) -> None:
        """清空本会话全部历史（双通道表行）."""
        conn = self._connect()
        try:
            self._ensure_tables(conn)
            for table in self._CHANNEL_TABLES.values():
                conn.execute(f"DELETE FROM {table} WHERE session=?", (self._sid(),))
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()

    def clear(self):
        """SQLite 无需显式清缓存."""
        pass


# ---------- 存储后端工厂（HISTORY_BACKEND=json|sqlite，默认 json 行为不变） ----------


def _make_store():
    if os.getenv("HISTORY_BACKEND", "json").strip().lower() == "sqlite":
        return SqliteHistoryStore()
    return HistoryStore()


# 模块级共享存储实例（当前会话），以下函数为历史稳定接口，委托给当前后端
_store = _make_store()


def load_history():
    """读取当前会话的历史记录，返回 list[dict].

    文件不存在或损坏时返回空列表，不抛异常（初赛版本：刷新不丢失）。
    每条记录字段：timestamp, product_name, score, type(food/supplement), additives_count。
    """
    return _store.load_summary()


# 公开包装函数需要暴露 .clear()，供 app.py 演示模式(?demo=1)重置缓存使用
load_history.clear = _store.clear


def save_history(record):
    """追加一条历史记录到当前会话的本地 JSON 文件，并保留最近 50 条.

    record: dict，至少包含 timestamp/product_name/score/type/additives_count。
    异常时静默忽略（写入失败不阻断识别主流程）。
    """
    _store.save_summary(record)


def load_history_full():
    """读取当前会话的完整历史快照."""
    return _store.load_full()


# 同上：暴露 .clear() 供 app.py 演示模式重置缓存使用
load_history_full.clear = _store.clear


def save_history_full(result):
    """保存完整识别结果快照到当前会话，最多 _HISTORY_FULL_MAX 条."""
    _store.save_full(result)


def delete_history_at(index: int) -> bool:
    """删除本会话指定索引的历史记录."""
    return _store.delete_at(index)


def clear_all_history() -> None:
    """清空本会话全部历史记录."""
    _store.clear_all()


def add_history(result, default_engine="未知"):
    """识别成功后保存一条历史记录（Phase 4 起改为本地 JSON 持久化，刷新不丢失）.

    不保存图片数据（隐私保护，已在 Phase 0 确认）。
    摘要带 needs_attention / attention_tone，列表不再依赖分数叙事。
    """
    _store.add(result, default_engine)


def show_history(switch_page_func, safe_func, max_items: int = 3):
    """在侧边栏展示最近 N 条历史记录（调用时需已在 sidebar 上下文内）.

    每条记录整行可点击，跳转详情页；完整历史记录请前往独立历史页面查看。
    """
    st.header("历史记录")
    history = load_history()
    if not history:
        st.caption("暂无记录")
        return
    from utils.display import build_history_row_label, history_band_for_item

    for idx, item in enumerate(history[:max_items]):
        status, status_text, _ = history_band_for_item(item)
        # 简短时间显示（YYYY-MM-DD HH:MM），适老化不显示秒
        ts = item.get("timestamp", "")
        time_str = ts[:16].replace("T", " ") if ts else ""
        # 类型标签：保健食品 / 食品；行标签委托共享构建器（无 emoji，
        # 侧边栏用 marker 上色；数量后缀与页面版一致为「种」）
        type_tag = "保健食品" if item.get("type") == "supplement" else "食品"
        name = item.get("product_name", "未知")
        label = build_history_row_label(
            name,
            status_text,
            item.get("additives_count", 0),
            time_str,
            tone=status,
            type_tag=type_tag,
            include_emoji=False,
            count_suffix="种",
            safe_func=safe_func,
        )
        # 用 marker 给样式提供状态色，整行按钮点击查看详情
        st.markdown(
            f"<div class='sidebar-history-row-marker {status}'></div>",
            unsafe_allow_html=True,
        )
        if st.button(label, key=f"sb_history_{idx}", help="查看详情"):
            from utils.app_state import (
                set_detail_fallback_record,
                set_selected_history_index,
            )

            set_selected_history_index(idx)
            set_detail_fallback_record(item)
            switch_page_func("detail")
    if len(history) > max_items:
        if st.button(
            "查看全部历史记录", use_container_width=True, key="sb_view_all_history"
        ):
            switch_page_func("history")
