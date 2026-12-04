"""Unit & integration tests for multi-platform InboxStore migration & hybrid WeChat+QQ worker."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bridge.hybrid_worker import (
    load_or_create_hybrid_config,
    run_hybrid_cycle,
    save_hybrid_config,
)
from bridge.storage import InboxStore
from qq_todo.qq_protobuf import encode_simple_pb40800
from qq_todo.qq_source import QQSourceManager
from qq_todo.storage import TodoStore as QQTodoStore


def _build_plain_qq_db(path: Path, now_ts: int) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE group_msg_table(
            [40001] INTEGER PRIMARY KEY, [40011] INTEGER, [40013] INTEGER,
            [40030] INTEGER, [40033] INTEGER, [40050] INTEGER,
            [40600] BLOB, [40800] BLOB);
        CREATE TABLE group_info([group_id] TEXT, [group_name] TEXT);
        CREATE TABLE profile_info([uin] TEXT, [nick] TEXT);
        """
    )
    conn.execute("INSERT INTO group_info VALUES(?, ?)", ("700100200", "软工2301班通知群"))
    conn.execute("INSERT INTO profile_info VALUES(?, ?)", ("10001", "辅导员李老师"))
    conn.execute("INSERT INTO profile_info VALUES(?, ?)", ("10002", "同学甲"))
    rows = [
        (
            1,
            700100200,
            10001,
            now_ts - 300,
            None,
            encode_simple_pb40800("@全体成员 本周五 18:00 前提交软件工程实验报告"),
        ),
        (
            2,
            700100200,
            10002,
            now_ts - 240,
            None,
            encode_simple_pb40800("收到"),
        ),
        (
            3,
            700100200,
            10002,
            now_ts - 180,
            None,
            encode_simple_pb40800("+1"),
        ),
    ]
    for r in rows:
        conn.execute(
            "INSERT INTO group_msg_table([40001],[40030],[40033],[40050],[40600],[40800]) VALUES(?,?,?,?,?,?)",
            r,
        )
    conn.commit()
    conn.close()


class StorageMultiPlatformTests(unittest.TestCase):
    def test_legacy_schema_migration_and_backfill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy_inbox.db"
            # Build old `tasks` table WITHOUT `source_platform`
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    owner TEXT NOT NULL DEFAULT '',
                    deadline TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    status TEXT NOT NULL DEFAULT 'todo',
                    source_bundle_id TEXT NOT NULL DEFAULT '',
                    source_title TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO tasks (title, source_bundle_id, source_title, fingerprint, created_at)
                VALUES
                    ('微信课程群作业', 'wx:bundle1', '高数课程群', 'fp1', '2026-12-01 09:00:00'),
                    ('QQ实验报告提交', 'qq:700100', '软工群', 'fp2', '2026-12-01 09:05:00'),
                    ('QQ班群签到通知', '', 'QQ · 2301班', 'fp3', '2026-12-01 09:10:00'),
                    ('手动待办A', 'manual', '我的计划', 'fp4', '2026-12-01 09:15:00'),
                    ('手动待办B', '', '', 'fp5', '2026-12-01 09:20:00'),
                    ('手动待办C', '', '手动新建', 'fp6', '2026-12-01 09:25:00');
                """
            )
            conn.commit()
            conn.close()

            store = InboxStore(db_path=db_path)
            tasks = {t.title: t for t in store.list_tasks(include_done=True)}
            self.assertEqual(tasks["微信课程群作业"].source_platform, "wechat")
            self.assertEqual(tasks["QQ实验报告提交"].source_platform, "qq")
            self.assertEqual(tasks["QQ班群签到通知"].source_platform, "qq")
            self.assertEqual(tasks["手动待办A"].source_platform, "manual")
            self.assertEqual(tasks["手动待办B"].source_platform, "manual")
            self.assertEqual(tasks["手动待办C"].source_platform, "manual")

            counts = store.count_tasks_by_platform(status="todo")
            self.assertEqual(counts, {"all": 6, "wechat": 1, "qq": 2, "manual": 3})

            # Filtering by platform and status
            qq_only = store.list_tasks(status="todo", source_platform="qq")
            self.assertEqual(len(qq_only), 2)
            all_tasks = store.list_tasks(status="todo", source_platform="all")
            self.assertEqual(len(all_tasks), 6)

    def test_add_task_platform_inference_and_import_from_qq_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = InboxStore(db_path=root / "inbox.db")

            t_wx, c1 = store.add_task(title="提交微信群周报", source_title="研发群")
            t_qq, c2 = store.add_task(
                title="QQ群填表问卷",
                source_bundle_id="qq:998877",
                source_title="QQ · 通知群",
            )
            t_man, c3 = store.add_task(title="个人复盘总结", source_title="手动新建")
            self.assertTrue(c1 and c2 and c3)
            self.assertEqual(t_wx.source_platform, "wechat")
            self.assertEqual(t_qq.source_platform, "qq")
            self.assertEqual(t_man.source_platform, "manual")

            # Build standalone qq_todo DB with 1 duplicate, 1 new pending, 1 new done
            qq_db = root / "qq_inbox.db"
            qq_store = QQTodoStore(db_path=qq_db)
            qq_store.upsert_ai_task(
                title="QQ群填表问卷",
                detail="已存在应去重",
                priority="high",
                source_type="qq_local_db",
                source_chat="通知群",
            )
            qq_store.upsert_ai_task(
                title="周五前提交算法实验报告",
                detail="发至学习委员邮箱",
                priority="high",
                due_text="2026-12-08 18:00",
                source_type="qq_local_db",
                source_chat="软工2301班",
            )
            done_item, _ = qq_store.upsert_ai_task(
                title="已完成校园跑打卡",
                priority="low",
                source_type="qq_onebot",
                source_chat="体育课群",
            )
            qq_store.set_task_status(done_item["id"], "done")

            imported1 = store.import_from_qq_store(qq_db)
            self.assertEqual(imported1, 2)
            # Second import must deduplicate cleanly
            imported2 = store.import_from_qq_store(qq_db)
            self.assertEqual(imported2, 0)

            all_qq = {t.title: t for t in store.list_tasks(include_done=True, source_platform="qq")}
            self.assertIn("周五前提交算法实验报告", all_qq)
            self.assertEqual(all_qq["周五前提交算法实验报告"].source_title, "QQ · 软工2301班")
            self.assertEqual(all_qq["周五前提交算法实验报告"].deadline, "2026-12-08 18:00")
            self.assertEqual(all_qq["已完成校园跑打卡"].status, "done")


class HybridWorkerTests(unittest.TestCase):
    def test_hybrid_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "hybrid_sources.json"
            cfg = load_or_create_hybrid_config(cfg_path)
            self.assertTrue(cfg["wechat_enabled"])
            self.assertTrue(cfg["qq_enabled"])
            self.assertEqual(cfg["qq_source_mode"], "auto")
            self.assertEqual(cfg["qq_onebot_url"], "http://127.0.0.1:3000")
            self.assertEqual(cfg["qq_max_groups"], 8)
            self.assertEqual(cfg["qq_lookback_hours"], 24)
            self.assertTrue(cfg["auto_check_updates"])

            cfg["qq_watch_groups"] = ["700100200", "软工2301班通知群"]
            cfg["qq_max_groups"] = 12
            save_hybrid_config(cfg, cfg_path)
            reloaded = load_or_create_hybrid_config(cfg_path)
            self.assertEqual(reloaded["qq_watch_groups"], ["700100200", "软工2301班通知群"])
            self.assertEqual(reloaded["qq_max_groups"], 12)

    def test_run_hybrid_cycle_with_local_qq_db_and_mocked_llm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now_ts = int(time.time())
            qq_db = root / "nt_msg_plain.db"
            _build_plain_qq_db(qq_db, now_ts)

            store = InboxStore(db_path=root / "inbox.db")
            wm_path = root / "qq_hybrid_watermarks.json"
            hybrid_cfg = {
                "wechat_enabled": True,
                "qq_enabled": True,
                "qq_source_mode": "local_db",
                "qq_db_path": str(qq_db),
                "qq_db_key": "",
                "qq_watch_groups": [],
                "qq_max_groups": 8,
                "qq_lookback_hours": 24,
            }
            worker_cfg = {
                "enabled": True,
                "backend": "openai_compatible",
                "api_base_url": "http://127.0.0.1:19999/v1",
                "api_model": "mock-model",
                "api_key": "test-key",
            }

            def fake_wechat_runner(cfg, *, store, **kwargs):
                store.add_task(
                    title="周四下午2点参加产品评审会",
                    detail="来自微信核心产品群",
                    deadline="周四 14:00",
                    priority="high",
                    source_bundle_id="wx:123",
                    source_title="核心产品群",
                    source_platform="wechat",
                )
                return {"ok": True, "added_count": 1, "completed_count": 0}

            llm_calls: list[str] = []

            def fake_chat_json(settings, sys_prompt, user_prompt, **kwargs):
                llm_calls.append(user_prompt)
                return {
                    "tasks": [
                        {
                            "title": "本周五18:00前提交软件工程实验报告",
                            "detail": "辅导员李老师要求本周五18:00前提交",
                            "due_text": "本周五 18:00",
                            "priority": "high",
                            "category": "课程作业",
                        }
                    ]
                }

            with patch("bridge.llm_client.chat_json_completion", side_effect=fake_chat_json):
                res = run_hybrid_cycle(
                    store=store,
                    sources=("wechat", "qq"),
                    force=True,
                    worker_cfg=worker_cfg,
                    hybrid_cfg=hybrid_cfg,
                    qq_watermarks_path=wm_path,
                    wechat_runner=fake_wechat_runner,
                )

            self.assertTrue(res["ok"], res)
            self.assertFalse(res["partial_failure"])
            self.assertEqual(res["added_count"], 2)
            self.assertEqual(res["wechat_added"], 1)
            self.assertEqual(res["qq_added"], 1)
            self.assertEqual(len(llm_calls), 1)
            self.assertTrue(wm_path.is_file())
            self.assertGreaterEqual(res["qq"]["filtered_noise_count"], 2)

            qq_tasks = store.list_tasks(status="todo", source_platform="qq")
            self.assertEqual(len(qq_tasks), 1)
            self.assertEqual(qq_tasks[0].source_platform, "qq")
            self.assertEqual(qq_tasks[0].source_bundle_id, "qq:700100200")
            self.assertEqual(qq_tasks[0].source_title, "QQ · 软工2301班通知群")

            wx_tasks = store.list_tasks(status="todo", source_platform="wechat")
            self.assertEqual(len(wx_tasks), 1)

            # Second cycle with watermark advanced should fetch no new QQ msgs -> 0 new tasks
            with patch("bridge.llm_client.chat_json_completion", side_effect=fake_chat_json):
                res2 = run_hybrid_cycle(
                    store=store,
                    sources=("qq",),
                    force=True,
                    worker_cfg=worker_cfg,
                    hybrid_cfg=hybrid_cfg,
                    qq_watermarks_path=wm_path,
                )
            self.assertTrue(res2["ok"])
            self.assertEqual(res2["qq_added"], 0)
            self.assertEqual(len(llm_calls), 1)

            # Mark QQ task done & force lookback rescan -> must NEVER reopen completed task!
            store.toggle_task(qq_tasks[0].id, True)
            with patch("bridge.llm_client.chat_json_completion", side_effect=fake_chat_json):
                res3 = run_hybrid_cycle(
                    store=store,
                    sources=("qq",),
                    force=True,
                    worker_cfg=worker_cfg,
                    hybrid_cfg=hybrid_cfg,
                    qq_watermarks_path=wm_path,
                    lookback_hours=24,
                )
            self.assertTrue(res3["ok"])
            self.assertEqual(res3["qq_added"], 0)
            self.assertEqual(len(store.list_tasks(status="todo", source_platform="qq")), 0)
            self.assertEqual(len(store.list_tasks(status="done", source_platform="qq")), 1)

    def test_partial_failure_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now_ts = int(time.time())
            qq_db = root / "nt_msg_plain.db"
            _build_plain_qq_db(qq_db, now_ts)
            store = InboxStore(db_path=root / "inbox.db")

            worker_cfg = {
                "enabled": True,
                "backend": "openai_compatible",
                "api_base_url": "http://127.0.0.1:19999/v1",
                "api_model": "mock-model",
                "api_key": "test-key",
            }
            hybrid_cfg = {
                "wechat_enabled": True,
                "qq_enabled": True,
                "qq_source_mode": "local_db",
                "qq_db_path": str(qq_db),
            }

            # Case 1: WeChat offline, QQ healthy -> QQ still succeeds!
            def offline_wechat(cfg, *, store, **kwargs):
                return {"ok": False, "error": "wechat-cli 5200 离线"}

            with patch(
                "bridge.llm_client.chat_json_completion",
                return_value={
                    "tasks": [
                        {
                            "title": "提交软工实验报告",
                            "detail": "周五截止",
                            "due_text": "周五 18:00",
                            "priority": "high",
                        }
                    ]
                },
            ):
                res1 = run_hybrid_cycle(
                    store=store,
                    sources=("wechat", "qq"),
                    worker_cfg=worker_cfg,
                    hybrid_cfg=hybrid_cfg,
                    qq_watermarks_path=root / "wm1.json",
                    wechat_runner=offline_wechat,
                )
            self.assertTrue(res1["ok"], res1)
            self.assertTrue(res1["partial_failure"])
            self.assertFalse(res1["wechat"]["ok"])
            self.assertTrue(res1["qq"]["ok"])
            self.assertEqual(res1["qq_added"], 1)

            # Case 2: QQ broken, WeChat healthy -> WeChat still succeeds!
            class BrokenQQManager:
                mode = "local_db"

                def fetch_recent_messages(self, since_ts: int, limit: int = 500):
                    raise RuntimeError("nt_msg.db 被锁定或密钥无效")

            def healthy_wechat(cfg, *, store, **kwargs):
                store.add_task(
                    title="回复导师邮件",
                    source_title="实验室群",
                    source_platform="wechat",
                )
                return {"ok": True, "added_count": 1, "completed_count": 0}

            res2 = run_hybrid_cycle(
                store=store,
                sources=("wechat", "qq"),
                worker_cfg=worker_cfg,
                hybrid_cfg=hybrid_cfg,
                qq_manager=BrokenQQManager(),
                qq_watermarks_path=root / "wm2.json",
                wechat_runner=healthy_wechat,
            )
            self.assertTrue(res2["ok"], res2)
            self.assertTrue(res2["partial_failure"])
            self.assertTrue(res2["wechat"]["ok"])
            self.assertFalse(res2["qq"]["ok"])
            self.assertEqual(res2["wechat_added"], 1)

            # Case 3: Both offline -> overall ok=False
            res3 = run_hybrid_cycle(
                store=store,
                sources=("wechat", "qq"),
                worker_cfg=worker_cfg,
                hybrid_cfg=hybrid_cfg,
                qq_manager=BrokenQQManager(),
                qq_watermarks_path=root / "wm3.json",
                wechat_runner=offline_wechat,
            )
            self.assertFalse(res3["ok"])
            self.assertEqual(len(res3["errors"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
