"""High-performance SQLite persistence for WeChat + QQ + WeCom Inbox items, Tasks & Delivery history."""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import weakref
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

from .config import INBOX_DB_PATH, ensure_data_dirs
from .parser import AttachmentInfo, ChatMessage, ParsedBundle


@dataclass
class TaskItem:
    id: int
    title: str
    detail: str
    owner: str
    deadline: str
    priority: str  # high | normal | low
    status: str  # todo | done
    source_bundle_id: str
    source_title: str
    fingerprint: str
    created_at: str
    completed_at: str
    source_platform: str = "wechat"  # wechat | qq | wecom | manual

    @property
    def source_app(self) -> str:
        return self.source_platform

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "detail": self.detail,
            "owner": self.owner,
            "deadline": self.deadline,
            "priority": self.priority,
            "status": self.status,
            "source_bundle_id": self.source_bundle_id,
            "source_title": self.source_title,
            "fingerprint": self.fingerprint,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "source_platform": self.source_platform,
        }


_MANUAL_SOURCE_TITLES = frozenset(
    {"", "手动新建", "手动添加", "桌面软件添加", "桌面小浮窗", "桌面工作台", "手机端添加"}
)

_PLATFORM_ALIAS_MAP: dict[str, str] = {
    "qq": "qq",
    "qq_local_db": "qq",
    "qq_onebot": "qq",
    "qq_group": "qq",
    "wecom": "wecom",
    "wxwork": "wecom",
    "wecom_callback": "wecom",
    "wecom_webhook": "wecom",
    "wecom_local_db": "wecom",
    "wecom_uia": "wecom",
    "wecom_drop": "wecom",
    "wecom_clipboard": "wecom",
    "enterprise_wechat": "wecom",
    "qiwei": "wecom",
    "manual": "manual",
    "local": "manual",
    "user": "manual",
    "wechat": "wechat",
    "wx": "wechat",
    "weixin": "wechat",
}

_TASK_SELECT_COLS = (
    "id, title, detail, owner, deadline, priority, status, "
    "source_bundle_id, source_title, source_platform, fingerprint, created_at, completed_at"
)

_TASK_ORDER_SQL = """
    ORDER BY
        CASE status WHEN 'todo' THEN 0 WHEN 'done' THEN 1 ELSE 2 END ASC,
        CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END ASC,
        id DESC
"""


def normalize_source_platform(
    source_platform: str | None = None,
    *,
    source_bundle_id: str = "",
    source_title: str = "",
) -> str:
    """Normalize or infer a task's source platform (`wechat` | `qq` | `wecom` | `manual`)."""
    if source_platform:
        raw = str(source_platform).strip().lower()
        if raw:
            mapped = _PLATFORM_ALIAS_MAP.get(raw)
            return mapped if mapped is not None else raw

    bid = str(source_bundle_id or "").strip().lower()
    stitle = str(source_title or "").strip()
    stitle_low = stitle.lower()
    if bid.startswith("qq:") or stitle_low.startswith("qq"):
        return "qq"
    if (
        bid.startswith("wecom:")
        or bid.startswith("wxwork:")
        or stitle_low.startswith(("wecom", "wxwork", "企微", "企业微信"))
    ):
        return "wecom"
    if bid == "manual" or stitle in _MANUAL_SOURCE_TITLES:
        return "manual"
    return "wechat"


@dataclass
class SyncLogRecord:
    id: int
    synced_at: str
    trigger_type: str  # hourly | manual | bundle_extract
    agent_name: str
    bundles_scanned: int
    new_tasks_count: int
    summary: str
    status: str  # success | noop | error

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "synced_at": self.synced_at,
            "trigger_type": self.trigger_type,
            "agent_name": self.agent_name,
            "bundles_scanned": self.bundles_scanned,
            "new_tasks_count": self.new_tasks_count,
            "summary": self.summary,
            "status": self.status,
        }


def task_fingerprint(title: str) -> str:
    norm = "".join(ch.lower() for ch in title.strip() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
    return hashlib.sha1(norm.encode("utf-8", errors="ignore")).hexdigest()[:16]


@dataclass
class DeliveryRecord:
    id: int
    bundle_id: str
    target_id: str
    target_name: str
    template_name: str
    status: str  # running | success | error
    mode: str
    summary: str
    output_text: str
    output_path: str
    created_at: str


# Process-wide revision counter keyed by resolved DB path so multiple InboxStore
# instances pointing to the same SQLite file invalidate each other instantly.
_GLOBAL_REV_LOCK = threading.Lock()
_GLOBAL_DB_REVS: dict[str, int] = {}


def _get_global_rev(db_key: str) -> int:
    with _GLOBAL_REV_LOCK:
        return _GLOBAL_DB_REVS.get(db_key, 0)


def _bump_global_rev(db_key: str) -> int:
    with _GLOBAL_REV_LOCK:
        nxt = _GLOBAL_DB_REVS.get(db_key, 0) + 1
        _GLOBAL_DB_REVS[db_key] = nxt
        return nxt


def _is_windows_temp_db(db_path: Path) -> bool:
    if sys.platform != "win32":
        return False
    try:
        resolved = db_path.resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        return resolved.is_relative_to(temp_root)
    except Exception:
        return False


def _close_conns(conns: list[sqlite3.Connection], lock: threading.RLock | None = None) -> None:
    if lock is not None:
        with lock:
            items = list(conns)
            conns.clear()
    else:
        items = list(conns)
        conns.clear()
    for conn in items:
        try:
            conn.close()
        except Exception:
            pass


_LIVE_STORES: "weakref.WeakSet[InboxStore]" = weakref.WeakSet()


@atexit.register
def _close_all_live_stores() -> None:
    for st in list(_LIVE_STORES):
        try:
            st.close()
        except Exception:
            pass


class InboxStore:
    """Thread-safe high-throughput SQLite (WAL) repository with versioned read cache and batch API."""

    def __init__(self, db_path: Path | None = None, *, persistent_connection: bool | None = None) -> None:
        ensure_data_dirs()
        self.db_path = Path(db_path) if db_path is not None else INBOX_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_key = str(self.db_path.resolve()).lower()
        self._wal_path = Path(str(self.db_path) + "-wal")
        self._lock = threading.RLock()
        self._batch_local = threading.local()
        self._persistent = (not _is_windows_temp_db(self.db_path)) if persistent_connection is None else bool(persistent_connection)
        self._pool_max = 4
        self._idle_conns: list[sqlite3.Connection] = []
        self._checked_out_conns: set[sqlite3.Connection] = set()
        self._closed = False

        # Cross-process & multi-instance validated read caches (separate versions per dataset)
        self._tasks_cache_ver: tuple[int, tuple[int, int, int, int]] | None = None
        self._all_tasks_cache: list[TaskItem] | None = None
        self._filtered_cache: dict[tuple[Any, ...], list[TaskItem]] = {}
        self._filtered_cache_ver: tuple[int, tuple[int, int, int, int]] | None = None
        self._logs_cache_ver: tuple[int, tuple[int, int, int, int]] | None = None
        self._sync_logs_cache: list[SyncLogRecord] | None = None
        self._sync_logs_limit: int = 0
        self._change_listeners: list[Any] = []

        self._init_schema()
        if self._persistent:
            _LIVE_STORES.add(self)
            weakref.finalize(self, _close_conns, self._idle_conns, None)

    def close(self) -> None:
        """Close all idle/checked-out SQLite handles owned by this store."""
        with self._lock:
            self._closed = True
            _close_conns(self._idle_conns, self._lock)
            active = list(self._checked_out_conns)
            self._checked_out_conns.clear()
        for conn in active:
            try:
                conn.close()
            except Exception:
                pass

    def __enter__(self) -> InboxStore:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def add_change_listener(self, callback: Any) -> None:
        with self._lock:
            if callback not in self._change_listeners:
                self._change_listeners.append(callback)

    def remove_change_listener(self, callback: Any) -> None:
        with self._lock:
            if callback in self._change_listeners:
                self._change_listeners.remove(callback)

    def _notify_listeners(self) -> None:
        listeners = list(self._change_listeners)
        for cb in listeners:
            try:
                cb()
            except Exception:
                pass

    def _db_stat_sig(self) -> tuple[int, int, int, int]:
        try:
            st_db = os.stat(self.db_path)
            db_m, db_s = st_db.st_mtime_ns, st_db.st_size
        except OSError:
            db_m, db_s = 0, 0
        try:
            st_wal = os.stat(self._wal_path)
            wal_m, wal_s = st_wal.st_mtime_ns, st_wal.st_size
        except OSError:
            wal_m, wal_s = 0, 0
        return (db_m, db_s, wal_m, wal_s)

    @property
    def revision(self) -> str:
        """Monotonic revision token combining in-process counter and DB/WAL file stat."""
        g_rev = _get_global_rev(self._db_key)
        st = self._db_stat_sig()
        return f"{g_rev}:{st[0]}:{st[1]}:{st[2]}:{st[3]}"

    def _current_version(self) -> tuple[int, tuple[int, int, int, int]]:
        return (_get_global_rev(self._db_key), self._db_stat_sig())

    def _invalidate_cache(self, *, notify: bool = True) -> None:
        _bump_global_rev(self._db_key)
        with self._lock:
            self._tasks_cache_ver = None
            self._all_tasks_cache = None
            self._filtered_cache.clear()
            self._filtered_cache_ver = None
            self._logs_cache_ver = None
            self._sync_logs_cache = None
            self._sync_logs_limit = 0
        if notify:
            self._notify_listeners()

    def _open_raw_connection(
        self,
        *,
        row_factory: Any = sqlite3.Row,
        check_same_thread: bool = True,
        isolation_level: str | None = None,
    ) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=15,
            check_same_thread=check_same_thread,
            isolation_level=isolation_level,
        )
        if row_factory is not None:
            conn.row_factory = row_factory
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-16000")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    def _checkout_conn(self, *, row_factory: Any = sqlite3.Row) -> tuple[sqlite3.Connection, bool]:
        """Borrow a connection from the bounded pool (when persistent) or open a scoped one."""
        if not self._persistent:
            return self._open_raw_connection(row_factory=row_factory, check_same_thread=True, isolation_level=None), True
        conn: sqlite3.Connection | None = None
        with self._lock:
            self._closed = False
            while self._idle_conns:
                cand = self._idle_conns.pop()
                try:
                    cand.row_factory = row_factory
                    conn = cand
                    break
                except sqlite3.Error:
                    try:
                        cand.close()
                    except Exception:
                        pass
        if conn is None:
            conn = self._open_raw_connection(row_factory=row_factory, check_same_thread=False, isolation_level=None)
        with self._lock:
            self._checked_out_conns.add(conn)
        return conn, False

    def _return_conn(self, conn: sqlite3.Connection, *, close_direct: bool) -> None:
        if close_direct:
            try:
                conn.close()
            except Exception:
                pass
            return
        should_close = False
        with self._lock:
            self._checked_out_conns.discard(conn)
            if self._closed or len(self._idle_conns) >= self._pool_max:
                should_close = True
            else:
                self._idle_conns.append(conn)
        if should_close:
            try:
                conn.close()
            except Exception:
                pass

    @contextmanager
    def batch(self) -> Iterator[sqlite3.Connection]:
        """Group multiple writes into ONE atomic BEGIN IMMEDIATE transaction (100x-600x faster)."""
        depth = int(getattr(self._batch_local, "depth", 0))
        if depth > 0 and getattr(self._batch_local, "conn", None) is not None:
            self._batch_local.depth = depth + 1
            try:
                yield self._batch_local.conn
            finally:
                self._batch_local.depth = depth
            return

        conn, close_direct = self._checkout_conn(row_factory=sqlite3.Row)
        self._batch_local.conn = conn
        self._batch_local.depth = 1
        self._batch_local.dirty = False
        committed = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
                committed = True
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            dirty = bool(getattr(self._batch_local, "dirty", False))
            self._batch_local.conn = None
            self._batch_local.depth = 0
            self._batch_local.dirty = False
            self._return_conn(conn, close_direct=close_direct)
            if dirty and committed:
                self._invalidate_cache(notify=True)

    @contextmanager
    def _connect(self, *, write: bool = True, row_factory: Any = sqlite3.Row) -> Iterator[sqlite3.Connection]:
        batched = getattr(self._batch_local, "conn", None)
        if batched is not None:
            if write:
                self._batch_local.dirty = True
            prev_rf = batched.row_factory
            batched.row_factory = row_factory
            try:
                yield batched
            finally:
                batched.row_factory = prev_rf
            return

        conn, close_direct = self._checkout_conn(row_factory=row_factory)
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield conn
                    conn.execute("COMMIT")
                except BaseException:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
            else:
                yield conn
        finally:
            self._return_conn(conn, close_direct=close_direct)

    def _init_schema(self) -> None:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            if self._persistent:
                try:
                    conn.execute("PRAGMA journal_mode=WAL")
                except sqlite3.Error:
                    pass
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA busy_timeout=15000")
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS bundles (
                        bundle_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        source TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        bundle_dir TEXT NOT NULL,
                        markdown_path TEXT NOT NULL,
                        plain_text TEXT NOT NULL,
                        markdown_text TEXT NOT NULL,
                        messages_json TEXT NOT NULL,
                        participants_json TEXT NOT NULL,
                        attachments_json TEXT NOT NULL,
                        urls_json TEXT NOT NULL,
                        original_archives_json TEXT NOT NULL,
                        batch_count INTEGER NOT NULL DEFAULT 1,
                        queued_for_merge INTEGER NOT NULL DEFAULT 0
                    );

                    CREATE TABLE IF NOT EXISTS deliveries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        bundle_id TEXT NOT NULL,
                        target_id TEXT NOT NULL,
                        target_name TEXT NOT NULL,
                        template_name TEXT NOT NULL,
                        status TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        summary TEXT NOT NULL DEFAULT '',
                        output_text TEXT NOT NULL DEFAULT '',
                        output_path TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(bundle_id) REFERENCES bundles(bundle_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_bundles_created ON bundles(created_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_deliveries_bundle ON deliveries(bundle_id, id DESC);

                    CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        detail TEXT NOT NULL DEFAULT '',
                        owner TEXT NOT NULL DEFAULT '',
                        deadline TEXT NOT NULL DEFAULT '',
                        priority TEXT NOT NULL DEFAULT 'normal',
                        status TEXT NOT NULL DEFAULT 'todo',
                        source_bundle_id TEXT NOT NULL DEFAULT '',
                        source_title TEXT NOT NULL DEFAULT '',
                        source_platform TEXT NOT NULL DEFAULT 'wechat',
                        fingerprint TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        completed_at TEXT NOT NULL DEFAULT ''
                    );

                    CREATE TABLE IF NOT EXISTS sync_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        synced_at TEXT NOT NULL,
                        trigger_type TEXT NOT NULL,
                        agent_name TEXT NOT NULL,
                        bundles_scanned INTEGER NOT NULL DEFAULT 0,
                        new_tasks_count INTEGER NOT NULL DEFAULT 0,
                        summary TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, id DESC);
                    CREATE INDEX IF NOT EXISTS idx_tasks_fp ON tasks(fingerprint);
                    CREATE INDEX IF NOT EXISTS idx_sync_logs_time ON sync_logs(id DESC);
                    """
                )

                # Safe idempotent migration for legacy databases missing `source_platform`
                cols = {
                    str(r["name"]).lower()
                    for r in conn.execute("PRAGMA table_info(tasks)").fetchall()
                }
                if "source_platform" not in cols:
                    conn.execute(
                        "ALTER TABLE tasks ADD COLUMN source_platform TEXT NOT NULL DEFAULT 'wechat'"
                    )
                    conn.execute(
                        """
                        UPDATE tasks
                        SET source_platform = 'qq'
                        WHERE lower(source_bundle_id) LIKE 'qq:%'
                           OR lower(source_title) LIKE 'qq%'
                        """
                    )
                    conn.execute(
                        """
                        UPDATE tasks
                        SET source_platform = 'manual'
                        WHERE source_platform = 'wechat'
                          AND (
                              lower(source_bundle_id) = 'manual'
                              OR source_title IN ('', '手动新建', '手动添加', '桌面软件添加', '桌面小浮窗', '桌面工作台')
                          )
                        """
                    )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_tasks_platform ON tasks(source_platform, status, id DESC)"
                )
        finally:
            conn.close()

    def save_bundle(self, bundle: ParsedBundle, queued_for_merge: bool = False) -> None:
        with self._connect(write=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO bundles (
                    bundle_id, title, source, created_at, bundle_dir, markdown_path,
                    plain_text, markdown_text, messages_json, participants_json,
                    attachments_json, urls_json, original_archives_json, batch_count, queued_for_merge
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bundle.bundle_id,
                    bundle.title,
                    bundle.source,
                    bundle.created_at,
                    bundle.bundle_dir,
                    bundle.markdown_path,
                    bundle.plain_text,
                    bundle.markdown_text,
                    json.dumps([m.__dict__ for m in bundle.messages], ensure_ascii=False),
                    json.dumps(bundle.participants, ensure_ascii=False),
                    json.dumps([a.__dict__ for a in bundle.attachments], ensure_ascii=False),
                    json.dumps(bundle.urls, ensure_ascii=False),
                    json.dumps(bundle.original_archives, ensure_ascii=False),
                    bundle.batch_count,
                    1 if queued_for_merge else 0,
                ),
            )

    def _row_to_bundle(self, row: sqlite3.Row) -> ParsedBundle:
        msgs = [ChatMessage(**m) for m in json.loads(row["messages_json"] or "[]")]
        atts = [AttachmentInfo(**a) for a in json.loads(row["attachments_json"] or "[]")]
        return ParsedBundle(
            bundle_id=row["bundle_id"],
            title=row["title"],
            source=row["source"],
            created_at=row["created_at"],
            bundle_dir=row["bundle_dir"],
            markdown_path=row["markdown_path"],
            plain_text=row["plain_text"],
            markdown_text=row["markdown_text"],
            messages=msgs,
            participants=json.loads(row["participants_json"] or "[]"),
            attachments=atts,
            urls=json.loads(row["urls_json"] or "[]"),
            original_archives=json.loads(row["original_archives_json"] or "[]"),
            batch_count=int(row["batch_count"] or 1),
        )

    def list_bundles(self, search: str = "", limit: int = 100) -> list[dict[str, Any]]:
        with self._connect(write=False) as conn:
            if search.strip():
                like = f"%{search.strip()}%"
                rows = conn.execute(
                    """
                    SELECT b.*,
                           (SELECT COUNT(*) FROM deliveries d WHERE d.bundle_id = b.bundle_id AND d.status = 'success') AS success_count
                    FROM bundles b
                    WHERE b.title LIKE ? OR b.plain_text LIKE ? OR b.participants_json LIKE ?
                    ORDER BY b.created_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT b.*,
                           (SELECT COUNT(*) FROM deliveries d WHERE d.bundle_id = b.bundle_id AND d.status = 'success') AS success_count
                    FROM bundles b
                    ORDER BY b.created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            result = []
            for r in rows:
                result.append(
                    {
                        "bundle": self._row_to_bundle(r),
                        "queued_for_merge": bool(r["queued_for_merge"]),
                        "success_count": int(r["success_count"] or 0),
                    }
                )
            return result

    def get_bundle(self, bundle_id: str) -> ParsedBundle | None:
        with self._connect(write=False) as conn:
            row = conn.execute("SELECT * FROM bundles WHERE bundle_id = ?", (bundle_id,)).fetchone()
            return self._row_to_bundle(row) if row else None

    def set_queued_for_merge(self, bundle_id: str, queued: bool) -> None:
        with self._connect(write=True) as conn:
            conn.execute(
                "UPDATE bundles SET queued_for_merge = ? WHERE bundle_id = ?",
                (1 if queued else 0, bundle_id),
            )

    def get_queued_bundles(self) -> list[ParsedBundle]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT * FROM bundles WHERE queued_for_merge = 1 ORDER BY created_at ASC"
            ).fetchall()
            return [self._row_to_bundle(r) for r in rows]

    def clear_merge_queue(self) -> None:
        with self._connect(write=True) as conn:
            conn.execute("UPDATE bundles SET queued_for_merge = 0 WHERE queued_for_merge = 1")

    def delete_bundle(self, bundle_id: str) -> None:
        with self._connect(write=True) as conn:
            conn.execute("DELETE FROM deliveries WHERE bundle_id = ?", (bundle_id,))
            conn.execute("DELETE FROM bundles WHERE bundle_id = ?", (bundle_id,))

    def record_delivery(
        self,
        *,
        bundle_id: str,
        target_id: str,
        target_name: str,
        template_name: str,
        status: str,
        mode: str,
        summary: str = "",
        output_text: str = "",
        output_path: str = "",
    ) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect(write=True) as conn:
            cur = conn.execute(
                """
                INSERT INTO deliveries (
                    bundle_id, target_id, target_name, template_name, status,
                    mode, summary, output_text, output_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bundle_id,
                    target_id,
                    target_name,
                    template_name,
                    status,
                    mode,
                    summary,
                    output_text,
                    output_path,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_delivery(
        self,
        delivery_id: int,
        *,
        status: str,
        summary: str,
        output_text: str,
        output_path: str = "",
    ) -> None:
        with self._connect(write=True) as conn:
            conn.execute(
                """
                UPDATE deliveries
                SET status = ?, summary = ?, output_text = ?, output_path = ?
                WHERE id = ?
                """,
                (status, summary, output_text, output_path, delivery_id),
            )

    def list_deliveries(self, bundle_id: str) -> list[DeliveryRecord]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT * FROM deliveries WHERE bundle_id = ? ORDER BY id DESC",
                (bundle_id,),
            ).fetchall()
            return [
                DeliveryRecord(
                    id=int(r["id"]),
                    bundle_id=r["bundle_id"],
                    target_id=r["target_id"],
                    target_name=r["target_name"],
                    template_name=r["template_name"],
                    status=r["status"],
                    mode=r["mode"],
                    summary=r["summary"],
                    output_text=r["output_text"],
                    output_path=r["output_path"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    # ── Tasks & Hourly Sync Logs ────────────────────────────────────────────

    @staticmethod
    def _tuple_to_task(row: tuple[Any, ...]) -> TaskItem:
        (
            tid,
            title,
            detail,
            owner,
            deadline,
            priority,
            status,
            source_bundle_id,
            source_title,
            raw_platform,
            fingerprint,
            created_at,
            completed_at,
        ) = row
        platform = normalize_source_platform(
            raw_platform,
            source_bundle_id=source_bundle_id,
            source_title=source_title,
        )
        return TaskItem(
            id=int(tid),
            title=title,
            detail=detail,
            owner=owner,
            deadline=deadline,
            priority=priority,
            status=status,
            source_bundle_id=source_bundle_id,
            source_title=source_title,
            fingerprint=fingerprint,
            created_at=created_at,
            completed_at=completed_at,
            source_platform=platform,
        )

    def _row_to_task(self, r: sqlite3.Row | tuple[Any, ...]) -> TaskItem:
        if isinstance(r, tuple):
            return self._tuple_to_task(r)
        raw_platform = r["source_platform"] if "source_platform" in r.keys() else None
        platform = normalize_source_platform(
            raw_platform,
            source_bundle_id=r["source_bundle_id"],
            source_title=r["source_title"],
        )
        return TaskItem(
            id=int(r["id"]),
            title=r["title"],
            detail=r["detail"],
            owner=r["owner"],
            deadline=r["deadline"],
            priority=r["priority"],
            status=r["status"],
            source_bundle_id=r["source_bundle_id"],
            source_title=r["source_title"],
            fingerprint=r["fingerprint"],
            created_at=r["created_at"],
            completed_at=r["completed_at"],
            source_platform=platform,
        )

    def _load_all_tasks_with_version(self) -> tuple[list[TaskItem], tuple[int, tuple[int, int, int, int]] | None]:
        with self._lock:
            ver_before = self._current_version()
            if self._all_tasks_cache is not None and self._tasks_cache_ver == ver_before:
                return self._all_tasks_cache, ver_before

        # Read outside the Python lock so readers don't serialize each other; verify version before publishing
        for _attempt in range(2):
            ver_before = self._current_version()
            with self._connect(write=False, row_factory=None) as conn:
                rows = conn.execute(f"SELECT {_TASK_SELECT_COLS} FROM tasks {_TASK_ORDER_SQL}").fetchall()
            tasks = [self._tuple_to_task(r) for r in rows]
            ver_after = self._current_version()
            if ver_after == ver_before:
                with self._lock:
                    self._all_tasks_cache = tasks
                    self._tasks_cache_ver = ver_before
                    self._filtered_cache.clear()
                    self._filtered_cache_ver = ver_before
                return tasks, ver_before
        return tasks, None

    def _load_all_tasks_cached(self) -> list[TaskItem]:
        tasks, _ = self._load_all_tasks_with_version()
        return tasks

    def get_task(self, task_id: int) -> TaskItem | None:
        tid = int(task_id)
        for t in self._load_all_tasks_cached():
            if t.id == tid:
                return t
        return None

    def add_task(
        self,
        *,
        title: str,
        detail: str = "",
        owner: str = "",
        deadline: str = "",
        priority: str = "normal",
        source_bundle_id: str = "",
        source_title: str = "",
        source_platform: str | None = None,
        source_app: str | None = None,
        deduplicate: bool = True,
    ) -> tuple[TaskItem, bool]:
        clean_title = " ".join(title.strip().split())[:120]
        if not clean_title:
            raise ValueError("Task title cannot be empty")
        prio = priority if priority in ("high", "normal", "low") else "normal"
        effective_platform = source_platform if source_platform is not None else source_app
        platform = normalize_source_platform(
            effective_platform,
            source_bundle_id=source_bundle_id,
            source_title=source_title,
        )
        fp = task_fingerprint(clean_title)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean_detail = detail.strip()[:400]
        clean_owner = owner.strip()[:40]
        clean_deadline = deadline.strip()[:40]
        clean_src_title = source_title[:80]

        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            if deduplicate and fp:
                existing = conn.execute(
                    f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE fingerprint = ? AND status IN ('todo', 'done') ORDER BY id DESC LIMIT 1",
                    (fp,),
                ).fetchone()
                if existing is not None:
                    task_obj = self._tuple_to_task(existing)
                    # Never reopen or mutate a task the user has already ticked done
                    if task_obj.status == "done":
                        return task_obj, False
                    # Merge fresh detail if existing lacked it
                    if clean_detail and not task_obj.detail:
                        conn.execute("UPDATE tasks SET detail = ? WHERE id = ?", (clean_detail, task_obj.id))
                        task_obj.detail = clean_detail
                        if not in_batch:
                            self._invalidate_cache(notify=True)
                    return task_obj, False

            cur = conn.execute(
                """
                INSERT INTO tasks (
                    title, detail, owner, deadline, priority, status,
                    source_bundle_id, source_title, source_platform,
                    fingerprint, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, 'todo', ?, ?, ?, ?, ?, '')
                """,
                (
                    clean_title,
                    clean_detail,
                    clean_owner,
                    clean_deadline,
                    prio,
                    source_bundle_id,
                    clean_src_title,
                    platform,
                    fp,
                    now,
                ),
            )
            new_id = int(cur.lastrowid)

        created_task = TaskItem(
            id=new_id,
            title=clean_title,
            detail=clean_detail,
            owner=clean_owner,
            deadline=clean_deadline,
            priority=prio,
            status="todo",
            source_bundle_id=source_bundle_id,
            source_title=clean_src_title,
            fingerprint=fp,
            created_at=now,
            completed_at="",
            source_platform=platform,
        )
        if not in_batch:
            self._invalidate_cache(notify=True)
        return created_task, True

    def add_tasks_batch(
        self,
        items: Iterable[dict[str, Any]],
        *,
        deduplicate: bool = True,
    ) -> list[tuple[TaskItem, bool]]:
        """Insert a batch of tasks inside ONE atomic WAL transaction (100x-500x faster)."""
        results: list[tuple[TaskItem, bool]] = []
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.batch() as conn:
            conn.row_factory = None
            fp_map: dict[str, TaskItem] = {}
            if deduplicate:
                rows = conn.execute(
                    f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE status IN ('todo', 'done') ORDER BY id ASC"
                ).fetchall()
                for r in rows:
                    t = self._tuple_to_task(r)
                    if t.fingerprint:
                        fp_map[t.fingerprint] = t

            for raw in items:
                clean_title = " ".join(str(raw.get("title") or "").strip().split())[:120]
                if not clean_title:
                    continue
                raw_prio = str(raw.get("priority") or "normal").strip().lower()
                prio = raw_prio if raw_prio in ("high", "normal", "low") else "normal"
                src_bid = str(raw.get("source_bundle_id") or "")
                src_title = str(raw.get("source_title") or "")[:80]
                eff_plat = raw.get("source_platform") if raw.get("source_platform") is not None else raw.get("source_app")
                platform = normalize_source_platform(eff_plat, source_bundle_id=src_bid, source_title=src_title)
                clean_detail = str(raw.get("detail") or "").strip()[:400]
                clean_owner = str(raw.get("owner") or "").strip()[:40]
                clean_deadline = str(raw.get("deadline") or "").strip()[:40]
                st_val = "done" if str(raw.get("status") or "todo").strip().lower() == "done" else "todo"
                comp_at = str(raw.get("completed_at") or (now if st_val == "done" else ""))
                created_at = str(raw.get("created_at") or now)
                fp = task_fingerprint(clean_title)

                if deduplicate and fp and fp in fp_map:
                    existing = fp_map[fp]
                    if existing.status != "done" and clean_detail and not existing.detail:
                        conn.execute("UPDATE tasks SET detail = ? WHERE id = ?", (clean_detail, existing.id))
                        existing.detail = clean_detail
                        self._batch_local.dirty = True
                    results.append((existing, False))
                    continue

                cur = conn.execute(
                    """
                    INSERT INTO tasks (
                        title, detail, owner, deadline, priority, status,
                        source_bundle_id, source_title, source_platform,
                        fingerprint, created_at, completed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean_title,
                        clean_detail,
                        clean_owner,
                        clean_deadline,
                        prio,
                        st_val,
                        src_bid,
                        src_title,
                        platform,
                        fp,
                        created_at,
                        comp_at,
                    ),
                )
                self._batch_local.dirty = True
                item_obj = TaskItem(
                    id=int(cur.lastrowid),
                    title=clean_title,
                    detail=clean_detail,
                    owner=clean_owner,
                    deadline=clean_deadline,
                    priority=prio,
                    status=st_val,
                    source_bundle_id=src_bid,
                    source_title=src_title,
                    fingerprint=fp,
                    created_at=created_at,
                    completed_at=comp_at,
                    source_platform=platform,
                )
                if fp:
                    fp_map[fp] = item_obj
                results.append((item_obj, True))
        return results

    def list_tasks(
        self,
        include_done: bool = True,
        include_archived: bool = False,
        status: str | None = None,
        source_platform: str | None = None,
    ) -> list[TaskItem]:
        st_norm = str(status).strip().lower() if (status is not None and str(status).strip() != "") else None
        sp_raw = str(source_platform or "").strip().lower()
        sp_norm = normalize_source_platform(sp_raw) if (sp_raw and sp_raw != "all") else None
        cache_key = (bool(include_done), bool(include_archived), st_norm, sp_norm)

        all_tasks, ver = self._load_all_tasks_with_version()
        if ver is not None:
            with self._lock:
                if self._filtered_cache_ver == ver:
                    cached = self._filtered_cache.get(cache_key)
                    if cached is not None:
                        return list(cached)

        out: list[TaskItem] = []
        for t in all_tasks:
            if st_norm is not None:
                if st_norm != "all" and t.status != st_norm:
                    continue
            else:
                if include_done and include_archived:
                    pass
                elif include_done:
                    if t.status not in ("todo", "done"):
                        continue
                else:
                    if t.status != "todo":
                        continue
            if sp_norm is not None and t.source_platform != sp_norm:
                continue
            out.append(t)

        if ver is not None:
            with self._lock:
                if self._filtered_cache_ver == ver and self._current_version() == ver:
                    self._filtered_cache[cache_key] = out
        return list(out)

    def search_tasks(
        self,
        query: str,
        *,
        include_done: bool = True,
        source_platform: str | None = None,
        limit: int = 200,
    ) -> list[TaskItem]:
        """Instant multi-token case-insensitive search across cached tasks."""
        tokens = [tok.lower() for tok in str(query or "").strip().split() if tok]
        tasks = self.list_tasks(include_done=include_done, source_platform=source_platform)
        if not tokens:
            return tasks[:limit]
        matched: list[TaskItem] = []
        for t in tasks:
            hay = f"{t.title} {t.detail} {t.source_title} {t.deadline} {t.owner} {t.source_platform}".lower()
            if all(tok in hay for tok in tokens):
                matched.append(t)
                if len(matched) >= limit:
                    break
        return matched

    def count_tasks_by_platform(self, status: str = "todo") -> dict[str, int]:
        """Return task counts broken down by platform (`all`, `wechat`, `qq`, `manual`, plus `wecom` when present)."""
        counts = {"all": 0, "wechat": 0, "qq": 0, "manual": 0}
        st = str(status or "").strip().lower()
        tasks = self._load_all_tasks_cached()
        for t in tasks:
            if st and st != "all":
                if t.status != st:
                    continue
            else:
                if t.status not in ("todo", "done"):
                    continue
            plat = t.source_platform or "wechat"
            counts["all"] += 1
            counts[plat] = counts.get(plat, 0) + 1
        return counts

    def import_from_qq_store(self, qq_db_path: Path) -> int:
        """Atomically import tasks from a standalone `qq_todo` SQLite DB strictly read-only."""
        src_path = Path(qq_db_path)
        if not src_path.is_file():
            return 0

        rows: list[sqlite3.Row] = []
        # Always snapshot into an isolated temp directory before opening SQLite so even
        # WAL-mode source databases never have a `-shm` file created or touched in the source dir.
        with tempfile.TemporaryDirectory(prefix="qq_import_ro_") as tmp_dir:
            snap = Path(tmp_dir) / src_path.name
            shutil.copy2(src_path, snap)
            for suf in ("-wal", "-shm"):
                sc = Path(str(src_path) + suf)
                if sc.is_file():
                    try:
                        shutil.copy2(sc, Path(str(snap) + suf))
                    except OSError:
                        pass
            src_conn = sqlite3.connect(f"{snap.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
            src_conn.row_factory = sqlite3.Row
            try:
                tbl = src_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'tasks'"
                ).fetchone()
                if tbl is None:
                    return 0
                rows = src_conn.execute("SELECT * FROM tasks ORDER BY id ASC").fetchall()
            finally:
                src_conn.close()

        if not rows:
            return 0

        batch_items: list[dict[str, Any]] = []
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for row in rows:
            keys = set(row.keys())
            title = str(row["title"] or "").strip() if "title" in keys else ""
            if not title:
                continue
            detail = str(row["detail"] or "").strip() if "detail" in keys else ""
            raw_prio = str(row["priority"] or "normal").strip().lower() if "priority" in keys else "normal"
            prio = "high" if raw_prio in ("high", "urgent", "p0", "p1") else (
                "low" if raw_prio in ("low", "p3") else "normal"
            )
            deadline = ""
            if "due_text" in keys and row["due_text"]:
                deadline = str(row["due_text"]).strip()
            elif "deadline" in keys and row["deadline"]:
                deadline = str(row["deadline"]).strip()

            source_type = str(row["source_type"] or "qq_local_db").strip().lower() if "source_type" in keys else "qq_local_db"
            source_chat = str(row["source_chat"] or "").strip() if "source_chat" in keys else ""
            raw_status = str(row["status"] or "pending").strip().lower() if "status" in keys else "pending"
            row_id = row["id"] if "id" in keys else ""
            comp_at = str(row["completed_at"] or "") if "completed_at" in keys else ""

            if source_type == "manual":
                platform = "manual"
                bundle_id = "manual"
                src_title = source_chat or "手动新建"
            else:
                platform = "qq"
                bundle_id = f"qq:import:{row_id}"
                if source_chat:
                    src_title = source_chat if source_chat.lower().startswith("qq") else f"QQ · {source_chat}"
                else:
                    src_title = "QQ 群通知"

            is_done = raw_status == "done"
            batch_items.append(
                {
                    "title": title,
                    "detail": detail,
                    "owner": "我",
                    "deadline": deadline,
                    "priority": prio,
                    "status": "done" if is_done else "todo",
                    "completed_at": comp_at or (now if is_done else ""),
                    "source_bundle_id": bundle_id,
                    "source_title": src_title,
                    "source_platform": platform,
                }
            )

        res = self.add_tasks_batch(batch_items, deduplicate=True)
        return sum(1 for _, created in res if created)

    def update_task(
        self,
        task_id: int,
        *,
        title: str | None = None,
        detail: str | None = None,
        owner: str | None = None,
        deadline: str | None = None,
        priority: str | None = None,
        source_platform: str | None = None,
        source_title: str | None = None,
        status: str | None = None,
    ) -> TaskItem | None:
        """Update selected fields on a task atomically and return the updated TaskItem."""
        tid = int(task_id)
        sets: list[str] = []
        params: list[Any] = []
        if title is not None:
            clean_title = " ".join(str(title).strip().split())[:120]
            if not clean_title:
                raise ValueError("Task title cannot be empty")
            sets.append("title = ?")
            params.append(clean_title)
            sets.append("fingerprint = ?")
            params.append(task_fingerprint(clean_title))
        if detail is not None:
            sets.append("detail = ?")
            params.append(str(detail).strip()[:400])
        if owner is not None:
            sets.append("owner = ?")
            params.append(str(owner).strip()[:40])
        if deadline is not None:
            sets.append("deadline = ?")
            params.append(str(deadline).strip()[:40])
        if priority is not None:
            prio = str(priority).strip().lower()
            prio = prio if prio in ("high", "normal", "low") else "normal"
            sets.append("priority = ?")
            params.append(prio)
        if source_platform is not None:
            sets.append("source_platform = ?")
            params.append(normalize_source_platform(source_platform))
        if source_title is not None:
            sets.append("source_title = ?")
            params.append(str(source_title).strip()[:80])
        if status is not None:
            st = "done" if str(status).strip().lower() == "done" else "todo"
            sets.append("status = ?")
            params.append(st)
            sets.append("completed_at = ?")
            params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S") if st == "done" else "")

        if not sets:
            return self.get_task(tid)

        params.append(tid)
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            cur = conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", tuple(params))
            if cur.rowcount <= 0:
                return None
            row = conn.execute(f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id = ?", (tid,)).fetchone()
        if not in_batch:
            self._invalidate_cache(notify=True)
        return self._tuple_to_task(row) if row is not None else None

    def restore_task(self, task: TaskItem | dict[str, Any]) -> TaskItem:
        """Restore a previously deleted task (for Ctrl+Z / Mobile Undo)."""
        if isinstance(task, TaskItem):
            data = task.to_dict()
        else:
            data = dict(task)
        clean_title = " ".join(str(data.get("title") or "").strip().split())[:120]
        if not clean_title:
            raise ValueError("Task title cannot be empty")
        prio = str(data.get("priority") or "normal").strip().lower()
        prio = prio if prio in ("high", "normal", "low") else "normal"
        st = "done" if str(data.get("status") or "todo").strip().lower() == "done" else "todo"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        src_bid = str(data.get("source_bundle_id") or "")
        src_title = str(data.get("source_title") or "")[:80]
        platform = normalize_source_platform(
            data.get("source_platform"),
            source_bundle_id=src_bid,
            source_title=src_title,
        )
        fp = str(data.get("fingerprint") or task_fingerprint(clean_title))
        created_at = str(data.get("created_at") or now)
        completed_at = str(data.get("completed_at") or (now if st == "done" else ""))
        detail = str(data.get("detail") or "").strip()[:400]
        owner = str(data.get("owner") or "").strip()[:40]
        deadline = str(data.get("deadline") or "").strip()[:40]

        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    title, detail, owner, deadline, priority, status,
                    source_bundle_id, source_title, source_platform,
                    fingerprint, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_title,
                    detail,
                    owner,
                    deadline,
                    prio,
                    st,
                    src_bid,
                    src_title,
                    platform,
                    fp,
                    created_at,
                    completed_at,
                ),
            )
            new_id = int(cur.lastrowid)
        if not in_batch:
            self._invalidate_cache(notify=True)
        return TaskItem(
            id=new_id,
            title=clean_title,
            detail=detail,
            owner=owner,
            deadline=deadline,
            priority=prio,
            status=st,
            source_bundle_id=src_bid,
            source_title=src_title,
            fingerprint=fp,
            created_at=created_at,
            completed_at=completed_at,
            source_platform=platform,
        )

    def toggle_task(self, task_id: int, done: bool) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if done else ""
        status = "done" if done else "todo"
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            conn.execute(
                "UPDATE tasks SET status = ?, completed_at = ? WHERE id = ?",
                (status, now, int(task_id)),
            )
        if not in_batch:
            self._invalidate_cache(notify=True)

    def bulk_toggle_tasks(self, task_ids: Iterable[int], done: bool) -> int:
        ids = [int(i) for i in task_ids]
        if not ids:
            return 0
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if done else ""
        status = "done" if done else "todo"
        placeholders = ",".join("?" for _ in ids)
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            cur = conn.execute(
                f"UPDATE tasks SET status = ?, completed_at = ? WHERE id IN ({placeholders})",
                (status, now, *ids),
            )
            changed = int(cur.rowcount or 0)
        if not in_batch:
            self._invalidate_cache(notify=True)
        return changed

    def update_task_deadline(self, task_id: int, deadline: str) -> None:
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            conn.execute(
                "UPDATE tasks SET deadline = ? WHERE id = ?",
                (deadline.strip()[:40], int(task_id)),
            )
        if not in_batch:
            self._invalidate_cache(notify=True)

    def delete_task(self, task_id: int) -> None:
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (int(task_id),))
        if not in_batch:
            self._invalidate_cache(notify=True)

    def bulk_delete_tasks(self, task_ids: Iterable[int]) -> list[TaskItem]:
        ids = [int(i) for i in task_ids]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            rows = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE id IN ({placeholders})",
                tuple(ids),
            ).fetchall()
            snapshot = [self._tuple_to_task(r) for r in rows]
            if snapshot:
                exact_ids = [t.id for t in snapshot]
                exact_ph = ",".join("?" for _ in exact_ids)
                conn.execute(f"DELETE FROM tasks WHERE id IN ({exact_ph})", tuple(exact_ids))
        if not in_batch and snapshot:
            self._invalidate_cache(notify=True)
        return snapshot

    def clear_completed_tasks_with_snapshot(self) -> list[TaskItem]:
        """Atomically snapshot and delete all completed tasks inside ONE write transaction."""
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            rows = conn.execute(
                f"SELECT {_TASK_SELECT_COLS} FROM tasks WHERE status = 'done' ORDER BY id DESC"
            ).fetchall()
            snapshot = [self._tuple_to_task(r) for r in rows]
            if snapshot:
                ids = [t.id for t in snapshot]
                placeholders = ",".join("?" for _ in ids)
                conn.execute(f"DELETE FROM tasks WHERE id IN ({placeholders})", tuple(ids))
        if not in_batch and snapshot:
            self._invalidate_cache(notify=True)
        return snapshot

    def clear_completed_tasks(self) -> int:
        return len(self.clear_completed_tasks_with_snapshot())

    def get_bundles_since(self, since_ts: str, limit: int = 20) -> list[ParsedBundle]:
        with self._connect(write=False) as conn:
            if since_ts:
                rows = conn.execute(
                    "SELECT * FROM bundles WHERE created_at > ? ORDER BY created_at DESC LIMIT ?",
                    (since_ts, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM bundles ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_bundle(r) for r in rows]

    def record_sync_log(
        self,
        *,
        trigger_type: str,
        agent_name: str,
        bundles_scanned: int,
        new_tasks_count: int,
        summary: str,
        status: str,
    ) -> SyncLogRecord:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        in_batch = getattr(self._batch_local, "conn", None) is not None
        with self._connect(write=True, row_factory=None) as conn:
            cur = conn.execute(
                """
                INSERT INTO sync_logs (
                    synced_at, trigger_type, agent_name, bundles_scanned,
                    new_tasks_count, summary, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (now, trigger_type, agent_name, bundles_scanned, new_tasks_count, summary, status),
            )
            rec_id = int(cur.lastrowid)
        if not in_batch:
            self._invalidate_cache(notify=True)
        return SyncLogRecord(
            id=rec_id,
            synced_at=now,
            trigger_type=trigger_type,
            agent_name=agent_name,
            bundles_scanned=bundles_scanned,
            new_tasks_count=new_tasks_count,
            summary=summary,
            status=status,
        )

    def list_sync_logs(self, limit: int = 30) -> list[SyncLogRecord]:
        lim = max(1, int(limit))
        with self._lock:
            ver_before = self._current_version()
            if (
                self._sync_logs_cache is not None
                and self._sync_logs_limit >= lim
                and self._logs_cache_ver == ver_before
            ):
                return list(self._sync_logs_cache[:lim])

        fetch_lim = max(lim, 30)
        ver_before = self._current_version()
        with self._connect(write=False, row_factory=None) as conn:
            rows = conn.execute(
                "SELECT id, synced_at, trigger_type, agent_name, bundles_scanned, new_tasks_count, summary, status FROM sync_logs ORDER BY id DESC LIMIT ?",
                (fetch_lim,),
            ).fetchall()
        logs = [
            SyncLogRecord(
                id=int(r[0]),
                synced_at=r[1],
                trigger_type=r[2],
                agent_name=r[3],
                bundles_scanned=int(r[4]),
                new_tasks_count=int(r[5]),
                summary=r[6],
                status=r[7],
            )
            for r in rows
        ]
        if self._current_version() == ver_before:
            with self._lock:
                self._sync_logs_cache = logs
                self._sync_logs_limit = fetch_lim
                self._logs_cache_ver = ver_before
        return list(logs[:lim])

    def get_last_sync_time(self) -> str:
        logs = self.list_sync_logs(limit=30)
        for log in logs:
            if log.status in ("success", "noop"):
                return str(log.synced_at)
        with self._connect(write=False, row_factory=None) as conn:
            row = conn.execute(
                "SELECT synced_at FROM sync_logs WHERE status IN ('success', 'noop') ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return str(row[0]) if row else ""
