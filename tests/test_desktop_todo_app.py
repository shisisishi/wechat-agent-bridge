"""Headless Qt smoke tests for DesktopTodoController, MainWindow, FloatingMiniWidget & Pill."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QLineEdit

from bridge.desktop_todo_app import (
    DesktopMainWindow,
    DesktopTodoController,
    FloatingMiniWidget,
    OBSIDIAN_QSS,
    THEME_OPTIONS,
    TaskCardWidget,
)
from bridge.storage import InboxStore


class DesktopTodoAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(OBSIDIAN_QSS)

    def test_controller_modes_and_live_task_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            store.add_task(
                title="准备周四小组 Presentation",
                detail="多放图表与案例",
                deadline="12月3日",
                priority="high",
                source_title="group name",
            )
            ctrl = DesktopTodoController(store=store)
            try:
                ctrl.show_both()
                self.assertEqual(ctrl.main_window._kpi_todo_val.text(), "1")
                self.assertEqual(ctrl.main_window._kpi_high_val.text(), "1")
                self.assertIn("1", ctrl.pill_widget._label.text())

                # Add task from floating widget -> immediately syncs to MainWindow + InboxStore
                ctrl.floating_widget._add_input.setText("晚饭后去操场跑步")
                ctrl.floating_widget._add_task()
                self.assertEqual(ctrl.main_window._kpi_todo_val.text(), "2")
                self.assertEqual(len(store.list_tasks(include_done=True)), 2)

                # Mark first task done -> KPI & progress ring update
                first_id = store.list_tasks(include_done=False)[0].id
                ctrl.floating_widget._on_toggle(first_id, True)
                self.assertEqual(ctrl.main_window._kpi_todo_val.text(), "1")
                self.assertEqual(ctrl.main_window._kpi_done_val.text(), "1")

                # Mode switching smoke check
                ctrl.show_pill()
                self.assertTrue(ctrl.pill_widget.isVisible())
                ctrl.show_floating()
                self.assertTrue(ctrl.floating_widget.isVisible())
                ctrl.show_main()
                self.assertTrue(ctrl.main_window.isVisible())
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

    def test_floating_widget_cards_never_clip_horizontally(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            store.add_task(
                title="下载《历年几何与代数B月考二(2017-2025)试题及答案》备考本周六月考",
                detail="老师11:59刚上传2017-2025历年月考真题及答案PDF和《5-1特征值与特征向量.PPT》；另注意课代表通知今日作业已提交",
                deadline="本周六（11月28日）月考前",
                priority="high",
                source_title="线性代数课程通知群",
            )
            ctrl = DesktopTodoController(store=store)
            try:
                ctrl.show_floating()
                self.app.processEvents()
                self.assertEqual(
                    ctrl.floating_widget._scroll.horizontalScrollBarPolicy(),
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                )
                self.assertEqual(
                    ctrl.main_window._scroll.horizontalScrollBarPolicy(),
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                )
                card = ctrl.floating_widget._list_lay.itemAt(0).widget()
                self.assertIsInstance(card, TaskCardWidget)
                viewport_w = ctrl.floating_widget._scroll.viewport().width()
                self.assertLessEqual(
                    card.minimumSizeHint().width(),
                    viewport_w,
                    f"Card min width {card.minimumSizeHint().width()} exceeds viewport {viewport_w}",
                )
                self.assertLessEqual(
                    ctrl.floating_widget._list_host.minimumSizeHint().width(),
                    viewport_w,
                )
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

    def test_chronological_lead_time_order(self) -> None:
        from datetime import date, timedelta

        later = date.today() + timedelta(days=5)
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            store.add_task(title="较晚的报告", deadline=f"{later.month}月{later.day}日", priority="high")
            store.add_task(title="明晚远程安装", deadline="明天 19:00", priority="high")
            store.add_task(title="明晚例会", deadline="明天晚上8:30", priority="high")
            ctrl = DesktopTodoController(store=store)
            try:
                ctrl.show_floating()
                self.app.processEvents()

                # Floating widget must sort strictly by time ascending (19:00 -> 20:30 -> +5d)
                titles = []
                for i in range(ctrl.floating_widget._list_lay.count() - 1):
                    w = ctrl.floating_widget._list_lay.itemAt(i).widget()
                    if isinstance(w, TaskCardWidget):
                        titles.append(w.task.title)
                self.assertEqual(titles, ["明晚远程安装", "明晚例会", "较晚的报告"])
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

    def test_floating_widget_resize_edges_zoom_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            store.add_task(
                title="提交年度项目总结报告（测试长标题在不同缩放与宽度下不裁剪）",
                detail="测试拖拽放大缩小与字号缩放时的完整排版与零横向裁剪",
                deadline="11月28日（明天）",
                priority="high",
                source_title="项目协作群",
            )
            state_file = Path(tmp) / "widget_ui_state.json"
            w = FloatingMiniWidget(store, state_path=state_file)
            try:
                w.refresh_view()
                w.show()
                self.app.processEvents()

                # Larger comfortable default size
                self.assertGreaterEqual(w.width(), 480)
                self.assertGreaterEqual(w.height(), 680)

                # 8-way edge & corner hit-testing
                self.assertEqual(w._hit_test_edges(QPoint(4, 4)), "TL")
                self.assertEqual(w._hit_test_edges(QPoint(w.width() - 4, w.height() - 4)), "BR")
                self.assertEqual(w._hit_test_edges(QPoint(w.width() - 4, w.height() // 2)), "R")
                self.assertEqual(w._hit_test_edges(QPoint(w.width() // 2, 4)), "T")
                self.assertEqual(w._hit_test_edges(QPoint(w.width() // 2, w.height() // 2)), "")

                # Programmatic drag-resize simulation on bottom-right corner
                start_w, start_h = w.width(), w.height()
                w._begin_resize("BR", QPoint(100, 100))
                w._apply_resize(QPoint(220, 180))
                self.assertEqual(w.width(), start_w + 120)
                self.assertEqual(w.height(), start_h + 80)
                w._resize_edges = ""
                w._save_ui_state()

                # Zoom in/out + zero horizontal clipping at multiple widths & scales
                w.set_zoom(1.2)
                self.assertEqual(w.get_zoom(), 1.2)
                self.assertEqual(w._zoom_lbl.text(), "120%")
                for test_w in (380, 500, 680):
                    w.resize(test_w, 640)
                    w.refresh_view()
                    self.app.processEvents()
                    card = w._list_lay.itemAt(0).widget()
                    self.assertIsInstance(card, TaskCardWidget)
                    viewport_w = w._scroll.viewport().width()
                    self.assertLessEqual(card.minimumSizeHint().width(), viewport_w)

                # Size preset cycling
                w.cycle_size_preset()
                self.assertTrue(state_file.is_file())
                saved_w, saved_h, saved_zoom = w.width(), w.height(), w.get_zoom()
            finally:
                w.close()

            # Re-open widget -> must restore persisted width, height & zoom
            w2 = FloatingMiniWidget(store, state_path=state_file)
            try:
                self.assertEqual(w2.width(), saved_w)
                self.assertEqual(w2.height(), saved_h)
                self.assertAlmostEqual(w2.get_zoom(), saved_zoom, places=2)
            finally:
                w2.close()

    def test_offscreen_corner_position_clamped_and_recenter(self) -> None:
        from PySide6.QtCore import QRect

        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            state_file = Path(tmp) / "widget_ui_state.json"
            state_file.write_text('{"width": 680, "height": 860, "x": 1650, "y": 980, "zoom": 1.0}', encoding="utf-8")
            w = FloatingMiniWidget(store, state_path=state_file)
            try:
                screen_geo = QRect(0, 0, 1707, 1020)
                w.restore_saved_position(screen_geo)
                # Must stay comfortably inside screen with safe margins (never stuck at bottom-right corner)
                self.assertLessEqual(w.x() + w.width(), screen_geo.right() - 30)
                self.assertLessEqual(w.y() + w.height(), screen_geo.bottom() - 30)
                self.assertGreaterEqual(w.x(), 30)
                self.assertGreaterEqual(w.y(), 30)
            finally:
                w.close()

            ctrl = DesktopTodoController(store=store)
            try:
                ctrl.recenter_windows()
                self.assertTrue(ctrl.main_window.isVisible())
                self.assertTrue(ctrl.floating_widget.isVisible())
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

    def test_ai_provider_switching_presets_and_draft_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            cfg_path = Path(tmp) / "auto_worker.json"
            win = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                win._load_worker_cfg(force=True)
                self.assertEqual(win._selected_backend(), "ollama")
                self.assertIn("🔒", win._cfg_privacy_lbl.text())
                self.assertFalse(win._cfg_api_key.isEnabled())
                win._cfg_model.setText("qwen3:8b")

                # Switch to DeepSeek -> cloud privacy hint, default URL/model, API key enabled
                win._select_backend("deepseek")
                self.assertEqual(win._selected_backend(), "deepseek")
                self.assertEqual(win._cfg_base_url.text(), "https://api.deepseek.com/v1")
                self.assertEqual(win._cfg_model.text(), "deepseek-chat")
                self.assertTrue(win._cfg_api_key.isEnabled())
                self.assertIn("☁️", win._cfg_privacy_lbl.text())
                win._cfg_api_key.setText("key-draft-deepseek-999")
                win._cfg_model.setText("deepseek-reasoner")

                # Switch to Local OpenAI (LM Studio / vLLM)
                win._select_backend("local_openai")
                self.assertEqual(win._selected_backend(), "local_openai")
                self.assertEqual(win._cfg_base_url.text(), "http://127.0.0.1:1234/v1")
                self.assertIn("🔒", win._cfg_privacy_lbl.text())
                win._cfg_base_url.setText("http://127.0.0.1:8000/v1")

                # Switch to Custom OpenAI-compatible API
                win._select_backend("openai_compatible")
                self.assertEqual(win._selected_backend(), "openai_compatible")
                self.assertEqual(win._cfg_base_url.text(), "https://api.openai.com/v1")
                self.assertIn("☁️", win._cfg_privacy_lbl.text())

                # Switch back -> unsaved per-provider edits must be preserved
                win._select_backend("deepseek")
                self.assertEqual(win._cfg_api_key.text(), "key-draft-deepseek-999")
                self.assertEqual(win._cfg_model.text(), "deepseek-reasoner")
                win._select_backend("local_openai")
                self.assertEqual(win._cfg_base_url.text(), "http://127.0.0.1:8000/v1")
                win._select_backend("ollama")
                self.assertEqual(win._cfg_model.text(), "qwen3:8b")
            finally:
                win.close()

    def test_save_and_reload_deepseek_config_preserves_unrelated_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            cfg_path = Path(tmp) / "auto_worker.json"
            cfg_path.write_text(
                json.dumps({"backend": "ollama", "quiet_hours_start": 22, "custom_note": "keep-me"}),
                encoding="utf-8",
            )
            win = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                win._load_worker_cfg(force=True)
                win._select_backend("deepseek")
                win._cfg_base_url.setText("https://api.deepseek.com/v1")
                win._cfg_model.setText("deepseek-reasoner")
                win._cfg_api_key.setText("key-live-test-key-42")
                self.assertEqual(win._cfg_api_key.echoMode(), QLineEdit.EchoMode.Password)
                win._cfg_key_toggle_btn.click()
                self.assertEqual(win._cfg_api_key.echoMode(), QLineEdit.EchoMode.Normal)

                with patch("bridge.desktop_todo_app._check_local_http", return_value=False):
                    win._save_worker_cfg()

                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["backend"], "deepseek")
                self.assertEqual(saved["deepseek_url"], "https://api.deepseek.com/v1")
                self.assertEqual(saved["deepseek_model"], "deepseek-reasoner")
                self.assertEqual(saved["deepseek_api_key"], "key-live-test-key-42")
                self.assertEqual(saved["api_base_url"], "https://api.deepseek.com/v1")
                self.assertEqual(saved["api_model"], "deepseek-reasoner")
                self.assertEqual(saved["api_key"], "key-live-test-key-42")
                self.assertEqual(saved["custom_note"], "keep-me")
                self.assertEqual(saved["quiet_hours_start"], 22)
            finally:
                win.close()

            win2 = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                with patch("bridge.desktop_todo_app._check_local_http", return_value=False):
                    win2._switch_tab(1)
                self.assertEqual(win2._selected_backend(), "deepseek")
                self.assertEqual(win2._cfg_base_url.text(), "https://api.deepseek.com/v1")
                self.assertEqual(win2._cfg_model.text(), "deepseek-reasoner")
                self.assertEqual(win2._cfg_api_key.text(), "key-live-test-key-42")
                self.assertIn("DeepSeek API (deepseek-reasoner)", win2._svc_status_lbl.text())
                self.assertIn("已配置密钥", win2._svc_status_lbl.text())
            finally:
                win2.close()

    def test_save_and_reload_local_openai_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            cfg_path = Path(tmp) / "auto_worker.json"
            win = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                win._load_worker_cfg(force=True)
                win._select_backend("local_openai")
                win._cfg_base_url.setText("http://127.0.0.1:1234/v1")
                win._cfg_model.setText("qwen3-8b")
                win._cfg_api_key.setText("")
                with patch("bridge.desktop_todo_app._check_local_http", return_value=False):
                    win._save_worker_cfg()
            finally:
                win.close()

            win2 = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                with patch("bridge.desktop_todo_app._check_local_http", return_value=False):
                    win2._switch_tab(1)
                self.assertEqual(win2._selected_backend(), "local_openai")
                self.assertEqual(win2._cfg_base_url.text(), "http://127.0.0.1:1234/v1")
                self.assertEqual(win2._cfg_model.text(), "qwen3-8b")
                self.assertIn("本地 OpenAI (qwen3-8b)", win2._svc_status_lbl.text())
            finally:
                win2.close()

    def test_llm_connection_test_and_model_fetch_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            cfg_path = Path(tmp) / "auto_worker.json"
            win = DesktopMainWindow(store, worker_config_path=cfg_path)
            try:
                win._load_worker_cfg(force=True)
                win._select_backend("deepseek")
                win._cfg_api_key.setText("key-mock-key")

                fake_res = {
                    "ok": True,
                    "latency_ms": 142,
                    "message": "连接 DeepSeek 官方 API 成功",
                    "models": ["deepseek-chat", "deepseek-reasoner"],
                }
                with patch("bridge.desktop_todo_app.test_llm_connection", return_value=fake_res):
                    win._start_test_llm()
                    self.assertIsNotNone(win._llm_test_thread)
                    win._llm_test_thread.wait(3000)
                    self.app.processEvents()

                self.assertIn("✅ 连接成功（142ms）", win._cfg_msg.text())
                self.assertGreaterEqual(win._cfg_model_picker.findData("deepseek-reasoner"), 0)

                win._on_llm_test_finished({"ok": False, "latency_ms": 0, "message": "HTTP 401 无效密钥", "models": []})
                self.assertIn("❌ 连接失败", win._cfg_msg.text())
                self.assertIn("401", win._cfg_msg.text())

                win._on_llm_models_finished({"ok": True, "models": ["model-alpha", "model-beta"], "error": ""})
                self.assertIn("2 个可用模型", win._cfg_msg.text())
                idx = win._cfg_model_picker.findData("model-beta")
                self.assertGreater(idx, 0)
                win._on_model_picker_activated(idx)
                self.assertEqual(win._cfg_model.text(), "model-beta")
            finally:
                win.close()

    def test_pure_todo_two_tab_layout_and_four_skins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = InboxStore(db_path=Path(tmp) / "inbox.db")
            ctrl = DesktopTodoController(store=store)
            try:
                win = ctrl.main_window
                flt = ctrl.floating_widget
                win.show()
                flt.show()
                self.app.processEvents()

                # Clean 2-tab Pure-Todo Desktop Studio: Tab 0 = Daily To-Dos, Tab 1 = WeChat Sync & AI
                self.assertEqual(win._stack.currentIndex(), 0)
                self.assertEqual(win._stack.count(), 2)
                self.assertEqual(len(win._nav_btns), 2)
                for b in win._nav_btns:
                    self.assertFalse(b.isHidden())

                # Pure sidebar sync button and 4-skin theme selector must be visible & functional
                self.assertFalse(win._side_sync_btn.isHidden())
                self.assertEqual(win._theme_combo.count(), 4)
                self.assertEqual([tid for tid, _ in THEME_OPTIONS], ["obsidian", "porcelain", "aurora", "warm_paper"])

                for tid, _label in THEME_OPTIONS:
                    win.set_theme(tid)
                    self.assertEqual(win.current_theme(), tid)
                    self.assertTrue(bool(win.styleSheet()))
                    self.assertEqual(flt.styleSheet(), win.styleSheet())
                    self.assertEqual(ctrl.pill_widget._theme_id, tid)
                win.set_theme("obsidian")
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

    def test_mode_transitions_bidirectional_sync_and_hygiene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            store = InboxStore(db_path=tmp_dir / "inbox.db")
            state_file = tmp_dir / "widget_ui_state.json"

            ctrl = DesktopTodoController(store=store)
            try:
                win = ctrl.main_window
                flt = ctrl.floating_widget
                pill = ctrl.pill_widget

                # Mode transitions: desktop -> floating -> edge_pill -> floating -> desktop
                ctrl.show_main()
                self.assertTrue(win.isVisible())
                self.assertFalse(pill.isVisible())

                ctrl.show_floating()
                self.assertTrue(flt.isVisible())
                self.assertTrue(bool(flt.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

                ctrl.show_pill()
                self.assertTrue(pill.isVisible())
                self.assertFalse(flt.isVisible())
                self.assertTrue(bool(pill.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))

                ctrl.show_floating()
                self.assertTrue(flt.isVisible())
                self.assertFalse(pill.isVisible())

                ctrl.show_main()
                self.assertTrue(win.isVisible())

                # Persist theme + zoom + size together without clobbering theme
                win.set_theme("porcelain")
                flt.resize(520, 720)
                flt.set_zoom(1.1)
                saved = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["theme"], "porcelain")
                self.assertEqual(saved["width"], 520)
                self.assertEqual(saved["height"], 720)
                self.assertAlmostEqual(saved["zoom"], 1.1, places=2)

                # Bidirectional live sync: add in DesktopMainWindow -> visible in FloatingMiniWidget
                win._m_title.setText("主窗新增实验报告任务")
                win._m_deadline.setText("明天 20:00")
                win._m_prio.setCurrentText("高优")
                win._add_task()
                self.app.processEvents()
                flt_cards = [
                    flt._list_lay.itemAt(i).widget()
                    for i in range(flt._list_lay.count() - 1)
                    if isinstance(flt._list_lay.itemAt(i).widget(), TaskCardWidget)
                ]
                self.assertEqual([c.task.title for c in flt_cards], ["主窗新增实验报告任务"])

                # Add in FloatingMiniWidget -> visible in DesktopMainWindow
                flt._add_input.setText("浮窗新增复习计划")
                flt._add_task()
                self.app.processEvents()
                self.assertEqual(win._kpi_todo_val.text(), "2")
                self.assertIn("2", pill._label.text())

                # Check off first task in FloatingMiniWidget -> moves below pending & updates progress %
                flt._set_filter("all")
                win._set_filter("all")
                first_id = store.list_tasks(include_done=False)[0].id
                flt._on_toggle(first_id, True)
                self.app.processEvents()
                self.assertEqual(win._kpi_todo_val.text(), "1")
                self.assertEqual(win._kpi_done_val.text(), "1")
                self.assertEqual(win._kpi_ratio_lbl.text(), "1 / 2")
                self.assertIn("1/2", flt._sub_lbl.text())

                ordered_flt = [
                    flt._list_lay.itemAt(i).widget().task
                    for i in range(flt._list_lay.count() - 1)
                    if isinstance(flt._list_lay.itemAt(i).widget(), TaskCardWidget)
                ]
                self.assertEqual([t.status for t in ordered_flt], ["todo", "done"])

                # Uncheck, filters, search, sort, clear completed, zero horizontal clipping
                flt._on_toggle(first_id, False)
                self.assertEqual(win._kpi_todo_val.text(), "2")
                flt._on_toggle(first_id, True)
                for key, expected_n in (("todo", 1), ("high", 0), ("done", 1), ("all", 2)):
                    flt._set_filter(key)
                    cnt = sum(
                        1
                        for i in range(flt._list_lay.count() - 1)
                        if isinstance(flt._list_lay.itemAt(i).widget(), TaskCardWidget)
                    )
                    self.assertEqual(cnt, expected_n)

                win._m_search.setText("复习计划")
                win.refresh_view()
                self.assertEqual(
                    sum(
                        1
                        for i in range(win._m_list_lay.count() - 1)
                        if isinstance(win._m_list_lay.itemAt(i).widget(), TaskCardWidget)
                    ),
                    1,
                )
                win._m_search.setText("")
                win._m_sort.setCurrentIndex(1)
                win._m_sort.setCurrentIndex(0)

                for w_px in (380, 480):
                    flt._set_filter("all")
                    flt.resize(w_px, 660)
                    flt.refresh_view()
                    self.app.processEvents()
                    vp = flt._scroll.viewport().width()
                    for i in range(flt._list_lay.count() - 1):
                        card = flt._list_lay.itemAt(i).widget()
                        if isinstance(card, TaskCardWidget):
                            self.assertLessEqual(card.minimumSizeHint().width(), vp)

                flt._clear_done()
                self.assertEqual(win._kpi_done_val.text(), "0")
                self.assertEqual(len(store.list_tasks(include_done=True)), 1)

                # Tray menu check (if tray available): only core Pure-Todo actions exist
                if ctrl.tray is not None and ctrl.tray.contextMenu() is not None:
                    tray_texts = [a.text() for a in ctrl.tray.contextMenu().actions() if a.text()]
                    self.assertEqual(len(tray_texts), 7)
                    self.assertTrue(any("同步微信" in txt for txt in tray_texts))
            finally:
                ctrl._watch_timer.stop()
                ctrl._auto_patrol_timer.stop()
                ctrl.floating_widget.close()
                ctrl.main_window.close()
                ctrl.pill_widget.close()

            # Fresh controller must restore saved theme, size & zoom
            ctrl2 = DesktopTodoController(store=store)
            try:
                self.assertEqual(ctrl2.main_window.current_theme(), "porcelain")
                self.assertEqual(ctrl2.floating_widget._theme_id, "porcelain")
                self.assertEqual(ctrl2.pill_widget._theme_id, "porcelain")
                self.assertEqual(ctrl2.floating_widget.width(), 520)
                self.assertAlmostEqual(ctrl2.floating_widget.get_zoom(), 1.1, places=2)
            finally:
                ctrl2._watch_timer.stop()
                ctrl2._auto_patrol_timer.stop()
                ctrl2.floating_widget.close()
                ctrl2.main_window.close()
                ctrl2.pill_widget.close()

    def test_real_local_http_mock_llm_e2e_and_diagnostics(self) -> None:
        import socket
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from bridge.auto_todo_worker import run_single_cycle
        from bridge.llm_client import chat_json_completion, list_available_models, test_llm_connection

        state = {"mode": "ok", "hits": 0}

        class MockLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: object) -> None:
                return

            def _send(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                state["hits"] += 1
                if self.path.endswith("/models"):
                    if state["mode"] == "401":
                        self._send(401, {"error": {"message": "invalid api key"}})
                        return
                    self._send(200, {"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]})
                    return
                self._send(404, {"error": {"message": "not found"}})

            def do_POST(self) -> None:
                state["hits"] += 1
                length = int(self.headers.get("Content-Length", "0"))
                _body = self.rfile.read(length) if length else b"{}"
                mode = state["mode"]
                if mode == "401":
                    self._send(401, {"error": {"message": "Incorrect API key"}})
                    return
                if mode == "402":
                    self._send(402, {"error": {"message": "Insufficient Balance"}})
                    return
                if mode == "404":
                    self._send(404, {"error": {"message": "Model not found"}})
                    return
                content = (
                    '<think>分析群消息：班长要求明晚19点提交信号实验报告</think>'
                    '{"tasks":[{"title":"提交信号与系统实验报告","detail":"教学平台提交PDF",'
                    '"deadline":"明天 19:00","priority":"high"}]}'
                )
                self._send(
                    200,
                    {"id": "chatcmpl-mock", "choices": [{"message": {"role": "assistant", "content": content}}]},
                )

        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockLLMHandler)
        port = srv.server_address[1]
        t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
        t_srv.start()
        base_url = f"http://127.0.0.1:{port}/v1"

        try:
            settings = {
                "backend": "deepseek",
                "deepseek_url": base_url,
                "deepseek_model": "deepseek-reasoner",
                "deepseek_api_key": "key-secret-do-not-leak-9876",
            }
            # 1. GET /v1/models
            m_res = list_available_models(settings, timeout_sec=5.0)
            self.assertTrue(m_res["ok"])
            self.assertEqual(m_res["models"], ["deepseek-chat", "deepseek-reasoner"])
            self.assertGreaterEqual(state["hits"], 1)

            # 2. test_llm_connection() + chat_json_completion() with <think> strip
            c_res = test_llm_connection(settings, timeout_sec=5.0)
            self.assertTrue(c_res["ok"])
            j_res = chat_json_completion(settings, "sys", "usr")
            self.assertEqual(len(j_res.get("tasks", [])), 1)
            self.assertEqual(j_res["tasks"][0]["title"], "提交信号与系统实验报告")

            # 3. Full AutoTodoWorker run_single_cycle saving into isolated temp SQLite DB
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                store = InboxStore(db_path=tmp_dir / "e2e_inbox.db")
                wm = tmp_dir / "wm.json"
                pending = tmp_dir / "pending.json"
                pending.write_text(json.dumps({"999@chatroom": 2000}), encoding="utf-8")
                fake_pull = {
                    "ok": True,
                    "sessions_checked": 1,
                    "sessions_with_new": 1,
                    "total_new_messages": 1,
                    "existing_tasks": [],
                    "new_conversations": [
                        {
                            "talker": "999@chatroom",
                            "name": "课程实验通知群",
                            "is_group": True,
                            "messages": [{"t": "18:30", "sender": "班长", "text": "@所有人 明晚19点前提交信号与系统实验报告"}],
                        }
                    ],
                }
                with patch("bridge.auto_todo_worker._is_wechat_cli_fresh", return_value=(True, True)), patch(
                    "bridge.auto_todo_worker.pull_new_messages_for_review", return_value=fake_pull
                ):
                    cyc = run_single_cycle(settings, store=store, watermarks_path=wm, pending_path=pending)
                self.assertTrue(cyc["ok"])
                self.assertEqual(cyc["added_count"], 1)
                saved_tasks = store.list_tasks(include_done=True)
                self.assertEqual(len(saved_tasks), 1)
                self.assertEqual(saved_tasks[0].title, "提交信号与系统实验报告")

                # 4. GUI save + reload + zero plaintext API key in status bar
                cfg_path = tmp_dir / "auto_worker.json"
                win = DesktopMainWindow(store, worker_config_path=cfg_path)
                try:
                    win._load_worker_cfg(force=True)
                    win._select_backend("deepseek")
                    win._cfg_base_url.setText(base_url)
                    win._cfg_model.setText("deepseek-reasoner")
                    win._cfg_api_key.setText("key-secret-do-not-leak-9876")
                    self.assertEqual(win._cfg_api_key.echoMode(), QLineEdit.EchoMode.Password)
                    win._cfg_key_toggle_btn.click()
                    self.assertEqual(win._cfg_api_key.echoMode(), QLineEdit.EchoMode.Normal)
                    win._cfg_key_toggle_btn.click()
                    self.assertEqual(win._cfg_api_key.echoMode(), QLineEdit.EchoMode.Password)
                    with patch("bridge.desktop_todo_app._check_local_http", return_value=False):
                        win._save_worker_cfg()
                    self.assertNotIn("key-secret-do-not-leak-9876", win._svc_status_lbl.text())
                    self.assertNotIn("key-secret-do-not-leak-9876", win._cfg_msg.text())
                finally:
                    win.close()

            # 5. Error diagnostics: 401, 402, 404, connection refused
            for code, expected_kw in (("401", "401"), ("402", "余额"), ("404", "模型")):
                state["mode"] = code
                err_res = test_llm_connection(settings, timeout_sec=5.0)
                self.assertFalse(err_res["ok"])
                self.assertIn(expected_kw, err_res["message"])

            # Find an unused local port for connection-refused test
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                dead_port = s.getsockname()[1]
            dead_res = test_llm_connection(
                {**settings, "deepseek_url": f"http://127.0.0.1:{dead_port}/v1"},
                timeout_sec=2.0,
            )
            self.assertFalse(dead_res["ok"])
            self.assertTrue(any(k in dead_res["message"] for k in ("无法连接", "连接", "失败")))
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
