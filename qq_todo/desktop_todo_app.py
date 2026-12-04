"""QQ 待办助手 (qq-todo-studio) — Native PySide6 Desktop Studio, Floating Mini-Widget & Edge Pill.

Features:
- 4 synchronized QQ-Blue curated skins (`qq_midnight`, `sky_porcelain`, `cyber_indigo`, `warm_paper`)
- Clean 2-tab Desktop Studio (`📋 日常待办` & `🐧 QQ 同步与 AI`)
- Frameless always-on-top `FloatingMiniWidget` with 8-way resize, 3 size presets, Ctrl+Wheel/±/0 zoom
- Draggable QQ-Blue capsule `FloatingPillWidget` (`● QQ待办 · N`)
- Bidirectional SQLite live refresh + background QThread workers (zero UI freeze)
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .auto_todo_worker import QQAutoTodoWorker
from .config import detect_qq_nt_dbs, get_ui_state_path, load_config, save_config
from .llm_client import LLM_PROVIDER_PRESETS, LLMClient
from .qq_source import QQSourceManager
from .storage import TodoStore

try:
    from bridge import __version__ as _BRIDGE_APP_VERSION
    from bridge.updater import (
        REPO_WEB_URL as _UPDATER_REPO_URL,
        apply_update as _apply_bridge_update,
        check_for_updates as _check_bridge_updates,
        detect_install_mode as _detect_install_mode,
    )

    _UPDATER_AVAILABLE = True
except ImportError:
    _BRIDGE_APP_VERSION = "3.0.0"
    _UPDATER_REPO_URL = ""
    _apply_bridge_update = None
    _check_bridge_updates = None
    _detect_install_mode = None
    _UPDATER_AVAILABLE = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICON_PNG_PATH = PROJECT_ROOT / "assets" / "qq_todo.png"
DEFAULT_THEME_ID = "qq_midnight"

QQ_SOURCE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("local_db", "本地只读解码 nt_msg.db（推荐 · 不登账号）"),
    ("onebot", "本地 OneBot / NapCat 只读监听（实时免密钥）"),
    ("auto", "自动模式（优先本地库）"),
)

AI_PROVIDER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ollama", "本地部署 · Ollama"),
    ("local_openai", "本地部署 · LM Studio / vLLM"),
    ("deepseek", "DeepSeek 官方 API"),
    ("openai_compatible", "自定义 OpenAI 兼容 API"),
)

THEME_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("qq_midnight", "星夜企鹅蓝", "星夜蓝"),
    ("sky_porcelain", "晴空瓷白", "晴空白"),
    ("cyber_indigo", "赛博霓虹蓝", "赛博蓝"),
    ("warm_paper", "暖纸自习", "暖纸"),
)

THEMES: dict[str, dict[str, Any]] = {
    "qq_midnight": {
        "name": "星夜企鹅蓝 · QQ Midnight Blue",
        "short_name": "星夜蓝",
        "is_light": False,
        "bg": "#070d18",
        "sidebar": "#0b1426",
        "panel_bg": "#0f1a2d",
        "border": "#1d2d4a",
        "title": "#f8fafc",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "done": "#64748b",
        "accent": "#0ea5e9",
        "accent_hover": "#38bdf8",
        "primary": "#0284c7",
        "primary_hover": "#0369a1",
        "accent_alt": "#38bdf8",
        "accent_soft": "rgba(14, 165, 233, 42)",
        "accent_border": "rgba(56, 189, 248, 130)",
        "accent_text": "#38bdf8",
        "shell_bg": "rgba(11, 20, 38, 244)",
        "shell_border": "rgba(56, 189, 248, 72)",
        "header_bg": "rgba(14, 165, 233, 30)",
        "banner_bg": "rgba(15, 26, 45, 210)",
        "foot_bg": "rgba(7, 13, 24, 185)",
        "card_bg": "#0f1a2d",
        "card_hover": "#15243e",
        "card_border": "rgba(148, 163, 184, 42)",
        "card_urgent_bg": "rgba(42, 31, 50, 235)",
        "card_done_bg": "rgba(12, 20, 35, 165)",
        "input_bg": "#111f36",
        "input_border": "#263a5c",
        "btn_bg": "#152540",
        "btn_hover": "#1d3254",
        "btn_text": "#e2e8f0",
        "nav_hover": "#14223a",
        "icon_bg": "rgba(30, 48, 77, 165)",
        "icon_hover": "rgba(46, 72, 112, 220)",
        "kpi_pending": "#38bdf8",
        "kpi_noise": "#fbbf24",
        "kpi_done": "#34d399",
    },
    "sky_porcelain": {
        "name": "晴空瓷白 · Sky Porcelain",
        "short_name": "晴空白",
        "is_light": True,
        "bg": "#f4f8fd",
        "sidebar": "#ffffff",
        "panel_bg": "#ffffff",
        "border": "#d8e6f5",
        "title": "#0f172a",
        "text": "#1e293b",
        "muted": "#475569",
        "done": "#94a3b8",
        "accent": "#0284c7",
        "accent_hover": "#0369a1",
        "primary": "#0284c7",
        "primary_hover": "#0369a1",
        "accent_alt": "#0ea5e9",
        "accent_soft": "rgba(2, 132, 199, 24)",
        "accent_border": "rgba(2, 132, 199, 120)",
        "accent_text": "#0369a1",
        "shell_bg": "rgba(255, 255, 255, 250)",
        "shell_border": "rgba(2, 132, 199, 95)",
        "header_bg": "rgba(14, 165, 233, 22)",
        "banner_bg": "#edf5fc",
        "foot_bg": "#f4f8fd",
        "card_bg": "#ffffff",
        "card_hover": "#f8fbff",
        "card_border": "#d8e6f5",
        "card_urgent_bg": "#fffbeb",
        "card_done_bg": "#f8fafc",
        "input_bg": "#f8fbff",
        "input_border": "#bfd4ea",
        "btn_bg": "#eaf2fb",
        "btn_hover": "#dce9f8",
        "btn_text": "#0f172a",
        "nav_hover": "#eef5fc",
        "icon_bg": "#e6f0fa",
        "icon_hover": "#d3e4f6",
        "kpi_pending": "#0284c7",
        "kpi_noise": "#b45309",
        "kpi_done": "#047857",
    },
    "cyber_indigo": {
        "name": "赛博霓虹蓝 · Cyber Indigo",
        "short_name": "赛博蓝",
        "is_light": False,
        "bg": "#09091e",
        "sidebar": "#0e0f2c",
        "panel_bg": "#121336",
        "border": "#282a63",
        "title": "#ffffff",
        "text": "#eef2ff",
        "muted": "#a5b4fc",
        "done": "#6366f1",
        "accent": "#06b6d4",
        "accent_hover": "#22d3ee",
        "primary": "#0891b2",
        "primary_hover": "#0e7490",
        "accent_alt": "#818cf8",
        "accent_soft": "rgba(34, 211, 238, 36)",
        "accent_border": "rgba(129, 140, 248, 145)",
        "accent_text": "#22d3ee",
        "shell_bg": "rgba(14, 15, 44, 245)",
        "shell_border": "rgba(129, 140, 248, 95)",
        "header_bg": "rgba(34, 211, 238, 28)",
        "banner_bg": "rgba(18, 19, 54, 220)",
        "foot_bg": "rgba(9, 9, 30, 200)",
        "card_bg": "#121336",
        "card_hover": "#1b1d4d",
        "card_border": "rgba(129, 140, 248, 65)",
        "card_urgent_bg": "rgba(49, 26, 72, 235)",
        "card_done_bg": "rgba(16, 17, 46, 175)",
        "input_bg": "#171842",
        "input_border": "#363980",
        "btn_bg": "#1d1f52",
        "btn_hover": "#282b6e",
        "btn_text": "#e0e7ff",
        "nav_hover": "#1a1c4a",
        "icon_bg": "rgba(49, 46, 129, 165)",
        "icon_hover": "rgba(67, 56, 202, 220)",
        "kpi_pending": "#22d3ee",
        "kpi_noise": "#a78bfa",
        "kpi_done": "#34d399",
    },
    "warm_paper": {
        "name": "暖纸自习 · Warm Paper",
        "short_name": "暖纸",
        "is_light": True,
        "bg": "#faf6ee",
        "sidebar": "#fffdf8",
        "panel_bg": "#fffdf8",
        "border": "#e6dcc8",
        "title": "#1c1917",
        "text": "#292524",
        "muted": "#57534e",
        "done": "#a8a29e",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "primary": "#2563eb",
        "primary_hover": "#1d4ed8",
        "accent_alt": "#d97706",
        "accent_soft": "rgba(37, 99, 235, 22)",
        "accent_border": "rgba(37, 99, 235, 110)",
        "accent_text": "#1d4ed8",
        "shell_bg": "rgba(255, 253, 248, 250)",
        "shell_border": "rgba(180, 83, 9, 85)",
        "header_bg": "rgba(217, 119, 6, 20)",
        "banner_bg": "#f3ece0",
        "foot_bg": "#f6f0e4",
        "card_bg": "#fffdf8",
        "card_hover": "#faf4e8",
        "card_border": "#e4d8c3",
        "card_urgent_bg": "#fef3c7",
        "card_done_bg": "#f5efe3",
        "input_bg": "#faf6ee",
        "input_border": "#d6c9b2",
        "btn_bg": "#f0e8d8",
        "btn_hover": "#e5d9c4",
        "btn_text": "#1c1917",
        "nav_hover": "#f2eadb",
        "icon_bg": "#ede4d3",
        "icon_hover": "#dfd3bd",
        "kpi_pending": "#2563eb",
        "kpi_noise": "#b45309",
        "kpi_done": "#047857",
    },
}


def _normalize_theme_id(theme_id: str | None) -> str:
    tid = str(theme_id or DEFAULT_THEME_ID).strip().lower()
    return tid if tid in THEMES else DEFAULT_THEME_ID


def _get_theme(theme_id: str | None) -> dict[str, Any]:
    return THEMES[_normalize_theme_id(theme_id)]


def _is_light_theme(theme_id: str | None) -> bool:
    return bool(_get_theme(theme_id)["is_light"])


def load_ui_state(state_path: Path | None = None) -> dict[str, Any]:
    path = Path(state_path) if state_path is not None else get_ui_state_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_ui_state(updates: dict[str, Any], state_path: Path | None = None) -> None:
    path = Path(state_path) if state_path is not None else get_ui_state_path()
    try:
        merged = load_ui_state(path)
        merged.update(updates)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def build_theme_qss(theme_id: str = DEFAULT_THEME_ID) -> str:
    p = _get_theme(theme_id)
    return f"""
QWidget {{
    font-family: "Segoe UI Variable", "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif;
    color: {p['text']};
}}
QMainWindow, #MainRoot {{ background-color: {p['bg']}; }}
#Sidebar {{ background-color: {p['sidebar']}; border-right: 1px solid {p['border']}; }}
#BrandTitle, #PageHeading, #KpiRatio {{ color: {p['title']}; background: transparent; }}
#BrandSub, #AccentMeta {{ color: {p['accent_text']}; background: transparent; }}
#TaskTitle {{ color: {p['title']}; background: transparent; }}
#TaskTitleDone {{ color: {p['done']}; background: transparent; }}
#TaskDetail, #MutedLabel, #SectionHeading {{ color: {p['muted']}; background: transparent; }}
#RibbonBar {{
    background-color: {p['panel_bg']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}
#FloatingShell {{
    background-color: {p['shell_bg']};
    border: 1px solid {p['shell_border']};
    border-radius: 18px;
}}
#FloatingHeader {{
    background-color: {p['header_bg']};
    border-top-left-radius: 17px; border-top-right-radius: 17px;
    border-bottom: 1px solid {p['card_border']};
}}
#StatusBanner {{
    background-color: {p['banner_bg']};
    border-bottom: 1px solid {p['card_border']};
    color: {p['muted']}; font-size: 11.5px; padding: 6px 12px;
}}
#TaskCard {{ background-color: {p['card_bg']}; border: 1px solid {p['card_border']}; border-radius: 12px; }}
#TaskCard:hover {{ border: 1px solid {p['accent_border']}; background-color: {p['card_hover']}; }}
#TaskCardUrgent {{ background-color: {p['card_urgent_bg']}; border: 1px solid rgba(245, 158, 11, 155); border-radius: 12px; }}
#TaskCardDone {{ background-color: {p['card_done_bg']}; border: 1px solid {p['card_border']}; border-radius: 12px; }}
#KpiCard, #PanelCard, #ThemeCard {{ background-color: {p['panel_bg']}; border: 1px solid {p['border']}; border-radius: 14px; }}
#KpiCard:hover, #PanelCard:hover {{ border: 1px solid {p['accent_border']}; }}
QLineEdit, QComboBox, QSpinBox {{
    background-color: {p['input_bg']}; border: 1px solid {p['input_border']};
    border-radius: 9px; padding: 7px 11px; color: {p['text']}; font-size: 12.5px;
    selection-background-color: {p['accent']}; selection-color: #ffffff;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1.5px solid {p['accent']}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; border: none; background: transparent; }}
QComboBox QAbstractItemView {{
    background-color: {p['panel_bg']}; color: {p['text']};
    border: 1px solid {p['input_border']}; selection-background-color: {p['accent']}; selection-color: #ffffff;
}}
QPushButton {{
    background-color: {p['btn_bg']}; border: 1px solid {p['input_border']};
    border-radius: 9px; padding: 6px 12px; color: {p['btn_text']}; font-size: 12px; font-weight: 600;
}}
QPushButton:hover {{ background-color: {p['btn_hover']}; border-color: {p['accent_border']}; color: {p['title']}; }}
QPushButton[primary="true"] {{ background-color: {p['primary']}; border: 1px solid {p['primary_hover']}; color: #ffffff; }}
QPushButton[primary="true"]:hover {{ background-color: {p['primary_hover']}; color: #ffffff; }}
QPushButton[primary="true"]:disabled {{ background-color: {p['border']}; color: {p['muted']}; border-color: {p['border']}; }}
QPushButton[chip="true"] {{
    border-radius: 13px; padding: 4px 11px; font-size: 11.5px;
    background-color: {p['input_bg']}; border: 1px solid {p['input_border']}; color: {p['muted']};
}}
QPushButton[chip="true"]:hover {{ color: {p['title']}; border-color: {p['accent_border']}; }}
QPushButton[chip="true"][active="true"] {{ background-color: {p['primary']}; border-color: {p['primary']}; color: #ffffff; }}
QPushButton[nav="true"] {{
    text-align: left; padding: 10px 14px; border-radius: 10px;
    border: 1px solid transparent; background-color: transparent; color: {p['muted']}; font-size: 13px; font-weight: 700;
}}
QPushButton[nav="true"]:hover {{ background-color: {p['nav_hover']}; color: {p['title']}; }}
QPushButton[nav="true"][active="true"] {{
    background-color: {p['accent_soft']}; border: 1px solid {p['accent_border']}; color: {p['accent_text']};
}}
QPushButton[iconBtn="true"] {{
    padding: 4px 7px; border-radius: 8px; background-color: {p['icon_bg']};
    border: 1px solid {p['card_border']}; color: {p['btn_text']}; font-size: 12px; font-weight: 700;
}}
QPushButton[iconBtn="true"]:hover {{ background-color: {p['icon_hover']}; border-color: {p['accent_border']}; color: {p['title']}; }}
QPushButton[danger="true"] {{ background-color: transparent; border: none; color: {p['muted']}; padding: 2px 6px; font-size: 15px; }}
QPushButton[danger="true"]:hover {{ color: #fb7185; background-color: rgba(244, 63, 94, 35); border-radius: 6px; }}
QCheckBox {{ color: {p['text']}; spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 19px; height: 19px; border-radius: 9px; border: 2px solid {p['input_border']}; background-color: {p['panel_bg']}; }}
QCheckBox::indicator:hover {{ border-color: {p['accent']}; }}
QCheckBox::indicator:checked {{ background-color: {p['accent']}; border-color: {p['accent']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
QScrollBar::handle:vertical {{ background: rgba(148, 163, 184, 80); border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {p['accent_border']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
"""


def make_app_icon(size: int = 64) -> QIcon:
    if ICON_PNG_PATH.is_file():
        pm = QPixmap(str(ICON_PNG_PATH))
        if not pm.isNull():
            scaled = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            return QIcon(scaled)
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#0099ff"))
    grad.setColorAt(0.65, QColor("#0284c7"))
    grad.setColorAt(1.0, QColor("#0369a1"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.25, size * 0.25)
    p.fillPath(path, grad)
    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(size * 0.11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(int(size * 0.28), int(size * 0.53), int(size * 0.44), int(size * 0.68))
    p.drawLine(int(size * 0.44), int(size * 0.68), int(size * 0.74), int(size * 0.35))
    p.end()
    return QIcon(pix)


def _task_get(task: Any, key: str, default: Any = "") -> Any:
    if isinstance(task, dict):
        val = task.get(key, default)
        return default if val is None else val
    val = getattr(task, key, default)
    return default if val is None else val


def _is_done_task(task: Any) -> bool:
    return str(_task_get(task, "status", "pending")).strip().lower() == "done"


def _sort_tasks(tasks: list[Any]) -> list[Any]:
    """Pending tasks sorted by urgency/lead-time/priority at top; completed tasks at bottom."""
    prio_rank = {"high": 0, "medium": 1, "normal": 1, "low": 2}

    def _key(t: Any) -> tuple[Any, ...]:
        done = _is_done_task(t)
        if done:
            return (1, 9, 9, str(_task_get(t, "completed_at", "")), -int(_task_get(t, "id", 0) or 0))
        badge = str(_task_get(t, "lead_badge", "") or "")
        urgent_rank = 0 if any(tok in badge for tok in ("已截止", "今天", "紧急", "过期", "预警", "剩")) else 1
        due_ts_raw = _task_get(t, "due_ts", 0)
        try:
            due_ts = float(due_ts_raw) if due_ts_raw else 9e12
        except (TypeError, ValueError):
            due_ts = 9e12
        prio = prio_rank.get(str(_task_get(t, "priority", "medium")).strip().lower(), 1)
        return (0, urgent_rank, prio, due_ts, -int(_task_get(t, "id", 0) or 0))

    return sorted(tasks, key=_key)


class ProgressRingWidget(QWidget):
    """Animated circular completion progress ring painted in synchronized theme accent."""

    def __init__(self, diameter: int = 44, parent: QWidget | None = None, *, theme_id: str = DEFAULT_THEME_ID):
        super().__init__(parent)
        self._diameter = diameter
        self._pct: float = 0.0
        self._has_initial_value: bool = False
        self._theme_id = _normalize_theme_id(theme_id)
        self.setFixedSize(diameter, diameter)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(420)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_val)

    def set_theme(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id)
        if tid != self._theme_id:
            self._theme_id = tid
            self.update()

    def _on_anim_val(self, val: Any) -> None:
        self._pct = float(val)
        self.update()

    def set_diameter(self, diameter: int) -> None:
        d = max(28, min(96, int(diameter)))
        if d != self._diameter:
            self._diameter = d
            self.setFixedSize(d, d)
            self.update()

    def set_percent(self, pct: float, *, animate: bool | None = None) -> None:
        clamped = max(0.0, min(100.0, float(pct)))
        should_animate = animate if animate is not None else (self._has_initial_value and self.isVisible())
        self._has_initial_value = True
        if (not should_animate) or abs(clamped - self._pct) < 0.2:
            self._anim.stop()
            self._pct = clamped
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._pct)
        self._anim.setEndValue(clamped)
        self._anim.start()

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        stroke = max(3.2, self._diameter * 0.105)
        rect = QRectF(stroke, stroke, self._diameter - stroke * 2, self._diameter - stroke * 2)
        pal = _get_theme(self._theme_id)
        is_light = bool(pal["is_light"])

        track_color = QColor(100, 116, 139, 55) if is_light else QColor(148, 163, 184, 52)
        track_pen = QPen(track_color, stroke)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawEllipse(rect)

        if self._pct > 0:
            grad = QLinearGradient(0, 0, self._diameter, self._diameter)
            grad.setColorAt(0.0, QColor(pal["accent"]))
            grad.setColorAt(1.0, QColor(pal["accent_alt"]))
            arc_pen = QPen(grad, stroke)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            span = int(-round((self._pct / 100.0) * 360 * 16))
            p.drawArc(rect, 90 * 16, span)

        p.setPen(QColor(pal["title"]))
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSize(max(7, int(self._diameter * 0.21)))
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f"{int(round(self._pct))}%")
        p.end()


class QQScanWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        store: TodoStore | None = None,
        lookback_hours: int | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._config = copy.deepcopy(config) if isinstance(config, dict) else None
        self._store = store
        self._lookback_hours = lookback_hours

    def run(self) -> None:
        try:
            cfg = self._config if self._config is not None else load_config()
            worker = QQAutoTodoWorker(config=cfg, store=self._store)
            res = worker.run_once(lookback_hours=self._lookback_hours)
            if not isinstance(res, dict):
                res = {"ok": True, "summary": str(res)}
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        self.finished_result.emit(res)


class QQSourceTestWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, config: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._config = copy.deepcopy(config)

    def run(self) -> None:
        try:
            res = QQSourceManager(self._config).test_source()
            if not isinstance(res, dict):
                res = {"ok": bool(res), "message": str(res)}
        except Exception as exc:
            res = {"ok": False, "message": str(exc), "error": str(exc)}
        self.finished_result.emit(res)


class LLMTestWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, config: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._config = copy.deepcopy(config)

    def run(self) -> None:
        try:
            res = LLMClient(self._config).test_connection()
            if not isinstance(res, dict):
                res = {"ok": bool(res), "message": str(res)}
        except Exception as exc:
            res = {"ok": False, "latency_ms": 0, "message": str(exc), "models": []}
        self.finished_result.emit(res)


class LLMModelsWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, config: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._config = copy.deepcopy(config)

    def run(self) -> None:
        try:
            res = LLMClient(self._config).fetch_models()
            if isinstance(res, list):
                res = {"ok": True, "models": res}
            elif not isinstance(res, dict):
                res = {"ok": False, "models": [], "error": str(res)}
        except Exception as exc:
            res = {"ok": False, "models": [], "error": str(exc)}
        self.finished_result.emit(res)


class UpdateCheckWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, project_root: Path = PROJECT_ROOT, parent: QWidget | None = None):
        super().__init__(parent)
        self._project_root = Path(project_root)

    def run(self) -> None:
        if not _UPDATER_AVAILABLE or _check_bridge_updates is None:
            self.finished_result.emit({"ok": False, "has_update": False, "error": "当前为独立模式，未安装 bridge.updater"})
            return
        try:
            res = _check_bridge_updates(project_root=self._project_root)
        except Exception as exc:
            res = {"ok": False, "has_update": False, "error": str(exc)}
        self.finished_result.emit(res)


class UpdateApplyWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(
        self,
        project_root: Path = PROJECT_ROOT,
        update_info: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._project_root = Path(project_root)
        self._update_info = copy.deepcopy(update_info) if isinstance(update_info, dict) else None

    def run(self) -> None:
        if not _UPDATER_AVAILABLE or _apply_bridge_update is None:
            self.finished_result.emit({"ok": False, "message": "当前为独立模式，无法自动更新"})
            return
        try:
            res = _apply_bridge_update(self._project_root, update_info=self._update_info)
        except Exception as exc:
            res = {"ok": False, "message": str(exc)}
        self.finished_result.emit(res)


class TaskCardWidget(QFrame):
    """Interactive to-do card with clickable check-off circle, badges, and delete action."""

    toggled = Signal(int, bool)
    deleted = Signal(int)

    def __init__(
        self,
        task: Any,
        *,
        compact: bool = False,
        scale: float = 1.0,
        theme_id: str = DEFAULT_THEME_ID,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.task = task
        self._theme_id = _normalize_theme_id(theme_id)
        is_light = _is_light_theme(self._theme_id)
        s = max(0.82, min(1.45, float(scale)))

        task_id = int(_task_get(task, "id", 0) or 0)
        title = str(_task_get(task, "title", "") or "")
        detail = str(_task_get(task, "detail", "") or "")
        priority = str(_task_get(task, "priority", "medium") or "medium").strip().lower()
        source_type = str(_task_get(task, "source_type", "manual") or "manual").strip().lower()
        source_chat = str(_task_get(task, "source_chat", "") or "")
        due_text = str(_task_get(task, "due_text", "") or "")
        lead_badge = str(_task_get(task, "lead_badge", "") or "")
        is_done = _is_done_task(task)
        is_urgent = (not is_done) and (
            priority == "high" or any(tok in lead_badge for tok in ("已截止", "今天", "预警", "剩", "紧急"))
        )

        if is_done:
            self.setObjectName("TaskCardDone")
        elif is_urgent and lead_badge:
            self.setObjectName("TaskCardUrgent")
        else:
            self.setObjectName("TaskCard")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        root = QHBoxLayout(self)
        root.setContentsMargins(
            max(8, round(11 * s)),
            max(6, round(9 * s)),
            max(6, round(8 * s)),
            max(6, round(9 * s)),
        )
        root.setSpacing(max(7, round(9 * s)))

        chk = QCheckBox()
        chk.setChecked(is_done)
        chk.setCursor(Qt.CursorShape.PointingHandCursor)
        ind_px = max(16, round(19 * s))
        rad_px = ind_px // 2
        chk.setStyleSheet(
            f"QCheckBox::indicator {{ width: {ind_px}px; height: {ind_px}px; border-radius: {rad_px}px; }}"
        )
        chk.toggled.connect(lambda checked, tid=task_id: self.toggled.emit(tid, checked))
        root.addWidget(chk, 0, Qt.AlignmentFlag.AlignTop)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(max(3, round(4 * s)))

        title_lbl = QLabel(title)
        title_lbl.setWordWrap(True)
        title_lbl.setMinimumWidth(0)
        title_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        t_font = QFont(self.font())
        t_font.setBold(True)
        t_font.setPointSize(max(8, round((10.0 if not compact else 9.5) * s)))
        t_font.setStrikeOut(is_done)
        title_lbl.setFont(t_font)
        title_lbl.setObjectName("TaskTitleDone" if is_done else "TaskTitle")
        body.addWidget(title_lbl)

        if detail:
            detail_lbl = QLabel(detail)
            detail_lbl.setWordWrap(True)
            detail_lbl.setMinimumWidth(0)
            detail_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            detail_lbl.setObjectName("TaskDetail")
            detail_lbl.setStyleSheet(f"font-size: {max(10, round(11.5 * s))}px;")
            body.addWidget(detail_lbl)

        rose_fg, rose_bg = ("#be123c", "rgba(225,29,72,22)") if is_light else ("#fb7185", "rgba(244,63,94,44)")
        amber_fg, amber_bg = ("#b45309", "rgba(217,119,6,26)") if is_light else ("#fcd34d", "rgba(245,158,11,46)")
        qq_fg, qq_bg = ("#0369a1", "rgba(2,132,199,22)") if is_light else ("#38bdf8", "rgba(14,165,233,38)")
        man_fg, man_bg = ("#475569", "rgba(100,116,139,20)") if is_light else ("#cbd5e1", "rgba(148,163,184,30)")

        tags_row = QHBoxLayout()
        tags_row.setContentsMargins(0, 2, 0, 0)
        tags_row.setSpacing(5)
        has_tag = False

        if priority == "high" and not is_done:
            tags_row.addWidget(self._make_pill("高优", rose_fg, rose_bg, scale=s))
            has_tag = True

        time_label = lead_badge or due_text
        full_time_label = time_label
        if compact and "（" in time_label:
            time_label = time_label.split("（", 1)[0].strip() or time_label
        if time_label:
            limit = max(10, int((15 if compact else 26) / max(1.0, s)))
            t_fg, t_bg = (rose_fg, rose_bg) if any(x in time_label for x in ("已截止", "今天", "过期")) else (amber_fg, amber_bg)
            prefix = "" if any(ch in time_label for ch in ("⏰", "🚨", "⛔", "🔥", "📅")) else "⏰ "
            tags_row.addWidget(
                self._make_pill(
                    f"{prefix}{self._clip(time_label, limit)}",
                    t_fg,
                    t_bg,
                    tooltip=full_time_label,
                    scale=s,
                )
            )
            has_tag = True

        is_qq = source_type.startswith("qq")
        src_display = source_chat or ("QQ 群提炼" if is_qq else "手动新建")
        src_limit = max(9, int((13 if compact else 20) / max(1.0, s)))
        src_prefix = "🐧 " if is_qq else "📝 "
        tags_row.addWidget(
            self._make_pill(
                f"{src_prefix}{self._clip(src_display, src_limit)}",
                qq_fg if is_qq else man_fg,
                qq_bg if is_qq else man_bg,
                tooltip=src_display,
                scale=s,
            )
        )
        has_tag = True

        if has_tag:
            tags_row.addStretch(1)
            body.addLayout(tags_row)

        root.addLayout(body, 1)

        del_btn = QPushButton("×")
        del_btn.setProperty("danger", True)
        del_sz = max(22, round(24 * s))
        del_btn.setFixedSize(del_sz, del_sz)
        del_btn.setToolTip("删除待办")
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.clicked.connect(lambda _=False, tid=task_id: self.deleted.emit(tid))
        root.addWidget(del_btn, 0, Qt.AlignmentFlag.AlignTop)

    @staticmethod
    def _clip(text: str, max_len: int) -> str:
        s = (text or "").strip()
        return s if len(s) <= max_len else s[: max(1, max_len - 1)] + "…"

    @staticmethod
    def _make_pill(text: str, fg: str, bg: str, tooltip: str = "", scale: float = 1.0) -> QLabel:
        lbl = QLabel(text)
        if tooltip and tooltip != text:
            lbl.setToolTip(tooltip)
        fs = max(9, round(10.5 * scale))
        pv = max(1, round(2 * scale))
        ph = max(5, round(7 * scale))
        lbl.setStyleSheet(
            f"color: {fg}; background-color: {bg}; border-radius: 6px; padding: {pv}px {ph}px; font-size: {fs}px; font-weight: 600;"
        )
        return lbl


class FloatingPillWidget(QWidget):
    """Draggable QQ-Blue capsule docked at screen edge (`● QQ待办 · N`)."""

    clicked_expand = Signal()
    double_clicked_main = Signal()

    def __init__(self, parent: QWidget | None = None, *, theme_id: str = DEFAULT_THEME_ID):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(166, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("单击展开置顶小浮窗 · 双击打开 QQ 待办主窗口 · 拖拽移动位置")
        self._drag_start: QPoint | None = None
        self._moved = False
        self._todo_count = 0
        self._theme_id = _normalize_theme_id(theme_id)

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(210)
        self._click_timer.timeout.connect(self.clicked_expand.emit)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)

        self._shell = QFrame()
        inner = QHBoxLayout(self._shell)
        inner.setContentsMargins(14, 0, 12, 0)
        inner.setSpacing(8)
        self._label = QLabel("● QQ待办 · 0")
        inner.addWidget(self._label)
        layout.addWidget(self._shell)
        self.set_theme(self._theme_id)

    def set_theme(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id)
        self._theme_id = tid
        pill_styles = {
            "qq_midnight": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0099ff, stop:0.6 #0ea5e9, stop:1 #0284c7)",
                "rgba(186,230,253,130)",
                "#ffffff",
            ),
            "sky_porcelain": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ffffff, stop:1 #e0f2fe)",
                "rgba(2,132,199,170)",
                "#0369a1",
            ),
            "cyber_indigo": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #06b6d4, stop:0.55 #4f46e5, stop:1 #818cf8)",
                "rgba(165,180,252,165)",
                "#ffffff",
            ),
            "warm_paper": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #fffdf8, stop:1 #fef3c7)",
                "rgba(37,99,235,160)",
                "#1d4ed8",
            ),
        }
        bg, border, fg = pill_styles.get(tid, pill_styles[DEFAULT_THEME_ID])
        self._shell.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1.5px solid {border}; border-radius: 19px; }}"
        )
        self._label.setStyleSheet(
            f"color: {fg}; font-size: 12.5px; font-weight: 700; background: transparent; border: none;"
        )

    def set_todo_count(self, count: int) -> None:
        self._todo_count = max(0, int(count))
        self._label.setText(f"● QQ待办 · {self._todo_count}" if self._todo_count > 0 else "✓ QQ待办 · 0")

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._moved = False

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_start is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_start
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                pad = 20
                max_x = max(geo.left() + pad, geo.right() - self.width() - pad)
                max_y = max(geo.top() + pad, geo.bottom() - self.height() - pad)
                target = QPoint(
                    max(geo.left() + pad, min(target.x(), max_x)),
                    max(geo.top() + pad, min(target.y(), max_y)),
                )
            if (target - self.pos()).manhattanLength() > 4:
                self._moved = True
            self.move(target)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            was_moved = self._moved
            self._drag_start = None
            self._moved = False
            if not was_moved:
                self._click_timer.start()

    def mouseDoubleClickEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.double_clicked_main.emit()


class FloatingMiniWidget(QWidget):
    """Frameless translucent always-on-top QQ to-do widget with 8-way resize & font zoom."""

    DEFAULT_SIZE = (480, 690)
    MIN_SIZE = (440, 440)
    RESIZE_MARGIN = 14
    ZOOM_MIN = 0.85
    ZOOM_MAX = 1.40
    ZOOM_STEP = 0.10
    SIZE_PRESETS = ((440, 600, "紧凑"), (520, 720, "标准"), (660, 840, "宽屏"))

    switch_to_main = Signal()
    collapse_to_pill = Signal()
    request_scan = Signal()
    data_changed = Signal()
    theme_changed = Signal(str)

    def __init__(
        self,
        store: TodoStore,
        parent: QWidget | None = None,
        *,
        state_path: Path | None = None,
        theme_id: str | None = None,
    ):
        super().__init__(parent)
        self.store = store
        self._state_path = Path(state_path) if state_path is not None else get_ui_state_path()

        saved = load_ui_state(self._state_path)
        self._theme_id = _normalize_theme_id(theme_id or saved.get("theme"))
        self._zoom: float = max(
            self.ZOOM_MIN,
            min(self.ZOOM_MAX, round(float(saved.get("zoom") or 1.0), 2)),
        )
        init_w = max(self.MIN_SIZE[0], int(saved.get("width") or self.DEFAULT_SIZE[0]))
        init_h = max(self.MIN_SIZE[1], int(saved.get("height") or self.DEFAULT_SIZE[1]))
        self._saved_pos: tuple[int, int] | None = (
            (int(saved["x"]), int(saved["y"]))
            if saved.get("x") is not None and saved.get("y") is not None
            else None
        )

        self._pinned = True
        self._filter = "all"
        self._add_high = False
        self._drag_offset: QPoint | None = None
        self._resize_edges = ""
        self._resize_start_global: QPoint | None = None
        self._resize_start_geo: QRect | None = None

        self.setWindowTitle("QQ 待办助手 · 置顶小浮窗")
        self.setWindowIcon(make_app_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(*self.MIN_SIZE)
        self.resize(init_w, init_h)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        self._shell = QFrame()
        self._shell.setObjectName("FloatingShell")
        self._shell.setMouseTracking(True)
        shadow = QGraphicsDropShadowEffect(self._shell)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 7)
        shadow.setColor(QColor(0, 0, 0, 135))
        self._shell.setGraphicsEffect(shadow)
        outer.addWidget(self._shell)

        shell_lay = QVBoxLayout(self._shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        # Draggable Header
        self._header = QFrame()
        self._header.setObjectName("FloatingHeader")
        self._header.setMouseTracking(True)
        self._header.setCursor(Qt.CursorShape.OpenHandCursor)
        hl = QHBoxLayout(self._header)
        hl.setContentsMargins(12, 10, 10, 10)
        hl.setSpacing(5)

        self._ring = ProgressRingWidget(36, theme_id=self._theme_id)
        hl.addWidget(self._ring)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self._title_lbl = QLabel("QQ 待办助手")
        self._title_lbl.setObjectName("BrandTitle")
        self._sub_lbl = QLabel("0 待办 · 0/0 已完成")
        self._sub_lbl.setObjectName("BrandSub")
        title_col.addWidget(self._title_lbl)
        title_col.addWidget(self._sub_lbl)
        hl.addLayout(title_col, 1)

        self._theme_btn = QPushButton(_get_theme(self._theme_id)["short_name"])
        self._theme_btn.setProperty("iconBtn", True)
        self._theme_btn.setToolTip("点击切换 4 套皮肤（与主窗口实时同步）")
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.clicked.connect(self._cycle_theme)
        hl.addWidget(self._theme_btn)

        self._size_preset_btn = QPushButton("↔")
        self._size_preset_btn.setProperty("iconBtn", True)
        self._size_preset_btn.setToolTip("切换浮窗尺寸（紧凑 / 标准 / 宽屏），也可拖拽四边/四角自由缩放")
        self._size_preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._size_preset_btn.clicked.connect(self.cycle_size_preset)
        hl.addWidget(self._size_preset_btn)

        self._pin_btn = QPushButton("📌")
        self._pin_btn.setProperty("iconBtn", True)
        self._pin_btn.setToolTip("置顶开/关（当前已置顶）")
        self._pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_btn.clicked.connect(self._toggle_pin)
        hl.addWidget(self._pin_btn)

        open_main_btn = QPushButton("主")
        open_main_btn.setProperty("iconBtn", True)
        open_main_btn.setToolTip("打开 QQ 待办主窗口")
        open_main_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_main_btn.clicked.connect(self.switch_to_main.emit)
        hl.addWidget(open_main_btn)

        pill_btn = QPushButton("●")
        pill_btn.setProperty("iconBtn", True)
        pill_btn.setToolTip("缩成贴边悬浮球")
        pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pill_btn.clicked.connect(self.collapse_to_pill.emit)
        hl.addWidget(pill_btn)

        close_btn = QPushButton("×")
        close_btn.setProperty("iconBtn", True)
        close_btn.setToolTip("隐藏到系统托盘")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hl.addWidget(close_btn)
        shell_lay.addWidget(self._header)

        # Status Banner
        self._banner = QLabel("🔒 本地只读模式 · 实时同步 QQ 群待办")
        self._banner.setObjectName("StatusBanner")
        self._banner.setWordWrap(True)
        shell_lay.addWidget(self._banner)

        # Quick-add bar
        add_wrap = QWidget()
        add_lay = QHBoxLayout(add_wrap)
        add_lay.setContentsMargins(12, 9, 12, 5)
        add_lay.setSpacing(6)

        self._add_input = QLineEdit()
        self._add_input.setPlaceholderText("随手记一条待办，回车直接存...")
        self._add_input.returnPressed.connect(self._add_task)
        add_lay.addWidget(self._add_input, 1)

        self._prio_btn = QPushButton("高优")
        self._prio_btn.setProperty("iconBtn", True)
        self._prio_btn.setToolTip("切换是否标记为高优待办")
        self._prio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prio_btn.clicked.connect(self._toggle_add_high)
        add_lay.addWidget(self._prio_btn)

        self._add_btn = QPushButton("新建")
        self._add_btn.setProperty("primary", True)
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.clicked.connect(self._add_task)
        add_lay.addWidget(self._add_btn)
        shell_lay.addWidget(add_wrap)

        # Filter pills + Zoom controls
        filter_wrap = QWidget()
        fl = QHBoxLayout(filter_wrap)
        fl.setContentsMargins(12, 2, 12, 6)
        fl.setSpacing(5)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in (("all", "全部"), ("pending", "待处理"), ("qq", "QQ群"), ("manual", "手动")):
            b = QPushButton(label)
            b.setProperty("chip", True)
            b.setProperty("active", key == self._filter)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            fl.addWidget(b)
        fl.addStretch(1)

        self._zoom_out_btn = QPushButton("−")
        self._zoom_out_btn.setToolTip("缩小字体与卡片 (Ctrl + - 或 Ctrl + 滚轮向下)")
        self._zoom_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_out_btn.clicked.connect(lambda: self.step_zoom(-1))
        fl.addWidget(self._zoom_out_btn)

        self._zoom_lbl = QPushButton("100%")
        self._zoom_lbl.setToolTip("当前缩放比例（点击重置为 100%，Ctrl + 0）")
        self._zoom_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_lbl.clicked.connect(lambda: self.set_zoom(1.0))
        fl.addWidget(self._zoom_lbl)

        self._zoom_in_btn = QPushButton("+")
        self._zoom_in_btn.setToolTip("放大字体与卡片 (Ctrl + + 或 Ctrl + 滚轮向上)")
        self._zoom_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_in_btn.clicked.connect(lambda: self.step_zoom(1))
        fl.addWidget(self._zoom_in_btn)
        shell_lay.addWidget(filter_wrap)

        # Scrollable tasks
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll
        self._list_host = QWidget()
        self._list_host.setMinimumWidth(0)
        self._list_host.setStyleSheet("background: transparent;")
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(10, 4, 10, 12)
        self._list_lay.setSpacing(8)
        self._list_lay.addStretch(1)
        scroll.setWidget(self._list_host)
        shell_lay.addWidget(scroll, 1)

        # Footer + bottom-right resize grip
        foot = QFrame()
        self._foot = foot
        foot.setMouseTracking(True)
        foot_lay = QHBoxLayout(foot)
        foot_lay.setContentsMargins(10, 8, 6, 8)
        foot_lay.setSpacing(6)

        self._scan_btn = QPushButton("⚡ 扫描 QQ")
        self._scan_btn.setProperty("primary", True)
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.setToolTip("立即扫描 QQ 群消息并提炼待办")
        self._scan_btn.clicked.connect(self.request_scan.emit)
        foot_lay.addWidget(self._scan_btn)

        foot_lay.addStretch(1)

        clear_btn = QPushButton("清完成")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setToolTip("删除所有已勾选完成的待办")
        clear_btn.clicked.connect(self._clear_done)
        foot_lay.addWidget(clear_btn)

        self._resize_grip = QLabel("⋱")
        self._resize_grip.setToolTip("按住拖拽自由缩放浮窗")
        self._resize_grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._resize_grip.setFixedSize(18, 22)
        self._resize_grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._resize_grip.setMouseTracking(True)
        foot_lay.addWidget(self._resize_grip)

        shell_lay.addWidget(foot)
        for w_target in (self._shell, self._header, self._foot, self._resize_grip):
            w_target.installEventFilter(self)
        self.setStyleSheet(build_theme_qss(self._theme_id))
        self._apply_zoom_styles()


    def has_saved_position(self) -> bool:
        return self._saved_pos is not None

    def ensure_inside_screen(self, available_geo: QRect, *, margin: int = 32) -> None:
        safe_m = max(12, min(margin, available_geo.width() // 10, available_geo.height() // 10))
        max_w = max(self.MIN_SIZE[0], available_geo.width() - safe_m * 2)
        max_h = max(self.MIN_SIZE[1], available_geo.height() - safe_m * 2)
        if self.width() > max_w or self.height() > max_h:
            self.resize(min(self.width(), max_w), min(self.height(), max_h))
        min_x = available_geo.left() + safe_m
        min_y = available_geo.top() + safe_m
        max_x = max(min_x, available_geo.right() - self.width() - safe_m)
        max_y = max(min_y, available_geo.bottom() - self.height() - safe_m)
        self.move(max(min_x, min(self.x(), max_x)), max(min_y, min(self.y(), max_y)))

    def restore_saved_position(self, available_geo: QRect) -> None:
        if self._saved_pos is None:
            return
        self.move(self._saved_pos[0], self._saved_pos[1])
        self.ensure_inside_screen(available_geo, margin=32)

    def _save_ui_state(self) -> None:
        save_ui_state(
            {
                "width": int(self.width()),
                "height": int(self.height()),
                "x": int(self.x()),
                "y": int(self.y()),
                "zoom": round(self._zoom, 2),
                "theme": self._theme_id,
            },
            self._state_path,
        )

    def _cycle_theme(self) -> None:
        ids = [t[0] for t in THEME_OPTIONS]
        idx = (ids.index(self._theme_id) + 1) % len(ids) if self._theme_id in ids else 0
        nxt = ids[idx]
        self.set_theme(nxt)
        self._save_ui_state()
        self.theme_changed.emit(nxt)

    def set_theme(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id)
        self._theme_id = tid
        self._ring.set_theme(tid)
        self._theme_btn.setText(_get_theme(tid)["short_name"])
        qss = build_theme_qss(tid)
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        self._apply_zoom_styles()
        self.refresh_view()

    def get_zoom(self) -> float:
        return self._zoom

    def step_zoom(self, delta_steps: int) -> None:
        self.set_zoom(self._zoom + delta_steps * self.ZOOM_STEP)

    def set_zoom(self, zoom: float) -> None:
        clamped = max(self.ZOOM_MIN, min(self.ZOOM_MAX, round(float(zoom), 2)))
        if abs(clamped - self._zoom) < 0.005:
            self._zoom_lbl.setText(f"{int(round(self._zoom * 100))}%")
            return
        self._zoom = clamped
        self._apply_zoom_styles()
        self._save_ui_state()
        self.refresh_view()

    def _apply_zoom_styles(self) -> None:
        s = self._zoom
        pal = _get_theme(self._theme_id)
        self.setMinimumWidth(self.MIN_SIZE[0] + max(0, round((s - 1.1) * 80)))
        self._ring.set_diameter(round(36 * s))
        self._ring.set_theme(self._theme_id)
        self._title_lbl.setStyleSheet(
            f"font-size: {max(12, round(14.0 * s))}px; font-weight: 800; color: {pal['title']}; background: transparent;"
        )
        self._sub_lbl.setStyleSheet(
            f"font-size: {max(10, round(11.0 * s))}px; color: {pal['accent_text']}; font-weight: 600; background: transparent;"
        )
        self._banner.setStyleSheet(
            f"background-color: {pal['banner_bg']}; border-bottom: 1px solid {pal['card_border']}; "
            f"color: {pal['muted']}; font-size: {max(10, round(11.0 * s))}px; padding: {max(4, round(6 * s))}px 12px;"
        )
        zoom_qss = (
            f"QPushButton {{ padding: 2px 6px; border-radius: 7px; font-size: 11px; font-weight: 700; "
            f"background-color: {pal['icon_bg']}; border: 1px solid {pal['card_border']}; color: {pal['btn_text']}; }}"
            f"QPushButton:hover {{ border-color: {pal['accent_border']}; color: {pal['title']}; background-color: {pal['icon_hover']}; }}"
        )
        for zb in (self._zoom_out_btn, self._zoom_lbl, self._zoom_in_btn):
            zb.setStyleSheet(zoom_qss)
        self._add_input.setStyleSheet(f"font-size: {max(11, round(12.5 * s))}px; padding: {max(5, round(7 * s))}px 10px;")
        self._add_btn.setStyleSheet(f"font-size: {max(11, round(12.0 * s))}px; padding: {max(5, round(6 * s))}px 11px;")
        self._foot.setStyleSheet(
            f"QFrame {{ border-top: 1px solid {pal['card_border']}; background-color: {pal['foot_bg']}; "
            f"border-bottom-left-radius: 17px; border-bottom-right-radius: 17px; }} "
            f"QPushButton {{ padding: {max(4, round(5 * s))}px {max(7, round(9 * s))}px; font-size: {max(10, round(11.5 * s))}px; }}"
        )
        self._resize_grip.setStyleSheet(
            f"color: {pal['muted']}; font-size: 14px; font-weight: 700; background: transparent; border: none;"
        )
        self._zoom_lbl.setText(f"{int(round(s * 100))}%")

    def cycle_size_preset(self) -> None:
        cur_w = self.width()
        next_idx = 0
        for idx, (pw, _ph, _name) in enumerate(self.SIZE_PRESETS):
            if cur_w < pw - 20:
                next_idx = idx
                break
        tw, th, name = self.SIZE_PRESETS[next_idx]
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            tw = min(tw, max(self.MIN_SIZE[0], geo.width() - 24))
            th = min(th, max(self.MIN_SIZE[1], geo.height() - 28))
            old_right = self.x() + self.width()
            new_x = max(geo.left() + 8, min(old_right - tw, geo.right() - tw - 12))
            new_y = max(geo.top() + 8, min(self.y(), geo.bottom() - th - 12))
            self.setGeometry(new_x, new_y, tw, th)
        else:
            self.resize(tw, th)
        self._size_preset_btn.setToolTip(f"当前档位：{name} ({tw}×{th}) · 点击切换紧凑/标准/宽屏")
        self._save_ui_state()
        self.refresh_view()

    def set_scan_busy(self, busy: bool) -> None:
        self._scan_btn.setEnabled(not busy)
        self._scan_btn.setText("扫描中..." if busy else "⚡ 扫描 QQ")

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        flags = Qt.WindowType.FramelessWindowHint
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        pos = self.pos()
        self.setWindowFlags(flags)
        self.move(pos)
        self.show()
        self._pin_btn.setStyleSheet("" if self._pinned else "color: #64748b;")
        self._pin_btn.setToolTip("置顶开/关（当前已置顶）" if self._pinned else "置顶开/关（当前未置顶）")

    def _toggle_add_high(self) -> None:
        self._add_high = not self._add_high
        self._prio_btn.setStyleSheet(
            "background-color: rgba(244,63,94,65); border-color: #fb7185; color: #fb7185;" if self._add_high else ""
        )

    def _set_filter(self, key: str) -> None:
        self._filter = key
        for k, btn in self._filter_btns.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh_view()

    def _add_task(self) -> None:
        title = self._add_input.text().strip()
        if not title:
            return
        self._add_input.clear()
        self.store.add_manual_task(
            title=title,
            priority="high" if self._add_high else "medium",
            category="置顶浮窗",
        )
        self.data_changed.emit()

    def _clear_done(self) -> None:
        for t in self.store.list_tasks(include_done=True):
            if _is_done_task(t):
                self.store.delete_task(int(_task_get(t, "id", 0) or 0))
        self.data_changed.emit()

    def _on_toggle(self, task_id: int, done: bool) -> None:
        self.store.set_task_status(task_id, "done" if done else "pending")
        self.data_changed.emit()

    def _on_delete(self, task_id: int) -> None:
        self.store.delete_task(task_id)
        self.data_changed.emit()


    def refresh_view(self) -> None:
        raw_tasks = self.store.list_tasks(include_done=True)
        tasks = _sort_tasks(raw_tasks)
        stats = self.store.get_stats() or {}
        pending_cnt = int(stats.get("pending", sum(1 for t in tasks if not _is_done_task(t))))
        done_cnt = int(stats.get("done", sum(1 for t in tasks if _is_done_task(t))))
        total = int(stats.get("total", len(tasks)))
        pct = float(stats.get("completion_rate", (done_cnt / total * 100.0) if total else 0.0))

        self._ring.set_percent(pct)
        self._sub_lbl.setText(f"{pending_cnt} 待处理 · {done_cnt}/{total} 已完成")
        self._filter_btns["all"].setText(f"全部 {total}")
        self._filter_btns["pending"].setText(f"待处理 {pending_cnt}")
        qq_cnt = sum(1 for t in tasks if str(_task_get(t, "source_type", "")).startswith("qq"))
        man_cnt = total - qq_cnt
        self._filter_btns["qq"].setText(f"QQ群 {qq_cnt}")
        self._filter_btns["manual"].setText(f"手动 {man_cnt}")

        last_sync = str(stats.get("last_sync_at") or "").strip()
        last_mode = str(stats.get("last_source_mode") or "").strip()
        noise_cnt = int(stats.get("filtered_noise_count") or 0)
        if last_sync:
            mode_txt = "本地库" if "local" in last_mode else ("OneBot" if "onebot" in last_mode else "只读同步")
            self._banner.setText(f"🔒 {mode_txt} · 最近同步 {last_sync[:16]} · 已过滤 {noise_cnt} 条水群")
        else:
            self._banner.setText(f"🔒 本地只读解码不涉账号 · 已过滤 {noise_cnt} 条水群")

        if self._filter == "pending":
            visible = [t for t in tasks if not _is_done_task(t)]
        elif self._filter == "qq":
            visible = [t for t in tasks if str(_task_get(t, "source_type", "")).startswith("qq")]
        elif self._filter == "manual":
            visible = [t for t in tasks if not str(_task_get(t, "source_type", "")).startswith("qq")]
        else:
            visible = tasks

        while self._list_lay.count() > 1:
            item = self._list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if not visible:
            empty = QLabel("当前分类下暂无待办 ✨")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setObjectName("MutedLabel")
            empty.setStyleSheet("font-size: 13px; padding: 36px 8px; background: transparent;")
            self._list_lay.insertWidget(0, empty)
            return

        use_compact = self.width() < round(600 * max(1.0, self._zoom))
        for idx, t in enumerate(visible):
            card = TaskCardWidget(t, compact=use_compact, scale=self._zoom, theme_id=self._theme_id)
            card.toggled.connect(self._on_toggle)
            card.deleted.connect(self._on_delete)
            self._list_lay.insertWidget(idx, card)

    def _hit_test_edges(self, local_pos: QPoint) -> str:
        m = self.RESIZE_MARGIN
        w, h = self.width(), self.height()
        x, y = local_pos.x(), local_pos.y()
        edges = ""
        if y <= m:
            edges += "T"
        elif y >= h - m:
            edges += "B"
        if x <= m:
            edges += "L"
        elif x >= w - m:
            edges += "R"
        return edges

    @staticmethod
    def _cursor_for_edges(edges: str) -> Qt.CursorShape | None:
        if edges in ("TL", "BR"):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in ("TR", "BL"):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in ("L", "R"):
            return Qt.CursorShape.SizeHorCursor
        if edges in ("T", "B"):
            return Qt.CursorShape.SizeVerCursor
        return None

    def _update_hover_cursor(self, local_pos: QPoint) -> None:
        cur = self._cursor_for_edges(self._hit_test_edges(local_pos))
        if cur is not None:
            self.setCursor(cur)
        else:
            self.unsetCursor()

    def _begin_resize(self, edges: str, global_pos: QPoint) -> None:
        self._resize_edges = edges
        self._resize_start_global = global_pos
        self._resize_start_geo = QRect(self.geometry())
        self._drag_offset = None
        cur = self._cursor_for_edges(edges)
        if cur is not None:
            self.setCursor(cur)

    def _apply_resize(self, global_pos: QPoint) -> None:
        if not self._resize_edges or self._resize_start_global is None or self._resize_start_geo is None:
            return
        delta = global_pos - self._resize_start_global
        geo = QRect(self._resize_start_geo)
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if "R" in self._resize_edges:
            geo.setRight(max(geo.left() + min_w - 1, geo.right() + delta.x()))
        if "B" in self._resize_edges:
            geo.setBottom(max(geo.top() + min_h - 1, geo.bottom() + delta.y()))
        if "L" in self._resize_edges:
            geo.setLeft(min(geo.right() - min_w + 1, geo.left() + delta.x()))
        if "T" in self._resize_edges:
            geo.setTop(min(geo.bottom() - min_h + 1, geo.top() + delta.y()))
        self.setGeometry(geo)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        etype = event.type()
        grip = getattr(self, "_resize_grip", None)
        if grip is not None and watched is grip:
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._begin_resize("BR", event.globalPosition().toPoint())
                return True
            if etype == QEvent.Type.MouseMove and self._resize_edges and (event.buttons() & Qt.MouseButton.LeftButton):
                self._apply_resize(event.globalPosition().toPoint())
                return True
            if etype == QEvent.Type.MouseButtonRelease and self._resize_edges:
                self._resize_edges = ""
                self._resize_start_global = None
                self._resize_start_geo = None
                self._save_ui_state()
                self.refresh_view()
                return True
        elif watched in (self._shell, self._header, self._foot):
            if etype == QEvent.Type.MouseMove:
                local_pos = self.mapFromGlobal(event.globalPosition().toPoint())
                if self._resize_edges and (event.buttons() & Qt.MouseButton.LeftButton):
                    self._apply_resize(event.globalPosition().toPoint())
                    return True
                if not (event.buttons() & Qt.MouseButton.LeftButton):
                    cur = self._cursor_for_edges(self._hit_test_edges(local_pos))
                    if cur is not None:
                        watched.setCursor(cur)
                    elif watched is self._header:
                        watched.setCursor(Qt.CursorShape.OpenHandCursor)
                    else:
                        watched.unsetCursor()
            elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                edges = self._hit_test_edges(self.mapFromGlobal(event.globalPosition().toPoint()))
                if edges:
                    self._begin_resize(edges, event.globalPosition().toPoint())
                    return True
            elif etype == QEvent.Type.MouseButtonRelease and self._resize_edges:
                self._resize_edges = ""
                self._resize_start_global = None
                self._resize_start_geo = None
                self._save_ui_state()
                self.refresh_view()
                return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            local_pos = event.position().toPoint()
            edges = self._hit_test_edges(local_pos)
            if edges:
                self._begin_resize(edges, event.globalPosition().toPoint())
                return
            if self._header.geometry().contains(self._shell.mapFromParent(local_pos)):
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self._header.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: Any) -> None:
        if self._resize_edges and (event.buttons() & Qt.MouseButton.LeftButton):
            self._apply_resize(event.globalPosition().toPoint())
            return
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            return
        self._update_hover_cursor(event.position().toPoint())

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            was_resizing = bool(self._resize_edges)
            changed = bool(self._resize_edges or self._drag_offset is not None)
            self._resize_edges = ""
            self._resize_start_global = None
            self._resize_start_geo = None
            self._drag_offset = None
            self._header.setCursor(Qt.CursorShape.OpenHandCursor)
            self.unsetCursor()
            if changed:
                self._save_ui_state()
            if was_resizing:
                self.refresh_view()

    def wheelEvent(self, event: Any) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.step_zoom(1)
            elif delta < 0:
                self.step_zoom(-1)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event: Any) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            key = event.key()
            if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.step_zoom(1)
                event.accept()
                return
            if key == Qt.Key.Key_Minus:
                self.step_zoom(-1)
                event.accept()
                return
            if key == Qt.Key.Key_0:
                self.set_zoom(1.0)
                event.accept()
                return
        super().keyPressEvent(event)


class DesktopMainWindow(QMainWindow):
    """Pure 2-tab QQ 待办助手 Desktop Studio (`📋 日常待办` + `🐧 QQ 同步与 AI`)."""

    switch_to_floating = Signal()
    switch_to_pill = Signal()
    request_scan = Signal()
    data_changed = Signal()
    config_saved = Signal(dict)
    theme_changed = Signal(str)

    def __init__(
        self,
        store: TodoStore,
        config: dict[str, Any] | None = None,
        parent: QWidget | None = None,
        *,
        state_path: Path | None = None,
    ):
        super().__init__(parent)
        self.store = store
        self._config: dict[str, Any] = copy.deepcopy(config) if isinstance(config, dict) else load_config()
        self._state_path = Path(state_path) if state_path is not None else get_ui_state_path()

        saved_ui = load_ui_state(self._state_path)
        cfg_theme = (self._config.get("ui") or {}).get("theme") if isinstance(self._config.get("ui"), dict) else None
        self._theme_id = _normalize_theme_id(saved_ui.get("theme") or cfg_theme)

        self._source_filter = "all"
        self._quick_prio = "medium"
        self._cfg_syncing = False
        self._provider_drafts: dict[str, dict[str, str]] = {}
        self._active_provider = "ollama"
        self._qq_test_thread: QQSourceTestWorkerThread | None = None
        self._llm_test_thread: LLMTestWorkerThread | None = None
        self._llm_models_thread: LLMModelsWorkerThread | None = None
        self._update_check_thread: UpdateCheckWorkerThread | None = None
        self._update_apply_thread: UpdateApplyWorkerThread | None = None
        self._latest_update_info: dict[str, Any] | None = None

        self.setWindowTitle("QQ 待办助手 · 桌面工作台")
        self.setWindowIcon(make_app_icon())
        self.resize(1160, 740)
        self.setMinimumSize(1090, 640)

        root = QWidget()
        root.setObjectName("MainRoot")
        self.setCentralWidget(root)
        main_lay = QHBoxLayout(root)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # Left Sidebar (Clean 2-tab navigation + 4-skin quick switcher + Floating/Pill launchers)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(226)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(16, 20, 16, 16)
        sb_lay.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(make_app_icon(38).pixmap(38, 38))
        brand_row.addWidget(icon_lbl)
        b_col = QVBoxLayout()
        b_col.setSpacing(2)
        b_t = QLabel("QQ 待办助手")
        b_t.setObjectName("BrandTitle")
        b_t.setStyleSheet("font-size: 16px; font-weight: 800;")
        b_s = QLabel("本地只读 · 不登账号 · 4 套皮肤")
        b_s.setObjectName("BrandSub")
        b_s.setStyleSheet("font-size: 10px; font-weight: 700;")
        b_col.addWidget(b_t)
        b_col.addWidget(b_s)
        brand_row.addLayout(b_col, 1)
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(14)

        self._nav_btns: list[QPushButton] = []
        for idx, text in enumerate(("📋  日常待办", "🐧  QQ 同步与 AI")):
            b = QPushButton(text)
            b.setProperty("nav", True)
            b.setProperty("active", idx == 0)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            self._nav_btns.append(b)
            sb_lay.addWidget(b)

        sb_lay.addStretch(1)

        # 4-skin quick switcher card
        theme_card = QFrame()
        theme_card.setObjectName("ThemeCard")
        t_lay = QVBoxLayout(theme_card)
        t_lay.setContentsMargins(10, 9, 10, 9)
        t_lay.setSpacing(6)
        t_lbl = QLabel("🎨 4 套 QQ 皮肤")
        t_lbl.setObjectName("MutedLabel")
        t_lbl.setStyleSheet("font-size: 11px; font-weight: 700;")
        t_lay.addWidget(t_lbl)
        self._theme_combo = QComboBox()
        for tid, tname, _short in THEME_OPTIONS:
            self._theme_combo.addItem(tname, tid)
        t_idx = self._theme_combo.findData(self._theme_id)
        if t_idx >= 0:
            self._theme_combo.setCurrentIndex(t_idx)
        self._theme_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        t_lay.addWidget(self._theme_combo)
        sb_lay.addWidget(theme_card)

        self._side_scan_btn = QPushButton("⚡ 立即扫描 QQ")
        self._side_scan_btn.setProperty("primary", True)
        self._side_scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._side_scan_btn.setToolTip("立即读取本地 QQ 数据源并提炼新待办")
        self._side_scan_btn.clicked.connect(self.request_scan.emit)
        sb_lay.addWidget(self._side_scan_btn)

        to_float_btn = QPushButton("📌 置顶浮窗")
        to_float_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        to_float_btn.clicked.connect(self.switch_to_floating.emit)
        sb_lay.addWidget(to_float_btn)

        to_pill_btn = QPushButton("● 贴边球")
        to_pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        to_pill_btn.clicked.connect(self.switch_to_pill.emit)
        sb_lay.addWidget(to_pill_btn)

        main_lay.addWidget(sidebar)

        # Stacked 2-Tab Pages
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_todo_page())
        self._stack.addWidget(self._build_sync_ai_page())
        self._stack.setCurrentIndex(0)
        main_lay.addWidget(self._stack, 1)

        self._load_config_into_form(self._config)
        self.set_theme(self._theme_id, persist=False)


    def _build_todo_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)

        # Top privacy & status ribbon
        ribbon = QFrame()
        ribbon.setObjectName("RibbonBar")
        rb = QHBoxLayout(ribbon)
        rb.setContentsMargins(14, 9, 12, 9)
        rb.setSpacing(8)

        self._ribbon_privacy = QLabel("🔒 本地只读 · 不登账号")
        self._ribbon_privacy.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
        rb.addWidget(self._ribbon_privacy)

        self._sync_pill = QLabel("● 就绪")
        self._sync_pill.setStyleSheet("font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 10px;")
        rb.addWidget(self._sync_pill)
        rb.addStretch(1)

        self._ribbon_theme_btns: dict[str, QPushButton] = {}
        for tid, _full, short_name in THEME_OPTIONS:
            tb = QPushButton(short_name)
            tb.setProperty("chip", True)
            tb.setProperty("active", tid == self._theme_id)
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.clicked.connect(lambda _=False, t=tid: self.set_theme(t))
            self._ribbon_theme_btns[tid] = tb
            rb.addWidget(tb)

        rb_float = QPushButton("📌 置顶浮窗")
        rb_float.setCursor(Qt.CursorShape.PointingHandCursor)
        rb_float.clicked.connect(self.switch_to_floating.emit)
        rb.addWidget(rb_float)

        rb_pill = QPushButton("● 贴边球")
        rb_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        rb_pill.clicked.connect(self.switch_to_pill.emit)
        rb.addWidget(rb_pill)
        lay.addWidget(ribbon)

        # Two-column workspace body
        body = QHBoxLayout()
        body.setSpacing(14)

        # Left stats & status column
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        left_host = QWidget()
        left_host.setFixedWidth(264)
        left_host.setLayout(left_col)

        ring_card = QFrame()
        ring_card.setObjectName("KpiCard")
        rl = QHBoxLayout(ring_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(14)
        self._main_ring = ProgressRingWidget(66, theme_id=self._theme_id)
        rl.addWidget(self._main_ring)
        r_txt = QVBoxLayout()
        r_txt.setSpacing(3)
        rl1 = QLabel("今日完成率")
        rl1.setObjectName("MutedLabel")
        rl1.setStyleSheet("font-size: 12px; font-weight: 700;")
        self._kpi_pct_lbl = QLabel("0%")
        self._kpi_pct_lbl.setObjectName("KpiRatio")
        self._kpi_pct_lbl.setStyleSheet("font-size: 22px; font-weight: 800;")
        self._kpi_ratio_lbl = QLabel("0 / 0 项已完成")
        self._kpi_ratio_lbl.setObjectName("MutedLabel")
        self._kpi_ratio_lbl.setStyleSheet("font-size: 11.5px;")
        r_txt.addWidget(rl1)
        r_txt.addWidget(self._kpi_pct_lbl)
        r_txt.addWidget(self._kpi_ratio_lbl)
        rl.addLayout(r_txt, 1)
        left_col.addWidget(ring_card)

        self._kpi_pending_val = self._make_kpi_card(left_col, "待处理", "0", "当前待办与预警任务")
        self._kpi_noise_val = self._make_kpi_card(left_col, "已过滤水群", "0", "自动屏蔽 +1 / 收到 / 闲聊")
        self._kpi_done_val = self._make_kpi_card(left_col, "今日已完成", "0", "已完成事项自动沉底")

        # Active Theme & Source Mode status card
        status_card = QFrame()
        status_card.setObjectName("PanelCard")
        sc_lay = QVBoxLayout(status_card)
        sc_lay.setContentsMargins(14, 12, 14, 12)
        sc_lay.setSpacing(5)
        sc_h = QLabel("当前工作态")
        sc_h.setObjectName("SectionHeading")
        sc_h.setStyleSheet("font-size: 11.5px; font-weight: 700;")
        self._status_theme_lbl = QLabel("皮肤：星夜企鹅蓝")
        self._status_theme_lbl.setStyleSheet("font-size: 12px; font-weight: 600; background: transparent;")
        self._status_source_lbl = QLabel("数据源：本地只读解码 nt_msg.db")
        self._status_source_lbl.setWordWrap(True)
        self._status_source_lbl.setStyleSheet("font-size: 12px; background: transparent;")
        self._status_ai_lbl = QLabel("AI 引擎：Ollama (qwen2.5:7b)")
        self._status_ai_lbl.setWordWrap(True)
        self._status_ai_lbl.setObjectName("MutedLabel")
        self._status_ai_lbl.setStyleSheet("font-size: 11.5px;")
        go_cfg_btn = QPushButton("🐧 配置 QQ 数据源与 AI →")
        go_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        go_cfg_btn.clicked.connect(lambda: self._switch_tab(1))
        sc_lay.addWidget(sc_h)
        sc_lay.addWidget(self._status_theme_lbl)
        sc_lay.addWidget(self._status_source_lbl)
        sc_lay.addWidget(self._status_ai_lbl)
        sc_lay.addSpacing(4)
        sc_lay.addWidget(go_cfg_btn)
        left_col.addWidget(status_card)
        left_col.addStretch(1)
        body.addWidget(left_host)

        # Right task workspace column
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        # Quick-add bar
        add_card = QFrame()
        add_card.setObjectName("PanelCard")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(8)
        self._m_title = QLineEdit()
        self._m_title.setPlaceholderText("随手记一条待办，回车直接存...")
        self._m_title.returnPressed.connect(self._add_task)
        al.addWidget(self._m_title, 3)

        self._m_due = QLineEdit()
        self._m_due.setPlaceholderText("截止时间（可选）")
        self._m_due.returnPressed.connect(self._add_task)
        al.addWidget(self._m_due, 1)

        self._m_prio_pill = QPushButton("优先级：普通")
        self._m_prio_pill.setProperty("chip", True)
        self._m_prio_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._m_prio_pill.setToolTip("点击切换优先级：普通 → 高优 → 低优")
        self._m_prio_pill.clicked.connect(self._cycle_quick_priority)
        al.addWidget(self._m_prio_pill)

        add_btn = QPushButton("回车新建")
        add_btn.setProperty("primary", True)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._add_task)
        al.addWidget(add_btn)
        right_col.addWidget(add_card)

        # Source filter pills + Live search + Scan/Clear
        bar = QHBoxLayout()
        bar.setSpacing(7)
        self._source_filter_btns: dict[str, QPushButton] = {}
        for k, label in (("all", "全部"), ("qq", "QQ 群提炼"), ("manual", "手动新建")):
            b = QPushButton(label)
            b.setProperty("chip", True)
            b.setProperty("active", k == self._source_filter)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, key=k: self._set_source_filter(key))
            self._source_filter_btns[k] = b
            bar.addWidget(b)
        bar.addStretch(1)

        self._m_search = QLineEdit()
        self._m_search.setPlaceholderText("搜索待办、群名或备注...")
        self._m_search.setMinimumWidth(110)
        self._m_search.setMaximumWidth(210)
        self._m_search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._m_search.textChanged.connect(lambda _: self.refresh_view())
        bar.addWidget(self._m_search)

        self._main_scan_btn = QPushButton("⚡ 扫描 QQ")
        self._main_scan_btn.setProperty("primary", True)
        self._main_scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._main_scan_btn.clicked.connect(self.request_scan.emit)
        bar.addWidget(self._main_scan_btn)

        clear_btn = QPushButton("清完成")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_done)
        bar.addWidget(clear_btn)
        right_col.addLayout(bar)

        # Scrollable task list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._m_list_host = QWidget()
        self._m_list_host.setMinimumWidth(0)
        self._m_list_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._m_list_host.setStyleSheet("background: transparent;")
        self._m_list_lay = QVBoxLayout(self._m_list_host)
        self._m_list_lay.setContentsMargins(0, 2, 6, 8)
        self._m_list_lay.setSpacing(9)
        self._m_list_lay.addStretch(1)
        scroll.setWidget(self._m_list_host)
        right_col.addWidget(scroll, 1)

        body.addLayout(right_col, 1)
        lay.addLayout(body, 1)
        return page

    def _make_kpi_card(self, parent_lay: QVBoxLayout, label: str, val: str, sub: str) -> QLabel:
        card = QFrame()
        card.setObjectName("KpiCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(15, 11, 15, 11)
        cl.setSpacing(2)
        top_row = QHBoxLayout()
        l1 = QLabel(label)
        l1.setObjectName("MutedLabel")
        l1.setStyleSheet("font-size: 12px; font-weight: 700;")
        l2 = QLabel(val)
        l2.setStyleSheet("font-size: 24px; font-weight: 800; background: transparent;")
        top_row.addWidget(l1)
        top_row.addStretch(1)
        top_row.addWidget(l2)
        sub_l = QLabel(sub)
        sub_l.setObjectName("MutedLabel")
        sub_l.setStyleSheet("font-size: 11px;")
        cl.addLayout(top_row)
        cl.addWidget(sub_l)
        parent_lay.addWidget(card)
        return l2


    def _build_sync_ai_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("SyncPage")
        page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        page.setStyleSheet("QWidget#SyncPage { background: transparent; }")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(22, 18, 22, 20)
        lay.setSpacing(14)

        h = QLabel("QQ 双模式同步与 AI 模型引擎")
        h.setObjectName("PageHeading")
        h.setStyleSheet("font-size: 21px; font-weight: 800;")
        lay.addWidget(h)
        sub_h = QLabel("100% 本地只读采集 · 严禁任何发消息或改写操作 · 自由切换本地 Ollama / LM Studio 与 DeepSeek API")
        sub_h.setObjectName("MutedLabel")
        sub_h.setWordWrap(True)
        sub_h.setStyleSheet("font-size: 12.5px;")
        lay.addWidget(sub_h)

        # Section A — QQ 双模式数据源配置
        qq_card = QFrame()
        qq_card.setObjectName("PanelCard")
        ql = QVBoxLayout(qq_card)
        ql.setContentsMargins(18, 15, 18, 15)
        ql.setSpacing(10)

        sec_a = QLabel("🐧 Section A · QQ 双模式数据源配置（100% 本地只读）")
        sec_a.setObjectName("BrandTitle")
        sec_a.setStyleSheet("font-size: 14.5px; font-weight: 800;")
        ql.addWidget(sec_a)

        row_mode = QHBoxLayout()
        row_mode.setSpacing(8)
        m_lbl = QLabel("数据源模式：")
        m_lbl.setFixedWidth(92)
        row_mode.addWidget(m_lbl)
        self._qq_mode_combo = QComboBox()
        for code, label in QQ_SOURCE_OPTIONS:
            self._qq_mode_combo.addItem(label, code)
        self._qq_mode_combo.currentIndexChanged.connect(self._on_qq_mode_changed)
        row_mode.addWidget(self._qq_mode_combo, 1)
        ql.addLayout(row_mode)

        self._qq_privacy_banner = QLabel("")
        self._qq_privacy_banner.setWordWrap(True)
        ql.addWidget(self._qq_privacy_banner)

        # Local DB controls
        self._local_db_box = QWidget()
        self._local_db_box.setObjectName("LocalDbBox")
        self._local_db_box.setStyleSheet("QWidget#LocalDbBox { background: transparent; }")
        ldb_lay = QVBoxLayout(self._local_db_box)
        ldb_lay.setContentsMargins(0, 2, 0, 2)
        ldb_lay.setSpacing(8)

        r_path = QHBoxLayout()
        r_path.setSpacing(8)
        p_lbl = QLabel("数据库路径：")
        p_lbl.setFixedWidth(92)
        r_path.addWidget(p_lbl)
        self._ldb_path = QLineEdit()
        self._ldb_path.setPlaceholderText("nt_msg.db 或 nt_msg_plain.db 路径（可点击右侧自动探测）")
        r_path.addWidget(self._ldb_path, 1)

        detect_btn = QPushButton("🔍 自动探测本机 QQNT")
        detect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        detect_btn.clicked.connect(self._on_detect_qq_dbs)
        r_path.addWidget(detect_btn)

        browse_btn = QPushButton("📂 浏览")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self._on_browse_qq_db)
        r_path.addWidget(browse_btn)
        ldb_lay.addLayout(r_path)

        r_key = QHBoxLayout()
        r_key.setSpacing(8)
        k_lbl = QLabel("DB Key：")
        k_lbl.setFixedWidth(92)
        r_key.addWidget(k_lbl)
        self._ldb_key = QLineEdit()
        self._ldb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._ldb_key.setPlaceholderText("SQLCipher 密钥（明文 nt_msg_plain.db 可留空）")
        r_key.addWidget(self._ldb_key, 1)

        self._ldb_key_eye = QPushButton("显示")
        self._ldb_key_eye.setProperty("iconBtn", True)
        self._ldb_key_eye.setCheckable(True)
        self._ldb_key_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ldb_key_eye.clicked.connect(
            lambda: self._toggle_secret_echo(self._ldb_key, self._ldb_key_eye)
        )
        r_key.addWidget(self._ldb_key_eye)

        self._ldb_private_chk = QCheckBox("含私聊消息")
        self._ldb_private_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        r_key.addWidget(self._ldb_private_chk)
        ldb_lay.addLayout(r_key)
        ql.addWidget(self._local_db_box)

        # OneBot controls
        self._onebot_box = QWidget()
        self._onebot_box.setObjectName("OneBotBox")
        self._onebot_box.setStyleSheet("QWidget#OneBotBox { background: transparent; }")
        ob_lay = QVBoxLayout(self._onebot_box)
        ob_lay.setContentsMargins(0, 2, 0, 2)
        ob_lay.setSpacing(8)

        r_ob_url = QHBoxLayout()
        r_ob_url.setSpacing(8)
        ou_lbl = QLabel("OneBot 地址：")
        ou_lbl.setFixedWidth(92)
        r_ob_url.addWidget(ou_lbl)
        self._ob_url = QLineEdit()
        self._ob_url.setPlaceholderText("http://127.0.0.1:3000")
        r_ob_url.addWidget(self._ob_url, 1)

        r_ob_url.addWidget(QLabel("每群拉取条数："))
        self._ob_limit = QSpinBox()
        self._ob_limit.setRange(5, 200)
        self._ob_limit.setValue(40)
        r_ob_url.addWidget(self._ob_limit)
        ob_lay.addLayout(r_ob_url)

        r_ob_tok = QHBoxLayout()
        r_ob_tok.setSpacing(8)
        ot_lbl = QLabel("Access Token：")
        ot_lbl.setFixedWidth(92)
        r_ob_tok.addWidget(ot_lbl)
        self._ob_token = QLineEdit()
        self._ob_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._ob_token.setPlaceholderText("可选 · 仅用于本机只读鉴权")
        r_ob_tok.addWidget(self._ob_token, 1)

        self._ob_tok_eye = QPushButton("显示")
        self._ob_tok_eye.setProperty("iconBtn", True)
        self._ob_tok_eye.setCheckable(True)
        self._ob_tok_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ob_tok_eye.clicked.connect(
            lambda: self._toggle_secret_echo(self._ob_token, self._ob_tok_eye)
        )
        r_ob_tok.addWidget(self._ob_tok_eye)
        ob_lay.addLayout(r_ob_tok)
        ql.addWidget(self._onebot_box)

        # Section A action row
        r_qq_act = QHBoxLayout()
        r_qq_act.setSpacing(8)
        self._qq_status_msg = QLabel("提示：支持先测试数据源，再一键扫描提炼待办。")
        self._qq_status_msg.setObjectName("MutedLabel")
        self._qq_status_msg.setWordWrap(True)
        self._qq_status_msg.setStyleSheet("font-size: 12px;")
        r_qq_act.addWidget(self._qq_status_msg, 1)

        self._test_qq_btn = QPushButton("🔌 测试 QQ 数据源")
        self._test_qq_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_qq_btn.clicked.connect(self._start_test_qq_source)
        r_qq_act.addWidget(self._test_qq_btn)

        self._tab_scan_btn = QPushButton("⚡ 立即扫描提炼待办")
        self._tab_scan_btn.setProperty("primary", True)
        self._tab_scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tab_scan_btn.clicked.connect(self.request_scan.emit)
        r_qq_act.addWidget(self._tab_scan_btn)
        ql.addLayout(r_qq_act)
        lay.addWidget(qq_card)

        # Section B — AI 模型引擎配置
        ai_card = QFrame()
        ai_card.setObjectName("PanelCard")
        al = QVBoxLayout(ai_card)
        al.setContentsMargins(18, 15, 18, 15)
        al.setSpacing(10)

        sec_b = QLabel("🤖 Section B · AI 模型引擎配置（本地模型 / DeepSeek 自由切换）")
        sec_b.setObjectName("BrandTitle")
        sec_b.setStyleSheet("font-size: 14.5px; font-weight: 800;")
        al.addWidget(sec_b)

        r_prov = QHBoxLayout()
        r_prov.setSpacing(8)
        pr_lbl = QLabel("推理引擎：")
        pr_lbl.setFixedWidth(92)
        r_prov.addWidget(pr_lbl)
        self._ai_provider = QComboBox()
        for code, label in AI_PROVIDER_OPTIONS:
            self._ai_provider.addItem(label, code)
        self._ai_provider.currentIndexChanged.connect(self._on_ai_provider_changed)
        r_prov.addWidget(self._ai_provider, 1)
        al.addLayout(r_prov)

        self._ai_privacy_banner = QLabel("")
        self._ai_privacy_banner.setWordWrap(True)
        al.addWidget(self._ai_privacy_banner)

        r_url = QHBoxLayout()
        r_url.setSpacing(8)
        u_lbl = QLabel("接口地址：")
        u_lbl.setFixedWidth(92)
        r_url.addWidget(u_lbl)
        self._ai_base_url = QLineEdit()
        self._ai_base_url.setPlaceholderText("http://127.0.0.1:11434")
        r_url.addWidget(self._ai_base_url, 1)
        al.addLayout(r_url)

        r_mod = QHBoxLayout()
        r_mod.setSpacing(8)
        mo_lbl = QLabel("模型名称：")
        mo_lbl.setFixedWidth(92)
        r_mod.addWidget(mo_lbl)
        self._ai_model = QLineEdit()
        self._ai_model.setPlaceholderText("qwen2.5:7b")
        r_mod.addWidget(self._ai_model, 1)

        self._ai_model_picker = QComboBox()
        self._ai_model_picker.setMinimumWidth(168)
        self._ai_model_picker.activated.connect(self._on_model_picker_activated)
        r_mod.addWidget(self._ai_model_picker)

        self._fetch_models_btn = QPushButton("📋 获取模型列表")
        self._fetch_models_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_models_btn.clicked.connect(self._start_fetch_models)
        r_mod.addWidget(self._fetch_models_btn)
        al.addLayout(r_mod)

        r_akey = QHBoxLayout()
        r_akey.setSpacing(8)
        ak_lbl = QLabel("API Key：")
        ak_lbl.setFixedWidth(92)
        r_akey.addWidget(ak_lbl)
        self._ai_api_key = QLineEdit()
        self._ai_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        r_akey.addWidget(self._ai_api_key, 1)

        self._ai_key_eye = QPushButton("显示")
        self._ai_key_eye.setProperty("iconBtn", True)
        self._ai_key_eye.setCheckable(True)
        self._ai_key_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ai_key_eye.clicked.connect(
            lambda: self._toggle_secret_echo(self._ai_api_key, self._ai_key_eye)
        )
        r_akey.addWidget(self._ai_key_eye)
        al.addLayout(r_akey)

        # Sync cadence & auto-complete controls
        r_sync = QHBoxLayout()
        r_sync.setSpacing(12)
        self._sync_enabled_chk = QCheckBox("开启定时自动扫描")
        self._sync_enabled_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        r_sync.addWidget(self._sync_enabled_chk)

        r_sync.addWidget(QLabel("间隔(分)："))
        self._sync_interval = QSpinBox()
        self._sync_interval.setRange(5, 240)
        self._sync_interval.setValue(15)
        r_sync.addWidget(self._sync_interval)

        r_sync.addWidget(QLabel("回看(小时)："))
        self._sync_lookback = QSpinBox()
        self._sync_lookback.setRange(1, 168)
        self._sync_lookback.setValue(24)
        r_sync.addWidget(self._sync_lookback)

        self._sync_autocomplete_chk = QCheckBox("根据群聊后续自动画勾")
        self._sync_autocomplete_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        r_sync.addWidget(self._sync_autocomplete_chk)
        r_sync.addStretch(1)
        al.addLayout(r_sync)

        r_ai_act = QHBoxLayout()
        r_ai_act.setSpacing(8)
        self._ai_status_msg = QLabel("提示：修改后点击「💾 保存全部配置」立即持久化并生效。")
        self._ai_status_msg.setObjectName("MutedLabel")
        self._ai_status_msg.setWordWrap(True)
        self._ai_status_msg.setStyleSheet("font-size: 12px;")
        r_ai_act.addWidget(self._ai_status_msg, 1)

        self._test_llm_btn = QPushButton("🔌 测试模型连接")
        self._test_llm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_llm_btn.clicked.connect(self._start_test_llm)
        r_ai_act.addWidget(self._test_llm_btn)

        save_btn = QPushButton("💾 保存全部配置")
        save_btn.setProperty("primary", True)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_all_config)
        r_ai_act.addWidget(save_btn)
        al.addLayout(r_ai_act)
        lay.addWidget(ai_card)

        # Section C — Compact GitHub Software Updater
        upd_card = QFrame()
        upd_card.setObjectName("PanelCard")
        ul = QHBoxLayout(upd_card)
        ul.setContentsMargins(18, 12, 18, 12)
        ul.setSpacing(10)

        upd_info_col = QVBoxLayout()
        upd_info_col.setSpacing(3)
        mode_hint = (
            ("Git 仓库" if _detect_install_mode(PROJECT_ROOT) == "git" else "ZIP 绿色包")
            if (_UPDATER_AVAILABLE and _detect_install_mode is not None)
            else "独立运行"
        )
        upd_title = QLabel(f"Section C · 软件更新（当前 v{_BRIDGE_APP_VERSION} · {mode_hint}）")
        upd_title.setObjectName("BrandTitle")
        upd_title.setStyleSheet("font-size: 13.5px; font-weight: 800;")
        self._upd_status_lbl = QLabel(
            "检查 GitHub 仓库最新版本，安全更新自动保留数据库与个人配置。"
            if _UPDATER_AVAILABLE
            else "独立运行模式：未检测到内置 bridge.updater 模块。"
        )
        self._upd_status_lbl.setObjectName("MutedLabel")
        self._upd_status_lbl.setWordWrap(True)
        self._upd_status_lbl.setStyleSheet("font-size: 12px;")
        upd_info_col.addWidget(upd_title)
        upd_info_col.addWidget(self._upd_status_lbl)
        ul.addLayout(upd_info_col, 1)

        self._upd_check_btn = QPushButton("检查更新")
        self._upd_check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_check_btn.setEnabled(_UPDATER_AVAILABLE)
        self._upd_check_btn.clicked.connect(self._start_check_updates)
        ul.addWidget(self._upd_check_btn)

        self._upd_apply_btn = QPushButton("一键安全更新")
        self._upd_apply_btn.setProperty("primary", True)
        self._upd_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_apply_btn.setEnabled(False)
        self._upd_apply_btn.clicked.connect(self._start_apply_update)
        ul.addWidget(self._upd_apply_btn)
        lay.addWidget(upd_card)

        lay.addStretch(1)

        scroll.setWidget(page)
        return scroll


    def current_theme(self) -> str:
        return self._theme_id

    def _switch_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        for i, b in enumerate(self._nav_btns):
            b.setProperty("active", i == index)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _on_theme_combo_changed(self, _idx: int = -1) -> None:
        tid = str(self._theme_combo.currentData() or DEFAULT_THEME_ID)
        self.set_theme(tid)

    def set_theme(self, theme_id: str, *, persist: bool = True) -> None:
        tid = _normalize_theme_id(theme_id)
        self._theme_id = tid
        idx = self._theme_combo.findData(tid)
        if idx >= 0 and self._theme_combo.currentIndex() != idx:
            self._theme_combo.blockSignals(True)
            self._theme_combo.setCurrentIndex(idx)
            self._theme_combo.blockSignals(False)
        for k, btn in self._ribbon_theme_btns.items():
            btn.setProperty("active", k == tid)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.setStyleSheet(build_theme_qss(tid))
        self._apply_theme_widgets(tid)
        if persist:
            save_ui_state({"theme": tid}, self._state_path)
            ui_cfg = self._config.setdefault("ui", {})
            if isinstance(ui_cfg, dict):
                ui_cfg["theme"] = tid
        self.refresh_view()
        self.theme_changed.emit(tid)

    def _apply_theme_widgets(self, theme_id: str) -> None:
        pal = _get_theme(theme_id)
        is_light = bool(pal["is_light"])
        self._main_ring.set_theme(theme_id)
        self._kpi_pending_val.setStyleSheet(
            f"color: {pal['kpi_pending']}; font-size: 24px; font-weight: 800; background: transparent;"
        )
        self._kpi_noise_val.setStyleSheet(
            f"color: {pal['kpi_noise']}; font-size: 24px; font-weight: 800; background: transparent;"
        )
        self._kpi_done_val.setStyleSheet(
            f"color: {pal['kpi_done']}; font-size: 24px; font-weight: 800; background: transparent;"
        )
        pill_bg = "rgba(2, 132, 199, 22)" if is_light else "rgba(14, 165, 233, 38)"
        pill_fg = "#0369a1" if is_light else "#7dd3fc"
        pill_bd = "rgba(2, 132, 199, 95)" if is_light else "rgba(56, 189, 248, 110)"
        self._sync_pill.setStyleSheet(
            f"color: {pill_fg}; background-color: {pill_bg}; border: 1px solid {pill_bd}; "
            "border-radius: 10px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
        )
        self._ribbon_privacy.setStyleSheet(
            f"color: {pal['title']}; font-size: 12px; font-weight: 700; background: transparent;"
        )
        self._update_qq_privacy_banner()
        self._update_ai_privacy_banner()
        self._refresh_status_card()

    def _update_qq_privacy_banner(self) -> None:
        mode = str(self._qq_mode_combo.currentData() or "local_db")
        is_light = _is_light_theme(self._theme_id)
        if mode == "onebot":
            txt = "⚡ 仅连接本机 127.0.0.1 OneBot 只读接口 · 严禁发消息接口"
            fg = "#b45309" if is_light else "#fcd34d"
            bg = "rgba(217, 119, 6, 20)" if is_light else "rgba(245, 158, 11, 28)"
            bd = "rgba(217, 119, 6, 115)" if is_light else "rgba(251, 191, 36, 110)"
        elif mode == "auto":
            txt = "🔒 自动模式：优先纯本地只读解码 nt_msg.db，未就绪时自动回退本机 OneBot 只读接口 · 零写操作"
            fg = "#0369a1" if is_light else "#7dd3fc"
            bg = "rgba(2, 132, 199, 18)" if is_light else "rgba(14, 165, 233, 28)"
            bd = "rgba(2, 132, 199, 105)" if is_light else "rgba(56, 189, 248, 110)"
        else:
            txt = "🔒 纯本地只读解码 nt_msg.db · 不登 QQ 账号 · 免导历史 · 聊天不出电脑"
            fg = "#047857" if is_light else "#6ee7b7"
            bg = "rgba(5, 150, 105, 18)" if is_light else "rgba(16, 185, 129, 28)"
            bd = "rgba(5, 150, 105, 115)" if is_light else "rgba(52, 211, 153, 110)"
        self._qq_privacy_banner.setText(txt)
        self._qq_privacy_banner.setStyleSheet(
            f"background: {bg}; border: 1px solid {bd}; border-radius: 9px; "
            f"padding: 7px 11px; color: {fg}; font-size: 12px; font-weight: 700;"
        )

    def _update_ai_privacy_banner(self) -> None:
        prov = str(self._ai_provider.currentData() or "ollama")
        preset = LLM_PROVIDER_PRESETS.get(prov) or LLM_PROVIDER_PRESETS["ollama"]
        is_light = _is_light_theme(self._theme_id)
        if prov in ("ollama", "local_openai"):
            txt = f"🔒 纯本地模型推理（断网可用 · 0 云端上传） · {preset['privacy_hint']}"
            fg = "#047857" if is_light else "#6ee7b7"
            bg = "rgba(5, 150, 105, 18)" if is_light else "rgba(16, 185, 129, 28)"
            bd = "rgba(5, 150, 105, 115)" if is_light else "rgba(52, 211, 153, 110)"
        else:
            txt = f"☁️ 本地解码 QQ 消息，仅向配置的云端 API 发送过滤水群后的精华摘要 · {preset['privacy_hint']}"
            fg = "#0369a1" if is_light else "#7dd3fc"
            bg = "rgba(2, 132, 199, 18)" if is_light else "rgba(56, 189, 248, 28)"
            bd = "rgba(2, 132, 199, 105)" if is_light else "rgba(56, 189, 248, 110)"
        self._ai_privacy_banner.setText(txt)
        self._ai_privacy_banner.setStyleSheet(
            f"background: {bg}; border: 1px solid {bd}; border-radius: 9px; "
            f"padding: 7px 11px; color: {fg}; font-size: 12px; font-weight: 700;"
        )

    @staticmethod
    def _toggle_secret_echo(line_edit: QLineEdit, btn: QPushButton) -> None:
        show = btn.isChecked()
        line_edit.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password)
        btn.setText("隐藏" if show else "显示")

    def _on_qq_mode_changed(self, _idx: int = -1) -> None:
        mode = str(self._qq_mode_combo.currentData() or "local_db")
        self._local_db_box.setVisible(mode in ("local_db", "auto"))
        self._onebot_box.setVisible(mode in ("onebot", "auto"))
        self._update_qq_privacy_banner()
        self._refresh_status_card()

    def _populate_model_picker(self, models: list[str], current_model: str = "") -> None:
        seen: list[str] = []
        for m in models:
            val = str(m or "").strip()
            if val and val not in seen:
                seen.append(val)
        self._ai_model_picker.blockSignals(True)
        self._ai_model_picker.clear()
        self._ai_model_picker.addItem("快速选择模型...", "")
        for m in seen:
            self._ai_model_picker.addItem(m, m)
        if current_model and current_model in seen:
            idx = self._ai_model_picker.findData(current_model)
            if idx >= 0:
                self._ai_model_picker.setCurrentIndex(idx)
        self._ai_model_picker.blockSignals(False)

    def _on_model_picker_activated(self, index: int) -> None:
        val = self._ai_model_picker.itemData(index)
        if isinstance(val, str) and val.strip():
            self._ai_model.setText(val.strip())

    def _on_ai_provider_changed(self, _idx: int = -1) -> None:
        if self._cfg_syncing:
            return
        if self._active_provider:
            self._provider_drafts[self._active_provider] = {
                "base_url": self._ai_base_url.text().strip(),
                "model": self._ai_model.text().strip(),
                "api_key": self._ai_api_key.text().strip(),
            }
        prov = str(self._ai_provider.currentData() or "ollama")
        self._apply_provider_fields(prov)
        self._refresh_status_card()


    def _apply_provider_fields(self, prov: str) -> None:
        preset = LLM_PROVIDER_PRESETS.get(prov) or LLM_PROVIDER_PRESETS["ollama"]
        self._cfg_syncing = True
        try:
            draft = self._provider_drafts.get(prov) or {
                "base_url": str(preset["default_url"]),
                "model": str(preset["default_model"]),
                "api_key": "",
            }
            self._ai_base_url.setPlaceholderText(str(preset["default_url"]))
            self._ai_model.setPlaceholderText(str(preset["default_model"]))
            key_ph = {
                "ollama": "本地 Ollama 无需填写 API Key",
                "local_openai": "本地 LM Studio / vLLM 一般留空即可",
                "deepseek": "输入 DeepSeek API Key（留空读 DEEPSEEK_API_KEY）",
                "openai_compatible": "输入 API Key（留空读 OPENAI_API_KEY）",
            }.get(prov, "输入 API Key")
            self._ai_api_key.setPlaceholderText(key_ph)
            self._ai_api_key.setEnabled(prov != "ollama")
            self._ai_key_eye.setEnabled(prov != "ollama")
            self._ai_base_url.setText(draft.get("base_url", ""))
            self._ai_model.setText(draft.get("model", ""))
            self._ai_api_key.setText(draft.get("api_key", ""))
            self._populate_model_picker(list(preset.get("suggested_models") or []), draft.get("model", ""))
            self._active_provider = prov
            self._update_ai_privacy_banner()
        finally:
            self._cfg_syncing = False

    def _load_config_into_form(self, cfg: dict[str, Any]) -> None:
        self._cfg_syncing = True
        try:
            self._config = copy.deepcopy(cfg)
            mode = str(cfg.get("qq_source_mode") or "local_db").strip().lower()
            idx = self._qq_mode_combo.findData(mode)
            self._qq_mode_combo.setCurrentIndex(idx if idx >= 0 else 0)

            ldb = cfg.get("local_db") or {}
            self._ldb_path.setText(str(ldb.get("db_path") or ""))
            self._ldb_key.setText(str(ldb.get("db_key") or ""))
            self._ldb_private_chk.setChecked(bool(ldb.get("include_private_chats", False)))

            ob = cfg.get("onebot") or {}
            self._ob_url.setText(str(ob.get("base_url") or "http://127.0.0.1:3000"))
            self._ob_token.setText(str(ob.get("access_token") or ""))
            self._ob_limit.setValue(max(5, min(200, int(ob.get("messages_per_group") or 40))))

            llm = cfg.get("llm") or {}
            prov = str(llm.get("provider") or "ollama").strip().lower()
            if prov not in LLM_PROVIDER_PRESETS:
                prov = "ollama"
            self._provider_drafts[prov] = {
                "base_url": str(llm.get("base_url") or LLM_PROVIDER_PRESETS[prov]["default_url"]),
                "model": str(llm.get("model") or LLM_PROVIDER_PRESETS[prov]["default_model"]),
                "api_key": str(llm.get("api_key") or ""),
            }
            p_idx = self._ai_provider.findData(prov)
            self._ai_provider.setCurrentIndex(p_idx if p_idx >= 0 else 0)

            sync = cfg.get("sync") or {}
            self._sync_enabled_chk.setChecked(bool(sync.get("enabled", True)))
            self._sync_interval.setValue(max(5, min(240, int(sync.get("interval_minutes") or 15))))
            self._sync_lookback.setValue(max(1, min(168, int(sync.get("lookback_hours") or 24))))
            self._sync_autocomplete_chk.setChecked(bool(sync.get("auto_complete_from_chat", True)))
        finally:
            self._cfg_syncing = False
        self._apply_provider_fields(str(self._ai_provider.currentData() or "ollama"))
        self._on_qq_mode_changed()

    def collect_form_config(self) -> dict[str, Any]:
        cfg = copy.deepcopy(self._config)
        cfg["qq_source_mode"] = str(self._qq_mode_combo.currentData() or "local_db")
        ldb = cfg.setdefault("local_db", {})
        ldb["db_path"] = self._ldb_path.text().strip()
        ldb["db_key"] = self._ldb_key.text().strip()
        ldb["include_private_chats"] = bool(self._ldb_private_chk.isChecked())

        ob = cfg.setdefault("onebot", {})
        ob["base_url"] = self._ob_url.text().strip() or "http://127.0.0.1:3000"
        ob["access_token"] = self._ob_token.text().strip()
        ob["messages_per_group"] = int(self._ob_limit.value())

        prov = str(self._ai_provider.currentData() or "ollama")
        preset = LLM_PROVIDER_PRESETS.get(prov) or LLM_PROVIDER_PRESETS["ollama"]
        llm = cfg.setdefault("llm", {})
        llm["provider"] = prov
        llm["base_url"] = self._ai_base_url.text().strip() or str(preset["default_url"])
        llm["model"] = self._ai_model.text().strip() or str(preset["default_model"])
        llm["api_key"] = "" if prov == "ollama" else self._ai_api_key.text().strip()

        sync = cfg.setdefault("sync", {})
        sync["enabled"] = bool(self._sync_enabled_chk.isChecked())
        sync["interval_minutes"] = int(self._sync_interval.value())
        sync["lookback_hours"] = int(self._sync_lookback.value())
        sync["auto_complete_from_chat"] = bool(self._sync_autocomplete_chk.isChecked())

        ui = cfg.setdefault("ui", {})
        ui["theme"] = self._theme_id
        return cfg

    def _save_all_config(self) -> None:
        cfg = self.collect_form_config()
        save_config(cfg)
        self._config = copy.deepcopy(cfg)
        save_ui_state({"theme": self._theme_id}, self._state_path)
        self._ai_status_msg.setText(
            f"✅ 已保存全部配置：数据源={cfg['qq_source_mode']}，引擎={cfg['llm']['provider']} ({cfg['llm']['model']})。"
        )
        self._refresh_status_card()
        self.config_saved.emit(copy.deepcopy(cfg))

    def _on_detect_qq_dbs(self) -> None:
        found = detect_qq_nt_dbs()
        if not found:
            self._qq_status_msg.setText("⚠ 未在默认 Documents\\Tencent Files 路径探测到 nt_msg.db，可点击「📂 浏览」手动选择。")
            return
        best = found[0]
        self._ldb_path.setText(str(best.get("path") or ""))
        kind = "明文 SQLite" if best.get("is_plaintext") else "SQLCipher 加密"
        size_mb = (int(best.get("size_bytes") or 0)) / (1024 * 1024)
        self._qq_status_msg.setText(
            f"✅ 探测到 {len(found)} 个 QQNT 数据库，已填入 UIN {best.get('uin')}（{kind} · {size_mb:.1f} MB）。"
        )

    def _on_browse_qq_db(self) -> None:
        start_dir = str(Path(self._ldb_path.text().strip()).parent) if self._ldb_path.text().strip() else str(Path.home() / "Documents")
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 QQNT 数据库文件 (nt_msg.db / nt_msg_plain.db)",
            start_dir,
            "SQLite Database (*.db);;All Files (*.*)",
        )
        if path:
            self._ldb_path.setText(path)
            self._qq_status_msg.setText(f"📂 已选择数据库：{Path(path).name}")

    def _start_test_qq_source(self) -> None:
        if self._qq_test_thread and self._qq_test_thread.isRunning():
            return
        cfg = self.collect_form_config()
        self._test_qq_btn.setEnabled(False)
        self._qq_status_msg.setText("⏳ 正在只读检测 QQ 数据源...")
        self._qq_test_thread = QQSourceTestWorkerThread(cfg, parent=self)
        self._qq_test_thread.finished_result.connect(self._on_qq_test_finished)
        self._qq_test_thread.start()

    def _on_qq_test_finished(self, res: dict[str, Any]) -> None:
        self._test_qq_btn.setEnabled(True)
        msg = str(res.get("message") or res.get("error") or "").strip()
        if res.get("ok"):
            self._qq_status_msg.setText(f"✅ QQ 数据源连接正常：{msg or '只读校验通过'}")
        else:
            self._qq_status_msg.setText(f"❌ QQ 数据源检测失败：{msg or '请检查数据库路径/密钥或 OneBot 服务'}")

    def _start_fetch_models(self) -> None:
        if self._llm_models_thread and self._llm_models_thread.isRunning():
            return
        cfg = self.collect_form_config()
        self._fetch_models_btn.setEnabled(False)
        self._ai_status_msg.setText(f"⏳ 正在从 {cfg['llm']['base_url']} 拉取模型列表...")
        self._llm_models_thread = LLMModelsWorkerThread(cfg, parent=self)
        self._llm_models_thread.finished_result.connect(self._on_fetch_models_finished)
        self._llm_models_thread.start()

    def _on_fetch_models_finished(self, res: dict[str, Any]) -> None:
        self._fetch_models_btn.setEnabled(True)
        models = [str(m).strip() for m in (res.get("models") or []) if str(m).strip()]
        if res.get("ok") and models:
            cur = self._ai_model.text().strip()
            self._populate_model_picker(models, cur)
            if not cur:
                self._ai_model.setText(models[0])
            self._ai_status_msg.setText(f"✅ 已获取到 {len(models)} 个可用模型，可在下拉框快速选择。")
        else:
            err = str(res.get("error") or res.get("message") or "未返回可用模型").strip()
            self._ai_status_msg.setText(f"⚠ 获取模型列表失败：{err}")

    def _start_test_llm(self) -> None:
        if self._llm_test_thread and self._llm_test_thread.isRunning():
            return
        cfg = self.collect_form_config()
        self._test_llm_btn.setEnabled(False)
        self._ai_status_msg.setText(f"⏳ 正在测试模型连接 ({cfg['llm']['provider']} / {cfg['llm']['model']})...")
        self._llm_test_thread = LLMTestWorkerThread(cfg, parent=self)
        self._llm_test_thread.finished_result.connect(self._on_test_llm_finished)
        self._llm_test_thread.start()

    def _on_test_llm_finished(self, res: dict[str, Any]) -> None:
        self._test_llm_btn.setEnabled(True)
        models = [str(m).strip() for m in (res.get("models") or []) if str(m).strip()]
        if models:
            self._populate_model_picker(models, self._ai_model.text().strip())
        latency = int(res.get("latency_ms") or 0)
        msg = str(res.get("message") or "").strip()
        if res.get("ok"):
            self._ai_status_msg.setText(f"✅ 模型连接成功（{latency}ms）{(' · ' + msg) if msg else ''}")
        else:
            self._ai_status_msg.setText(f"❌ 模型连接失败：{msg or '请检查接口地址、模型名称与 API Key'}")

    def _start_check_updates(self) -> None:
        if not _UPDATER_AVAILABLE:
            self._upd_status_lbl.setText("当前为独立模式，未安装 bridge.updater。")
            return
        if self._update_check_thread and self._update_check_thread.isRunning():
            return
        self._upd_check_btn.setEnabled(False)
        self._upd_status_lbl.setText("正在检查 GitHub 最新版本...")
        self._update_check_thread = UpdateCheckWorkerThread(project_root=PROJECT_ROOT, parent=self)
        self._update_check_thread.finished_result.connect(self._on_update_check_finished)
        self._update_check_thread.start()

    def _on_update_check_finished(self, info: dict[str, Any]) -> None:
        self._upd_check_btn.setEnabled(_UPDATER_AVAILABLE)
        self._latest_update_info = copy.deepcopy(info) if isinstance(info, dict) else None
        if not isinstance(info, dict) or not info.get("ok"):
            err = str((info or {}).get("error") or "无法连接 GitHub").strip()
            self._upd_status_lbl.setText(f"检查更新失败：{err}")
            return
        cur = str(info.get("current_version") or _BRIDGE_APP_VERSION).lstrip("vV")
        lat = str(info.get("latest_version") or cur).lstrip("vV")
        if info.get("has_update"):
            self._upd_status_lbl.setText(f"发现新版本 v{lat}（当前 v{cur}），可点击右侧一键安全更新。")
            self._upd_apply_btn.setEnabled(True)
        else:
            self._upd_status_lbl.setText(f"当前已是最新版本（v{cur}）。")
            self._upd_apply_btn.setEnabled(False)

    def _start_apply_update(self) -> None:
        if not _UPDATER_AVAILABLE:
            return
        if self._update_apply_thread and self._update_apply_thread.isRunning():
            return
        self._upd_apply_btn.setEnabled(False)
        self._upd_check_btn.setEnabled(False)
        self._upd_status_lbl.setText("正在执行安全更新（自动保留数据库与个人配置）...")
        self._update_apply_thread = UpdateApplyWorkerThread(
            project_root=PROJECT_ROOT,
            update_info=self._latest_update_info,
            parent=self,
        )
        self._update_apply_thread.finished_result.connect(self._on_update_apply_finished)
        self._update_apply_thread.start()

    def _on_update_apply_finished(self, res: dict[str, Any]) -> None:
        self._upd_check_btn.setEnabled(_UPDATER_AVAILABLE)
        ok = bool(res.get("ok"))
        msg = str(res.get("message") or ("更新成功，重启后生效。" if ok else "更新失败")).strip()
        self._upd_status_lbl.setText(f"更新完成：{msg}" if ok else f"更新未完成：{msg}")
        if not ok and self._latest_update_info and self._latest_update_info.get("has_update"):
            self._upd_apply_btn.setEnabled(True)

    def set_scan_busy(self, busy: bool) -> None:
        for btn, idle, active in (
            (self._side_scan_btn, "⚡ 立即扫描 QQ", "扫描中..."),
            (self._main_scan_btn, "⚡ 扫描 QQ", "扫描中..."),
            (self._tab_scan_btn, "⚡ 立即扫描提炼待办", "正在扫描提炼..."),
        ):
            btn.setEnabled(not busy)
            btn.setText(active if busy else idle)
        if busy:
            self._sync_pill.setText("⏳ 正在扫描 QQ 群...")

    def _refresh_status_card(self) -> None:
        theme_name = _get_theme(self._theme_id)["name"]
        mode = str(self._qq_mode_combo.currentData() or self._config.get("qq_source_mode") or "local_db")
        mode_map = {
            "local_db": "本地只读解码 nt_msg.db",
            "onebot": "本机 OneBot 只读监听",
            "auto": "自动模式（优先本地库）",
        }
        prov = str(self._ai_provider.currentData() or (self._config.get("llm") or {}).get("provider") or "ollama")
        model = self._ai_model.text().strip() or str((self._config.get("llm") or {}).get("model") or "qwen2.5:7b")
        self._status_theme_lbl.setText(f"当前皮肤：{theme_name.split('·')[0].strip()}")
        self._status_source_lbl.setText(f"QQ 数据源：{mode_map.get(mode, mode)}")
        self._status_ai_lbl.setText(f"AI 模型：{prov} · {model}")

    def _cycle_quick_priority(self) -> None:
        order = (("medium", "优先级：普通"), ("high", "优先级：高优"), ("low", "优先级：低优"))
        cur_idx = next((i for i, (k, _) in enumerate(order) if k == self._quick_prio), 0)
        nxt_k, nxt_lbl = order[(cur_idx + 1) % len(order)]
        self._quick_prio = nxt_k
        self._m_prio_pill.setText(nxt_lbl)
        self._m_prio_pill.setProperty("active", nxt_k == "high")
        self._m_prio_pill.style().unpolish(self._m_prio_pill)
        self._m_prio_pill.style().polish(self._m_prio_pill)

    def _set_source_filter(self, key: str) -> None:
        self._source_filter = key
        for k, b in self._source_filter_btns.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _add_task(self) -> None:
        title = self._m_title.text().strip()
        if not title:
            return
        self.store.add_manual_task(
            title=title,
            priority=self._quick_prio,
            due_text=self._m_due.text().strip(),
            category="自主计划",
        )
        self._m_title.clear()
        self._m_due.clear()
        self.data_changed.emit()

    def _clear_done(self) -> None:
        for t in self.store.list_tasks(include_done=True):
            if _is_done_task(t):
                self.store.delete_task(int(_task_get(t, "id", 0) or 0))
        self.data_changed.emit()

    def _on_toggle(self, task_id: int, done: bool) -> None:
        self.store.set_task_status(task_id, "done" if done else "pending")
        self.data_changed.emit()

    def _on_delete(self, task_id: int) -> None:
        self.store.delete_task(task_id)
        self.data_changed.emit()

    def refresh_view(self) -> None:
        tasks = _sort_tasks(self.store.list_tasks(include_done=True))
        stats = self.store.get_stats() or {}
        pending_cnt = int(stats.get("pending", sum(1 for t in tasks if not _is_done_task(t))))
        done_cnt = int(stats.get("done", sum(1 for t in tasks if _is_done_task(t))))
        total = int(stats.get("total", len(tasks)))
        noise_cnt = int(stats.get("filtered_noise_count") or 0)
        pct = float(stats.get("completion_rate", (done_cnt / total * 100.0) if total else 0.0))

        self._main_ring.set_percent(pct)
        self._kpi_pct_lbl.setText(f"{int(round(pct))}%")
        self._kpi_ratio_lbl.setText(f"{done_cnt} / {total} 项已完成")
        self._kpi_pending_val.setText(str(pending_cnt))
        self._kpi_noise_val.setText(str(noise_cnt))
        self._kpi_done_val.setText(str(done_cnt))

        last_sync = str(stats.get("last_sync_at") or "").strip()
        self._sync_pill.setText(f"● 最近同步 {last_sync[5:16]}" if len(last_sync) >= 16 else "● 本地只读就绪")
        self._refresh_status_card()

        qq_cnt = sum(1 for t in tasks if str(_task_get(t, "source_type", "")).startswith("qq"))
        man_cnt = total - qq_cnt
        self._source_filter_btns["all"].setText(f"全部 {total}")
        self._source_filter_btns["qq"].setText(f"QQ 群提炼 {qq_cnt}")
        self._source_filter_btns["manual"].setText(f"手动新建 {man_cnt}")

        kw = self._m_search.text().strip().lower()
        visible = tasks
        if self._source_filter == "qq":
            visible = [t for t in visible if str(_task_get(t, "source_type", "")).startswith("qq")]
        elif self._source_filter == "manual":
            visible = [t for t in visible if not str(_task_get(t, "source_type", "")).startswith("qq")]
        if kw:
            visible = [
                t
                for t in visible
                if kw in (
                    f"{_task_get(t, 'title', '')} {_task_get(t, 'detail', '')} {_task_get(t, 'source_chat', '')}"
                ).lower()
            ]

        while self._m_list_lay.count() > 1:
            item = self._m_list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if not visible:
            empty = QLabel("当前条件下暂无待办事项，可在上方输入回车新建或点击扫描 QQ 群 ✨")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setObjectName("MutedLabel")
            empty.setStyleSheet("font-size: 13.5px; padding: 48px 12px; background: transparent;")
            self._m_list_lay.insertWidget(0, empty)
            return

        for idx, t in enumerate(visible):
            card = TaskCardWidget(t, compact=False, theme_id=self._theme_id)
            card.toggled.connect(self._on_toggle)
            card.deleted.connect(self._on_delete)
            self._m_list_lay.insertWidget(idx, card)


class DesktopAppController:
    """Coordinates DesktopMainWindow, FloatingMiniWidget, FloatingPillWidget, tray & live SQLite watch."""

    def __init__(
        self,
        mode: str = "both",
        store: TodoStore | None = None,
        config: dict[str, Any] | None = None,
    ):
        self.mode = str(mode or "both").strip().lower()
        self.config: dict[str, Any] = copy.deepcopy(config) if isinstance(config, dict) else load_config()
        self.store = store if store is not None else TodoStore()

        self._state_path = get_ui_state_path()
        saved_theme = _normalize_theme_id(
            load_ui_state(self._state_path).get("theme") or (self.config.get("ui") or {}).get("theme")
        )

        self.main_window = DesktopMainWindow(self.store, config=self.config, state_path=self._state_path)
        self.floating_widget = FloatingMiniWidget(self.store, state_path=self._state_path, theme_id=saved_theme)
        self.pill_widget = FloatingPillWidget(theme_id=saved_theme)
        self._scan_thread: QQScanWorkerThread | None = None
        self._last_db_sig: tuple[Any, ...] = ()

        # Wire navigation & mode switches
        self.floating_widget.switch_to_main.connect(self.show_main)
        self.floating_widget.collapse_to_pill.connect(self.show_pill)
        self.main_window.switch_to_floating.connect(self.show_floating)
        self.main_window.switch_to_pill.connect(self.show_pill)
        self.pill_widget.clicked_expand.connect(self.show_floating)
        self.pill_widget.double_clicked_main.connect(self.show_main)

        # Wire shared mutations, scans & 4-skin live sync
        self.floating_widget.data_changed.connect(self.refresh_all)
        self.main_window.data_changed.connect(self.refresh_all)
        self.floating_widget.request_scan.connect(self.trigger_scan)
        self.main_window.request_scan.connect(self.trigger_scan)
        self.main_window.config_saved.connect(self._on_config_saved)
        self.main_window.theme_changed.connect(self._sync_theme_from_main)
        self.floating_widget.theme_changed.connect(self._sync_theme_from_floating)

        # Place floating widget & pill comfortably inside primary screen
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            if self.floating_widget.has_saved_position():
                self.floating_widget.restore_saved_position(geo)
            else:
                self.floating_widget.move(
                    max(geo.left() + 44, geo.right() - self.floating_widget.width() - 64),
                    max(geo.top() + 44, geo.top() + (geo.height() - self.floating_widget.height()) // 2),
                )
                self.floating_widget.ensure_inside_screen(geo, margin=32)
            self.pill_widget.move(
                max(geo.left() + 44, geo.right() - self.pill_widget.width() - 56),
                max(geo.top() + 88, geo.top() + int(geo.height() * 0.22)),
            )

        self._setup_tray()
        self._sync_theme_from_main(self.main_window.current_theme())
        self.refresh_all()

        # Live bidirectional SQLite watch every 2.5 seconds
        self._watch_timer = QTimer()
        self._watch_timer.setInterval(2500)
        self._watch_timer.timeout.connect(self._poll_db_changes)
        self._watch_timer.start()

        # Background auto-scan timer honoring sync.enabled / sync.interval_minutes
        self._auto_scan_timer = QTimer()
        self._auto_scan_timer.timeout.connect(self.trigger_scan)
        self._sync_auto_scan_timer()

    def show_initial_mode(self, mode: str | None = None) -> None:
        m = str(mode or self.mode or "both").strip().lower()
        if m == "widget":
            self.show_floating()
        elif m in ("desktop", "window"):
            self.show_main()
        elif m == "pill":
            self.show_pill()
        else:
            self.show_both()

    def _sync_theme_from_main(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_theme_qss(tid))
        self.floating_widget.set_theme(tid)
        self.pill_widget.set_theme(tid)

    def _sync_theme_from_floating(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id)
        self.main_window.set_theme(tid, persist=True)

    def _on_config_saved(self, new_cfg: dict[str, Any]) -> None:
        self.config = copy.deepcopy(new_cfg)
        self._sync_auto_scan_timer()

    def _sync_auto_scan_timer(self) -> None:
        sync = self.config.get("sync") or {}
        if not bool(sync.get("enabled", True)):
            if self._auto_scan_timer.isActive():
                self._auto_scan_timer.stop()
            return
        mins = max(5, int(sync.get("interval_minutes") or 15))
        self._auto_scan_timer.setInterval(mins * 60 * 1000)
        if not self._auto_scan_timer.isActive():
            self._auto_scan_timer.start()

    def _setup_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(make_app_icon())
        tray.setToolTip("QQ 待办助手 · 本地只读桌面工作台")
        menu = QMenu()

        a_main = QAction("打开 QQ 待办主窗口", menu)
        a_main.triggered.connect(self.show_main)
        a_float = QAction("显示/隐藏置顶小浮窗", menu)
        a_float.triggered.connect(self.toggle_floating)
        a_pill = QAction("切换贴边悬浮球", menu)
        a_pill.triggered.connect(self.show_pill)
        a_scan = QAction("立即扫描 QQ 群待办", menu)
        a_scan.triggered.connect(self.trigger_scan)
        a_recenter = QAction("居中找回窗口", menu)
        a_recenter.triggered.connect(self.recenter_windows)
        a_quit = QAction("退出", menu)
        a_quit.triggered.connect(QApplication.quit)

        for act in (a_main, a_float, a_pill):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(a_scan)
        menu.addAction(a_recenter)
        menu.addSeparator()
        menu.addAction(a_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_click)
        tray.show()
        self.tray = tray

    def _on_tray_click(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.floating_widget.isVisible():
                self.floating_widget.raise_()
                self.floating_widget.activateWindow()
            else:
                self.show_floating()

    def _db_signature(self) -> tuple[Any, ...]:
        db_p = getattr(self.store, "db_path", None)
        out: list[Any] = []
        if db_p is not None:
            p_obj = Path(db_p)
            for p in (p_obj, Path(str(p_obj) + "-wal")):
                st = p.stat() if p.is_file() else None
                out.append(st.st_mtime if st else 0.0)
                out.append(st.st_size if st else 0)
        else:
            st_dict = self.store.get_stats() or {}
            out.extend([st_dict.get("total", 0), st_dict.get("pending", 0), st_dict.get("done", 0), st_dict.get("last_sync_at", "")])
        return tuple(out)

    def _poll_db_changes(self) -> None:
        sig = self._db_signature()
        if sig != self._last_db_sig:
            self._last_db_sig = sig
            self.refresh_all()

    def refresh_all(self) -> None:
        self._last_db_sig = self._db_signature()
        stats = self.store.get_stats() or {}
        pending = int(stats.get("pending") or 0)
        self.pill_widget.set_todo_count(pending)
        self.floating_widget.refresh_view()
        self.main_window.refresh_view()

    def recenter_windows(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            fw = min(self.floating_widget.width(), max(self.floating_widget.MIN_SIZE[0], geo.width() - 96))
            fh = min(self.floating_widget.height(), max(self.floating_widget.MIN_SIZE[1], geo.height() - 96))
            self.floating_widget.resize(fw, fh)
            self.floating_widget.move(
                geo.left() + max(44, (geo.width() - fw) // 2),
                geo.top() + max(44, (geo.height() - fh) // 2),
            )
            self.floating_widget._save_ui_state()
            self.pill_widget.move(
                max(geo.left() + 44, geo.right() - self.pill_widget.width() - 56),
                max(geo.top() + 88, geo.top() + int(geo.height() * 0.22)),
            )
            mw, mh = self.main_window.width(), self.main_window.height()
            self.main_window.move(
                geo.left() + max(32, (geo.width() - mw) // 2),
                geo.top() + max(32, (geo.height() - mh) // 2),
            )
        self.show_both()

    def toggle_floating(self) -> None:
        if self.floating_widget.isVisible():
            self.floating_widget.hide()
        else:
            self.show_floating()

    def show_floating(self) -> None:
        self.pill_widget.hide()
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.floating_widget.ensure_inside_screen(screen.availableGeometry(), margin=32)
        self.floating_widget.refresh_view()
        self.floating_widget.show()
        self.floating_widget.raise_()
        self.floating_widget.activateWindow()

    def show_main(self) -> None:
        self.pill_widget.hide()
        self.main_window.refresh_view()
        self.main_window.show()
        self.main_window.raise_()
        self.main_window.activateWindow()

    def show_both(self) -> None:
        self.pill_widget.hide()
        self.refresh_all()
        self.main_window.show()
        self.floating_widget.show()
        self.floating_widget.raise_()

    def show_pill(self) -> None:
        self.floating_widget.hide()
        self.main_window.hide()
        self.pill_widget.show()
        self.pill_widget.raise_()

    def trigger_scan(self) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            return
        cfg = self.main_window.collect_form_config()
        self.floating_widget.set_scan_busy(True)
        self.main_window.set_scan_busy(True)
        t = QQScanWorkerThread(config=cfg, store=self.store)
        t.finished_result.connect(self._on_scan_done)
        self._scan_thread = t
        t.start()

    def _on_scan_done(self, res: dict[str, Any]) -> None:
        self.floating_widget.set_scan_busy(False)
        self.main_window.set_scan_busy(False)
        self.refresh_all()
        if res.get("ok"):
            added = int(res.get("added_count") or res.get("created") or 0)
            completed = int(res.get("completed_count") or res.get("auto_completed") or 0)
            filtered = int(res.get("filtered_noise_count") or res.get("noise_filtered") or 0)
            parts = []
            if added:
                parts.append(f"新增 {added} 条 QQ 待办")
            if completed:
                parts.append(f"自动画勾 {completed} 条")
            if filtered:
                parts.append(f"过滤 {filtered} 条水群")
            msg = "、".join(parts) + "！" if parts else str(res.get("message") or "本轮扫描完成，暂无新增待办。")
            self.main_window._qq_status_msg.setText(f"✅ {msg}")
            if self.tray is not None:
                self.tray.showMessage("QQ 待办助手", msg, make_app_icon(), 3500)
        else:
            err = str(res.get("error") or res.get("message") or "扫描失败，请检查 QQ 数据源或 AI 模型配置")
            self.main_window._qq_status_msg.setText(f"❌ {err}")
            if self.tray is not None:
                self.tray.showMessage("QQ 扫描提示", err, make_app_icon(), 4000)


def launch_app(mode: str = "both") -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("QQ 待办助手")
    app.setWindowIcon(make_app_icon())
    app.setQuitOnLastWindowClosed(False)

    cfg = load_config()
    saved_theme = _normalize_theme_id(
        load_ui_state().get("theme") or (cfg.get("ui") or {}).get("theme")
    )
    app.setStyleSheet(build_theme_qss(saved_theme))

    controller = DesktopAppController(mode=mode, config=cfg)
    controller.show_initial_mode(mode)
    return int(app.exec())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qq-todo-studio")
    parser.add_argument(
        "--mode",
        choices=["both", "desktop", "widget", "pill"],
        default="both",
        help="启动形态: both / desktop / widget / pill",
    )
    args = parser.parse_args(argv)
    return launch_app(mode=args.mode)


if __name__ == "__main__":
    raise SystemExit(main())
