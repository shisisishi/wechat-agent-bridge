"""Comprehensive v3.2 Overhaul Verification Suite.

Covers:
- InboxStore persistent WAL connection pool, atomic batch(), add_tasks_batch(),
  update_task(), restore_task(), bulk_toggle_tasks(), bulk_delete_tasks(),
  search_tasks(), multi-instance revision/cache invalidation, and strictly read-only
  import_from_qq_store().
- WeComInboxStore batch transaction & cached list_sessions() invalidation.
- hybrid_worker P0 watermark data-loss fix for both QQ and WeCom (failed & max_groups
  truncated chats never advance watermarks; last_message_ts stays safely clamped).
- auto_todo_worker lossless bigram-pruned is_fuzzy_duplicate equivalence against
  brute-force reference + separated extract_errors vs completion_errors.
- qq_local_db KDF & decrypted snapshot cache hit and file-change invalidation.
- parser zip-slip boundary enforcement.
- mobile_todo_server ETag/304, gzip, PATCH /api/tasks/<id>, POST /api/tasks/restore,
  POST /api/tasks/bulk-toggle, SSE /api/events, safe Content-Length, bounded _RateLimiter.
- desktop_todo_app Smart Time Buckets, Ctrl+Z Undo banner, Batch Complete,
  TaskEditDialog, CommandPaletteDialog, and diffed TaskCardWidget object reuse.
"""

from __future__ import annotations

import errno
import gzip
import hashlib
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from bridge.auto_todo_worker import is_fuzzy_duplicate, run_single_cycle
from bridge.desktop_todo_app import (
    CommandPaletteDialog,
    DesktopTodoController,
    TaskCardWidget,
    TaskEditDialog,
)
from bridge.hybrid_worker import _run_qq_hybrid_source, _run_wecom_hybrid_source
from bridge.mobile_todo_server import _RateLimiter, create_mobile_server
from bridge.parser import _extract_wechat_zip
from bridge.storage import InboxStore
from qq_todo.qq_local_db import (
    QQLocalDBReader,
    _SNAPSHOT_CACHE,
    create_encrypted_test_nt_msg_db,
)
from qq_todo.qq_protobuf import encode_simple_pb40800
from wecom_todo.wecom_callback import WeComInboxStore


def _reference_fuzzy_duplicate(title: str, existing_titles: list[str], threshold: float = 0.68) -> bool:
    import re as _re

    norm = _re.sub(r"[\s《》【】\[\]()（）:：,，。！？!?·\-_]+", "", title.lower())
    if len(norm) < 4:
        return True
    for ex in existing_titles:
        ex_norm = _re.sub(r"[\s《》【】\[\]()（）:：,，。！？!?·\-_]+", "", ex.lower())
        if not ex_norm:
            continue
        if norm in ex_norm or ex_norm in norm:
            return True
        if SequenceMatcher(None, norm, ex_norm).ratio() >= threshold:
            return True
    return False


@dataclass
class _FakeQQMsg:
    msg_id: str
    group_id: str
    group_name: str
    sender_id: str
    sender_name: str
    text: str
    timestamp: int
    chat_type: str = "group"
    is_self: bool = False


class StorageAndWeComStoreV32Tests(unittest.TestCase):
    def test_persistent_wal_context_manager_and_batch_crud(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_store_") as tmp:
            db_path = Path(tmp) / "inbox.db"
            events: list[int] = []
            with InboxStore(db_path=db_path, persistent_connection=True) as store:
                store.add_change_listener(lambda: events.append(1))

                # Batch insert 50 tasks in one transaction -> only 1 change notification
                items = [
                    {
                        "title": f"批处理任务 #{i:03d} 完成性能验收",
                        "detail": f"详情 {i}",
                        "deadline": "明天 18:00" if i % 2 == 0 else "",
                        "priority": "high" if i % 5 == 0 else "normal",
                        "source_platform": ("wechat", "qq", "wecom", "manual")[i % 4],
                        "source_title": f"群聊_{i % 3}",
                    }
                    for i in range(50)
                ]
                res = store.add_tasks_batch(items)
                self.assertEqual(len(res), 50)
                self.assertTrue(all(is_new for _, is_new in res))
                self.assertEqual(len(events), 1)

                # Dedup on second batch insert -> 0 new
                res2 = store.add_tasks_batch(items[:5])
                self.assertTrue(all(not is_new for _, is_new in res2))

                first_task = res[0][0]
                got = store.get_task(first_task.id)
                self.assertIsNotNone(got)
                assert got is not None
                self.assertEqual(got.title, first_task.title)

                # Inline update_task
                updated = store.update_task(
                    first_task.id,
                    title="已编辑的批处理任务 #000",
                    deadline="2026-12-31 18:00",
                    priority="low",
                    source_platform="wecom",
                    detail="更新后的说明",
                )
                self.assertIsNotNone(updated)
                assert updated is not None
                self.assertEqual(updated.title, "已编辑的批处理任务 #000")
                self.assertEqual(updated.priority, "low")
                self.assertEqual(updated.source_platform, "wecom")

                # Bulk toggle & search_tasks
                ids = [r[0].id for r in res[:5]]
                changed = store.bulk_toggle_tasks(ids, True)
                self.assertEqual(changed, 5)
                done_list = store.list_tasks(status="done")
                self.assertEqual(len(done_list), 5)

                hits = store.search_tasks("已编辑的批处理任务", source_platform="wecom")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0].id, first_task.id)

                # Delete + restore_task
                snap = updated.to_dict()
                store.delete_task(first_task.id)
                self.assertIsNone(store.get_task(first_task.id))
                restored = store.restore_task(snap)
                self.assertEqual(restored.title, snap["title"])
                self.assertEqual(restored.source_platform, "wecom")

                # Bulk delete returns deleted TaskItem snapshots (for Undo)
                removed = store.bulk_delete_tasks(ids[1:4])
                self.assertEqual(len(removed), 3)

                # Atomic clear_completed_tasks_with_snapshot deletes and returns exact set
                cleared = store.clear_completed_tasks_with_snapshot()
                self.assertEqual(len(cleared), 1)
                self.assertEqual(len(store.list_tasks(status="done")), 0)

                # 8 parallel short-lived threads writing same title -> BEGIN IMMEDIATE guarantees 1 row & pool <= 4
                created_flags: list[bool] = []
                lock = threading.Lock()

                def _worker() -> None:
                    _, is_new = store.add_task(title="并发去重压测唯一标题任务", deduplicate=True)
                    with lock:
                        created_flags.append(is_new)

                threads = [threading.Thread(target=_worker) for _ in range(8)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join(timeout=5)
                self.assertEqual(sum(1 for x in created_flags if x), 1)
                self.assertLessEqual(len(store._idle_conns), store._pool_max)

    def test_multi_instance_cache_invalidation_and_readonly_qq_import(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_multi_") as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "inbox.db"
            store_a = InboxStore(db_path=db_path)
            store_b = InboxStore(db_path=db_path)

            self.assertEqual(len(store_b.list_tasks(include_done=True)), 0)
            rev0 = store_b.revision

            store_a.add_task(title="实例A写入的新待办", source_platform="wechat")
            self.assertNotEqual(store_b.revision, rev0)
            b_tasks = store_b.list_tasks(include_done=True)
            self.assertEqual(len(b_tasks), 1)
            self.assertEqual(b_tasks[0].title, "实例A写入的新待办")

            # Strictly read-only import_from_qq_store on WAL-mode DB: source directory stays untouched (no -shm created)
            qq_dir = tmp_dir / "qq_ro_dir"
            qq_dir.mkdir()
            qq_db = qq_dir / "qq_source.db"
            qc = sqlite3.connect(str(qq_db))
            qc.execute("PRAGMA journal_mode=WAL")
            qc.execute(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT, detail TEXT, priority TEXT, due_text TEXT, source_type TEXT, source_chat TEXT, status TEXT)"
            )
            qc.execute(
                "INSERT INTO tasks VALUES (1, 'QQ只读导入验证任务', '详情', 'high', '周五前', 'qq_local_db', '通知群', 'pending')"
            )
            qc.commit()
            qc.close()

            before_dir_entries = sorted(p.name for p in qq_dir.iterdir())
            sha_before = hashlib.sha256(qq_db.read_bytes()).hexdigest()
            imported = store_a.import_from_qq_store(qq_db)
            sha_after = hashlib.sha256(qq_db.read_bytes()).hexdigest()
            after_dir_entries = sorted(p.name for p in qq_dir.iterdir())
            self.assertEqual(imported, 1)
            self.assertEqual(sha_before, sha_after)
            self.assertEqual(before_dir_entries, after_dir_entries)
            self.assertEqual(len(store_b.list_tasks(include_done=True)), 2)

    def test_wecom_inbox_store_batch_and_session_cache_invalidation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_wc_") as tmp:
            wc_store = WeComInboxStore(Path(tmp) / "wecom_inbox.db")
            base_ts = 1765100000
            batch = [
                {
                    "msg_id": f"m_{i}",
                    "chat_id": f"room_{i % 3}",
                    "chat_name": f"项目组_{i % 3}",
                    "sender_id": "u1",
                    "sender_name": "同事A",
                    "timestamp": base_ts + i,
                    "text": f"请确认第 {i} 项里程碑",
                }
                for i in range(30)
            ]
            res = wc_store.insert_messages(batch)
            self.assertEqual(res["inserted"], 30)
            self.assertEqual(res["duplicates"], 0)
            s1 = wc_store.list_sessions()
            self.assertEqual(len(s1), 3)

            # Adding a new room invalidates cached sessions immediately
            wc_store.insert_message(
                {
                    "msg_id": "m_new",
                    "chat_id": "room_99",
                    "chat_name": "新项目组",
                    "sender_id": "u2",
                    "sender_name": "同事B",
                    "timestamp": base_ts + 999,
                    "text": "请明天评审架构图",
                }
            )
            s2 = wc_store.list_sessions()
            self.assertEqual(len(s2), 4)


class HybridWatermarkAndDedupeV32Tests(unittest.TestCase):
    def test_qq_hybrid_watermark_preserves_failed_and_truncated_groups(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_qq_wm_") as tmp:
            tmp_dir = Path(tmp)
            store = InboxStore(db_path=tmp_dir / "inbox.db")
            wm_path = tmp_dir / "qq_wm.json"
            now_ts = int(time.time())

            msgs = [
                # Group A (newest -> evaluated, succeeds)
                _FakeQQMsg("a1", "g_ok", "成功群", "u1", "班长", "请大家明天18点前提交实验报告", now_ts - 10),
                # Group B (second newest -> evaluated, LLM fails!)
                _FakeQQMsg("b1", "g_fail", "失败群", "u2", "助教", "请周五前完成系统架构评审作业", now_ts - 20),
                # Group C (older -> truncated because qq_max_groups=2)
                _FakeQQMsg("c1", "g_trunc", "截断群", "u3", "老师", "请下周提交开题答辩PPT", now_ts - 30),
                # Group D (noise only -> watermark may advance safely)
                _FakeQQMsg("d1", "g_noise", "闲聊群", "u4", "同学", "收到", now_ts - 5),
            ]

            class _FakeQQMgr:
                mode = "local_db"

                def fetch_recent_messages(self, *, since_ts: int = 0, limit: int = 600):
                    return msgs, {"source_mode": "local_db"}

            def _fake_llm(_settings, _sys_prompt, user_prompt, **_kwargs):
                if "失败群" in user_prompt:
                    raise RuntimeError("simulated upstream 503")
                return {"tasks": [{"title": "来自成功群的实测待办", "priority": "high", "due_text": "明天 18:00"}]}

            res = _run_qq_hybrid_source(
                store=store,
                worker_cfg={"backend": "deepseek", "api_key": "sk-test", "model": "deepseek-chat"},
                hybrid_cfg={"qq_enabled": True, "qq_max_groups": 2, "qq_lookback_hours": 24},
                qq_manager=_FakeQQMgr(),
                llm_fn=_fake_llm,
                watermarks_path=wm_path,
            )

            self.assertEqual(res["added_count"], 1)
            self.assertEqual(len(res["llm_errors"]), 1)
            wm = json.loads(wm_path.read_text(encoding="utf-8"))
            groups_wm = wm.get("groups", {})
            self.assertIn("g_ok", groups_wm)
            self.assertIn("g_noise", groups_wm)
            self.assertNotIn("g_fail", groups_wm)
            self.assertNotIn("g_trunc", groups_wm)
            self.assertLess(wm["last_message_ts"], now_ts - 30)
            # Verify digest-window (>28 messages) advances group watermark ONLY to 28th delivered message
            wm_path_burst = tmp_dir / "qq_wm_burst.json"
            burst_msgs = [
                _FakeQQMsg(f"bm_{i}", "g_burst", "高频通知群", "u1", "班长", f"请按时提交第 {i:02d} 项实验材料", now_ts - 100 + i)
                for i in range(35)
            ]

            class _BurstQQMgr:
                mode = "onebot"

                def fetch_recent_messages(self, *, since_ts: int = 0, limit: int = 600):
                    return burst_msgs, {"source_mode": "qq_onebot", "failed_groups": ["g_down"]}

            _run_qq_hybrid_source(
                store=store,
                worker_cfg={"backend": "deepseek", "api_key": "sk-test", "model": "deepseek-chat"},
                hybrid_cfg={"qq_enabled": True, "qq_max_groups": 4, "qq_lookback_hours": 24},
                qq_manager=_BurstQQMgr(),
                llm_fn=lambda *_a, **_kw: {"tasks": []},
                watermarks_path=wm_path_burst,
            )
            wm_b = json.loads(wm_path_burst.read_text(encoding="utf-8"))
            self.assertEqual(wm_b["groups"]["g_burst"], now_ts - 100 + 27)
            self.assertEqual(wm_b["last_message_ts"], 0)

    def test_wecom_hybrid_watermark_preserves_failed_and_truncated_groups(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_wc_wm_") as tmp:
            tmp_dir = Path(tmp)
            store = InboxStore(db_path=tmp_dir / "inbox.db")
            wm_path = tmp_dir / "wecom_wm.json"
            now_ts = int(time.time())

            records = [
                {"msg_id": "w1", "chat_id": "wc_ok", "chat_name": "企微成功群", "sender_name": "主管", "timestamp": now_ts - 10, "text": "请今天下班前提交上线检查表"},
                {"msg_id": "w2", "chat_id": "wc_fail", "chat_name": "企微失败群", "sender_name": "研发", "timestamp": now_ts - 20, "text": "请明天提交接口联调文档"},
                {"msg_id": "w3", "chat_id": "wc_trunc", "chat_name": "企微截断群", "sender_name": "测试", "timestamp": now_ts - 30, "text": "请本周五完成回归测试报告"},
            ]

            class _FakeWeComSrc:
                def fetch_recent_messages(self, *, since_ts: int = 0, limit: int = 600):
                    return records, {"source_mode": "wecom_callback"}

            def _fake_llm(_settings, _sys_prompt, user_prompt, **_kwargs):
                if "失败群" in user_prompt:
                    raise RuntimeError("simulated timeout")
                return {"tasks": [{"title": "来自企微成功群的待办", "priority": "normal", "due_text": "今天 18:00"}]}

            res = _run_wecom_hybrid_source(
                store=store,
                worker_cfg={"backend": "deepseek", "api_key": "sk-test", "model": "deepseek-chat"},
                hybrid_cfg={"wecom_enabled": True, "wecom_max_groups": 2, "wecom_lookback_hours": 24},
                wecom_source=_FakeWeComSrc(),
                llm_fn=_fake_llm,
                watermarks_path=wm_path,
            )

            self.assertEqual(res["added_count"], 1)
            self.assertEqual(len(res["llm_errors"]), 1)
            wm = json.loads(wm_path.read_text(encoding="utf-8"))
            groups_wm = wm.get("groups", {})
            self.assertIn("wc_ok", groups_wm)
            self.assertNotIn("wc_fail", groups_wm)
            self.assertNotIn("wc_trunc", groups_wm)
            self.assertLess(wm["last_message_ts"], now_ts - 30)

    def test_fuzzy_duplicate_lossless_equivalence(self) -> None:
        existing = [
            "提交第 0010 号项目评审材料与实验数据汇总报告",
            "周五前填写奖学金综合测评登记表",
            "完成操作系统内核实验三并上传代码",
            "联系导师确认论文开题答辩时间",
            "AB",
            "   ",
            "AAAAABBBBB",
            "axbxcxdxe",
        ] + [f"用于触发大于16条二元组索引路径的普通占位标题编号{i:02d}" for i in range(20)]
        probes = [
            "提交第 0010 号项目评审材料与汇总",
            "提交第 0010 号项目评审材料与实验数据汇总报告!",
            "周五前填写奖学金综合测评表",
            "填写奖学金综合测评登记表",
            "操作系统内核实验三",
            "完全无关的周六社团聚餐安排",
            "abcde",  # 0 shared bigrams with 'axbxcxdxe', yet SequenceMatcher ratio = 10/14 = 0.714 >= 0.68!
            "ab",
            "a",
            "",
            "AAAAABBBB",
            "BBBBAAAAAA",
            "联系导师确认论文开题时间",
            "联系导师修改期末试卷",
        ]
        for threshold in (0.60, 0.68, 0.72, 0.85):
            for cand in probes:
                self.assertEqual(
                    is_fuzzy_duplicate(cand, existing, threshold=threshold),
                    _reference_fuzzy_duplicate(cand, existing, threshold=threshold),
                    f"mismatch for cand={cand!r} threshold={threshold}",
                )

        # Direct zero-shared-bigram counterexample without short substring interference:
        # SequenceMatcher("abcde", "axbxcxdxe").ratio() == 10 / 14 ~= 0.7143
        long_only = ["axbxcxdxe"] + [f"占位测试待办标题编号{i:02d}" for i in range(20)]
        self.assertTrue(is_fuzzy_duplicate("abcde", long_only, threshold=0.68))
        self.assertFalse(is_fuzzy_duplicate("abcde", long_only, threshold=0.72))

    def test_run_single_cycle_separates_extract_and_completion_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_cycle_") as tmp:
            tmp_dir = Path(tmp)
            store = InboxStore(db_path=tmp_dir / "inbox.db")
            t_open, _ = store.add_task(title="提交开题报告初稿", source_title="导师群", source_platform="wechat")
            wm_path = tmp_dir / "wm.json"
            fake_pull = {
                "ok": True,
                "sessions_checked": 1,
                "sessions_with_new": 1,
                "total_new_messages": 1,
                "existing_tasks": [t_open.to_dict()],
                "new_conversations": [
                    {
                        "talker": "chat_1@chatroom",
                        "name": "导师群",
                        "is_group": True,
                        "messages": [
                            {
                                "t": "14:05",
                                "sender": "我",
                                "is_self": True,
                                "text": "老师，开题报告初稿已经发到您邮箱了，已完成提交",
                            }
                        ],
                    }
                ],
            }

            def _failing_comp(_digest: str, _rel: list[dict]) -> list[dict]:
                raise RuntimeError("comp err")

            with (
                mock.patch("bridge.auto_todo_worker._is_wechat_cli_fresh", return_value=(True, True)),
                mock.patch("bridge.auto_todo_worker.pull_new_messages_for_review", return_value=fake_pull),
            ):
                res = run_single_cycle(
                    {
                        "enabled": True,
                        "quiet_hours_start": 0,
                        "quiet_hours_end": 0,
                        "backend": "deepseek",
                        "api_key": "sk-test",
                        "model": "deepseek-chat",
                    },
                    store=store,
                    watermarks_path=wm_path,
                    pending_path=tmp_dir / "pending.json",
                    extractor_fn=lambda _d, _e: [],
                    completion_checker_fn=_failing_comp,
                )

            # Extraction succeeded -> cycle commits ok=True instead of falsely tripping all-failed abort
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["llm_errors"]), 1)
            self.assertIn("check-done", res["llm_errors"][0])


class QQLocalCacheAndParserSecurityTests(unittest.TestCase):
    def test_qq_local_db_snapshot_cache_hit_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_qq_cache_") as tmp:
            tmp_dir = Path(tmp)
            plain = tmp_dir / "plain.db"
            conn = sqlite3.connect(str(plain))
            conn.execute(
                'CREATE TABLE group_msg_table ([40001] INTEGER PRIMARY KEY, [40011] INTEGER, [40013] INTEGER, [40030] INTEGER, [40033] INTEGER, [40050] INTEGER, [40600] BLOB, [40800] BLOB)'
            )
            conn.execute(
                'INSERT INTO group_msg_table([40001],[40030],[40033],[40050],[40600],[40800]) VALUES (1, 90001, 10001, 1765100000, NULL, ?)',
                (encode_simple_pb40800("第一条测试通知：周五前提交材料"),),
            )
            conn.commit()
            conn.close()

            enc = tmp_dir / "nt_msg.db"
            create_encrypted_test_nt_msg_db(plain, enc, "TestKey2026!", kdf_iter=4000)

            reader = QQLocalDBReader({"db_path": str(enc), "db_key": "TestKey2026!", "kdf_iter": 4000})
            m1 = reader.fetch_recent_messages(since_ts=1765000000)
            self.assertEqual(len(m1), 1)
            cache_size_after_first = len(_SNAPSHOT_CACHE)
            self.assertGreaterEqual(cache_size_after_first, 1)

            # Second poll reuses cached decrypted snapshot (should not invoke decrypt again)
            with mock.patch(
                "qq_todo.qq_local_db.decrypt_sqlcipher_db_pure_python",
                side_effect=AssertionError("must hit cache"),
            ):
                m2 = reader.fetch_recent_messages(since_ts=1765000000)
            self.assertEqual(len(m2), 1)
            self.assertEqual(m2[0].text, m1[0].text)

            # Mutating encrypted DB invalidates snapshot cache and picks up the new message
            conn2 = sqlite3.connect(str(plain))
            conn2.execute(
                'INSERT INTO group_msg_table([40001],[40030],[40033],[40050],[40600],[40800]) VALUES (2, 90001, 10002, 1765100100, NULL, ?)',
                (encode_simple_pb40800("第二条新增通知：周六答辩"),),
            )
            conn2.commit()
            conn2.close()
            create_encrypted_test_nt_msg_db(plain, enc, "TestKey2026!", kdf_iter=4000)
            m3 = reader.fetch_recent_messages(since_ts=1765000000)
            self.assertEqual(len(m3), 2)

    def test_extract_zip_archive_blocks_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_zip_") as tmp:
            tmp_dir = Path(tmp)
            bad_zip = tmp_dir / "evil.zip"
            out_dir = tmp_dir / "extract"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escaped.txt", "pwned")
                zf.writestr("safe.txt", "hello")
            texts, _atts, _title = _extract_wechat_zip(bad_zip, out_dir)
            self.assertFalse((tmp_dir / "escaped.txt").exists())
            self.assertTrue((out_dir / "safe.txt").exists())
            self.assertIn("hello", texts)


class MobileServerV32Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="v32_mobile_")
        self.tmp_dir = Path(self._tmp.name)
        self.store = InboxStore(db_path=self.tmp_dir / "inbox.db")
        self.token = "v32-test-token-999"
        self.server = create_mobile_server(
            store=self.store,
            host="127.0.0.1",
            port=0,
            token=self.token,
        )
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()
        self._conn: http.client.HTTPConnection | None = None

    def tearDown(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2)
        self._tmp.cleanup()

    def _connect_with_retry(self, *, timeout: float = 5.0) -> http.client.HTTPConnection:
        last_exc: OSError | None = None
        for attempt in range(4):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
            try:
                conn.connect()
                return conn
            except OSError as exc:
                conn.close()
                last_exc = exc
                is_addr_in_use = exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10048
                if not is_addr_in_use or attempt == 3:
                    raise
                time.sleep(0.05 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    def _req(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        hdrs = {"Authorization": f"Bearer {self.token}"}
        if headers:
            hdrs.update(headers)
        for attempt in range(2):
            if self._conn is None:
                self._conn = self._connect_with_retry(timeout=5.0)
            try:
                self._conn.request(method, path, body=body, headers=hdrs)
                resp = self._conn.getresponse()
                raw = resp.read()
                resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
                if resp.will_close:
                    self._conn.close()
                    self._conn = None
                return resp.status, resp_hdrs, raw
            except (http.client.HTTPException, OSError):
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                if attempt == 1:
                    raise
                time.sleep(0.05)
        raise RuntimeError("unreachable")

    def test_etag_304_gzip_patch_restore_bulk_toggle_and_sse(self) -> None:
        t1, _ = self.store.add_task(title="移动端测试待办一", detail="详细描述信息用于超过 gzip 最小压缩阈值" * 4, source_platform="wechat")
        t2, _ = self.store.add_task(title="移动端测试待办二", detail="企业微信群组同步任务详细说明字段内容" * 4, source_platform="wecom")
        for idx in range(4):
            self.store.add_task(title=f"移动端扩展测试任务 #{idx}", detail="用于触发大于 1KB 响应体启用 gzip 压缩", source_platform="qq")

        # 1. GET /api/tasks with gzip -> 200 + ETag + valid gzip JSON
        st, hdrs, raw = self._req("GET", "/api/tasks", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("content-encoding"), "gzip")
        etag = hdrs.get("etag", "")
        self.assertTrue(etag)
        payload = json.loads(gzip.decompress(raw).decode("utf-8"))
        self.assertEqual(len(payload["tasks"]), 6)
        self.assertEqual(payload["platform_counts"]["wecom"], 1)

        # 2. Conditional GET with If-None-Match -> 304 Not Modified
        st304, _, raw304 = self._req("GET", "/api/tasks", headers={"If-None-Match": etag})
        self.assertEqual(st304, 304)
        self.assertEqual(raw304, b"")

        # 3. PATCH /api/tasks/<id> -> updates task & changes ETag
        patch_body = json.dumps(
            {"title": "已修改移动端待办一", "priority": "high", "deadline": "明天 12:00", "source_platform": "qq"}
        ).encode("utf-8")
        st_p, _, raw_p = self._req(
            "PATCH", f"/api/tasks/{t1.id}", body=patch_body, headers={"Content-Type": "application/json"}
        )
        self.assertEqual(st_p, 200)
        patched = json.loads(raw_p.decode("utf-8"))["task"]
        self.assertEqual(patched["title"], "已修改移动端待办一")
        self.assertEqual(patched["source_platform"], "qq")

        st2, hdrs2, _ = self._req("GET", "/api/tasks", headers={"If-None-Match": etag})
        self.assertEqual(st2, 200)
        self.assertNotEqual(hdrs2.get("etag"), etag)

        # 4. POST /api/tasks/bulk-toggle
        st_bt, _, raw_bt = self._req(
            "POST",
            "/api/tasks/bulk-toggle",
            body=json.dumps({"ids": [t1.id, t2.id], "done": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_bt, 200)
        self.assertEqual(json.loads(raw_bt.decode("utf-8"))["changed"], 2)

        # 5. DELETE + POST /api/tasks/restore
        snap = self.store.get_task(t2.id)
        assert snap is not None
        snap_dict = snap.to_dict()
        st_d, _, _ = self._req("DELETE", f"/api/tasks/{t2.id}")
        self.assertEqual(st_d, 200)
        st_r, _, raw_r = self._req(
            "POST",
            "/api/tasks/restore",
            body=json.dumps({"task": snap_dict}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_r, 200)
        self.assertEqual(json.loads(raw_r.decode("utf-8"))["task"]["title"], snap_dict["title"])

        # 6. Chat endpoints remain strictly isolated (404)
        st_iso, _, _ = self._req("GET", "/api/messages")
        self.assertEqual(st_iso, 404)

        # 7. SSE /api/events sends initial rev frame immediately on authenticated stream
        conn = self._connect_with_retry(timeout=3.0)
        try:
            conn.request("GET", "/api/events", headers={"Authorization": f"Bearer {self.token}"})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))
            first_line = resp.fp.readline().decode("utf-8", errors="ignore")
            self.assertIn("event: rev", first_line)
        finally:
            conn.close()

    def test_rate_limiter_bounded_capacity(self) -> None:
        rl = _RateLimiter(max_failures=3, window_sec=60, max_keys=10)
        for i in range(25):
            rl.record_failure(f"10.0.0.{i}")
        self.assertLessEqual(len(rl._hits), 10)


class DesktopProductivityV32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_smart_buckets_undo_batch_complete_dialogs_and_card_pool_reuse(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v32_ui_") as tmp:
            tmp_dir = Path(tmp)
            store = InboxStore(db_path=tmp_dir / "inbox.db")
            t_today, _ = store.add_task(title="今日截止任务", deadline="今天 23:59", priority="high", source_platform="wechat")
            t_undated, _ = store.add_task(title="无日期常规任务", deadline="", priority="normal", source_platform="qq")
            t_overdue, _ = store.add_task(title="历史逾期任务", deadline="2025-01-01 12:00", priority="normal", source_platform="wecom")

            ctrl = DesktopTodoController(
                store=store,
                worker_config_path=tmp_dir / "worker.json",
                hybrid_config_path=tmp_dir / "hybrid.json",
            )
            try:
                win = ctrl.main_window
                # Verify card pool reuse on unchanged refresh
                cards_before = {
                    win._m_list_lay.itemAt(i).widget().task.id: id(win._m_list_lay.itemAt(i).widget())
                    for i in range(win._m_list_lay.count())
                    if isinstance(win._m_list_lay.itemAt(i).widget(), TaskCardWidget)
                }
                self.assertEqual(len(cards_before), 3)
                ctrl.refresh_all()
                cards_after = {
                    win._m_list_lay.itemAt(i).widget().task.id: id(win._m_list_lay.itemAt(i).widget())
                    for i in range(win._m_list_lay.count())
                    if isinstance(win._m_list_lay.itemAt(i).widget(), TaskCardWidget)
                }
                self.assertEqual(cards_before, cards_after)

                # Mutate 1 task -> other 2 cards keep exact same Qt widget instances
                store.update_task(t_today.id, title="今日截止任务(已改)")
                ctrl.refresh_all()
                cards_after_edit = {
                    win._m_list_lay.itemAt(i).widget().task.id: id(win._m_list_lay.itemAt(i).widget())
                    for i in range(win._m_list_lay.count())
                    if isinstance(win._m_list_lay.itemAt(i).widget(), TaskCardWidget)
                }
                self.assertNotEqual(cards_after_edit[t_today.id], cards_before[t_today.id])
                self.assertEqual(cards_after_edit[t_undated.id], cards_before[t_undated.id])
                self.assertEqual(cards_after_edit[t_overdue.id], cards_before[t_overdue.id])

                # Smart Time Buckets
                win._set_smart_bucket("undated")
                self.assertEqual([t.id for t in win._last_visible_tasks], [t_undated.id])
                win._set_smart_bucket("overdue")
                self.assertEqual([t.id for t in win._last_visible_tasks], [t_overdue.id])
                win._set_smart_bucket("all")
                self.assertEqual(len(win._last_visible_tasks), 3)

                # Delete + Ctrl+Z Undo restores task cleanly
                win._on_delete(t_undated.id)
                self.assertIsNone(store.get_task(t_undated.id))
                self.assertFalse(win._undo_banner.isHidden())
                self.assertTrue(win.undo_last_action())
                self.assertTrue(any(t.title == "无日期常规任务" for t in store.list_tasks(include_done=True)))
                self.assertTrue(win._undo_banner.isHidden())

                # Batch Complete + Undo reverts all toggled items
                done_count = win._batch_complete_visible()
                self.assertEqual(done_count, 3)
                self.assertEqual(len(store.list_tasks(status="todo")), 0)
                self.assertTrue(win.undo_last_action())
                self.assertEqual(len(store.list_tasks(status="todo")), 3)

                # TaskEditDialog values extraction
                dlg_edit = TaskEditDialog(t_overdue, parent=win)
                dlg_edit._title.setText("修改后的逾期任务")
                self.assertEqual(dlg_edit.values()["title"], "修改后的逾期任务")
                dlg_edit.close()

                # CommandPaletteDialog filtering & trigger
                fired: list[str] = []
                pal = CommandPaletteDialog(
                    [
                        ("🎨 切换皮肤：企微靛蓝", "theme wecom", lambda: fired.append("wecom")),
                        ("⚡ 立即三端同步", "sync patrol", lambda: fired.append("sync")),
                    ],
                    parent=win,
                )
                pal._input.setText("同步")
                self.assertEqual(pal._list.count(), 1)
                pal._trigger_current()
                self.assertIsNotNone(pal.selected_callback)
                pal.selected_callback()
                self.assertEqual(fired, ["sync"])
                pal.close()
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()
                self.app.processEvents()


class WeChat42CompatibilityTests(unittest.TestCase):
    def test_detect_newest_version_subdir_and_account_activity_score(self) -> None:
        from bridge.agents.detector import _detect_newest_version_subdir
        from bridge.wechat_db_client import _account_activity_score

        with tempfile.TemporaryDirectory(prefix="v32_wx42_") as tmp:
            root = Path(tmp)
            inst = root / "Weixin"
            (inst / "4.1.10.53").mkdir(parents=True)
            (inst / "4.2.1.11").mkdir(parents=True)
            (inst / "plugins").mkdir(parents=True)
            self.assertEqual(_detect_newest_version_subdir(inst), "4.2.1.11")

            # Simulate NTFS pitfall: dormant account has newer db_storage folder,
            # while active account has newer message/message_0.db-wal & larger DB.
            acc_active = root / "wxid_active_52c6" / "db_storage"
            acc_dormant = root / "wxid_dormant_8042" / "db_storage"
            (acc_active / "message").mkdir(parents=True)
            (acc_dormant / "message").mkdir(parents=True)

            active_db = acc_active / "message" / "message_0.db"
            active_wal = acc_active / "message" / "message_0.db-wal"
            dormant_db = acc_dormant / "message" / "message_0.db"
            active_db.write_bytes(b"A" * 65536)
            active_wal.write_bytes(b"W" * 4096)
            dormant_db.write_bytes(b"D" * 1024)

            now = time.time()
            os.utime(dormant_db, (now - 86400 * 10, now - 86400 * 10))
            os.utime(active_db, (now - 60, now - 60))
            os.utime(active_wal, (now - 10, now - 10))
            # Make dormant parent folder appear newer than active parent folder
            os.utime(acc_active, (now - 86400 * 30, now - 86400 * 30))
            os.utime(acc_dormant, (now - 3600, now - 3600))

            s_active = _account_activity_score(acc_active)
            s_dormant = _account_activity_score(acc_dormant)
            self.assertGreater(s_active, s_dormant)
            self.assertEqual(s_active[1], 65536)

    def test_extract_key_v3_reuses_existing_and_derives_from_passphrase(self) -> None:
        import hmac as _hmac
        import importlib.util
        import struct

        script_path = (
            Path(__file__).resolve().parent.parent
            / "third_party"
            / "wechat-cli"
            / "python"
            / "extract_key_v3.py"
        )
        spec = importlib.util.spec_from_file_location("extract_key_v3_testmod", script_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # Build a valid synthetic SQLCipher 4 page1 (4096 bytes) derived from a 64-hex master passphrase
        passphrase_hex = "11" * 32
        salt = bytes.fromhex("a1b2c3d4e5f60718293a4b5c6d7e8f90")
        enc_key = hashlib.pbkdf2_hmac("sha512", bytes.fromhex(passphrase_hex), salt, 256000, dklen=32)
        mac_salt = bytes(b ^ 0x3A for b in salt)
        mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=32)
        body = bytes(4096 - 16 - 80)
        iv = bytes(16)
        hm = _hmac.new(mac_key, body + iv, hashlib.sha512)
        hm.update(struct.pack("<I", 1))
        page1 = salt + body + iv + hm.digest()
        self.assertEqual(len(page1), 4096)
        self.assertTrue(mod.verify_enc_key(enc_key, page1))

        db_files = [("message/message_0.db", "fake", 4096, salt.hex(), page1)]
        salt_to_dbs = {salt.hex(): ["message/message_0.db"]}

        # 1) Passphrase derivation recovers enc_key cleanly
        km1: dict[str, str] = {}
        rem1 = {salt.hex()}
        derived = mod.try_derive_from_passphrase(passphrase_hex, db_files, salt_to_dbs, km1, rem1)
        self.assertEqual(derived, 1)
        self.assertEqual(km1[salt.hex()], enc_key.hex())
        self.assertEqual(rem1, set())

        # 2) Existing all_keys.json reuse verifies & recovers enc_key without memory scan
        with tempfile.TemporaryDirectory(prefix="v32_keys_") as tmp:
            kf = Path(tmp) / "all_keys.json"
            kf.write_text(
                json.dumps({"message/message_0.db": {"enc_key": enc_key.hex(), "salt": salt.hex()}}),
                encoding="utf-8",
            )
            km2: dict[str, str] = {}
            rem2 = {salt.hex()}
            reused = mod.try_reuse_existing_keys(str(kf), db_files, salt_to_dbs, km2, rem2)
            self.assertEqual(reused, 1)
            self.assertEqual(km2[salt.hex()], enc_key.hex())
            self.assertEqual(rem2, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
