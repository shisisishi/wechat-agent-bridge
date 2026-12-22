"""Native Windows Pure-Todo Desktop Studio + Always-On-Top Floating Widget (PySide6).

Provides three seamlessly switchable views backed by the shared ~/.wechat-agent-bridge/inbox.db:
1. FloatingMiniWidget  -- Sleek frameless translucent always-on-top to-do widget (4 skins, 8-way resize, zoom)
2. DesktopMainWindow   -- Clean 2-tab Pure-Todo Studio (Daily To-Dos + WeChat Sync & Multi-LLM Config)
3. FloatingPillWidget  -- Compact draggable edge pill (`微信待办 · N`)

Automatically syncs live every 2.5s with:
- Local read-only WeChat 4.x bridge (`http://127.0.0.1:5200`)
- Multi-backend AI auto_todo_worker (Ollama / LM Studio / DeepSeek API / OpenAI-compatible)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from functools import lru_cache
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
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import __version__ as APP_VERSION
from .auto_todo_worker import (
    WORKER_CONFIG_PATH,
    is_local_patrol_disabled,
    load_or_create_worker_config,
    run_single_cycle,
)
from .config import DATA_DIR, ensure_data_dirs
from .hybrid_worker import (
    HYBRID_CONFIG_PATH,
    ingest_wecom_text,
    load_or_create_hybrid_config,
    run_hybrid_cycle,
    save_hybrid_config,
    test_qq_source,
    test_wecom_source,
)
from .lead_time import evaluate_task_lead_time, sort_tasks_with_lead_time
from .llm_client import (
    LLM_PROVIDER_PRESETS,
    list_available_models,
    resolve_llm_settings,
    test_llm_connection,
)
from .storage import InboxStore, TaskItem, normalize_source_platform
from .updater import (
    REPO_WEB_URL,
    apply_update,
    check_for_updates,
    detect_install_mode,
)
from .win_integration import get_desktop_shortcuts_status, install_desktop_shortcuts

AI_BACKEND_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ollama", "本地部署 · Ollama（离线免费）"),
    ("deepseek", "DeepSeek 官方 API"),
    ("local_openai", "本地部署 · LM Studio / vLLM"),
    ("openai_compatible", "自定义 OpenAI 兼容 API"),
    ("swarm", "关闭自动巡检 (手动模式)"),
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WIDGET_UI_STATE_PATH = DATA_DIR / "widget_ui_state.json"

THEME_OPTIONS: tuple[tuple[str, str], ...] = (
    ("obsidian", "黑曜翡翠"),
    ("porcelain", "瓷白晨雾"),
    ("aurora", "极光赛博"),
    ("warm_paper", "暖纸自习"),
    ("qq_midnight", "企鹅星蓝"),
    ("wecom-indigo", "企微靛蓝"),
)

QQ_SOURCE_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("auto", "auto · 自动（优先本地只读库，回退 OneBot）"),
    ("local_db", "local_db · 本地只读解码 nt_msg.db"),
    ("onebot", "onebot · 本机 OneBot / NapCat 只读接口"),
)

WECOM_SOURCE_MODE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("auto", "auto · 自动（回调收件箱 + 导出目录 + 本地只读）"),
    ("callback", "callback · 官方回调只读网关 (127.0.0.1:18796)"),
    ("drop", "drop · 导出文件拖拽目录 (wecom_drop/)"),
    ("local_db", "local_db · 本地 WXWork 数据目录只读"),
    ("uia", "uia · 桌面只读 UIA 窗口快照（零管理员）"),
)

PLATFORM_FILTER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("all", "全部"),
    ("wechat", "微信"),
    ("qq", "QQ"),
    ("wecom", "企微"),
    ("manual", "手动"),
)

_THEME_PALETTES: dict[str, dict[str, str]] = {
    "obsidian": {
        "text": "#f1f5f9",
        "title": "#f8fafc",
        "muted": "#94a3b8",
        "done": "#64748b",
        "bg": "#070b14",
        "sidebar": "#0c1324",
        "border": "#1e293b",
        "shell_bg": "rgba(12, 19, 36, 242)",
        "shell_border": "rgba(148, 163, 184, 58)",
        "header_bg": "rgba(7, 193, 96, 26)",
        "banner_bg": "rgba(15, 23, 42, 180)",
        "foot_bg": "rgba(7, 11, 20, 160)",
        "card_bg": "rgba(22, 33, 56, 215)",
        "card_hover": "rgba(26, 40, 66, 235)",
        "card_border": "rgba(148, 163, 184, 38)",
        "card_adv_bg": "rgba(34, 30, 52, 230)",
        "card_exp_bg": "rgba(18, 24, 38, 175)",
        "card_done_bg": "rgba(15, 23, 42, 145)",
        "panel_bg": "#0f172a",
        "input_bg": "#131d33",
        "input_border": "#26354d",
        "btn_bg": "#17233b",
        "btn_hover": "#1e2e4d",
        "btn_text": "#e2e8f0",
        "accent": "#07c160",
        "accent_hover": "#10b981",
        "accent_soft": "rgba(7, 193, 96, 42)",
        "accent_border": "rgba(7, 193, 96, 120)",
        "accent_text": "#34d399",
        "nav_hover": "#162238",
        "icon_bg": "rgba(30, 41, 59, 150)",
        "icon_hover": "rgba(51, 65, 85, 210)",
    },
    "porcelain": {
        "text": "#1e293b",
        "title": "#0f172a",
        "muted": "#64748b",
        "done": "#94a3b8",
        "bg": "#f4f7fb",
        "sidebar": "#ffffff",
        "border": "#e2e8f0",
        "shell_bg": "rgba(255, 255, 255, 248)",
        "shell_border": "rgba(148, 163, 184, 110)",
        "header_bg": "rgba(16, 185, 129, 24)",
        "banner_bg": "rgba(241, 245, 249, 235)",
        "foot_bg": "rgba(248, 250, 252, 240)",
        "card_bg": "#ffffff",
        "card_hover": "#f8fafc",
        "card_border": "#e2e8f0",
        "card_adv_bg": "#fffbeb",
        "card_exp_bg": "#fff1f2",
        "card_done_bg": "#f8fafc",
        "panel_bg": "#ffffff",
        "input_bg": "#f8fafc",
        "input_border": "#cbd5e1",
        "btn_bg": "#f1f5f9",
        "btn_hover": "#e2e8f0",
        "btn_text": "#1e293b",
        "accent": "#059669",
        "accent_hover": "#10b981",
        "accent_soft": "rgba(16, 185, 129, 32)",
        "accent_border": "rgba(5, 150, 105, 110)",
        "accent_text": "#047857",
        "nav_hover": "#f1f5f9",
        "icon_bg": "rgba(226, 232, 240, 190)",
        "icon_hover": "rgba(203, 213, 225, 235)",
    },
    "aurora": {
        "text": "#eef2ff",
        "title": "#ffffff",
        "muted": "#a5b4fc",
        "done": "#6366f1",
        "bg": "#090717",
        "sidebar": "#110e26",
        "border": "#27204d",
        "shell_bg": "rgba(17, 14, 38, 244)",
        "shell_border": "rgba(129, 140, 248, 80)",
        "header_bg": "rgba(6, 182, 212, 34)",
        "banner_bg": "rgba(23, 19, 52, 210)",
        "foot_bg": "rgba(12, 9, 28, 195)",
        "card_bg": "rgba(28, 23, 62, 222)",
        "card_hover": "rgba(38, 31, 82, 240)",
        "card_border": "rgba(129, 140, 248, 56)",
        "card_adv_bg": "rgba(49, 31, 74, 232)",
        "card_exp_bg": "rgba(39, 18, 46, 200)",
        "card_done_bg": "rgba(20, 17, 44, 165)",
        "panel_bg": "#151130",
        "input_bg": "#1b163d",
        "input_border": "#37306b",
        "btn_bg": "#211b4a",
        "btn_hover": "#2d2563",
        "btn_text": "#e0e7ff",
        "accent": "#06b6d4",
        "accent_hover": "#22d3ee",
        "accent_soft": "rgba(6, 182, 212, 42)",
        "accent_border": "rgba(34, 211, 238, 130)",
        "accent_text": "#67e8f9",
        "nav_hover": "#1d1742",
        "icon_bg": "rgba(49, 46, 129, 145)",
        "icon_hover": "rgba(67, 56, 202, 200)",
    },
    "warm_paper": {
        "text": "#292524",
        "title": "#1c1917",
        "muted": "#78716c",
        "done": "#a8a29e",
        "bg": "#f6f1e7",
        "sidebar": "#fbf8f2",
        "border": "#e7dfd2",
        "shell_bg": "rgba(251, 248, 242, 248)",
        "shell_border": "rgba(168, 162, 158, 115)",
        "header_bg": "rgba(180, 83, 9, 22)",
        "banner_bg": "rgba(245, 239, 228, 238)",
        "foot_bg": "rgba(246, 241, 231, 242)",
        "card_bg": "#fffdf9",
        "card_hover": "#faf6ee",
        "card_border": "#e5dccb",
        "card_adv_bg": "#fef3c7",
        "card_exp_bg": "#ffe4e6",
        "card_done_bg": "#f5f0e6",
        "panel_bg": "#fffdf9",
        "input_bg": "#faf6ee",
        "input_border": "#d6cbb8",
        "btn_bg": "#f1eadc",
        "btn_hover": "#e7decb",
        "btn_text": "#292524",
        "accent": "#2f855a",
        "accent_hover": "#38a169",
        "accent_soft": "rgba(47, 133, 90, 30)",
        "accent_border": "rgba(47, 133, 90, 115)",
        "accent_text": "#276749",
        "nav_hover": "#f1eadc",
        "icon_bg": "rgba(231, 223, 210, 195)",
        "icon_hover": "rgba(214, 203, 184, 235)",
    },
    "qq_midnight": {
        "text": "#f1f5f9",
        "title": "#f8fafc",
        "muted": "#94a3b8",
        "done": "#64748b",
        "bg": "#070d18",
        "sidebar": "#0b1426",
        "border": "#1d2d4a",
        "shell_bg": "rgba(11, 20, 38, 244)",
        "shell_border": "rgba(56, 189, 248, 76)",
        "header_bg": "rgba(18, 183, 245, 32)",
        "banner_bg": "rgba(15, 26, 45, 212)",
        "foot_bg": "rgba(7, 13, 24, 185)",
        "card_bg": "rgba(16, 28, 50, 224)",
        "card_hover": "rgba(22, 39, 68, 242)",
        "card_border": "rgba(56, 189, 248, 48)",
        "card_adv_bg": "rgba(42, 31, 56, 232)",
        "card_exp_bg": "rgba(38, 20, 38, 196)",
        "card_done_bg": "rgba(12, 20, 35, 165)",
        "panel_bg": "#0f1a2d",
        "input_bg": "#111f36",
        "input_border": "#263a5c",
        "btn_bg": "#152540",
        "btn_hover": "#1d3254",
        "btn_text": "#e2e8f0",
        "accent": "#0ea5e9",
        "accent_hover": "#38bdf8",
        "accent_soft": "rgba(18, 183, 245, 42)",
        "accent_border": "rgba(56, 189, 248, 132)",
        "accent_text": "#38bdf8",
        "nav_hover": "#14223a",
        "icon_bg": "rgba(30, 48, 77, 165)",
        "icon_hover": "rgba(46, 72, 112, 220)",
    },
    "wecom-indigo": {
        "text": "#f1f5f9",
        "title": "#f8fafc",
        "muted": "#94a3b8",
        "done": "#64748b",
        "bg": "#0b1120",
        "sidebar": "#0f172a",
        "border": "#1e3a5f",
        "shell_bg": "rgba(15, 23, 42, 246)",
        "shell_border": "rgba(56, 189, 248, 86)",
        "header_bg": "rgba(37, 99, 235, 38)",
        "banner_bg": "rgba(15, 23, 42, 218)",
        "foot_bg": "rgba(11, 17, 32, 196)",
        "card_bg": "rgba(20, 32, 58, 228)",
        "card_hover": "rgba(27, 45, 82, 242)",
        "card_border": "rgba(37, 99, 235, 72)",
        "card_adv_bg": "rgba(38, 33, 66, 232)",
        "card_exp_bg": "rgba(42, 21, 44, 198)",
        "card_done_bg": "rgba(15, 23, 42, 168)",
        "panel_bg": "#0f172a",
        "input_bg": "#142038",
        "input_border": "#25406b",
        "btn_bg": "#172747",
        "btn_hover": "#1e3461",
        "btn_text": "#dbeafe",
        "accent": "#2563eb",
        "accent_hover": "#38bdf8",
        "accent_soft": "rgba(37, 99, 235, 52)",
        "accent_border": "rgba(56, 189, 248, 138)",
        "accent_text": "#38bdf8",
        "nav_hover": "#162645",
        "icon_bg": "rgba(30, 58, 95, 170)",
        "icon_hover": "rgba(37, 99, 235, 190)",
    },
}


def load_widget_ui_state(state_path: Path = WIDGET_UI_STATE_PATH) -> dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_widget_ui_state(data: dict[str, Any], state_path: Path = WIDGET_UI_STATE_PATH) -> None:
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(state_path)
    except Exception:
        pass

def _normalize_theme_id(theme_id: str | None, *, default: str = "obsidian") -> str:
    tid = str(theme_id or default).strip().lower()
    if tid in ("wecom_indigo", "wecom"):
        tid = "wecom-indigo"
    return tid if tid in _THEME_PALETTES else default


def _is_light_theme(theme_id: str) -> bool:
    return _normalize_theme_id(theme_id) in {"porcelain", "warm_paper"}


def _get_theme_palette(theme_id: str) -> dict[str, str]:
    return _THEME_PALETTES[_normalize_theme_id(theme_id)]


@lru_cache(maxsize=16)
def build_theme_qss(theme_id: str = "obsidian") -> str:
    p = _get_theme_palette(theme_id)
    return f"""
QWidget {{
    font-family: "Microsoft YaHei UI", "Segoe UI Variable", "Microsoft YaHei", "PingFang SC", sans-serif;
    color: {p['text']};
}}
QMainWindow, #MainRoot {{ background-color: {p['bg']}; }}
#Sidebar {{ background-color: {p['sidebar']}; border-right: 1px solid {p['border']}; }}
#BrandTitle, #PageHeading, #KpiRatio {{ color: {p['title']}; background: transparent; }}
#BrandSub, #LogMeta {{ color: {p['accent_text']}; background: transparent; }}
#TaskTitle {{ color: {p['title']}; background: transparent; }}
#TaskTitleDone {{ color: {p['done']}; background: transparent; }}
#TaskDetail {{ color: {p['muted']}; background: transparent; font-size: 12px; }}
#MutedLabel, #SectionHeading {{ color: {p['muted']}; background: transparent; }}
#LogBody {{ color: {p['text']}; background: transparent; }}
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
    color: {p['muted']}; font-size: 11px; padding: 6px 12px;
}}
#TaskCard {{ background-color: {p['card_bg']}; border: 1px solid {p['card_border']}; border-radius: 12px; }}
#TaskCard:hover {{ border: 1px solid {p['accent_border']}; background-color: {p['card_hover']}; }}
#TaskCardAdvance {{ background-color: {p['card_adv_bg']}; border: 1px solid rgba(251, 191, 36, 155); border-radius: 12px; }}
#TaskCardExpired {{ background-color: {p['card_exp_bg']}; border: 1px solid rgba(244, 63, 94, 95); border-radius: 12px; }}
#TaskCardDone {{ background-color: {p['card_done_bg']}; border: 1px solid {p['card_border']}; border-radius: 12px; }}
#KpiCard, #PanelCard, #ThemeCard {{ background-color: {p['panel_bg']}; border: 1px solid {p['border']}; border-radius: 14px; }}
#KpiCard:hover, #PanelCard:hover {{ border: 1px solid {p['accent_border']}; }}
QLineEdit, QComboBox, QSpinBox {{
    background-color: {p['input_bg']}; border: 1px solid {p['input_border']};
    border-radius: 9px; padding: 6px 11px; min-height: 22px; color: {p['text']}; font-size: 12.5px;
    selection-background-color: {p['accent']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {p['accent']}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background-color: {p['panel_bg']}; color: {p['text']};
    border: 1px solid {p['input_border']}; selection-background-color: {p['accent']}; selection-color: #ffffff;
}}
QPushButton {{
    background-color: {p['btn_bg']}; border: 1px solid {p['input_border']};
    border-radius: 9px; padding: 6px 12px; color: {p['btn_text']}; font-size: 12px; font-weight: 600;
}}
QPushButton:hover {{ background-color: {p['btn_hover']}; border-color: {p['accent_border']}; color: {p['title']}; }}
QPushButton[primary="true"] {{ background-color: {p['accent']}; border: 1px solid {p['accent_hover']}; color: #ffffff; }}
QPushButton[primary="true"]:hover {{ background-color: {p['accent_hover']}; color: #ffffff; }}
QPushButton[primary="true"]:disabled {{ background-color: {p['border']}; color: {p['muted']}; border-color: {p['border']}; }}
QPushButton[chip="true"] {{
    border-radius: 13px; padding: 4px 11px; font-size: 11.5px; background-color: {p['input_bg']}; color: {p['muted']};
}}
QPushButton[chip="true"]:hover {{ color: {p['title']}; border-color: {p['accent_border']}; }}
QPushButton[chip="true"][active="true"] {{ background-color: {p['accent']}; border-color: {p['accent']}; color: #ffffff; }}
QPushButton[platChip="true"] {{
    border-radius: 12px; padding: 3px 8px; font-size: 11px; font-weight: 700;
    background-color: {p['input_bg']}; border: 1px solid {p['input_border']}; color: {p['muted']};
}}
QPushButton[platChip="true"]:hover {{ color: {p['title']}; border-color: {p['accent_border']}; }}
QPushButton[platChip="true"][active="true"] {{ background-color: {p['accent']}; border-color: {p['accent']}; color: #ffffff; }}
QPushButton[platChip="true"][platform="wechat"][active="true"] {{ background-color: #059669; border-color: #10b981; color: #ffffff; }}
QPushButton[platChip="true"][platform="qq"][active="true"] {{ background-color: #0284c7; border-color: #12b7f5; color: #ffffff; }}
QPushButton[platChip="true"][platform="wecom"][active="true"] {{ background-color: #2563eb; border-color: #38bdf8; color: #ffffff; }}
QPushButton[platChip="true"][platform="manual"][active="true"] {{ background-color: #475569; border-color: #64748b; color: #ffffff; }}
#UpdateBanner {{
    background-color: {p['accent_soft']};
    border-bottom: 1px solid {p['accent_border']};
}}
#UpdateBannerText {{
    color: {p['title']}; font-size: 12.5px; font-weight: 700; background: transparent;
}}
#UndoBanner {{
    background-color: {p['panel_bg']};
    border-bottom: 1px solid {p['accent_border']};
}}
#UndoBannerText {{
    color: {p['title']}; font-size: 12px; font-weight: 600; background: transparent;
}}
QPushButton[bucketChip="true"] {{
    border-radius: 11px; padding: 3px 9px; font-size: 11px; font-weight: 600;
    background-color: {p['input_bg']}; border: 1px solid {p['input_border']}; color: {p['muted']};
}}
QPushButton[bucketChip="true"]:hover {{ color: {p['title']}; border-color: {p['accent_border']}; }}
QPushButton[bucketChip="true"][active="true"] {{
    background-color: {p['accent_soft']}; border-color: {p['accent_border']}; color: {p['accent_text']};
}}
QPushButton[nav="true"] {{
    text-align: left; padding: 10px 14px; border-radius: 10px;
    border: 1px solid transparent; background-color: transparent; color: {p['muted']}; font-size: 13px;
}}
QPushButton[nav="true"]:hover {{ background-color: {p['nav_hover']}; color: {p['title']}; }}
QPushButton[nav="true"][active="true"] {{
    background-color: {p['accent_soft']}; border: 1px solid {p['accent_border']}; color: {p['accent_text']};
}}
QPushButton[iconBtn="true"] {{
    padding: 4px 7px; border-radius: 8px; background-color: {p['icon_bg']};
    border: 1px solid {p['card_border']}; font-size: 12px;
}}
QPushButton[iconBtn="true"]:hover {{ background-color: {p['icon_hover']}; border-color: {p['accent_border']}; }}
QPushButton[danger="true"] {{ background-color: transparent; border: none; color: {p['muted']}; padding: 2px 6px; font-size: 15px; }}
QPushButton[danger="true"]:hover {{ color: #fb7185; background-color: rgba(244, 63, 94, 35); border-radius: 6px; }}
QCheckBox::indicator {{ width: 19px; height: 19px; border-radius: 6px; border: 2px solid {p['input_border']}; background-color: {p['panel_bg']}; }}
QCheckBox::indicator:hover {{ border-color: {p['accent']}; }}
QCheckBox::indicator:checked {{ background-color: {p['accent']}; border-color: {p['accent']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
QScrollBar::handle:vertical {{ background: rgba(148, 163, 184, 70); border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {p['accent_border']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
"""


OBSIDIAN_QSS = build_theme_qss("obsidian")


def make_app_icon(size: int = 64) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#07c160"))
    grad.setColorAt(0.6, QColor("#10b981"))
    grad.setColorAt(1.0, QColor("#06b6d4"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.25, size * 0.25)
    p.fillPath(path, grad)
    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(size * 0.11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(int(size * 0.27), int(size * 0.52), int(size * 0.43), int(size * 0.68))
    p.drawLine(int(size * 0.43), int(size * 0.68), int(size * 0.74), int(size * 0.34))
    p.end()
    return QIcon(pix)


def _check_local_http(url: str, timeout: float = 1.8) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_background_wechat_service() -> None:
    """Start local wechat-cli web service silently if port 5200 is down."""
    if _check_local_http("http://127.0.0.1:5200/api/health", timeout=1.5):
        return
    from .wechat_db_client import find_node_executable

    wechat_dir = PROJECT_ROOT / "third_party" / "wechat-cli"
    dist_entry = wechat_dir / "dist" / "index.js"
    node_bin = find_node_executable()
    if not dist_entry.is_file() or not node_bin:
        return
    env = os.environ.copy()
    env["HOST"] = "127.0.0.1"
    env["PORT"] = "5200"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            [node_bin, str(dist_entry), "web"],
            cwd=str(wechat_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception:
        pass


class ProgressRingWidget(QWidget):
    """Animated circular completion progress ring."""

    def __init__(self, diameter: int = 38, parent: QWidget | None = None, *, theme_id: str = "obsidian"):
        super().__init__(parent)
        self._diameter = diameter
        self._pct: float = 0.0
        self._has_initial_value: bool = False
        self._theme_id = str(theme_id or "obsidian").strip().lower()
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
        d = max(26, min(64, int(diameter)))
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
        stroke = max(3.0, self._diameter * 0.1)
        rect = QRectF(stroke, stroke, self._diameter - stroke * 2, self._diameter - stroke * 2)
        pal = _get_theme_palette(self._theme_id)
        is_light = _is_light_theme(self._theme_id)

        track_color = QColor(100, 116, 139, 58) if is_light else QColor(148, 163, 184, 52)
        track_pen = QPen(track_color, stroke)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.drawEllipse(rect)

        if self._pct > 0:
            grad = QLinearGradient(0, 0, self._diameter, self._diameter)
            grad.setColorAt(0.0, QColor(pal["accent"]))
            grad.setColorAt(1.0, QColor(pal["accent_hover"] if is_light else "#06b6d4"))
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


def _normalize_app_mode(app_mode: str | None = None) -> str:
    raw = str(app_mode or os.environ.get("WECHAT_BRIDGE_APP_MODE") or "hybrid").strip().lower()
    if raw == "wechat":
        return "wechat"
    if raw == "wecom":
        return "wecom"
    return "hybrid"


def _default_theme_for_app_mode(app_mode: str) -> str:
    env_theme = os.environ.get("WECHAT_BRIDGE_DEFAULT_THEME", "").strip()
    if env_theme:
        return _normalize_theme_id(env_theme)
    return "wecom-indigo" if _normalize_app_mode(app_mode) == "wecom" else "obsidian"


def _is_update_check_suppressed() -> bool:
    if os.environ.get("WECHAT_BRIDGE_NO_UPDATE_CHECK", "").strip() == "1":
        return True
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return True
    return False


class PatrolWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(
        self,
        force_refresh: bool = False,
        lookback_hours: int = 0,
        parent: QWidget | None = None,
        *,
        app_mode: str = "hybrid",
        store: InboxStore | None = None,
        worker_config_path: Path | None = None,
        hybrid_config_path: Path | None = None,
    ):
        super().__init__(parent)
        self._force_refresh = force_refresh
        self._lookback_hours = lookback_hours
        self._app_mode = _normalize_app_mode(app_mode)
        self._store = store
        self._worker_config_path = worker_config_path
        self._hybrid_config_path = hybrid_config_path

    def run(self) -> None:
        try:
            cfg = load_or_create_worker_config(config_path=self._worker_config_path)
            if self._app_mode == "hybrid":
                hcfg = load_or_create_hybrid_config(config_path=self._hybrid_config_path)
                res = run_hybrid_cycle(
                    store=self._store,
                    sources=("wechat", "qq", "wecom"),
                    force=self._force_refresh,
                    worker_cfg=cfg,
                    hybrid_cfg=hcfg,
                    lookback_hours=self._lookback_hours,
                )
            elif self._app_mode == "wecom":
                hcfg = load_or_create_hybrid_config(config_path=self._hybrid_config_path)
                res = run_hybrid_cycle(
                    store=self._store,
                    sources=("wecom",),
                    force=self._force_refresh,
                    worker_cfg=cfg,
                    hybrid_cfg=hcfg,
                    lookback_hours=self._lookback_hours,
                )
            else:
                res = run_single_cycle(
                    cfg,
                    store=self._store,
                    force_refresh=self._force_refresh,
                    lookback_hours=self._lookback_hours,
                )
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        self.finished_result.emit(res)


class QQSourceTestWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, hybrid_cfg: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._hybrid_cfg = dict(hybrid_cfg)

    def run(self) -> None:
        try:
            res = test_qq_source(self._hybrid_cfg)
        except Exception as exc:
            res = {"ok": False, "source_mode": self._hybrid_cfg.get("qq_source_mode", "auto"), "message": str(exc)}
        self.finished_result.emit(res)


class WeComSourceTestWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, hybrid_cfg: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._hybrid_cfg = dict(hybrid_cfg)

    def run(self) -> None:
        try:
            res = test_wecom_source(self._hybrid_cfg)
        except Exception as exc:
            res = {"ok": False, "source_mode": self._hybrid_cfg.get("wecom_source_mode", "auto"), "message": str(exc)}
        self.finished_result.emit(res)


class WeComPasteDialog(QDialog):
    """Cross-platform manual paste & file-import dialog (WeCom / WeChat / QQ / Manual) for instant DDL extraction."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial_text: str = "",
        default_platform: str = "wecom",
    ):
        super().__init__(parent)
        self.setWindowTitle("粘贴 / 导入聊天消息提纯（微信 · QQ · 企微）")
        self.resize(580, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hint = QLabel(
            "无需管理员权限、Windows 与 macOS 通用：直接粘贴微信 / QQ / 企业微信群通知，或导入导出文本文件，本地 AI / 规则将自动提炼截止时间并生成对应来源待办。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("MutedLabel")
        lay.addWidget(hint)

        plat_row = QHBoxLayout()
        plat_row.addWidget(QLabel("来源平台："))
        self._platform_combo = QComboBox()
        self._platform_combo.addItem("企业微信 (企微)", "wecom")
        self._platform_combo.addItem("微信 (WeChat)", "wechat")
        self._platform_combo.addItem("QQ", "qq")
        self._platform_combo.addItem("手动 / 其他", "manual")
        idx = self._platform_combo.findData(default_platform if default_platform in ("wecom", "wechat", "qq", "manual") else "wecom")
        if idx >= 0:
            self._platform_combo.setCurrentIndex(idx)
        plat_row.addWidget(self._platform_combo)

        plat_row.addWidget(QLabel("来源群名："))
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("例如：项目评审群 / 班群通知（可留空）")
        default_chat = {"wecom": "企业微信消息", "wechat": "微信群通知", "qq": "QQ 群通知", "manual": "手动导入"}.get(
            self.source_platform(), "企业微信消息"
        )
        self._chat_input.setText(default_chat)
        plat_row.addWidget(self._chat_input, 1)
        lay.addLayout(plat_row)

        tool_row = QHBoxLayout()
        clip_btn = QPushButton("读取剪贴板")
        clip_btn.clicked.connect(self._fill_from_clipboard)
        tool_row.addWidget(clip_btn)

        file_btn = QPushButton("导入聊天文件 (.txt/.json/.csv/.md)")
        file_btn.clicked.connect(self._load_from_file)
        tool_row.addWidget(file_btn)
        tool_row.addStretch(1)
        lay.addLayout(tool_row)

        self._text_edit = QPlainTextEdit()
        self._text_edit.setPlaceholderText(
            "示例：\n王经理 2026-12-06 10:30:00\n@所有人 本周五 18:00 前提交接口文档与联调排期。"
        )
        if initial_text:
            self._text_edit.setPlainText(initial_text)
        lay.addWidget(self._text_edit, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton("提纯并加入待办")
        ok_btn.setProperty("primary", True)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        lay.addLayout(btn_row)

    def _fill_from_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            txt = cb.text().strip()
            if txt:
                self._text_edit.setPlainText(txt)

    def _load_from_file(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(
            self,
            "选择聊天记录文件",
            str(Path.home()),
            "Chat Export (*.txt *.md *.json *.jsonl *.csv);;All Files (*.*)",
        )
        if not picked:
            return
        try:
            p = Path(picked)
            content = p.read_text(encoding="utf-8", errors="replace").strip()
            if content:
                self._text_edit.setPlainText(content[:30000])
                if not self._chat_input.text().strip() or self._chat_input.text().strip() in (
                    "企业微信消息",
                    "微信群通知",
                    "QQ 群通知",
                    "手动导入",
                ):
                    self._chat_input.setText(p.stem[:40])
        except Exception:
            pass

    def source_platform(self) -> str:
        return str(self._platform_combo.currentData() or "wecom")

    def chat_name(self) -> str:
        fallback = {"wecom": "企业微信消息", "wechat": "微信群通知", "qq": "QQ 群通知", "manual": "手动导入"}.get(
            self.source_platform(), "企业微信消息"
        )
        return self._chat_input.text().strip() or fallback

    def raw_text(self) -> str:
        return self._text_edit.toPlainText().strip()


ChatImportDialog = WeComPasteDialog


class UpdateCheckWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, project_root: Path = PROJECT_ROOT, parent: QWidget | None = None):
        super().__init__(parent)
        self._project_root = Path(project_root)

    def run(self) -> None:
        try:
            res = check_for_updates(project_root=self._project_root)
        except Exception as exc:
            res = {"ok": False, "has_update": False, "current_version": APP_VERSION, "error": str(exc)}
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
        self._update_info = dict(update_info) if isinstance(update_info, dict) else None

    def run(self) -> None:
        try:
            res = apply_update(self._project_root, update_info=self._update_info)
        except Exception as exc:
            res = {"ok": False, "message": str(exc)}
        self.finished_result.emit(res)


class LLMConnectionTestWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, settings: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._settings = dict(settings)

    def run(self) -> None:
        try:
            res = test_llm_connection(self._settings)
        except Exception as exc:
            res = {"ok": False, "latency_ms": 0, "message": str(exc), "models": []}
        self.finished_result.emit(res)


class LLMModelListWorkerThread(QThread):
    finished_result = Signal(dict)

    def __init__(self, settings: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._settings = dict(settings)

    def run(self) -> None:
        try:
            res = list_available_models(self._settings)
        except Exception as exc:
            res = {"ok": False, "models": [], "error": str(exc)}
        self.finished_result.emit(res)


SMART_BUCKET_OPTIONS: tuple[tuple[str, str], ...] = (
    ("all", "全部时间"),
    ("today", "今日到期"),
    ("advance", "提前预警"),
    ("overdue", "已逾期"),
    ("undated", "无日期"),
)


def _task_matches_smart_bucket(task: TaskItem, lt: dict[str, Any], bucket: str) -> bool:
    if bucket == "all" or not bucket:
        return True
    is_done = task.status == "done"
    has_dl = bool(lt.get("has_deadline"))
    if bucket == "today":
        return (not is_done) and has_dl and (not lt.get("is_expired")) and lt.get("days_left") == 0
    if bucket == "advance":
        return (not is_done) and bool(lt.get("is_in_advance_window"))
    if bucket == "overdue":
        return (not is_done) and bool(lt.get("is_expired"))
    if bucket == "undated":
        return not has_dl
    return True


def _task_card_sig(
    task: TaskItem,
    lt: dict[str, Any],
    *,
    compact: bool,
    scale: float,
    theme_id: str,
) -> tuple[Any, ...]:
    return (
        task.id,
        task.title,
        task.detail,
        task.deadline,
        task.priority,
        task.status,
        task.source_platform,
        task.source_title,
        bool(lt.get("is_in_advance_window")),
        bool(lt.get("is_expired")),
        lt.get("days_left"),
        lt.get("deadline_display") or "",
        lt.get("advance_badge") or "",
        bool(compact),
        round(float(scale), 2),
        theme_id,
    )


class ServiceStatusWorkerThread(QThread):
    """Non-blocking background probe for local WeChat / Ollama / WeCom services."""

    status_ready = Signal(str)

    def __init__(self, active_cfg: dict[str, Any], hybrid_cfg: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._active_cfg = dict(active_cfg)
        self._hybrid_cfg = dict(hybrid_cfg)

    def run(self) -> None:
        ok_5200 = _check_local_http("http://127.0.0.1:5200/api/health", timeout=0.5)
        if is_local_patrol_disabled(self._active_cfg):
            patrol_status = "🤖 手动模式（自动同步已关闭）"
        else:
            eff = resolve_llm_settings(self._active_cfg)
            backend = eff["backend"]
            model_tag = eff["model"]
            qs = int(self._active_cfg.get("quiet_hours_start", 23))
            qe = int(self._active_cfg.get("quiet_hours_end", 6))
            if backend == "ollama":
                tags_url = f"{str(eff['base_url']).rstrip('/')}/api/tags"
                ok_ollama = _check_local_http(tags_url, timeout=0.5)
                engine_part = f"本地 Ollama ({model_tag}) · {'🟢运行中' if ok_ollama else '🟡按需拉起'}"
            elif backend == "deepseek":
                key_tag = "🔑已配置密钥" if eff.get("api_key") else "⚠未配置密钥"
                engine_part = f"DeepSeek API ({model_tag}) · {key_tag}"
            elif backend == "local_openai":
                engine_part = f"本地 OpenAI 兼容 ({model_tag})"
            else:
                key_tag = "🔑已配置密钥" if eff.get("api_key") else "免密钥/未填"
                engine_part = f"自定义 API ({model_tag}) · {key_tag}"
            patrol_status = (
                f"🤖 {engine_part}（每 {self._active_cfg.get('interval_minutes', 60)} 分钟，"
                f"静默 {qs:02d}:00–{qe:02d}:00）"
            )
        qq_part = f"QQ：{self._hybrid_cfg.get('qq_source_mode', 'auto')}"
        wc_port = int(self._hybrid_cfg.get("wecom_callback_port") or 18796)
        ok_wc = _check_local_http(f"http://127.0.0.1:{wc_port}/health", timeout=0.35)
        wc_part = f"企微：{'🟢回调在线' if ok_wc else '⚪' + str(self._hybrid_cfg.get('wecom_source_mode', 'auto'))}"
        self.status_ready.emit(
            f"微信读数：{'🟢 5200 在线' if ok_5200 else '⚪ 未启动'}   |   {qq_part}   |   {wc_part}   |   {patrol_status}"
        )


class TaskEditDialog(QDialog):
    """Inline modal editor for modifying an existing task's title, deadline, priority, platform & detail."""

    def __init__(self, task: TaskItem, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑待办事项")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        h = QLabel("编辑待办详情")
        h.setObjectName("PageHeading")
        h.setStyleSheet("font-size: 16px; font-weight: 800;")
        lay.addWidget(h)

        lay.addWidget(QLabel("待办标题"))
        self._title = QLineEdit(task.title)
        lay.addWidget(self._title)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._deadline = QLineEdit(task.deadline)
        self._deadline.setPlaceholderText("截止时间（如 明天 18:00 / 周五前）")
        row.addWidget(self._deadline, 2)

        self._prio = QComboBox()
        self._prio.addItem("普通", "normal")
        self._prio.addItem("高优", "high")
        self._prio.addItem("低优", "low")
        p_idx = self._prio.findData(task.priority)
        if p_idx >= 0:
            self._prio.setCurrentIndex(p_idx)
        row.addWidget(self._prio, 1)

        self._plat = QComboBox()
        for pk, pl in (("wechat", "微信"), ("qq", "QQ"), ("wecom", "企微"), ("manual", "手动")):
            self._plat.addItem(pl, pk)
        pl_idx = self._plat.findData(task.source_platform)
        if pl_idx >= 0:
            self._plat.setCurrentIndex(pl_idx)
        row.addWidget(self._plat, 1)
        lay.addLayout(row)

        lay.addWidget(QLabel("补充说明（可选）"))
        self._detail = QPlainTextEdit(task.detail)
        self._detail.setFixedHeight(96)
        lay.addWidget(self._detail)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)
        save_btn = QPushButton("保存修改")
        save_btn.setProperty("primary", True)
        save_btn.clicked.connect(self._on_accept)
        btns.addWidget(save_btn)
        lay.addLayout(btns)

    def _on_accept(self) -> None:
        if not self._title.text().strip():
            self._title.setFocus()
            return
        self.accept()

    def values(self) -> dict[str, str]:
        return {
            "title": self._title.text().strip(),
            "deadline": self._deadline.text().strip(),
            "priority": str(self._prio.currentData() or "normal"),
            "source_platform": str(self._plat.currentData() or "manual"),
            "detail": self._detail.toPlainText().strip(),
        }


class CommandPaletteDialog(QDialog):
    """Spotlight / Linear-style Ctrl+K instant command & task launcher."""

    def __init__(self, actions: list[tuple[str, str, Any]], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("命令面板 (Ctrl+K)")
        self.setMinimumSize(520, 380)
        self._all_actions = actions
        self._filtered: list[tuple[str, str, Any]] = []
        self.selected_callback: Any = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self._input = QLineEdit()
        self._input.setPlaceholderText("输入命令、主题名、筛选条件或待办关键词，回车执行...")
        self._input.textChanged.connect(self._rebuild_list)
        self._input.returnPressed.connect(self._trigger_current)
        lay.addWidget(self._input)

        self._list = QListWidget()
        self._list.itemActivated.connect(lambda _item: self._trigger_current())
        lay.addWidget(self._list, 1)

        hint = QLabel("↑/↓ 选择 · Enter 执行 · Esc 关闭")
        hint.setObjectName("MutedLabel")
        hint.setStyleSheet("font-size: 11px;")
        lay.addWidget(hint)

        self._rebuild_list("")
        self._input.setFocus()

    def _rebuild_list(self, text: str) -> None:
        tokens = [t.lower() for t in str(text or "").strip().split() if t]
        self._list.clear()
        self._filtered = []
        for label, keywords, cb in self._all_actions:
            hay = f"{label} {keywords}".lower()
            if not tokens or all(tok in hay for tok in tokens):
                self._filtered.append((label, keywords, cb))
                self._list.addItem(QListWidgetItem(label))
                if len(self._filtered) >= 60:
                    break
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _trigger_current(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_callback = self._filtered[row][2]
            self.accept()


class TaskCardWidget(QFrame):
    toggled = Signal(int, bool)
    deleted = Signal(int)
    edited = Signal(int)

    def __init__(
        self,
        task: TaskItem,
        *,
        compact: bool = False,
        scale: float = 1.0,
        theme_id: str = "obsidian",
        lead_info: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.task = task
        self._theme_id = str(theme_id or "obsidian").strip().lower()
        is_light = _is_light_theme(self._theme_id)
        s = max(0.82, min(1.45, float(scale)))
        is_done = task.status == "done"
        lt = lead_info if lead_info is not None else evaluate_task_lead_time(task)
        is_adv = (not is_done) and bool(lt.get("is_in_advance_window"))
        is_exp = (not is_done) and bool(lt.get("is_expired"))
        if is_done:
            self.setObjectName("TaskCardDone")
        elif is_exp:
            self.setObjectName("TaskCardExpired")
        elif is_adv:
            self.setObjectName("TaskCardAdvance")
        else:
            self.setObjectName("TaskCard")
        self.setMinimumWidth(0)
        self.setMinimumHeight(max(80, round(82 * s)))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        root = QHBoxLayout(self)
        root.setContentsMargins(
            max(7, round(10 * s)),
            max(6, round(9 * s)),
            max(6, round(8 * s)),
            max(6, round(9 * s)),
        )
        root.setSpacing(max(6, round(8 * s)))

        chk = QCheckBox()
        chk.setChecked(is_done)
        chk.setCursor(Qt.CursorShape.PointingHandCursor)
        if abs(s - 1.0) > 0.01:
            ind_px = max(15, round(19 * s))
            rad_px = max(4, round(6 * s))
            chk.setStyleSheet(
                f"QCheckBox::indicator {{ width: {ind_px}px; height: {ind_px}px; border-radius: {rad_px}px; }}"
            )
        chk.toggled.connect(lambda checked: self.toggled.emit(task.id, checked))
        root.addWidget(chk, 0, Qt.AlignmentFlag.AlignTop)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(max(3, round(4 * s)))

        title_lbl = QLabel(task.title)
        title_lbl.setWordWrap(True)
        title_lbl.setMinimumWidth(0)
        title_lbl.setMinimumHeight(max(20, round(22 * s)))
        title_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        t_font = QFont(self.font())
        t_font.setBold(True)
        t_font.setPointSize(max(8, round((10.0 if not compact else 9.5) * s)))
        t_font.setStrikeOut(is_done)
        title_lbl.setFont(t_font)
        title_lbl.setObjectName("TaskTitleDone" if is_done else "TaskTitle")
        body.addWidget(title_lbl)

        if task.detail:
            detail_lbl = QLabel(task.detail)
            detail_lbl.setWordWrap(True)
            detail_lbl.setMinimumWidth(0)
            detail_lbl.setMinimumHeight(max(18, round(20 * s)))
            detail_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            detail_lbl.setObjectName("TaskDetail")
            if abs(s - 1.0) > 0.01:
                detail_lbl.setStyleSheet(f"font-size: {max(10, round(11.5 * s))}px;")
            body.addWidget(detail_lbl)

        time_prefix = "截止 "
        rose_fg, rose_bg = ("#be123c", "rgba(225,29,72,24)") if is_light else ("#fb7185", "rgba(244,63,94,44)")
        amber_fg, amber_bg = ("#b45309", "rgba(217,119,6,28)") if is_light else ("#fcd34d", "rgba(245,158,11,48)")
        amber_soft_fg, amber_soft_bg = ("#92400e", "rgba(217,119,6,24)") if is_light else ("#fbbf24", "rgba(245,158,11,38)")
        today_fg, today_bg = ("#047857", "rgba(5,150,105,26)") if is_light else ("#34d399", "rgba(16,185,129,48)")

        platform = normalize_source_platform(
            getattr(task, "source_platform", None),
            source_bundle_id=task.source_bundle_id,
            source_title=task.source_title,
        )
        self.source_platform = platform
        src_badge_text, src_fg, src_bg, src_bd = self._format_source_badge(
            platform, task.source_title, is_light=is_light, max_len=max(10, int((15 if compact else 20) / max(1.0, s)))
        )

        if is_exp:
            orig_dl = lt.get("deadline_display") or task.deadline
            time_label = f"已截止 · {orig_dl}" if (not compact and orig_dl) else "已截止"
            time_prefix = ""
            due_fg, due_bg = rose_fg, rose_bg
        elif is_adv:
            orig_dl = lt.get("deadline_display") or task.deadline
            d_left = lt.get("days_left")
            if d_left == 0:
                raw_badge = str(lt.get("advance_badge") or "今天截止").replace("🚨", "").replace("⏰", "").strip()
                time_label = raw_badge or "今天截止"
                due_fg, due_bg = rose_fg, rose_bg
            elif compact:
                time_label = f"预警·剩{d_left}天"
                due_fg, due_bg = amber_fg, amber_bg
            else:
                time_label = f"提前预警 · 剩 {d_left} 天（原截止 {orig_dl}）"
                due_fg, due_bg = amber_fg, amber_bg
            time_prefix = ""
        else:
            time_label = lt.get("deadline_display") or task.deadline
            if lt.get("days_left") == 0:
                due_fg, due_bg = today_fg, today_bg
            else:
                due_fg, due_bg = amber_soft_fg, amber_soft_bg

        self._source_badge_lbl = self._make_pill(
            src_badge_text,
            src_fg,
            src_bg,
            tooltip=task.source_title or src_badge_text,
            scale=s,
            border=src_bd,
        )

        if compact:
            meta_row = QHBoxLayout()
            meta_row.setContentsMargins(0, 2, 0, 0)
            meta_row.setSpacing(5)
            has_meta = False
            due_limit = max(8, int(13 / max(1.0, s)))
            if task.priority == "high":
                meta_row.addWidget(self._make_pill("高优", rose_fg, rose_bg, scale=s))
                has_meta = True
            if time_label:
                due_txt = self._clip(time_label, due_limit)
                meta_row.addWidget(
                    self._make_pill(
                        f"{time_prefix}{due_txt}",
                        due_fg,
                        due_bg,
                        tooltip=lt.get("advance_badge") or task.deadline or lt.get("deadline_display", ""),
                        scale=s,
                    )
                )
                has_meta = True
            if has_meta:
                meta_row.addStretch(1)
                body.addLayout(meta_row)
                src_row = QHBoxLayout()
                src_row.setContentsMargins(0, 1, 0, 0)
                src_row.setSpacing(5)
                src_row.addWidget(self._source_badge_lbl)
                src_row.addStretch(1)
                body.addLayout(src_row)
            else:
                meta_row.addWidget(self._source_badge_lbl)
                meta_row.addStretch(1)
                body.addLayout(meta_row)
        else:
            tags_row = QHBoxLayout()
            tags_row.setContentsMargins(0, 2, 0, 0)
            tags_row.setSpacing(6)
            tags_row.addWidget(self._source_badge_lbl)
            if task.priority == "high":
                tags_row.addWidget(self._make_pill("高优", rose_fg, rose_bg, scale=s))
            if time_label:
                due_txt = self._clip(time_label, max(14, int(26 / max(1.0, s))))
                tags_row.addWidget(
                    self._make_pill(
                        f"{time_prefix}{due_txt}",
                        due_fg,
                        due_bg,
                        tooltip=lt.get("advance_badge") or task.deadline or lt.get("deadline_display", ""),
                        scale=s,
                    )
                )
            tags_row.addStretch(1)
            body.addLayout(tags_row)

        root.addLayout(body, 1)

        if not compact:
            edit_btn = QPushButton("✎")
            edit_btn.setProperty("iconBtn", True)
            edit_sz = max(22, round(24 * s))
            edit_btn.setFixedSize(edit_sz, edit_sz)
            edit_btn.setToolTip("编辑待办（或双击卡片）")
            edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_btn.clicked.connect(lambda: self.edited.emit(task.id))
            root.addWidget(edit_btn, 0, Qt.AlignmentFlag.AlignTop)

        del_btn = QPushButton("×")
        del_btn.setProperty("danger", True)
        del_sz = max(22, round(24 * s))
        del_btn.setFixedSize(del_sz, del_sz)
        del_btn.setToolTip("删除待办（支持 Ctrl+Z 撤销）")
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.clicked.connect(lambda: self.deleted.emit(task.id))
        root.addWidget(del_btn, 0, Qt.AlignmentFlag.AlignTop)

    def mouseDoubleClickEvent(self, event: Any) -> None:
        self.edited.emit(self.task.id)
        super().mouseDoubleClickEvent(event)

    @classmethod
    def _format_source_badge(
        cls,
        platform: str,
        source_title: str,
        *,
        is_light: bool,
        max_len: int = 18,
    ) -> tuple[str, str, str, str]:
        raw = str(source_title or "").strip()
        if platform == "qq":
            clean = raw
            for prefix in ("QQ · ", "QQ·", "qq · ", "qq·", "QQ:", "QQ "):
                if clean.startswith(prefix):
                    clean = clean[len(prefix) :].strip()
                    break
            label = f"QQ · {cls._clip(clean, max_len)}" if clean else "QQ"
            fg, bg, bd = (
                ("#1d4ed8", "rgba(37, 99, 235, 22)", "rgba(37, 99, 235, 85)")
                if is_light
                else ("#38bdf8", "rgba(18, 183, 245, 36)", "rgba(18, 183, 245, 95)")
            )
            return label, fg, bg, bd
        if platform == "wecom":
            clean = raw
            for prefix in ("企微 · ", "企微·", "企业微信 · ", "企业微信·", "WeCom · ", "wecom · ", "企微:", "企微 "):
                if clean.startswith(prefix):
                    clean = clean[len(prefix) :].strip()
                    break
            label = f"企微 · {cls._clip(clean, max_len)}" if clean else "企微"
            fg, bg, bd = (
                ("#2563eb", "#dbeafe", "rgba(37, 99, 235, 115)")
                if is_light
                else ("#dbeafe", "rgba(37, 99, 235, 68)", "rgba(56, 189, 248, 125)")
            )
            return label, fg, bg, bd
        if platform == "manual":
            fg, bg, bd = (
                ("#475569", "rgba(100, 116, 139, 22)", "rgba(100, 116, 139, 75)")
                if is_light
                else ("#cbd5e1", "rgba(148, 163, 184, 34)", "rgba(148, 163, 184, 75)")
            )
            return "手动", fg, bg, bd
        clean = raw
        for prefix in ("微信 · ", "微信·", "微信:", "微信 "):
            if clean.startswith(prefix):
                clean = clean[len(prefix) :].strip()
                break
        label = f"微信 · {cls._clip(clean, max_len)}" if clean else "微信"
        fg, bg, bd = (
            ("#047857", "rgba(16, 185, 129, 26)", "rgba(5, 150, 105, 85)")
            if is_light
            else ("#34d399", "rgba(16, 185, 129, 40)", "rgba(16, 185, 129, 95)")
        )
        return label, fg, bg, bd

    @staticmethod
    def _clip(text: str, max_len: int) -> str:
        s = (text or "").strip()
        return s if len(s) <= max_len else s[: max(1, max_len - 1)] + "…"

    @staticmethod
    def _make_pill(
        text: str,
        fg: str,
        bg: str,
        tooltip: str = "",
        scale: float = 1.0,
        border: str = "",
    ) -> QLabel:
        lbl = QLabel(text)
        if tooltip and tooltip != text:
            lbl.setToolTip(tooltip)
        fs = max(9, round(10.5 * scale))
        pv = max(2, round(2.5 * scale))
        ph = max(6, round(8 * scale))
        bd_css = f"border: 1px solid {border};" if border else ""
        lbl.setMinimumHeight(max(22, round(24 * scale)))
        lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        lbl.setStyleSheet(
            f"color: {fg}; background-color: {bg}; {bd_css} border-radius: 6px; padding: {pv}px {ph}px; font-size: {fs}px; font-weight: 600;"
        )
        return lbl


class FloatingPillWidget(QWidget):
    """Draggable compact floating pill docked at screen edge."""

    clicked_expand = Signal()

    def __init__(self, parent: QWidget | None = None, *, app_mode: str = "hybrid"):
        super().__init__(parent)
        self._app_mode = _normalize_app_mode(app_mode)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        pill_w = 224 if self._app_mode == "hybrid" else (184 if self._app_mode == "wecom" else 172)
        self.setFixedSize(pill_w, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drag_start: QPoint | None = None
        self._moved = False
        self._todo_count = -1
        self._theme_id = _default_theme_for_app_mode(self._app_mode)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)

        self._shell = QFrame()
        inner = QHBoxLayout(self._shell)
        inner.setContentsMargins(14, 0, 12, 0)
        inner.setSpacing(8)
        default_lbl = (
            "● 微信+QQ+企微 · 0"
            if self._app_mode == "hybrid"
            else ("● 企微待办 · 0" if self._app_mode == "wecom" else "● 微信待办 · 0")
        )
        self._label = QLabel(default_lbl)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self._label)
        layout.addWidget(self._shell)
        self.set_theme(self._theme_id)

    def set_theme(self, theme_id: str) -> None:
        tid = _normalize_theme_id(theme_id, default=_default_theme_for_app_mode(self._app_mode))
        self._theme_id = tid
        pill_styles = {
            "obsidian": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #07c160, stop:0.65 #10b981, stop:1 #06b6d4)",
                "rgba(255,255,255,85)",
                "#ffffff",
            ),
            "porcelain": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ffffff, stop:1 #ecfdf5)",
                "rgba(5,150,105,155)",
                "#047857",
            ),
            "aurora": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0891b2, stop:0.55 #4f46e5, stop:1 #7c3aed)",
                "rgba(165,180,252,140)",
                "#ffffff",
            ),
            "warm_paper": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #fffdf9, stop:1 #ecfdf5)",
                "rgba(47,133,90,155)",
                "#276749",
            ),
            "qq_midnight": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0099ff, stop:0.6 #0ea5e9, stop:1 #0284c7)",
                "rgba(186,230,253,135)",
                "#ffffff",
            ),
            "wecom-indigo": (
                "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0f172a, stop:0.55 #2563eb, stop:1 #38bdf8)",
                "rgba(219,234,254,150)",
                "#ffffff",
            ),
        }
        bg, border, fg = pill_styles.get(tid, pill_styles["obsidian"])
        self._shell.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1.5px solid {border}; border-radius: 19px; }}"
        )
        self._label.setStyleSheet(
            f"color: {fg}; font-size: 12.5px; font-weight: 700; background: transparent; border: none;"
        )

    def set_todo_count(self, count: int) -> None:
        val = max(0, int(count))
        if val == self._todo_count:
            return
        self._todo_count = val
        if self._app_mode == "hybrid":
            self._label.setText(
                f"● 微信+QQ+企微 · {self._todo_count}" if self._todo_count > 0 else "✓ 微信+QQ+企微 · 0"
            )
        elif self._app_mode == "wecom":
            self._label.setText(
                f"● 企微待办 · {self._todo_count}" if self._todo_count > 0 else "✓ 企微待办 · 0"
            )
        else:
            self._label.setText(f"● 微信待办 · {self._todo_count}" if self._todo_count > 0 else "✓ 待办已清空")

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
                pad = 24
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
                self.clicked_expand.emit()


def _sync_task_card_pool(
    layout: QVBoxLayout,
    host: QWidget,
    pool: dict[int, tuple[tuple[Any, ...], TaskCardWidget]],
    visible: list[TaskItem],
    lead_map: dict[int, dict[str, Any]],
    *,
    compact: bool,
    scale: float,
    theme_id: str,
    empty_text: str,
    empty_style: str,
    on_toggle: Any,
    on_delete: Any,
    on_edit: Any,
) -> tuple[Any, ...]:
    """Diff-patch a QVBoxLayout of TaskCardWidgets in-place with setUpdatesEnabled(False) batching.

    Unchanged TaskCardWidgets stay alive in-place (zero QWidget teardown/recreation);
    only added, removed, or modified cards are touched.
    """
    new_sigs = [
        (
            t.id,
            _task_card_sig(
                t,
                lead_map.get(t.id) or evaluate_task_lead_time(t),
                compact=compact,
                scale=scale,
                theme_id=theme_id,
            ),
            t,
        )
        for t in visible
    ]
    render_sig = (tuple(sig for _, sig, _ in new_sigs), bool(visible), empty_text, theme_id, round(scale, 2), compact)

    host.setUpdatesEnabled(False)
    try:
        # Remove empty-state labels or stale/changed cards from layout
        desired_ids = {tid for tid, _, _ in new_sigs}
        desired_sig_map = {tid: sig for tid, sig, _ in new_sigs}

        # Clean up any removed or modified pooled cards first
        for old_tid in list(pool.keys()):
            old_sig, old_card = pool[old_tid]
            if old_tid not in desired_ids or desired_sig_map.get(old_tid) != old_sig:
                layout.removeWidget(old_card)
                old_card.hide()
                old_card.setParent(None)
                old_card.deleteLater()
                del pool[old_tid]

        # Remove any non-TaskCardWidget placeholders (e.g. empty state QLabel)
        idx_scan = 0
        while idx_scan < layout.count() - 1:
            item = layout.itemAt(idx_scan)
            w = item.widget() if item is not None else None
            if w is not None and not isinstance(w, TaskCardWidget):
                layout.takeAt(idx_scan)
                w.hide()
                w.setParent(None)
                w.deleteLater()
                continue
            idx_scan += 1

        if not visible:
            empty = QLabel(empty_text)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setObjectName("MutedLabel")
            empty.setStyleSheet(empty_style)
            layout.insertWidget(0, empty)
            return render_sig

        # Place cards in exact order, reusing unchanged instances in-place
        for target_idx, (tid, sig, task) in enumerate(new_sigs):
            existing = pool.get(tid)
            if existing is not None and existing[0] == sig:
                card = existing[1]
            else:
                card = TaskCardWidget(
                    task,
                    compact=compact,
                    scale=scale,
                    theme_id=theme_id,
                    lead_info=lead_map.get(tid),
                )
                card.toggled.connect(on_toggle)
                card.deleted.connect(on_delete)
                card.edited.connect(on_edit)
                pool[tid] = (sig, card)

            cur_item = layout.itemAt(target_idx)
            cur_widget = cur_item.widget() if cur_item is not None else None
            if cur_widget is not card:
                if layout.indexOf(card) >= 0:
                    layout.removeWidget(card)
                layout.insertWidget(target_idx, card)
    finally:
        host.setUpdatesEnabled(True)

    return render_sig


class FloatingMiniWidget(QWidget):
    """Frameless translucent always-on-top desktop to-do widget with 8-way resize & zoom."""

    DEFAULT_SIZE = (500, 740)
    MIN_SIZE = (430, 440)
    RESIZE_MARGIN = 14
    ZOOM_MIN = 0.85
    ZOOM_MAX = 1.40
    ZOOM_STEP = 0.10
    SIZE_PRESETS = ((440, 640, "精巧"), (520, 740, "舒适"), (680, 860, "大窗"))

    switch_to_main = Signal()
    collapse_to_pill = Signal()
    request_patrol = Signal()
    request_rescan = Signal()
    data_changed = Signal()

    def __init__(
        self,
        store: InboxStore,
        parent: QWidget | None = None,
        *,
        state_path: Path | None = None,
        app_mode: str = "hybrid",
        defer_refresh: bool = False,
    ):
        super().__init__(parent)
        self.store = store
        self._app_mode = _normalize_app_mode(app_mode)
        self._defer_refresh = bool(defer_refresh)
        self._card_pool: dict[int, tuple[tuple[Any, ...], TaskCardWidget]] = {}
        self._last_render_sig: tuple[Any, ...] | None = None
        self._last_fast_key: tuple[Any, ...] | None = None
        if state_path is not None:
            self._state_path = state_path
        elif store.db_path.parent != DATA_DIR:
            self._state_path = store.db_path.parent / "widget_ui_state.json"
        else:
            self._state_path = WIDGET_UI_STATE_PATH

        saved = load_widget_ui_state(self._state_path)
        default_theme = _default_theme_for_app_mode(self._app_mode)
        self._theme_id: str = _normalize_theme_id(saved.get("theme"), default=default_theme)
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
        self._filter = "todo"
        self._platform_filter = "all"
        self._add_high = False
        self._drag_offset: QPoint | None = None
        self._resize_edges: str = ""
        self._resize_start_global: QPoint | None = None
        self._resize_start_geo: QRect | None = None

        win_title = (
            "微信 + QQ + 企微 待办 · 桌面小浮窗"
            if self._app_mode == "hybrid"
            else ("企业微信实时待办 · 桌面小浮窗" if self._app_mode == "wecom" else "微信实时待办 · 桌面小浮窗")
        )
        self.setWindowTitle(win_title)
        self.setWindowIcon(make_app_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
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
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 150))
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
        hl.setSpacing(6)

        self._ring = ProgressRingWidget(36, theme_id=self._theme_id)
        hl.addWidget(self._ring)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self._title_lbl = QLabel(
            "微信 + QQ + 企微 待办"
            if self._app_mode == "hybrid"
            else ("企业微信实时待办" if self._app_mode == "wecom" else "微信实时待办")
        )
        self._title_lbl.setObjectName("BrandTitle")
        self._sub_lbl = QLabel("0/0 已完成")
        self._sub_lbl.setObjectName("BrandSub")
        title_col.addWidget(self._title_lbl)
        title_col.addWidget(self._sub_lbl)
        hl.addLayout(title_col, 1)

        self._size_preset_btn = QPushButton("↔")
        self._size_preset_btn.setProperty("iconBtn", True)
        self._size_preset_btn.setToolTip("一键切换浮窗尺寸（精巧 / 舒适 / 大窗），也可直接拖拽四边或四角自由缩放")
        self._size_preset_btn.clicked.connect(self.cycle_size_preset)
        hl.addWidget(self._size_preset_btn)

        self._pin_btn = QPushButton("钉")
        self._pin_btn.setProperty("iconBtn", True)
        self._pin_btn.setToolTip("置顶开/关（当前已置顶）")
        self._pin_btn.clicked.connect(self._toggle_pin)
        hl.addWidget(self._pin_btn)

        open_main_btn = QPushButton("主")
        open_main_btn.setProperty("iconBtn", True)
        open_main_btn.setToolTip("切换到完整桌面软件")
        open_main_btn.clicked.connect(self.switch_to_main.emit)
        hl.addWidget(open_main_btn)

        pill_btn = QPushButton("—")
        pill_btn.setProperty("iconBtn", True)
        pill_btn.setToolTip("缩成桌面悬浮球")
        pill_btn.clicked.connect(self.collapse_to_pill.emit)
        hl.addWidget(pill_btn)

        close_btn = QPushButton("×")
        close_btn.setProperty("iconBtn", True)
        close_btn.setToolTip("隐藏到系统托盘")
        close_btn.clicked.connect(self.hide)
        hl.addWidget(close_btn)
        shell_lay.addWidget(self._header)

        # Status Banner
        self._banner = QLabel("● 正在读取待办清单...")
        self._banner.setObjectName("StatusBanner")
        self._banner.setWordWrap(True)
        shell_lay.addWidget(self._banner)

        # Quick-add bar
        add_wrap = QWidget()
        add_lay = QHBoxLayout(add_wrap)
        add_lay.setContentsMargins(12, 10, 12, 6)
        add_lay.setSpacing(6)

        self._add_input = QLineEdit()
        self._add_input.setPlaceholderText("快速记一条待办，回车确认...")
        self._add_input.returnPressed.connect(self._add_task)
        add_lay.addWidget(self._add_input, 1)

        self._prio_btn = QPushButton("高优")
        self._prio_btn.setProperty("iconBtn", True)
        self._prio_btn.setToolTip("标记为高优待办")
        self._prio_btn.clicked.connect(self._toggle_add_high)
        add_lay.addWidget(self._prio_btn)

        self._add_btn = QPushButton("添加")
        self._add_btn.setProperty("primary", True)
        self._add_btn.clicked.connect(self._add_task)
        add_lay.addWidget(self._add_btn)
        shell_lay.addWidget(add_wrap)

        # Filter pills + Zoom controls
        filter_wrap = QWidget()
        fl = QHBoxLayout(filter_wrap)
        fl.setContentsMargins(12, 2, 12, 6)
        fl.setSpacing(5)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in (("todo", "待办"), ("high", "高优"), ("all", "全部"), ("done", "已完成")):
            b = QPushButton(label)
            b.setProperty("chip", True)
            b.setProperty("active", key == self._filter)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            fl.addWidget(b)
        fl.addStretch(1)

        zoom_pill_qss = (
            "QPushButton { padding: 2px 6px; border-radius: 7px; font-size: 11px; font-weight: 700; "
            "background-color: rgba(30,41,59,155); border: 1px solid rgba(148,163,184,38); color: #cbd5e1; }"
            "QPushButton:hover { border-color: rgba(7,193,96,150); color: #ffffff; background-color: rgba(51,65,85,210); }"
        )
        self._zoom_out_btn = QPushButton("−")
        self._zoom_out_btn.setToolTip("缩小字体与卡片 (Ctrl + - 或 Ctrl + 滚轮向下)")
        self._zoom_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_out_btn.setStyleSheet(zoom_pill_qss)
        self._zoom_out_btn.clicked.connect(lambda: self.step_zoom(-1))
        fl.addWidget(self._zoom_out_btn)

        self._zoom_lbl = QPushButton("100%")
        self._zoom_lbl.setToolTip("当前缩放比例（点击重置为 100%，Ctrl + 0）")
        self._zoom_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_lbl.setStyleSheet(zoom_pill_qss)
        self._zoom_lbl.clicked.connect(lambda: self.set_zoom(1.0))
        fl.addWidget(self._zoom_lbl)

        self._zoom_in_btn = QPushButton("+")
        self._zoom_in_btn.setToolTip("放大字体与卡片 (Ctrl + + 或 Ctrl + 滚轮向上)")
        self._zoom_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_in_btn.setStyleSheet(zoom_pill_qss)
        self._zoom_in_btn.clicked.connect(lambda: self.step_zoom(1))
        fl.addWidget(self._zoom_in_btn)

        shell_lay.addWidget(filter_wrap)

        # Source Platform filter pills (`全部 (N)` | `微信 (N)` | `QQ (N)` | `企微 (N)` | `手动 (N)`)
        plat_wrap = QWidget()
        plat_wrap.setObjectName("PlatformBar")
        pl = QHBoxLayout(plat_wrap)
        pl.setContentsMargins(10, 0, 10, 6)
        pl.setSpacing(4)
        self._platform_btns: dict[str, QPushButton] = {}
        for pkey, plabel in PLATFORM_FILTER_OPTIONS:
            pb = QPushButton(f"{plabel} (0)")
            pb.setProperty("platChip", True)
            pb.setProperty("platform", pkey)
            pb.setProperty("active", pkey == self._platform_filter)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _=False, pk=pkey: self._set_platform_filter(pk))
            self._platform_btns[pkey] = pb
            pl.addWidget(pb)
        pl.addStretch(1)
        shell_lay.addWidget(plat_wrap)

        # Scrollable tasks
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll
        self._list_host = QWidget()
        self._list_host.setMinimumWidth(0)
        self._list_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._list_host.setStyleSheet("background: transparent;")
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(10, 4, 10, 12)
        self._list_lay.setSpacing(8)
        self._list_lay.addStretch(1)
        scroll.setWidget(self._list_host)
        shell_lay.addWidget(scroll, 1)

        # Bottom action footer + bottom-right resize grip
        foot = QFrame()
        self._foot = foot
        foot.setMouseTracking(True)
        foot.setStyleSheet(
            "QFrame { border-top: 1px solid rgba(148,163,184,32); background-color: rgba(7,11,20,160); "
            "border-bottom-left-radius: 17px; border-bottom-right-radius: 17px; } "
            "QPushButton { padding: 5px 8px; font-size: 11.5px; }"
        )
        foot_lay = QHBoxLayout(foot)
        foot_lay.setContentsMargins(10, 9, 6, 9)
        foot_lay.setSpacing(6)

        sync_idle_txt = (
            "三端同步"
            if self._app_mode == "hybrid"
            else ("企微同步" if self._app_mode == "wecom" else "立即巡检")
        )
        self._patrol_btn = QPushButton(sync_idle_txt)
        self._patrol_btn.setProperty("primary", True)
        self._patrol_btn.setToolTip(
            "立即同步微信 + QQ + 企业微信最新消息并提炼待办"
            if self._app_mode == "hybrid"
            else (
                "立即同步企业微信只读源并提炼待办"
                if self._app_mode == "wecom"
                else "立即离线 AI 巡检最新微信消息"
            )
        )
        self._patrol_btn.clicked.connect(self.request_patrol.emit)
        foot_lay.addWidget(self._patrol_btn)

        self._rescan_btn = QPushButton("补扫 3h")
        self._rescan_btn.setToolTip("重新扫描最近 3 小时聊天消息（自动去重，补抓漏掉的约定）")
        self._rescan_btn.clicked.connect(self.request_rescan.emit)
        foot_lay.addWidget(self._rescan_btn)

        self._wecom_paste_btn = QPushButton("企微粘贴")
        self._wecom_paste_btn.setToolTip("粘贴复制的企业微信群通知或聊天记录，一键提纯为「企微」待办（零管理员权限）")
        self._wecom_paste_btn.clicked.connect(self._open_wecom_paste_dialog)
        foot_lay.addWidget(self._wecom_paste_btn)

        foot_lay.addStretch(1)

        clear_btn = QPushButton("清完成")
        clear_btn.setToolTip("清理已完成待办")
        clear_btn.clicked.connect(self._clear_done)
        foot_lay.addWidget(clear_btn)

        self._resize_grip = QLabel("⋱")
        self._resize_grip.setToolTip("按住拖拽自由放大/缩小浮窗")
        self._resize_grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._resize_grip.setFixedSize(18, 22)
        self._resize_grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._resize_grip.setStyleSheet(
            "color: #64748b; font-size: 14px; font-weight: 700; background: transparent; border: none;"
        )
        self._resize_grip.setMouseTracking(True)
        foot_lay.addWidget(self._resize_grip)

        shell_lay.addWidget(foot)
        for w_target in (self._shell, self._header, self._foot, self._resize_grip):
            w_target.installEventFilter(self)
        self._apply_zoom_styles()

    def has_saved_position(self) -> bool:
        return self._saved_pos is not None

    def ensure_inside_screen(self, available_geo: QRect, *, margin: int = 36) -> None:
        """Keep widget comfortably inside screen bounds so it is never trapped in a corner."""
        safe_m = max(12, min(margin, available_geo.width() // 10, available_geo.height() // 10))
        max_w = max(self.MIN_SIZE[0], available_geo.width() - safe_m * 2)
        max_h = max(self.MIN_SIZE[1], available_geo.height() - safe_m * 2)
        if self.width() > max_w or self.height() > max_h:
            self.resize(min(self.width(), max_w), min(self.height(), max_h))
        min_x = available_geo.left() + safe_m
        min_y = available_geo.top() + safe_m
        max_x = max(min_x, available_geo.right() - self.width() - safe_m)
        max_y = max(min_y, available_geo.bottom() - self.height() - safe_m)
        self.move(
            max(min_x, min(self.x(), max_x)),
            max(min_y, min(self.y(), max_y)),
        )

    def restore_saved_position(self, available_geo: QRect) -> None:
        if self._saved_pos is None:
            return
        sx, sy = self._saved_pos
        self.move(sx, sy)
        self.ensure_inside_screen(available_geo, margin=36)

    def _save_ui_state(self) -> None:
        state = load_widget_ui_state(self._state_path)
        state.update(
            {
                "width": int(self.width()),
                "height": int(self.height()),
                "x": int(self.x()),
                "y": int(self.y()),
                "zoom": round(self._zoom, 2),
                "theme": self._theme_id,
            }
        )
        save_widget_ui_state(state, self._state_path)

    def set_theme(self, theme_id: str, *, refresh: bool = True) -> None:
        tid = _normalize_theme_id(theme_id, default=_default_theme_for_app_mode(self._app_mode))
        self._theme_id = tid
        self._ring.set_theme(tid)
        qss = build_theme_qss(tid)
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        self._apply_zoom_styles()
        if refresh:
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
        pal = _get_theme_palette(self._theme_id)
        is_light = _is_light_theme(self._theme_id)
        self._ring.set_diameter(round(36 * s))
        self._ring.set_theme(self._theme_id)
        self._title_lbl.setStyleSheet(
            f"font-size: {max(12, round(14.5 * s))}px; font-weight: 800; color: {pal['title']}; background: transparent;"
        )
        self._sub_lbl.setStyleSheet(
            f"font-size: {max(10, round(11.5 * s))}px; color: {pal['accent_text']}; font-weight: 600; background: transparent;"
        )
        self._banner.setStyleSheet(
            f"background-color: {pal['banner_bg']}; border-bottom: 1px solid {pal['card_border']}; "
            f"color: {pal['muted']}; font-size: {max(10, round(11.5 * s))}px; padding: {max(4, round(6 * s))}px 12px;"
        )
        zoom_pill_qss = (
            f"QPushButton {{ padding: 2px 6px; border-radius: 7px; font-size: 11px; font-weight: 700; "
            f"background-color: {pal['icon_bg']}; border: 1px solid {pal['card_border']}; color: {pal['btn_text']}; }}"
            f"QPushButton:hover {{ border-color: {pal['accent_border']}; color: {pal['title']}; background-color: {pal['icon_hover']}; }}"
        )
        for zb in (self._zoom_out_btn, self._zoom_lbl, self._zoom_in_btn):
            zb.setStyleSheet(zoom_pill_qss)
        self._add_input.setStyleSheet(f"font-size: {max(11, round(12.5 * s))}px; padding: {max(5, round(7 * s))}px 11px;")
        self._add_btn.setStyleSheet(f"font-size: {max(11, round(12.0 * s))}px; padding: {max(5, round(6 * s))}px 12px;")
        self._foot.setStyleSheet(
            f"QFrame {{ border-top: 1px solid {pal['card_border']}; background-color: {pal['foot_bg']}; "
            f"border-bottom-left-radius: 17px; border-bottom-right-radius: 17px; }} "
            f"QPushButton {{ padding: {max(4, round(5 * s))}px {max(6, round(8 * s))}px; font-size: {max(10, round(11.5 * s))}px; }}"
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
        else:
            next_idx = 0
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
        self._size_preset_btn.setToolTip(
            f"当前档位：{name} ({tw}×{th}) · 点击切换尺寸，或直接拖拽四边/四角自由缩放"
        )
        self._save_ui_state()
        self.refresh_view()

    def set_patrol_busy(self, busy: bool) -> None:
        self._patrol_btn.setEnabled(not busy)
        self._rescan_btn.setEnabled(not busy)
        idle_txt = (
            "三端同步"
            if self._app_mode == "hybrid"
            else ("企微同步" if self._app_mode == "wecom" else "立即巡检")
        )
        self._patrol_btn.setText("同步中..." if busy else idle_txt)

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        flags = Qt.WindowType.FramelessWindowHint
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        pos = self.pos()
        self.setWindowFlags(flags)
        self.move(pos)
        self.show()
        self._pin_btn.setStyleSheet(
            "" if self._pinned else "color: #64748b;"
        )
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

    def _set_platform_filter(self, platform: str) -> None:
        key = str(platform or "all").strip().lower()
        if key not in self._platform_btns:
            key = "all"
        self._platform_filter = key
        for k, btn in self._platform_btns.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh_view()

    def _add_task(self) -> None:
        title = self._add_input.text().strip()
        if not title:
            return
        self._add_input.clear()
        self.store.add_task(
            title=title,
            priority="high" if self._add_high else "normal",
            source_title="桌面小浮窗",
            source_platform="manual",
            deduplicate=False,
        )
        self.data_changed.emit()

    def ingest_wecom_pasted_text(
        self,
        raw_text: str,
        *,
        chat_name: str = "企业微信消息",
        source_platform: str = "wecom",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        res = ingest_wecom_text(
            raw_text,
            store=self.store,
            chat_name=chat_name,
            source_platform=source_platform,
            use_llm=use_llm,
        )
        if res.get("ok") and res.get("summary"):
            self._banner.setText(f"● {res['summary']}")
        if res.get("added_count"):
            self.data_changed.emit()
        return res

    def _open_wecom_paste_dialog(self) -> None:
        cb = QApplication.clipboard()
        clip_txt = cb.text().strip() if cb is not None else ""
        default_plat = "wechat" if (sys.platform == "darwin" and self._app_mode != "wecom") else "wecom"
        dlg = WeComPasteDialog(
            self,
            initial_text=clip_txt if len(clip_txt) <= 4000 else "",
            default_platform=default_plat,
        )
        dlg.setStyleSheet(build_theme_qss(self._theme_id))
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.raw_text():
            self.ingest_wecom_pasted_text(
                dlg.raw_text(),
                chat_name=dlg.chat_name(),
                source_platform=dlg.source_platform(),
            )

    def _clear_done(self) -> None:
        self.store.clear_completed_tasks()
        self.data_changed.emit()

    def _on_toggle(self, task_id: int, done: bool) -> None:
        self.store.toggle_task(task_id, done)
        self.data_changed.emit()

    def _on_delete(self, task_id: int) -> None:
        self.store.delete_task(task_id)
        self.data_changed.emit()

    def _on_edit(self, task_id: int) -> None:
        task = self.store.get_task(task_id)
        if task is None:
            return
        dlg = TaskEditDialog(task, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.values()
            self.store.update_task(
                task_id,
                title=vals["title"],
                deadline=vals["deadline"],
                priority=vals["priority"],
                source_platform=vals["source_platform"],
                detail=vals["detail"],
            )
            self.data_changed.emit()

    def refresh_view(self, snapshot: dict[str, Any] | None = None) -> None:
        use_compact = self.width() < round(620 * max(1.0, self._zoom))
        snap_rev = snapshot.get("rev") if snapshot is not None else None
        fast_key = (
            (snap_rev, self._filter, self._platform_filter, self._theme_id, round(self._zoom, 2), use_compact)
            if snap_rev is not None
            else None
        )
        if fast_key is not None and fast_key == self._last_fast_key:
            return
        self._last_fast_key = fast_key
        if snapshot is not None:
            all_tasks = snapshot["sorted_all"]
            lead_map = snapshot["lead_map"]
            logs = snapshot["sync_logs"][:1]
        else:
            raw_all = self.store.list_tasks(include_done=True)
            all_tasks = sort_tasks_with_lead_time(raw_all)
            lead_map = {t.id: evaluate_task_lead_time(t) for t in all_tasks}
            logs = self.store.list_sync_logs(limit=1)

        todo_cnt = sum(1 for t in all_tasks if t.status != "done")
        done_cnt = len(all_tasks) - todo_cnt
        high_cnt = sum(1 for t in all_tasks if t.status != "done" and t.priority == "high")
        total = len(all_tasks)
        pct = (done_cnt / total * 100.0) if total else 0.0

        self._ring.set_percent(pct)
        self._sub_lbl.setText(f"{todo_cnt} 待办 · {done_cnt}/{total} 已完成")
        self._filter_btns["todo"].setText(f"待办 {todo_cnt}")
        self._filter_btns["high"].setText(f"高优 {high_cnt}")
        self._filter_btns["all"].setText(f"全部 {total}")
        self._filter_btns["done"].setText(f"已完成 {done_cnt}")

        if self._filter == "todo":
            status_bucket = [t for t in all_tasks if t.status != "done"]
        elif self._filter == "high":
            status_bucket = [t for t in all_tasks if t.status != "done" and t.priority == "high"]
        elif self._filter == "done":
            status_bucket = [t for t in all_tasks if t.status == "done"]
        else:
            status_bucket = all_tasks

        plat_counts = {"all": len(status_bucket), "wechat": 0, "qq": 0, "wecom": 0, "manual": 0}
        for t in status_bucket:
            plat = t.source_platform
            if plat in plat_counts:
                plat_counts[plat] += 1
        for pkey, plabel in PLATFORM_FILTER_OPTIONS:
            self._platform_btns[pkey].setText(f"{plabel} ({plat_counts.get(pkey, 0)})")

        if logs:
            l = logs[0]
            self._banner.setText(f"● {l.agent_name} · {l.synced_at[5:16]}：{l.summary}")
        else:
            ready_txt = (
                "● 已就绪 · 微信 + QQ + 企微 三端本地实时同步"
                if self._app_mode == "hybrid"
                else (
                    "● 已就绪 · 企业微信只读待办实时同步（支持粘贴提纯）"
                    if self._app_mode == "wecom"
                    else "● 已就绪 · 本地微信待办实时同步"
                )
            )
            self._banner.setText(ready_txt)

        if self._platform_filter != "all":
            visible = [t for t in status_bucket if t.source_platform == self._platform_filter]
        else:
            visible = status_bucket

        use_compact = self.width() < round(620 * max(1.0, self._zoom))
        quick_sig = (
            tuple(
                _task_card_sig(
                    t,
                    lead_map.get(t.id) or evaluate_task_lead_time(t),
                    compact=use_compact,
                    scale=self._zoom,
                    theme_id=self._theme_id,
                )
                for t in visible
            ),
            bool(visible),
            "当前分类下没有待办事项",
            self._theme_id,
            round(self._zoom, 2),
            use_compact,
        )
        if quick_sig == self._last_render_sig:
            return

        self._last_render_sig = _sync_task_card_pool(
            self._list_lay,
            self._list_host,
            self._card_pool,
            visible,
            lead_map,
            compact=use_compact,
            scale=self._zoom,
            theme_id=self._theme_id,
            empty_text="当前分类下没有待办事项",
            empty_style="font-size: 13px; padding: 36px 8px; background: transparent;",
            on_toggle=self._on_toggle,
            on_delete=self._on_delete,
            on_edit=self._on_edit,
        )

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
        edges = self._hit_test_edges(local_pos)
        cur = self._cursor_for_edges(edges)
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
            new_left = min(geo.right() - min_w + 1, geo.left() + delta.x())
            geo.setLeft(new_left)
        if "T" in self._resize_edges:
            new_top = min(geo.bottom() - min_h + 1, geo.top() + delta.y())
            geo.setTop(new_top)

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
                    edges = self._hit_test_edges(local_pos)
                    cur = self._cursor_for_edges(edges)
                    if cur is not None:
                        watched.setCursor(cur)
                    elif watched is self._header:
                        watched.setCursor(Qt.CursorShape.OpenHandCursor)
                    else:
                        watched.unsetCursor()
            elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                local_pos = self.mapFromGlobal(event.globalPosition().toPoint())
                edges = self._hit_test_edges(local_pos)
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
    """Pure-Todo native Desktop Studio window (Daily To-Dos + WeChat Sync & Multi-LLM Config)."""

    switch_to_floating = Signal()
    switch_to_pill = Signal()
    request_patrol = Signal()
    request_rescan = Signal()
    data_changed = Signal()
    worker_config_changed = Signal()
    theme_changed = Signal(str)

    def __init__(
        self,
        store: InboxStore,
        parent: QWidget | None = None,
        *,
        worker_config_path: Path | None = None,
        hybrid_config_path: Path | None = None,
        state_path: Path | None = None,
        app_mode: str = "hybrid",
        defer_refresh: bool = False,
    ):
        super().__init__(parent)
        self.store = store
        self._app_mode = _normalize_app_mode(app_mode)
        self._defer_refresh = bool(defer_refresh)
        self._card_pool: dict[int, tuple[tuple[Any, ...], TaskCardWidget]] = {}
        self._last_render_sig: tuple[Any, ...] | None = None
        self._last_logs_sig: tuple[Any, ...] | None = None
        self._last_fast_key: tuple[Any, ...] | None = None
        self._smart_bucket: str = "all"
        self._undo_stack: list[dict[str, Any]] = []
        self._last_visible_tasks: list[TaskItem] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(60)
        self._search_timer.timeout.connect(self.refresh_view)
        self._worker_config_path_override = worker_config_path
        if hybrid_config_path is not None:
            self._hybrid_config_path_override: Path | None = Path(hybrid_config_path)
        elif store.db_path.parent != DATA_DIR:
            self._hybrid_config_path_override = store.db_path.parent / "hybrid_sources.json"
        else:
            self._hybrid_config_path_override = None
        if state_path is not None:
            self._state_path = state_path
        elif store.db_path.parent != DATA_DIR:
            self._state_path = store.db_path.parent / "widget_ui_state.json"
        else:
            self._state_path = WIDGET_UI_STATE_PATH
        saved_ui = load_widget_ui_state(self._state_path)
        default_theme = _default_theme_for_app_mode(self._app_mode)
        self._theme_id = _normalize_theme_id(saved_ui.get("theme"), default=default_theme)
        self._provider_drafts: dict[str, dict[str, str]] = {}
        self._active_cfg_backend = "ollama"
        self._cfg_dirty = False
        self._cfg_loaded_once = False
        self._cfg_syncing = False
        self._hybrid_cfg_loaded_once = False
        self._hybrid_cfg_dirty = False
        self._llm_test_thread: LLMConnectionTestWorkerThread | None = None
        self._llm_models_thread: LLMModelListWorkerThread | None = None
        self._qq_test_thread: QQSourceTestWorkerThread | None = None
        self._wecom_test_thread: WeComSourceTestWorkerThread | None = None
        self._update_check_thread: UpdateCheckWorkerThread | None = None
        self._update_apply_thread: UpdateApplyWorkerThread | None = None
        self._latest_update_info: dict[str, Any] | None = None
        self._filter = "todo"
        self._platform_filter = "all"
        self._sort_mode = "time"
        is_hybrid = self._app_mode == "hybrid"
        is_wecom = self._app_mode == "wecom"
        self.setWindowTitle(
            f"微信 + QQ + 企微 待办工作台 · v{APP_VERSION[:3]}"
            if is_hybrid
            else (
                f"企业微信实时待办 · 桌面工作台 v{APP_VERSION[:3]}"
                if is_wecom
                else "微信实时待办 · 桌面工作台"
            )
        )
        self.setWindowIcon(make_app_icon())
        self.resize(1160, 760)
        self.setMinimumSize(1090, 660)

        root = QWidget()
        root.setObjectName("MainRoot")
        self.setCentralWidget(root)
        main_lay = QHBoxLayout(root)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # Left Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(228)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(16, 20, 16, 16)
        sb_lay.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(make_app_icon(36).pixmap(36, 36))
        brand_row.addWidget(icon_lbl)
        b_col = QVBoxLayout()
        b_col.setSpacing(1)
        b_t = QLabel(
            "微信+QQ+企微" if is_hybrid else ("企业微信待办" if is_wecom else "微信待办助手")
        )
        b_t.setObjectName("BrandTitle")
        b_t.setStyleSheet("font-size: 15px; font-weight: 800;")
        b_s = QLabel(
            f"3-IN-1 · v{APP_VERSION}"
            if is_hybrid
            else (f"WECOM · v{APP_VERSION}" if is_wecom else "PURE TODO SYNC")
        )
        b_s.setObjectName("BrandSub")
        b_s.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 0.6px;")
        b_col.addWidget(b_t)
        b_col.addWidget(b_s)
        brand_row.addLayout(b_col, 1)
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(14)

        nav_labels = (
            "日常待办",
            "三端同步与 AI" if is_hybrid else ("企微同步与 AI" if is_wecom else "微信同步与 AI"),
        )
        self._nav_btns: list[QPushButton] = []
        for idx, text in enumerate(nav_labels):
            b = QPushButton(text)
            b.setProperty("nav", True)
            b.setProperty("active", idx == 0)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            self._nav_btns.append(b)
            sb_lay.addWidget(b)

        sb_lay.addStretch(1)

        # Compact 5-skin theme selector
        theme_card = QFrame()
        theme_card.setObjectName("ThemeCard")
        t_lay = QVBoxLayout(theme_card)
        t_lay.setContentsMargins(10, 8, 10, 8)
        t_lay.setSpacing(6)
        t_lbl = QLabel("界面风格")
        t_lbl.setObjectName("MutedLabel")
        t_lbl.setStyleSheet("font-size: 11px; font-weight: 700;")
        t_lay.addWidget(t_lbl)
        self._theme_combo = QComboBox()
        for tid, tlabel in THEME_OPTIONS:
            self._theme_combo.addItem(tlabel, tid)
        t_idx = self._theme_combo.findData(self._theme_id)
        if t_idx >= 0:
            self._theme_combo.setCurrentIndex(t_idx)
        self._theme_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        t_lay.addWidget(self._theme_combo)
        sb_lay.addWidget(theme_card)

        self._side_sync_btn = QPushButton(
            "立即三端同步" if is_hybrid else ("立即同步企微" if is_wecom else "立即同步微信")
        )
        self._side_sync_btn.setProperty("primary", True)
        self._side_sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._side_sync_btn.setToolTip(
            "立即同步本地微信 + QQ + 企业微信最新消息并提取待办"
            if is_hybrid
            else (
                "立即同步企业微信只读源并提取待办"
                if is_wecom
                else "立即读取本地最新微信消息并提取待办"
            )
        )
        self._side_sync_btn.clicked.connect(self.request_patrol.emit)
        sb_lay.addWidget(self._side_sync_btn)

        to_float_btn = QPushButton("切到置顶悬浮窗")
        to_float_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        to_float_btn.clicked.connect(self.switch_to_floating.emit)
        sb_lay.addWidget(to_float_btn)

        to_pill_btn = QPushButton("● 缩成边缘悬浮球")
        to_pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        to_pill_btn.clicked.connect(self.switch_to_pill.emit)
        sb_lay.addWidget(to_pill_btn)

        main_lay.addWidget(sidebar)

        # Right Container: Subtle Top Update Banner (hidden by default) + Stacked Pages
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        self._update_banner = QFrame()
        self._update_banner.setObjectName("UpdateBanner")
        ub_lay = QHBoxLayout(self._update_banner)
        ub_lay.setContentsMargins(20, 7, 14, 7)
        ub_lay.setSpacing(10)
        self._update_banner_lbl = QLabel("")
        self._update_banner_lbl.setObjectName("UpdateBannerText")
        ub_lay.addWidget(self._update_banner_lbl, 1)
        self._update_banner_btn = QPushButton("点此一键更新")
        self._update_banner_btn.setProperty("primary", True)
        self._update_banner_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_banner_btn.clicked.connect(self._on_update_banner_clicked)
        ub_lay.addWidget(self._update_banner_btn)
        self._update_banner_close_btn = QPushButton("×")
        self._update_banner_close_btn.setProperty("danger", True)
        self._update_banner_close_btn.setFixedSize(24, 24)
        self._update_banner_close_btn.setToolTip("暂不提示")
        self._update_banner_close_btn.clicked.connect(self._update_banner.hide)
        ub_lay.addWidget(self._update_banner_close_btn)
        self._update_banner.setVisible(False)
        right_col.addWidget(self._update_banner)

        # Subtle Undo Notification Bar (revealed after delete / clear / batch-complete)
        self._undo_banner = QFrame()
        self._undo_banner.setObjectName("UndoBanner")
        un_lay = QHBoxLayout(self._undo_banner)
        un_lay.setContentsMargins(20, 6, 14, 6)
        un_lay.setSpacing(10)
        self._undo_banner_lbl = QLabel("")
        self._undo_banner_lbl.setObjectName("UndoBannerText")
        un_lay.addWidget(self._undo_banner_lbl, 1)
        self._undo_banner_btn = QPushButton("撤销 (Ctrl+Z)")
        self._undo_banner_btn.setProperty("primary", True)
        self._undo_banner_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._undo_banner_btn.clicked.connect(self.undo_last_action)
        un_lay.addWidget(self._undo_banner_btn)
        undo_close_btn = QPushButton("×")
        undo_close_btn.setProperty("danger", True)
        undo_close_btn.setFixedSize(22, 22)
        undo_close_btn.clicked.connect(self._undo_banner.hide)
        un_lay.addWidget(undo_close_btn)
        self._undo_banner.setVisible(False)
        right_col.addWidget(self._undo_banner)

        # Right Stacked Pages (Tab 0: Daily To-Dos, Tab 1: Dual-Source Sync & AI Settings)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_todo_page())
        self._stack.addWidget(self._build_ai_page())
        self._stack.setCurrentIndex(0)
        right_col.addWidget(self._stack, 1)
        main_lay.addLayout(right_col, 1)
        self._apply_theme_widgets(self._theme_id)
        self._load_hybrid_cfg(force=True)
        self._setup_shortcuts()
        self._maybe_schedule_startup_update_check()

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_command_palette)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._focus_quick_add)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo_last_action)
        QShortcut(QKeySequence("F5"), self, activated=self.request_patrol.emit)
        for idx, (tid, _tname) in enumerate(THEME_OPTIONS[:6], start=1):
            QShortcut(QKeySequence(f"Ctrl+{idx}"), self, activated=lambda t=tid: self.set_theme(t))

    def _focus_search(self) -> None:
        self._switch_tab(0)
        self._m_search.setFocus()
        self._m_search.selectAll()

    def _focus_quick_add(self) -> None:
        self._switch_tab(0)
        self._m_title.setFocus()

    def open_command_palette(self) -> None:
        actions: list[tuple[str, str, Any]] = [
            ("⚡ 立即执行三端同步 (F5)", "sync patrol 同步 微信 qq 企微", self.request_patrol.emit),
            ("🔄 补扫最近 3 小时聊天消息", "rescan 3h 补扫", self.request_rescan.emit),
            ("📋 粘贴/导入聊天消息提纯待办", "paste import 企微 微信 qq 粘贴 导入", self._open_wecom_paste_dialog),
            ("✅ 批量完成当前筛选的未完成待办", "batch complete 批量 完成", self._batch_complete_visible),
            ("🧹 清理已完成待办", "clear done 清理 已完成", self._clear_done),
            ("↩ 撤销上一次删除/批量操作 (Ctrl+Z)", "undo 撤销 恢复", self.undo_last_action),
            ("🔍 聚焦搜索框 (Ctrl+F)", "search 搜索", self._focus_search),
            ("➕ 快速新建待办 (Ctrl+N)", "new add 新建 添加", self._focus_quick_add),
            ("⚙ 打开多源同步与 AI 引擎设置", "settings ai config 设置 引擎", lambda: self._switch_tab(1)),
            ("🪟 切换到置顶悬浮窗", "floating widget 浮窗", self.switch_to_floating.emit),
            ("● 缩成边缘悬浮球", "pill 悬浮球", self.switch_to_pill.emit),
        ]
        for bkey, blabel in SMART_BUCKET_OPTIONS:
            actions.append(
                (f"🕒 智能时间筛选：{blabel}", f"bucket time {bkey} {blabel}", lambda k=bkey: self._set_smart_bucket(k))
            )
        for pkey, plabel in PLATFORM_FILTER_OPTIONS:
            actions.append(
                (f"🏷 来源筛选：{plabel}", f"platform source {pkey} {plabel}", lambda k=pkey: self._set_platform_filter(k))
            )
        for tid, tlabel in THEME_OPTIONS:
            actions.append(
                (f"🎨 切换主题：{tlabel}", f"theme skin {tid} {tlabel}", lambda t=tid: self.set_theme(t))
            )
        for task in self.store.list_tasks(include_done=True)[:35]:
            mark = "✓" if task.status == "done" else "○"
            actions.append(
                (
                    f"{mark} [{task.source_platform.upper()}] {task.title}" + (f" · {task.deadline}" if task.deadline else ""),
                    f"task todo {task.detail} {task.source_title}",
                    lambda tid=task.id, done=(task.status != "done"): self._on_toggle(tid, done),
                )
            )
        dlg = CommandPaletteDialog(actions, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and callable(dlg.selected_callback):
            dlg.selected_callback()

    def current_theme(self) -> str:
        return self._theme_id

    def _on_theme_combo_changed(self, _idx: int = -1) -> None:
        tid = str(self._theme_combo.currentData() or "obsidian").strip().lower()
        self.set_theme(tid)

    def _apply_theme_widgets(self, theme_id: str) -> None:
        is_light = _is_light_theme(theme_id)
        if hasattr(self, "_main_ring"):
            self._main_ring.set_theme(theme_id)
        if hasattr(self, "_kpi_todo_val"):
            self._kpi_todo_val.setStyleSheet(
                f"color: {'#0284c7' if is_light else '#38bdf8'}; font-size: 26px; font-weight: 800; background: transparent;"
            )
        if hasattr(self, "_kpi_high_val"):
            self._kpi_high_val.setStyleSheet(
                f"color: {'#e11d48' if is_light else '#fb7185'}; font-size: 26px; font-weight: 800; background: transparent;"
            )
        if hasattr(self, "_kpi_done_val"):
            self._kpi_done_val.setStyleSheet(
                f"color: {'#059669' if is_light else '#34d399'}; font-size: 26px; font-weight: 800; background: transparent;"
            )
        if hasattr(self, "_cfg_privacy_lbl"):
            self._apply_privacy_banner_style(self._selected_backend())

    def _apply_privacy_banner_style(self, backend_code: str) -> None:
        is_light = _is_light_theme(self._theme_id)
        code = str(backend_code or "").strip().lower()
        if code == "swarm":
            fg = "#475569" if is_light else "#cbd5e1"
            bg = "rgba(100,116,139,22)" if is_light else "rgba(100,116,139,30)"
            bd = "rgba(100,116,139,85)" if is_light else "rgba(148,163,184,70)"
            self._cfg_privacy_lbl.setStyleSheet(
                f"background: {bg}; border: 1px solid {bd}; border-radius: 8px; padding: 8px 12px; color: {fg}; font-size: 12px;"
            )
        elif code in ("ollama", "local_openai"):
            fg = "#047857" if is_light else "#6ee7b7"
            bg = "rgba(16,185,129,22)" if is_light else "rgba(16,185,129,28)"
            bd = "rgba(5,150,105,110)" if is_light else "rgba(52,211,153,100)"
            self._cfg_privacy_lbl.setStyleSheet(
                f"background: {bg}; border: 1px solid {bd}; border-radius: 8px; padding: 8px 12px; color: {fg}; font-size: 12px; font-weight: 600;"
            )
        else:
            fg = "#0369a1" if is_light else "#7dd3fc"
            bg = "rgba(2,132,199,18)" if is_light else "rgba(56,189,248,24)"
            bd = "rgba(2,132,199,95)" if is_light else "rgba(56,189,248,95)"
            self._cfg_privacy_lbl.setStyleSheet(
                f"background: {bg}; border: 1px solid {bd}; border-radius: 8px; padding: 8px 12px; color: {fg}; font-size: 12px; font-weight: 600;"
            )

    def set_theme(self, theme_id: str, *, persist: bool = True) -> None:
        tid = _normalize_theme_id(theme_id, default=_default_theme_for_app_mode(self._app_mode))
        self._theme_id = tid
        idx = self._theme_combo.findData(tid)
        if idx >= 0 and self._theme_combo.currentIndex() != idx:
            self._theme_combo.blockSignals(True)
            self._theme_combo.setCurrentIndex(idx)
            self._theme_combo.blockSignals(False)
        qss = build_theme_qss(tid)
        self.setStyleSheet(qss)
        self._apply_theme_widgets(tid)
        if persist:
            state = load_widget_ui_state(self._state_path)
            state["theme"] = tid
            save_widget_ui_state(state, self._state_path)
        self.refresh_view()
        self.theme_changed.emit(tid)

    def _switch_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        for i, b in enumerate(self._nav_btns):
            b.setProperty("active", i == index)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _build_todo_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(14)

        # Top header
        is_hybrid = self._app_mode == "hybrid"
        is_wecom = self._app_mode == "wecom"
        top = QHBoxLayout()
        h_lbl = QLabel(
            "微信 + QQ + 企微 待办中心"
            if is_hybrid
            else ("企业微信待办同步中心" if is_wecom else "微信待办同步中心")
        )
        h_lbl.setObjectName("PageHeading")
        h_lbl.setStyleSheet("font-size: 21px; font-weight: 800;")
        top.addWidget(h_lbl)
        top.addStretch(1)

        self._cmd_palette_btn = QPushButton("⌘K 命令")
        self._cmd_palette_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cmd_palette_btn.setToolTip("打开全局命令面板 (Ctrl+K)：快搜待办、换肤、智能筛选与批量操作")
        self._cmd_palette_btn.clicked.connect(self.open_command_palette)
        top.addWidget(self._cmd_palette_btn)

        self._main_wecom_paste_btn = QPushButton("粘贴/导入企微消息提纯")
        self._main_wecom_paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._main_wecom_paste_btn.setToolTip("零管理员权限：粘贴复制的企业微信群消息或通知，一键 AI 提纯生成「企微」待办")
        self._main_wecom_paste_btn.clicked.connect(self._open_wecom_paste_dialog)
        top.addWidget(self._main_wecom_paste_btn)

        self._main_patrol_btn = QPushButton(
            "立即三端同步" if is_hybrid else ("立即同步企微" if is_wecom else "立即同步微信")
        )
        self._main_patrol_btn.setProperty("primary", True)
        self._main_patrol_btn.clicked.connect(self.request_patrol.emit)
        top.addWidget(self._main_patrol_btn)

        self._main_rescan_btn = QPushButton("补扫 3h")
        self._main_rescan_btn.setToolTip("重新扫描最近 3 小时聊天消息（自动去重，补抓漏掉的约定）")
        self._main_rescan_btn.clicked.connect(self.request_rescan.emit)
        top.addWidget(self._main_rescan_btn)

        self._batch_done_btn = QPushButton("批量完成")
        self._batch_done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._batch_done_btn.setToolTip("将当前筛选出的未完成待办一键标记为已完成（支持 Ctrl+Z 撤销）")
        self._batch_done_btn.clicked.connect(self._batch_complete_visible)
        top.addWidget(self._batch_done_btn)

        clear_btn = QPushButton("清理已完成")
        clear_btn.clicked.connect(self._clear_done)
        top.addWidget(clear_btn)
        lay.addLayout(top)

        # KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_todo_val = self._add_kpi(kpi_row, "待办事项", "0", "#38bdf8")
        self._kpi_high_val = self._add_kpi(kpi_row, "高优紧急", "0", "#fb7185")
        self._kpi_done_val = self._add_kpi(kpi_row, "已完成", "0", "#34d399")

        ring_card = QFrame()
        ring_card.setObjectName("KpiCard")
        rl = QHBoxLayout(ring_card)
        rl.setContentsMargins(16, 12, 16, 12)
        self._main_ring = ProgressRingWidget(50)
        rl.addWidget(self._main_ring)
        r_txt = QVBoxLayout()
        rl1 = QLabel("完成进度")
        rl1.setObjectName("MutedLabel")
        rl1.setStyleSheet("font-size: 12px;")
        self._kpi_ratio_lbl = QLabel("0 / 0")
        self._kpi_ratio_lbl.setObjectName("KpiRatio")
        self._kpi_ratio_lbl.setStyleSheet("font-size: 18px; font-weight: 800;")
        r_txt.addWidget(rl1)
        r_txt.addWidget(self._kpi_ratio_lbl)
        rl.addLayout(r_txt, 1)
        kpi_row.addWidget(ring_card, 1)
        lay.addLayout(kpi_row)

        # Quick add bar
        add_card = QFrame()
        add_card.setObjectName("PanelCard")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(12, 10, 12, 10)
        al.setSpacing(8)
        self._m_title = QLineEdit()
        self._m_title.setPlaceholderText("输入新待办标题，回车添加并与置顶悬浮窗实时同步...")
        self._m_title.returnPressed.connect(self._add_task)
        al.addWidget(self._m_title, 3)

        self._m_deadline = QLineEdit()
        self._m_deadline.setPlaceholderText("截止时间（可选）")
        al.addWidget(self._m_deadline, 1)

        self._m_prio = QComboBox()
        self._m_prio.addItems(["普通", "高优", "低优"])
        al.addWidget(self._m_prio)

        add_btn = QPushButton("+ 添加待办")
        add_btn.setProperty("primary", True)
        add_btn.clicked.connect(self._add_task)
        al.addWidget(add_btn)
        lay.addWidget(add_card)

        # Filter + Search
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self._m_filter_btns: dict[str, QPushButton] = {}
        for k, label in (("todo", "待办"), ("high", "高优"), ("all", "全部"), ("done", "已完成")):
            b = QPushButton(label)
            b.setProperty("chip", True)
            b.setProperty("active", k == self._filter)
            b.clicked.connect(lambda _=False, key=k: self._set_filter(key))
            self._m_filter_btns[k] = b
            bar.addWidget(b)
        bar.addStretch(1)
        self._m_sort = QComboBox()
        self._m_sort.addItems(["按时间排序", "按优先级排序"])
        self._m_sort.setFixedWidth(132)
        self._m_sort.currentIndexChanged.connect(self._on_sort_changed)
        bar.addWidget(self._m_sort)

        self._m_search = QLineEdit()
        self._m_search.setPlaceholderText("搜索待办关键词或群名 (Ctrl+F)...")
        self._m_search.setFixedWidth(210)
        self._m_search.textChanged.connect(self._on_search_text_changed)
        bar.addWidget(self._m_search)
        lay.addLayout(bar)

        # Smart Time Bucket Filter Bar (`全部时间` | `今日到期` | `提前预警` | `已逾期` | `无日期`)
        bucket_bar = QHBoxLayout()
        bucket_bar.setContentsMargins(0, 0, 0, 0)
        bucket_bar.setSpacing(6)
        b_lbl = QLabel("智能时间：")
        b_lbl.setObjectName("MutedLabel")
        b_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        bucket_bar.addWidget(b_lbl)
        self._m_bucket_btns: dict[str, QPushButton] = {}
        for bkey, blabel in SMART_BUCKET_OPTIONS:
            bb = QPushButton(blabel)
            bb.setProperty("bucketChip", True)
            bb.setProperty("active", bkey == self._smart_bucket)
            bb.setCursor(Qt.CursorShape.PointingHandCursor)
            bb.clicked.connect(lambda _=False, bk=bkey: self._set_smart_bucket(bk))
            self._m_bucket_btns[bkey] = bb
            bucket_bar.addWidget(bb)
        bucket_bar.addStretch(1)
        self._perf_telemetry_lbl = QLabel("快捷键: Ctrl+K 命令 · Ctrl+F 搜索 · Ctrl+Z 撤销 · 双击编辑")
        self._perf_telemetry_lbl.setObjectName("MutedLabel")
        self._perf_telemetry_lbl.setStyleSheet("font-size: 11px;")
        bucket_bar.addWidget(self._perf_telemetry_lbl)
        lay.addLayout(bucket_bar)

        # Source Platform Filter Bar (`全部 (N)` | `微信 (N)` | `QQ (N)` | `手动 (N)`)
        plat_bar = QHBoxLayout()
        plat_bar.setContentsMargins(0, 0, 0, 0)
        plat_bar.setSpacing(7)
        plat_lbl = QLabel("来源筛选：")
        plat_lbl.setObjectName("MutedLabel")
        plat_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        plat_bar.addWidget(plat_lbl)
        self._m_platform_btns: dict[str, QPushButton] = {}
        for pkey, plabel in PLATFORM_FILTER_OPTIONS:
            pb = QPushButton(f"{plabel} (0)")
            pb.setProperty("platChip", True)
            pb.setProperty("platform", pkey)
            pb.setProperty("active", pkey == self._platform_filter)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _=False, pk=pkey: self._set_platform_filter(pk))
            self._m_platform_btns[pkey] = pb
            plat_bar.addWidget(pb)
        plat_bar.addStretch(1)
        self._m_source_hint = QLabel(
            "微信 + QQ + 企微 三端统一聚合 · 独立容错"
            if self._app_mode == "hybrid"
            else ("企业微信只读待办视图（支持粘贴提纯）" if self._app_mode == "wecom" else "本地微信待办单源视图")
        )
        self._m_source_hint.setObjectName("MutedLabel")
        self._m_source_hint.setStyleSheet("font-size: 11.5px;")
        plat_bar.addWidget(self._m_source_hint)
        lay.addLayout(plat_bar)

        # Scroll list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll
        self._m_list_host = QWidget()
        self._m_list_host.setMinimumWidth(0)
        self._m_list_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._m_list_host.setStyleSheet("background: transparent;")
        self._m_list_lay = QVBoxLayout(self._m_list_host)
        self._m_list_lay.setContentsMargins(0, 2, 6, 8)
        self._m_list_lay.setSpacing(9)
        self._m_list_lay.addStretch(1)
        scroll.setWidget(self._m_list_host)
        lay.addWidget(scroll, 1)
        return page

    def _add_kpi(self, parent_lay: QHBoxLayout, label: str, val: str, color: str) -> QLabel:
        card = QFrame()
        card.setObjectName("KpiCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(4)
        l1 = QLabel(label)
        l1.setObjectName("MutedLabel")
        l1.setStyleSheet("font-size: 12px;")
        l2 = QLabel(val)
        l2.setStyleSheet(f"color: {color}; font-size: 26px; font-weight: 800; background: transparent;")
        cl.addWidget(l1)
        cl.addWidget(l2)
        parent_lay.addWidget(card, 1)
        return l2

    def _build_ai_page(self) -> QWidget:
        is_hybrid = self._app_mode == "hybrid"
        is_wecom = self._app_mode == "wecom"
        page_scroll = QScrollArea()
        page_scroll.setWidgetResizable(True)
        page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("SyncPage")
        page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        page.setStyleSheet("QWidget#SyncPage { background: transparent; }")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 18, 24, 20)
        lay.setSpacing(12)

        h = QLabel(
            "三端同步与 AI 模型配置"
            if is_hybrid
            else ("企业微信同步与 AI 模型配置" if is_wecom else "微信同步 & AI 模型配置")
        )
        h.setObjectName("PageHeading")
        h.setStyleSheet("font-size: 20px; font-weight: 800;")
        lay.addWidget(h)
        sub_h = QLabel(
            "微信 4.x + QQNT + 企业微信 三端本地只读同步 · 自由切换 Ollama / LM Studio / DeepSeek / OpenAI 兼容 API · 内置 GitHub 安全更新"
            if is_hybrid
            else (
                "企业微信回调网关 / 导出目录 / 本地只读 / 零权限粘贴提纯 · 自由切换本地模型或云端 API"
                if is_wecom
                else "本地微信只读解码 · 自由切换本地模型 (Ollama / LM Studio) 与 DeepSeek / OpenAI 兼容 API"
            )
        )
        sub_h.setObjectName("MutedLabel")
        sub_h.setStyleSheet("font-size: 12px;")
        sub_h.setWordWrap(True)
        lay.addWidget(sub_h)

        cfg_card = QFrame()
        cfg_card.setObjectName("PanelCard")
        cfg_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        cl = QVBoxLayout(cfg_card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        ai_sec = QLabel("1. 微信 4.x 本地解码与 AI 提炼引擎")
        ai_sec.setObjectName("BrandTitle")
        ai_sec.setStyleSheet("font-size: 14px; font-weight: 800;")
        cl.addWidget(ai_sec)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("推理引擎："))
        self._cfg_backend = QComboBox()
        for code, label in AI_BACKEND_OPTIONS:
            self._cfg_backend.addItem(label, code)
        self._cfg_backend.setMinimumWidth(260)
        self._cfg_backend.setMinimumHeight(34)
        self._cfg_backend.currentIndexChanged.connect(self._on_backend_changed)
        row1.addWidget(self._cfg_backend, 1)

        row1.addWidget(QLabel("巡检间隔(分)："))
        self._cfg_interval = QSpinBox()
        self._cfg_interval.setRange(5, 180)
        self._cfg_interval.setMinimumWidth(86)
        self._cfg_interval.setMinimumHeight(34)
        self._cfg_interval.valueChanged.connect(self._on_cfg_field_edited)
        row1.addWidget(self._cfg_interval)
        cl.addLayout(row1)

        self._cfg_privacy_lbl = QLabel("")
        self._cfg_privacy_lbl.setWordWrap(True)
        self._cfg_privacy_lbl.setMinimumHeight(36)
        self._cfg_privacy_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        cl.addWidget(self._cfg_privacy_lbl)

        row_url = QHBoxLayout()
        row_url.setSpacing(8)
        url_lbl = QLabel("接口地址：")
        url_lbl.setFixedWidth(74)
        row_url.addWidget(url_lbl)
        self._cfg_base_url = QLineEdit()
        self._cfg_base_url.setMinimumHeight(34)
        self._cfg_base_url.setPlaceholderText("http://127.0.0.1:11434")
        self._cfg_base_url.textChanged.connect(self._on_cfg_field_edited)
        row_url.addWidget(self._cfg_base_url, 1)
        cl.addLayout(row_url)

        row_model = QHBoxLayout()
        row_model.setSpacing(8)
        model_lbl = QLabel("模型名称：")
        model_lbl.setFixedWidth(74)
        row_model.addWidget(model_lbl)
        self._cfg_model = QLineEdit()
        self._cfg_model.setMinimumHeight(34)
        self._cfg_model.setPlaceholderText("qwen2.5:7b")
        self._cfg_model.textChanged.connect(self._on_cfg_field_edited)
        row_model.addWidget(self._cfg_model, 1)

        self._cfg_model_picker = QComboBox()
        self._cfg_model_picker.setMinimumWidth(170)
        self._cfg_model_picker.setMinimumHeight(34)
        self._cfg_model_picker.setToolTip("快速选择推荐模型或已检测到的模型")
        self._cfg_model_picker.activated.connect(self._on_model_picker_activated)
        row_model.addWidget(self._cfg_model_picker)

        self._fetch_models_btn = QPushButton("获取模型")
        self._fetch_models_btn.setMinimumHeight(34)
        self._fetch_models_btn.clicked.connect(self._start_fetch_models)
        row_model.addWidget(self._fetch_models_btn)
        cl.addLayout(row_model)

        row_key = QHBoxLayout()
        row_key.setSpacing(8)
        key_lbl = QLabel("API Key：")
        key_lbl.setFixedWidth(74)
        row_key.addWidget(key_lbl)
        self._cfg_api_key = QLineEdit()
        self._cfg_api_key.setMinimumHeight(34)
        self._cfg_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._cfg_api_key.textChanged.connect(self._on_cfg_field_edited)
        row_key.addWidget(self._cfg_api_key, 1)

        self._cfg_key_toggle_btn = QPushButton("显示")
        self._cfg_key_toggle_btn.setProperty("iconBtn", True)
        self._cfg_key_toggle_btn.setCheckable(True)
        self._cfg_key_toggle_btn.setToolTip("显示 / 隐藏 API Key")
        self._cfg_key_toggle_btn.setFixedWidth(48)
        self._cfg_key_toggle_btn.setMinimumHeight(34)
        self._cfg_key_toggle_btn.clicked.connect(self._toggle_api_key_visibility)
        row_key.addWidget(self._cfg_key_toggle_btn)
        cl.addLayout(row_key)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self._cfg_msg = QLabel("提示：修改后点击保存立即生效，支持随时测试连接或立即同步微信待办。")
        self._cfg_msg.setObjectName("MutedLabel")
        self._cfg_msg.setWordWrap(True)
        self._cfg_msg.setStyleSheet("font-size: 12px;")
        row2.addWidget(self._cfg_msg, 1)

        self._test_llm_btn = QPushButton("测试连接")
        self._test_llm_btn.setMinimumHeight(34)
        self._test_llm_btn.clicked.connect(self._start_test_llm)
        row2.addWidget(self._test_llm_btn)

        save_btn = QPushButton("保存配置")
        save_btn.setProperty("primary", True)
        save_btn.setMinimumHeight(34)
        save_btn.clicked.connect(self._save_worker_cfg)
        row2.addWidget(save_btn)

        self._ai_run_btn = QPushButton("立即同步一次")
        self._ai_run_btn.setMinimumHeight(34)
        self._ai_run_btn.clicked.connect(self.request_patrol.emit)
        row2.addWidget(self._ai_run_btn)
        cl.addLayout(row2)
        self._svc_status_lbl = QLabel("服务检测中...")
        self._svc_status_lbl.setObjectName("MutedLabel")
        self._svc_status_lbl.setWordWrap(True)
        self._svc_status_lbl.setStyleSheet("font-size: 12px;")
        cl.addWidget(self._svc_status_lbl)
        lay.addWidget(cfg_card)

        self._apply_backend_ui("ollama", fill_fields=True)

        # 2. QQ Dual-Source Sync Configuration Card
        self._qq_card = self._build_qq_source_card()
        self._qq_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(self._qq_card)

        # 3. Built-in GitHub Software Auto-Updater Card
        self._updater_card = self._build_updater_card()
        self._updater_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(self._updater_card)

        log_h = QLabel("最近同步记录")
        log_h.setObjectName("SectionHeading")
        log_h.setStyleSheet("font-size: 13.5px; font-weight: 700;")
        lay.addWidget(log_h)

        self._logs_host = QWidget()
        self._logs_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._logs_host.setStyleSheet("background: transparent;")
        self._logs_lay = QVBoxLayout(self._logs_host)
        self._logs_lay.setContentsMargins(0, 0, 0, 8)
        self._logs_lay.setSpacing(8)
        self._logs_lay.addStretch(1)
        lay.addWidget(self._logs_host)
        lay.addStretch(1)

        page_scroll.setWidget(page)
        self._ai_page_scroll = page_scroll
        return page_scroll

    def _build_qq_source_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PanelCard")
        ql = QVBoxLayout(card)
        ql.setContentsMargins(16, 14, 16, 14)
        ql.setSpacing(9)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        sec_lbl = QLabel("2. QQ & 企业微信多源同步配置（本地只读 · 独立容错）")
        sec_lbl.setObjectName("BrandTitle")
        sec_lbl.setStyleSheet("font-size: 14px; font-weight: 800;")
        hdr.addWidget(sec_lbl)
        hdr.addStretch(1)

        self._wechat_enabled_chk = QCheckBox("启用微信同步")
        self._wechat_enabled_chk.setChecked(True)
        self._wechat_enabled_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wechat_enabled_chk.stateChanged.connect(self._on_hybrid_field_edited)
        hdr.addWidget(self._wechat_enabled_chk)

        self._qq_enabled_chk = QCheckBox("启用 QQ 同步")
        self._qq_enabled_chk.setChecked(True)
        self._qq_enabled_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qq_enabled_chk.stateChanged.connect(self._on_hybrid_field_edited)
        hdr.addWidget(self._qq_enabled_chk)

        self._wecom_enabled_chk = QCheckBox("启用企微同步")
        self._wecom_enabled_chk.setChecked(True)
        self._wecom_enabled_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wecom_enabled_chk.stateChanged.connect(self._on_hybrid_field_edited)
        hdr.addWidget(self._wecom_enabled_chk)
        ql.addLayout(hdr)

        row_mode = QHBoxLayout()
        row_mode.setSpacing(8)
        m_lbl = QLabel("QQ 模式：")
        m_lbl.setFixedWidth(74)
        row_mode.addWidget(m_lbl)
        self._qq_mode_combo = QComboBox()
        self._qq_mode_combo.setMinimumHeight(34)
        for code, label in QQ_SOURCE_MODE_OPTIONS:
            self._qq_mode_combo.addItem(label, code)
        self._qq_mode_combo.currentIndexChanged.connect(self._on_hybrid_field_edited)
        row_mode.addWidget(self._qq_mode_combo, 1)

        self._qq_detect_btn = QPushButton("自动检测本机 QQ")
        self._qq_detect_btn.setMinimumHeight(34)
        self._qq_detect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qq_detect_btn.clicked.connect(self._on_detect_qq_dbs)
        row_mode.addWidget(self._qq_detect_btn)
        ql.addLayout(row_mode)

        row_db = QHBoxLayout()
        row_db.setSpacing(8)
        db_lbl = QLabel("QQ 数据库：")
        db_lbl.setFixedWidth(74)
        row_db.addWidget(db_lbl)
        self._qq_db_path = QLineEdit()
        self._qq_db_path.setMinimumHeight(34)
        self._qq_db_path.setPlaceholderText("自动探测或选择 QQNT nt_msg.db / nt_msg_plain.db")
        self._qq_db_path.textChanged.connect(self._on_hybrid_field_edited)
        row_db.addWidget(self._qq_db_path, 1)

        qq_browse_btn = QPushButton("浏览")
        qq_browse_btn.setMinimumHeight(34)
        qq_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        qq_browse_btn.clicked.connect(self._on_browse_qq_db)
        row_db.addWidget(qq_browse_btn)
        ql.addLayout(row_db)

        row_key = QHBoxLayout()
        row_key.setSpacing(8)
        k_lbl = QLabel("DB Key：")
        k_lbl.setFixedWidth(74)
        row_key.addWidget(k_lbl)
        self._qq_db_key = QLineEdit()
        self._qq_db_key.setMinimumHeight(34)
        self._qq_db_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._qq_db_key.setPlaceholderText("SQLCipher 密钥（明文 nt_msg_plain.db 可留空）")
        self._qq_db_key.textChanged.connect(self._on_hybrid_field_edited)
        row_key.addWidget(self._qq_db_key, 1)

        self._qq_key_toggle_btn = QPushButton("显示")
        self._qq_key_toggle_btn.setProperty("iconBtn", True)
        self._qq_key_toggle_btn.setCheckable(True)
        self._qq_key_toggle_btn.setFixedWidth(48)
        self._qq_key_toggle_btn.setMinimumHeight(34)
        self._qq_key_toggle_btn.clicked.connect(
            lambda: self._toggle_secret_field(self._qq_db_key, self._qq_key_toggle_btn)
        )
        row_key.addWidget(self._qq_key_toggle_btn)
        ql.addLayout(row_key)

        row_ob = QHBoxLayout()
        row_ob.setSpacing(8)
        ob_lbl = QLabel("OneBot：")
        ob_lbl.setFixedWidth(74)
        row_ob.addWidget(ob_lbl)
        self._qq_onebot_url = QLineEdit()
        self._qq_onebot_url.setMinimumHeight(34)
        self._qq_onebot_url.setPlaceholderText("http://127.0.0.1:3000")
        self._qq_onebot_url.textChanged.connect(self._on_hybrid_field_edited)
        row_ob.addWidget(self._qq_onebot_url, 2)

        self._qq_onebot_token = QLineEdit()
        self._qq_onebot_token.setMinimumHeight(34)
        self._qq_onebot_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._qq_onebot_token.setPlaceholderText("OneBot Token（可选）")
        self._qq_onebot_token.textChanged.connect(self._on_hybrid_field_edited)
        row_ob.addWidget(self._qq_onebot_token, 1)

        self._qq_tok_toggle_btn = QPushButton("显示")
        self._qq_tok_toggle_btn.setProperty("iconBtn", True)
        self._qq_tok_toggle_btn.setCheckable(True)
        self._qq_tok_toggle_btn.setFixedWidth(48)
        self._qq_tok_toggle_btn.setMinimumHeight(34)
        self._qq_tok_toggle_btn.clicked.connect(
            lambda: self._toggle_secret_field(self._qq_onebot_token, self._qq_tok_toggle_btn)
        )
        row_ob.addWidget(self._qq_tok_toggle_btn)
        ql.addLayout(row_ob)

        row_act = QHBoxLayout()
        row_act.setSpacing(8)
        self._qq_cfg_msg = QLabel("提示：支持自动检测本机 QQNT 或配置本机 OneBot 只读接口，支持导入旧 QQ 待办库。")
        self._qq_cfg_msg.setObjectName("MutedLabel")
        self._qq_cfg_msg.setWordWrap(True)
        self._qq_cfg_msg.setStyleSheet("font-size: 12px;")
        row_act.addWidget(self._qq_cfg_msg, 1)

        self._qq_test_btn = QPushButton("测试 QQ 连接")
        self._qq_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qq_test_btn.clicked.connect(self._start_test_qq_source)
        row_act.addWidget(self._qq_test_btn)

        self._qq_import_btn = QPushButton("导入旧 QQ 待办库")
        self._qq_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qq_import_btn.clicked.connect(lambda: self.import_qq_store())
        row_act.addWidget(self._qq_import_btn)

        self._qq_save_btn = QPushButton("保存多源配置")
        self._qq_save_btn.setProperty("primary", True)
        self._qq_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qq_save_btn.clicked.connect(self._save_hybrid_cfg)
        row_act.addWidget(self._qq_save_btn)
        ql.addLayout(row_act)

        # WeCom (企业微信) read-only source controls
        wecom_div = QLabel("企业微信（WeCom）只读数据源配置：")
        wecom_div.setObjectName("SectionHeading")
        wecom_div.setStyleSheet("font-size: 12.5px; font-weight: 700; margin-top: 4px;")
        ql.addWidget(wecom_div)

        row_wc_mode = QHBoxLayout()
        row_wc_mode.setSpacing(8)
        wm_lbl = QLabel("企微模式：")
        wm_lbl.setFixedWidth(74)
        row_wc_mode.addWidget(wm_lbl)
        self._wecom_mode_combo = QComboBox()
        self._wecom_mode_combo.setMinimumHeight(34)
        for code, label in WECOM_SOURCE_MODE_OPTIONS:
            self._wecom_mode_combo.addItem(label, code)
        self._wecom_mode_combo.currentIndexChanged.connect(self._on_hybrid_field_edited)
        row_wc_mode.addWidget(self._wecom_mode_combo, 1)

        row_wc_mode.addWidget(QLabel("回调端口："))
        self._wecom_port_spin = QSpinBox()
        self._wecom_port_spin.setRange(1024, 65535)
        self._wecom_port_spin.setValue(18796)
        self._wecom_port_spin.setMinimumWidth(92)
        self._wecom_port_spin.setMinimumHeight(34)
        self._wecom_port_spin.valueChanged.connect(self._on_hybrid_field_edited)
        row_wc_mode.addWidget(self._wecom_port_spin)
        ql.addLayout(row_wc_mode)

        row_wc_drop = QHBoxLayout()
        row_wc_drop.setSpacing(8)
        wd_lbl = QLabel("导出目录：")
        wd_lbl.setFixedWidth(74)
        row_wc_drop.addWidget(wd_lbl)
        self._wecom_drop_dir = QLineEdit()
        self._wecom_drop_dir.setMinimumHeight(34)
        self._wecom_drop_dir.setPlaceholderText("留空使用默认 wecom_drop/（可拖入企微 .txt/.json/.jsonl 导出文件）")
        self._wecom_drop_dir.textChanged.connect(self._on_hybrid_field_edited)
        row_wc_drop.addWidget(self._wecom_drop_dir, 1)

        self._wecom_test_btn = QPushButton("检测企微源")
        self._wecom_test_btn.setMinimumHeight(34)
        self._wecom_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wecom_test_btn.clicked.connect(self._start_test_wecom_source)
        row_wc_drop.addWidget(self._wecom_test_btn)

        self._wecom_cfg_paste_btn = QPushButton("粘贴企微消息提纯")
        self._wecom_cfg_paste_btn.setMinimumHeight(34)
        self._wecom_cfg_paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wecom_cfg_paste_btn.clicked.connect(self._open_wecom_paste_dialog)
        row_wc_drop.addWidget(self._wecom_cfg_paste_btn)
        ql.addLayout(row_wc_drop)

        self._wecom_status_lbl = QLabel(
            "企微状态：支持官方回调网关 (127.0.0.1:18796)、wecom_drop/ 文件导入与零权限粘贴提纯。"
        )
        self._wecom_status_lbl.setObjectName("MutedLabel")
        self._wecom_status_lbl.setWordWrap(True)
        self._wecom_status_lbl.setStyleSheet("font-size: 12px;")
        ql.addWidget(self._wecom_status_lbl)
        return card

    def _build_updater_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("PanelCard")
        ul = QVBoxLayout(card)
        ul.setContentsMargins(16, 14, 16, 14)
        ul.setSpacing(8)

        mode = detect_install_mode(PROJECT_ROOT)
        mode_zh = "Git 仓库模式" if mode == "git" else "ZIP 绿色包模式"

        top = QHBoxLayout()
        top.setSpacing(10)
        sec_lbl = QLabel("3. GitHub 软件更新")
        sec_lbl.setObjectName("BrandTitle")
        sec_lbl.setStyleSheet("font-size: 14px; font-weight: 800;")
        top.addWidget(sec_lbl)

        self._upd_ver_lbl = QLabel(f"当前版本 v{APP_VERSION} · {mode_zh}")
        self._upd_ver_lbl.setObjectName("BrandSub")
        self._upd_ver_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        top.addWidget(self._upd_ver_lbl)
        top.addStretch(1)

        self._upd_auto_chk = QCheckBox("启动时静默检查新版本")
        self._upd_auto_chk.setChecked(True)
        self._upd_auto_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_auto_chk.stateChanged.connect(self._on_hybrid_field_edited)
        top.addWidget(self._upd_auto_chk)
        ul.addLayout(top)

        self._upd_status_lbl = QLabel("点击「检查更新」获取 GitHub 最新版本；更新自动保护 .env、数据库与个人配置。")
        self._upd_status_lbl.setObjectName("MutedLabel")
        self._upd_status_lbl.setWordWrap(True)
        self._upd_status_lbl.setStyleSheet("font-size: 12px;")
        ul.addWidget(self._upd_status_lbl)

        self._upd_notes_lbl = QLabel("")
        self._upd_notes_lbl.setObjectName("LogBody")
        self._upd_notes_lbl.setWordWrap(True)
        self._upd_notes_lbl.setStyleSheet("font-size: 12px;")
        self._upd_notes_lbl.setVisible(False)
        ul.addWidget(self._upd_notes_lbl)

        act = QHBoxLayout()
        act.setSpacing(8)
        act.addStretch(1)

        self._upd_web_btn = QPushButton("GitHub 发布页")
        self._upd_web_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_web_btn.clicked.connect(self._open_release_page)
        act.addWidget(self._upd_web_btn)

        self._upd_shortcut_btn = QPushButton("创建/更新桌面快捷方式")
        self._upd_shortcut_btn.setToolTip("在 Windows 桌面创建或修复「微信实时待办」与「微信待办小浮窗」快捷方式")
        self._upd_shortcut_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_shortcut_btn.setVisible(os.name == "nt")
        self._upd_shortcut_btn.clicked.connect(self._on_install_desktop_shortcuts)
        act.addWidget(self._upd_shortcut_btn)

        self._upd_check_btn = QPushButton("检查更新")
        self._upd_check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_check_btn.clicked.connect(self.start_check_updates)
        act.addWidget(self._upd_check_btn)

        self._upd_apply_btn = QPushButton("一键安全更新")
        self._upd_apply_btn.setProperty("primary", True)
        self._upd_apply_btn.setEnabled(False)
        self._upd_apply_btn.setToolTip("发现新版本后可一键更新，自动备份旧代码并跳过 .env 与数据库")
        self._upd_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._upd_apply_btn.clicked.connect(self.start_apply_update)
        act.addWidget(self._upd_apply_btn)
        ul.addLayout(act)
        return card

    def _get_worker_config_path(self) -> Path:
        return self._worker_config_path_override or WORKER_CONFIG_PATH

    def _selected_backend(self) -> str:
        data = self._cfg_backend.currentData()
        if isinstance(data, str) and data.strip():
            return data.strip().lower()
        txt = self._cfg_backend.currentText().strip().lower()
        return txt or "ollama"

    def _select_backend(self, code: str) -> None:
        target = str(code or "ollama").strip().lower()
        if target in ("disabled", "none"):
            target = "swarm"
        idx = self._cfg_backend.findData(target)
        if idx < 0:
            idx = self._cfg_backend.findText(target)
        if idx >= 0:
            self._cfg_backend.setCurrentIndex(idx)

    def _extract_provider_fields(self, cfg: dict[str, Any], backend: str) -> dict[str, str]:
        code = str(backend or "ollama").strip().lower()
        preset = LLM_PROVIDER_PRESETS.get(code)
        saved_backend = str(cfg.get("backend") or "ollama").strip().lower()
        if code == "ollama":
            return {
                "base_url": str(cfg.get("ollama_url") or preset["default_url"]).strip(),
                "model": str(cfg.get("model") or preset["default_model"]).strip(),
                "api_key": "",
            }
        if code == "deepseek":
            raw_ds_url = str(cfg.get("deepseek_url") or preset["default_url"]).strip()
            if raw_ds_url.lower().endswith("/chat/completions"):
                raw_ds_url = raw_ds_url[: -len("/chat/completions")].rstrip("/")
            return {
                "base_url": raw_ds_url or str(preset["default_url"]),
                "model": str(cfg.get("deepseek_model") or preset["default_model"]).strip(),
                "api_key": str(cfg.get("deepseek_api_key") or "").strip(),
            }
        if code in ("local_openai", "openai_compatible"):
            use_saved = saved_backend == code
            return {
                "base_url": str((cfg.get("api_base_url") if use_saved else "") or preset["default_url"]).strip(),
                "model": str((cfg.get("api_model") if use_saved else "") or preset["default_model"]).strip(),
                "api_key": str(cfg.get("api_key") or "").strip() if use_saved else "",
            }
        return {"base_url": "", "model": "", "api_key": ""}

    def _populate_model_picker(self, models: list[str], current_model: str = "") -> None:
        seen: list[str] = []
        for m in models:
            val = str(m or "").strip()
            if val and val not in seen:
                seen.append(val)
        self._cfg_model_picker.blockSignals(True)
        self._cfg_model_picker.clear()
        self._cfg_model_picker.addItem("快速选择模型...", "")
        for m in seen:
            self._cfg_model_picker.addItem(m, m)
        if current_model and current_model in seen:
            idx = self._cfg_model_picker.findData(current_model)
            if idx >= 0:
                self._cfg_model_picker.setCurrentIndex(idx)
        self._cfg_model_picker.blockSignals(False)

    def _apply_backend_ui(self, backend: str, *, fill_fields: bool = True) -> None:
        code = str(backend or "ollama").strip().lower()
        preset = LLM_PROVIDER_PRESETS.get(code)
        is_swarm = code in ("swarm", "disabled", "none")
        self._cfg_syncing = True
        try:
            self._cfg_base_url.setEnabled(not is_swarm)
            self._cfg_model.setEnabled(not is_swarm)
            self._cfg_model_picker.setEnabled(not is_swarm)
            self._fetch_models_btn.setEnabled(not is_swarm)
            self._test_llm_btn.setEnabled(not is_swarm)
            self._cfg_api_key.setEnabled(not is_swarm and code != "ollama")
            self._cfg_key_toggle_btn.setEnabled(not is_swarm and code != "ollama")

            if is_swarm:
                self._cfg_base_url.setPlaceholderText("Swarm / 手动托管模式无需配置地址")
                self._cfg_model.setPlaceholderText("自动巡检已关闭")
                self._cfg_api_key.setPlaceholderText("无需 API Key")
                self._cfg_privacy_lbl.setText("🤖 自动巡检已关闭（Swarm / 手动模式，仅按需手动触发）")
                self._apply_privacy_banner_style("swarm")
                self._populate_model_picker([])
            else:
                self._cfg_base_url.setPlaceholderText(str(preset["default_url"]))
                self._cfg_model.setPlaceholderText(str(preset["default_model"]))
                key_ph = {
                    "ollama": "本地 Ollama 无需填写 API Key",
                    "deepseek": "输入 DeepSeek API Key（留空则读取 DEEPSEEK_API_KEY 环境变量）",
                    "local_openai": "本地部署一般留空即可（可选）",
                    "openai_compatible": "输入 API Key（留空读 OPENAI_API_KEY 环境变量）",
                }.get(code, "输入 API Key")
                self._cfg_api_key.setPlaceholderText(key_ph)
                if code in ("ollama", "local_openai"):
                    self._cfg_privacy_lbl.setText(
                        f"🔒 纯本地解码 + 本地模型推理（断网可用 · 0 云端上传） · {preset['privacy_hint']}"
                    )
                else:
                    self._cfg_privacy_lbl.setText(
                        f"☁️ 本地解码聊天，仅向配置的 API 发送精简摘要 · {preset['privacy_hint']}"
                    )
                self._apply_privacy_banner_style(code)

            if fill_fields:
                draft = self._provider_drafts.get(code)
                if draft is None:
                    draft = (
                        {"base_url": "", "model": "", "api_key": ""}
                        if is_swarm
                        else {
                            "base_url": str(preset["default_url"]),
                            "model": str(preset["default_model"]),
                            "api_key": "",
                        }
                    )
                self._cfg_base_url.setText(draft.get("base_url", ""))
                self._cfg_model.setText(draft.get("model", ""))
                self._cfg_api_key.setText(draft.get("api_key", ""))
                if not is_swarm and preset:
                    self._populate_model_picker(list(preset.get("suggested_models") or []), draft.get("model", ""))
            self._active_cfg_backend = code
        finally:
            self._cfg_syncing = False

    def _on_cfg_field_edited(self, *_args: Any) -> None:
        if self._cfg_syncing:
            return
        code = self._selected_backend()
        self._provider_drafts[code] = {
            "base_url": self._cfg_base_url.text().strip(),
            "model": self._cfg_model.text().strip(),
            "api_key": self._cfg_api_key.text().strip(),
        }
        self._cfg_dirty = True

    def _on_backend_changed(self, _index: int = -1) -> None:
        if self._cfg_syncing:
            return
        old_code = self._active_cfg_backend
        if old_code:
            self._provider_drafts[old_code] = {
                "base_url": self._cfg_base_url.text().strip(),
                "model": self._cfg_model.text().strip(),
                "api_key": self._cfg_api_key.text().strip(),
            }
        new_code = self._selected_backend()
        self._apply_backend_ui(new_code, fill_fields=True)
        self._cfg_dirty = True

    def _on_model_picker_activated(self, index: int) -> None:
        val = self._cfg_model_picker.itemData(index)
        if isinstance(val, str) and val.strip():
            self._cfg_model.setText(val.strip())

    def _toggle_api_key_visibility(self) -> None:
        show = self._cfg_key_toggle_btn.isChecked()
        self._cfg_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        )
        self._cfg_key_toggle_btn.setText("隐藏" if show else "显示")

    def _load_worker_cfg(self, *, force: bool = False) -> dict[str, Any]:
        cfg = load_or_create_worker_config(config_path=self._get_worker_config_path())
        if self._cfg_loaded_once and self._cfg_dirty and not force:
            return cfg
        self._cfg_syncing = True
        try:
            for code in ("ollama", "deepseek", "local_openai", "openai_compatible"):
                if force or code not in self._provider_drafts:
                    self._provider_drafts[code] = self._extract_provider_fields(cfg, code)
            backend_val = str(cfg.get("backend") or "ollama").strip().lower()
            if cfg.get("enabled") is False and backend_val not in ("swarm", "disabled", "none"):
                backend_val = "swarm"
            if backend_val in ("disabled", "none"):
                backend_val = "swarm"
            self._select_backend(backend_val)
            self._apply_backend_ui(backend_val, fill_fields=True)
            self._cfg_interval.setValue(int(cfg.get("interval_minutes", 60)))
            self._cfg_loaded_once = True
            self._cfg_dirty = False
        finally:
            self._cfg_syncing = False
        return cfg

    def _build_current_llm_settings(self) -> dict[str, Any]:
        backend = self._selected_backend()
        base_url = self._cfg_base_url.text().strip()
        model = self._cfg_model.text().strip()
        api_key = self._cfg_api_key.text().strip()
        raw_cfg: dict[str, Any] = {"backend": backend}
        if backend == "ollama":
            raw_cfg["ollama_url"] = base_url
            raw_cfg["model"] = model
        elif backend == "deepseek":
            raw_cfg["deepseek_url"] = base_url
            raw_cfg["deepseek_model"] = model
            raw_cfg["deepseek_api_key"] = api_key
        else:
            raw_cfg["api_base_url"] = base_url
            raw_cfg["api_model"] = model
            raw_cfg["api_key"] = api_key
            raw_cfg["model"] = model
        return resolve_llm_settings(raw_cfg)

    def _start_fetch_models(self) -> None:
        if self._llm_models_thread and self._llm_models_thread.isRunning():
            return
        settings = self._build_current_llm_settings()
        self._fetch_models_btn.setEnabled(False)
        self._cfg_msg.setText(f"⏳ 正在从 {settings['base_url']} 获取可用模型列表...")
        self._llm_models_thread = LLMModelListWorkerThread(settings, parent=self)
        self._llm_models_thread.finished_result.connect(self._on_llm_models_finished)
        self._llm_models_thread.start()

    def _on_llm_models_finished(self, res: dict[str, Any]) -> None:
        self._fetch_models_btn.setEnabled(self._selected_backend() not in ("swarm", "disabled", "none"))
        models = [str(m).strip() for m in (res.get("models") or []) if str(m).strip()]
        if res.get("ok") and models:
            cur = self._cfg_model.text().strip()
            self._populate_model_picker(models, cur)
            if not cur:
                self._cfg_model.setText(models[0])
            self._cfg_msg.setText(f"✅ 已获取到 {len(models)} 个可用模型，可在下拉框快速切换。")
        else:
            err = str(res.get("error") or "未返回可用模型").strip()
            self._cfg_msg.setText(f"⚠ 获取模型列表失败：{err}")

    def _start_test_llm(self) -> None:
        if self._llm_test_thread and self._llm_test_thread.isRunning():
            return
        settings = self._build_current_llm_settings()
        self._test_llm_btn.setEnabled(False)
        self._cfg_msg.setText(f"⏳ 正在测试连接 {settings['provider_label']} ({settings['model']})...")
        self._llm_test_thread = LLMConnectionTestWorkerThread(settings, parent=self)
        self._llm_test_thread.finished_result.connect(self._on_llm_test_finished)
        self._llm_test_thread.start()

    def _on_llm_test_finished(self, res: dict[str, Any]) -> None:
        self._test_llm_btn.setEnabled(self._selected_backend() not in ("swarm", "disabled", "none"))
        models = [str(m).strip() for m in (res.get("models") or []) if str(m).strip()]
        if models:
            self._populate_model_picker(models, self._cfg_model.text().strip())
        latency = int(res.get("latency_ms") or 0)
        msg = str(res.get("message") or "").strip()
        if res.get("ok"):
            self._cfg_msg.setText(f"✅ 连接成功（{latency}ms）{(' · ' + msg) if msg else ''}")
        else:
            self._cfg_msg.setText(f"❌ 连接失败：{msg or '请检查接口地址、模型名称与 API Key'}")

    def _save_worker_cfg(self) -> None:
        backend = self._selected_backend()
        enabled = backend not in ("swarm", "disabled", "none")
        preset = LLM_PROVIDER_PRESETS.get(backend) or LLM_PROVIDER_PRESETS["ollama"]
        base_url = self._cfg_base_url.text().strip()
        model_in = self._cfg_model.text().strip()
        api_key = self._cfg_api_key.text().strip()

        overrides: dict[str, Any] = {
            "enabled": enabled,
            "backend": backend,
            "interval_minutes": int(self._cfg_interval.value()),
        }
        if not enabled:
            overrides["model"] = ""
        elif backend == "ollama":
            url_val = base_url or str(preset["default_url"])
            model_val = model_in or str(preset["default_model"])
            overrides.update({"ollama_url": url_val, "model": model_val})
        elif backend == "deepseek":
            url_val = base_url or str(preset["default_url"])
            model_val = model_in or str(preset["default_model"])
            overrides.update(
                {
                    "deepseek_url": url_val,
                    "deepseek_model": model_val,
                    "deepseek_api_key": api_key,
                    "api_base_url": url_val,
                    "api_model": model_val,
                    "api_key": api_key,
                    "model": model_val,
                }
            )
        else:
            url_val = base_url or str(preset["default_url"])
            model_val = model_in or str(preset["default_model"])
            overrides.update(
                {
                    "api_base_url": url_val,
                    "api_model": model_val,
                    "api_key": api_key,
                    "model": model_val,
                }
            )

        cfg = load_or_create_worker_config(
            config_path=self._get_worker_config_path(),
            overrides=overrides,
        )
        if enabled:
            self._provider_drafts[backend] = {
                "base_url": overrides.get("ollama_url")
                or overrides.get("deepseek_url")
                or overrides.get("api_base_url")
                or base_url,
                "model": str(overrides.get("model") or model_in),
                "api_key": api_key if backend != "ollama" else "",
            }
        self._cfg_dirty = False
        self._cfg_loaded_once = True
        if is_local_patrol_disabled(cfg):
            self._cfg_msg.setText("✅ 已保存：已切换为手动同步模式（自动定时同步已关闭）。")
        else:
            eff = resolve_llm_settings(cfg)
            self._cfg_msg.setText(
                f"✅ 已保存：引擎={eff['provider_label']}，模型={eff['model']}，间隔={cfg['interval_minutes']} 分钟。"
            )
        self._refresh_service_status(cfg)
        self.worker_config_changed.emit()

    def _refresh_service_status(self, cfg: dict[str, Any] | None = None) -> None:
        from concurrent.futures import ThreadPoolExecutor

        active_cfg = cfg if isinstance(cfg, dict) else load_or_create_worker_config(config_path=self._get_worker_config_path())
        wc_port = int(self._wecom_port_spin.value()) if hasattr(self, "_wecom_port_spin") else 18796
        is_disabled = is_local_patrol_disabled(active_cfg)
        eff = {} if is_disabled else resolve_llm_settings(active_cfg)
        need_ollama = (not is_disabled) and eff.get("backend") == "ollama"

        # Probe local HTTP health endpoints in parallel (3x faster than serial blocking!)
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_5200 = pool.submit(_check_local_http, "http://127.0.0.1:5200/api/health", 0.35)
            f_wc = pool.submit(_check_local_http, f"http://127.0.0.1:{wc_port}/health", 0.3)
            f_ol = (
                pool.submit(_check_local_http, f"{str(eff['base_url']).rstrip('/')}/api/tags", 0.35)
                if need_ollama
                else None
            )
            ok_5200 = bool(f_5200.result())
            ok_wecom_cb = bool(f_wc.result())
            ok_ollama = bool(f_ol.result()) if f_ol is not None else False

        if is_disabled:
            patrol_status = "🤖 手动模式（自动同步已关闭）"
        else:
            backend = eff["backend"]
            model_tag = eff["model"]
            qs = int(active_cfg.get("quiet_hours_start", 23))
            qe = int(active_cfg.get("quiet_hours_end", 6))
            if backend == "ollama":
                engine_part = f"本地 Ollama ({model_tag}) · {'🟢运行中' if ok_ollama else '🟡按需拉起'}"
            elif backend == "deepseek":
                key_tag = "🔑已配置密钥" if eff.get("api_key") else "⚠未配置密钥"
                engine_part = f"DeepSeek API ({model_tag}) · {key_tag}"
            elif backend == "local_openai":
                engine_part = f"本地 OpenAI ({model_tag}) · {eff['base_url']}"
            else:
                key_tag = "🔑已配置密钥" if eff.get("api_key") else "⚠未配置密钥"
                engine_part = f"自定义 API ({model_tag}) · {key_tag}"
            patrol_status = f"{engine_part} · 静默 {qs:02d}:00–{qe:02d}:00"
        self._svc_status_lbl.setText(
            f"实时状态：本地微信只读解码(5200) {'🟢在线' if ok_5200 else '🔴未启动'}   |   "
            f"企微回调({wc_port}) {'🟢在线' if ok_wecom_cb else '🟡按需/粘贴可用'}   |   {patrol_status}"
        )

    # ── QQ Dual-Source Config & Import Handlers ─────────────────────────────

    def _get_hybrid_config_path(self) -> Path:
        return self._hybrid_config_path_override or HYBRID_CONFIG_PATH

    @staticmethod
    def _toggle_secret_field(line_edit: QLineEdit, btn: QPushButton) -> None:
        show = btn.isChecked()
        line_edit.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password)
        btn.setText("隐藏" if show else "显示")

    def _on_hybrid_field_edited(self, *_args: Any) -> None:
        if self._cfg_syncing:
            return
        self._hybrid_cfg_dirty = True

    def _load_hybrid_cfg(self, *, force: bool = False) -> dict[str, Any]:
        cfg = load_or_create_hybrid_config(config_path=self._get_hybrid_config_path())
        if self._hybrid_cfg_loaded_once and self._hybrid_cfg_dirty and not force:
            return cfg
        self._cfg_syncing = True
        try:
            self._wechat_enabled_chk.setChecked(bool(cfg.get("wechat_enabled", True)))
            self._qq_enabled_chk.setChecked(bool(cfg.get("qq_enabled", True)))
            self._wecom_enabled_chk.setChecked(bool(cfg.get("wecom_enabled", True)))
            mode = str(cfg.get("qq_source_mode") or "auto").strip().lower()
            idx = self._qq_mode_combo.findData(mode)
            if idx >= 0:
                self._qq_mode_combo.setCurrentIndex(idx)
            self._qq_db_path.setText(str(cfg.get("qq_db_path") or ""))
            self._qq_db_key.setText(str(cfg.get("qq_db_key") or ""))
            self._qq_onebot_url.setText(str(cfg.get("qq_onebot_url") or "http://127.0.0.1:3000"))
            self._qq_onebot_token.setText(str(cfg.get("qq_onebot_token") or ""))
            wc_mode = str(cfg.get("wecom_source_mode") or "auto").strip().lower()
            wc_idx = self._wecom_mode_combo.findData(wc_mode)
            if wc_idx >= 0:
                self._wecom_mode_combo.setCurrentIndex(wc_idx)
            self._wecom_port_spin.setValue(int(cfg.get("wecom_callback_port") or 18796))
            self._wecom_drop_dir.setText(str(cfg.get("wecom_drop_dir") or ""))
            self._upd_auto_chk.setChecked(bool(cfg.get("auto_check_updates", True)))
            self._hybrid_cfg_loaded_once = True
            self._hybrid_cfg_dirty = False
        finally:
            self._cfg_syncing = False
        return cfg

    def _collect_hybrid_cfg(self) -> dict[str, Any]:
        base = load_or_create_hybrid_config(config_path=self._get_hybrid_config_path())
        base.update(
            {
                "wechat_enabled": bool(self._wechat_enabled_chk.isChecked()),
                "qq_enabled": bool(self._qq_enabled_chk.isChecked()),
                "wecom_enabled": bool(self._wecom_enabled_chk.isChecked()),
                "qq_source_mode": str(self._qq_mode_combo.currentData() or "auto"),
                "qq_db_path": self._qq_db_path.text().strip(),
                "qq_db_key": self._qq_db_key.text().strip(),
                "qq_onebot_url": self._qq_onebot_url.text().strip() or "http://127.0.0.1:3000",
                "qq_onebot_token": self._qq_onebot_token.text().strip(),
                "wecom_source_mode": str(self._wecom_mode_combo.currentData() or "auto"),
                "wecom_callback_port": int(self._wecom_port_spin.value()),
                "wecom_drop_dir": self._wecom_drop_dir.text().strip(),
                "auto_check_updates": bool(self._upd_auto_chk.isChecked()),
            }
        )
        return base

    def _save_hybrid_cfg(self) -> dict[str, Any]:
        cfg = self._collect_hybrid_cfg()
        save_hybrid_config(cfg, config_path=self._get_hybrid_config_path())
        self._hybrid_cfg_dirty = False
        self._hybrid_cfg_loaded_once = True
        self._qq_cfg_msg.setText(
            f"已保存多源配置：微信={'开启' if cfg['wechat_enabled'] else '关闭'}，"
            f"QQ={'开启' if cfg['qq_enabled'] else '关闭'}（{cfg['qq_source_mode']}），"
            f"企微={'开启' if cfg['wecom_enabled'] else '关闭'}（{cfg['wecom_source_mode']}）。"
        )
        return cfg

    def _on_detect_qq_dbs(self) -> None:
        try:
            from qq_todo.config import detect_qq_nt_dbs

            found = detect_qq_nt_dbs()
        except Exception as exc:
            self._qq_cfg_msg.setText(f"自动检测失败：{exc}")
            return
        if not found:
            self._qq_cfg_msg.setText("未在默认 Documents\\Tencent Files 检测到 QQNT 数据库，可点击「浏览」手动选择。")
            return
        best = found[0]
        self._qq_db_path.setText(str(best.get("path") or ""))
        kind = "明文 SQLite" if best.get("is_plaintext") else "SQLCipher 加密"
        size_mb = float(best.get("size_bytes") or 0) / (1024 * 1024)
        self._qq_cfg_msg.setText(
            f"检测到 {len(found)} 个 QQNT 数据库，已填入 UIN {best.get('uin', '-')}（{kind} · {size_mb:.1f} MB）。"
        )

    def _on_browse_qq_db(self) -> None:
        cur = self._qq_db_path.text().strip()
        start_dir = str(Path(cur).parent) if cur else str(Path.home() / "Documents")
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 QQNT 数据库文件 (nt_msg.db / nt_msg_plain.db)",
            start_dir,
            "SQLite Database (*.db);;All Files (*.*)",
        )
        if path:
            self._qq_db_path.setText(path)
            self._qq_cfg_msg.setText(f"已选择 QQ 数据库：{Path(path).name}")

    def _start_test_qq_source(self) -> None:
        if self._qq_test_thread and self._qq_test_thread.isRunning():
            return
        hcfg = self._collect_hybrid_cfg()
        self._qq_test_btn.setEnabled(False)
        self._qq_cfg_msg.setText(f"正在检测 QQ 数据源（模式={hcfg['qq_source_mode']}）...")
        self._qq_test_thread = QQSourceTestWorkerThread(hcfg, parent=self)
        self._qq_test_thread.finished_result.connect(self._on_qq_test_finished)
        self._qq_test_thread.start()

    def _on_qq_test_finished(self, res: dict[str, Any]) -> None:
        self._qq_test_btn.setEnabled(True)
        msg = str(res.get("message") or res.get("error") or "").strip()
        if res.get("ok"):
            self._qq_cfg_msg.setText(f"QQ 数据源连接正常：{msg or '只读校验通过'}")
        else:
            self._qq_cfg_msg.setText(f"QQ 数据源检测失败：{msg or '请检查数据库路径/密钥或 OneBot 服务'}")

    def _start_test_wecom_source(self) -> None:
        if self._wecom_test_thread and self._wecom_test_thread.isRunning():
            return
        hcfg = self._collect_hybrid_cfg()
        self._wecom_test_btn.setEnabled(False)
        self._wecom_status_lbl.setText(f"正在检测企业微信只读源（模式={hcfg['wecom_source_mode']}）...")
        self._wecom_test_thread = WeComSourceTestWorkerThread(hcfg, parent=self)
        self._wecom_test_thread.finished_result.connect(self._on_wecom_test_finished)
        self._wecom_test_thread.start()

    def _on_wecom_test_finished(self, res: dict[str, Any]) -> None:
        self._wecom_test_btn.setEnabled(True)
        msg = str(res.get("message") or res.get("error") or "").strip()
        if res.get("ok"):
            self._wecom_status_lbl.setText(f"企微数据源就绪：{msg or '只读校验通过'}")
        else:
            self._wecom_status_lbl.setText(f"企微数据源提示：{msg or '可直接粘贴企微消息提纯，或启动企微回调只读网关'}")

    def ingest_wecom_pasted_text(
        self,
        raw_text: str,
        *,
        chat_name: str = "企业微信消息",
        source_platform: str = "wecom",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        wcfg = load_or_create_worker_config(config_path=self._get_worker_config_path())
        res = ingest_wecom_text(
            raw_text,
            store=self.store,
            chat_name=chat_name,
            source_platform=source_platform,
            worker_cfg=wcfg,
            use_llm=use_llm,
        )
        if hasattr(self, "_wecom_status_lbl") and res.get("summary"):
            self._wecom_status_lbl.setText(str(res["summary"]))
        if res.get("added_count"):
            self.data_changed.emit()
        return res

    def _open_wecom_paste_dialog(self) -> None:
        cb = QApplication.clipboard()
        clip_txt = cb.text().strip() if cb is not None else ""
        default_plat = "wechat" if (sys.platform == "darwin" and self._app_mode != "wecom") else "wecom"
        dlg = WeComPasteDialog(
            self,
            initial_text=clip_txt if len(clip_txt) <= 4000 else "",
            default_platform=default_plat,
        )
        dlg.setStyleSheet(build_theme_qss(self._theme_id))
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.raw_text():
            self.ingest_wecom_pasted_text(
                dlg.raw_text(),
                chat_name=dlg.chat_name(),
                source_platform=dlg.source_platform(),
            )

    def import_qq_store(self, qq_db_path: Path | None = None) -> int:
        target: Path | None = Path(qq_db_path) if qq_db_path is not None else None
        if target is None:
            default_qq = Path.home() / ".qq-todo-studio" / "inbox.db"
            if default_qq.is_file():
                target = default_qq
            else:
                picked, _ = QFileDialog.getOpenFileName(
                    self,
                    "选择旧版 QQ 待办数据库 (inbox.db)",
                    str(Path.home()),
                    "SQLite Database (*.db);;All Files (*.*)",
                )
                if not picked:
                    self._qq_cfg_msg.setText("未找到默认 ~/.qq-todo-studio/inbox.db，已取消导入。")
                    return 0
                target = Path(picked)
        if not target.is_file():
            self._qq_cfg_msg.setText(f"未找到 QQ 待办库文件：{target}")
            return 0
        imported = self.store.import_from_qq_store(target)
        self._qq_cfg_msg.setText(
            f"已从 {target.name} 成功导入 {imported} 条 QQ 待办（重复项已自动去重）。"
            if imported > 0
            else f"已扫描 {target.name}，没有需要新增导入的待办（均已存在或为空）。"
        )
        if imported > 0:
            self.data_changed.emit()
        return imported

    # ── Built-in GitHub Software Updater Handlers ───────────────────────────

    def _maybe_schedule_startup_update_check(self) -> None:
        if _is_update_check_suppressed():
            return
        try:
            hcfg = load_or_create_hybrid_config(config_path=self._get_hybrid_config_path())
            if not hcfg.get("auto_check_updates", True):
                return
        except Exception:
            return
        QTimer.singleShot(3500, lambda: self.start_check_updates(silent=True))

    def start_check_updates(self, *, silent: bool = False) -> None:
        if self._update_check_thread and self._update_check_thread.isRunning():
            return
        self._upd_check_btn.setEnabled(False)
        if not silent:
            self._upd_status_lbl.setText("正在连接 GitHub 检查最新版本...")
        self._update_check_thread = UpdateCheckWorkerThread(project_root=PROJECT_ROOT, parent=self)
        self._update_check_thread.finished_result.connect(
            lambda res, s=silent: self._on_update_check_finished(res, silent=s)
        )
        self._update_check_thread.start()

    def show_update_banner(self, info: dict[str, Any]) -> None:
        latest = str(info.get("latest_version") or "").strip().lstrip("vV")
        title = str(info.get("release_title") or "").strip()
        ver_tag = f"v{latest}" if latest else (title or "最新版")
        self._update_banner_lbl.setText(f"发现新版本 {ver_tag} · 点此一键安全更新（自动保留 .env 与数据库）")
        self._update_banner.setVisible(True)

    def _on_update_check_finished(self, info: dict[str, Any], *, silent: bool = False) -> None:
        self._upd_check_btn.setEnabled(True)
        self._latest_update_info = dict(info) if isinstance(info, dict) else None
        if not isinstance(info, dict) or not info.get("ok"):
            err = str((info or {}).get("error") or "无法连接 GitHub").strip()
            if not silent:
                self._upd_status_lbl.setText(f"检查更新失败：{err}")
            return

        cur = str(info.get("current_version") or APP_VERSION).lstrip("vV")
        lat = str(info.get("latest_version") or cur).lstrip("vV")
        has_upd = bool(info.get("has_update"))
        notes = str(info.get("release_notes") or "").strip()
        if has_upd:
            self._upd_status_lbl.setText(
                f"发现新版本 v{lat}（当前 v{cur}）· {str(info.get('release_title') or '').strip()}"
            )
            if notes:
                preview = "\n".join(notes.splitlines()[:5])
                self._upd_notes_lbl.setText(preview)
                self._upd_notes_lbl.setVisible(True)
            else:
                self._upd_notes_lbl.setVisible(False)
            self._upd_apply_btn.setEnabled(True)
            self.show_update_banner(info)
        else:
            self._upd_apply_btn.setEnabled(False)
            self._upd_notes_lbl.setVisible(False)
            self._update_banner.setVisible(False)
            if not silent:
                self._upd_status_lbl.setText(f"当前已是最新版本（v{cur}），无需更新。")

    def _on_update_banner_clicked(self) -> None:
        self._switch_tab(1)
        if self._latest_update_info and self._latest_update_info.get("has_update"):
            self.start_apply_update()

    def start_apply_update(self) -> None:
        if self._update_apply_thread and self._update_apply_thread.isRunning():
            return
        self._upd_apply_btn.setEnabled(False)
        self._upd_check_btn.setEnabled(False)
        self._upd_status_lbl.setText("正在执行安全更新（自动备份并保护 .env、数据库与用户配置）...")
        self._update_apply_thread = UpdateApplyWorkerThread(
            project_root=PROJECT_ROOT,
            update_info=self._latest_update_info,
            parent=self,
        )
        self._update_apply_thread.finished_result.connect(self._on_update_apply_finished)
        self._update_apply_thread.start()

    def _on_update_apply_finished(self, res: dict[str, Any]) -> None:
        self._upd_check_btn.setEnabled(True)
        ok = bool(res.get("ok"))
        msg = str(res.get("message") or ("更新成功，请重启软件生效。" if ok else "更新失败")).strip()
        if ok:
            shortcut_note = ""
            if os.name == "nt":
                try:
                    sc_status = get_desktop_shortcuts_status(PROJECT_ROOT, sys.executable)
                    if sc_status.get("needs_repair") or sc_status.get("all_installed"):
                        sc_ok, _sc_msg = install_desktop_shortcuts(PROJECT_ROOT, sys.executable)
                        if sc_ok:
                            shortcut_note = "，已同步更新桌面快捷方式"
                except Exception:
                    pass
            self._upd_status_lbl.setText(f"更新完成：{msg}{shortcut_note}（重启软件即可体验新版本）")
            self._upd_apply_btn.setEnabled(False)
            self._update_banner.setVisible(False)
        else:
            self._upd_status_lbl.setText(f"更新未完成：{msg}")
            if self._latest_update_info and self._latest_update_info.get("has_update"):
                self._upd_apply_btn.setEnabled(True)

    def _on_install_desktop_shortcuts(self) -> None:
        ok, msg = install_desktop_shortcuts(PROJECT_ROOT, sys.executable)
        self._upd_status_lbl.setText(f"桌面快捷方式：{'✅ ' if ok else '⚠️ '}{msg}")

    def _open_release_page(self) -> None:
        url = str((self._latest_update_info or {}).get("release_url") or f"{REPO_WEB_URL}/releases").strip()
        QDesktopServices.openUrl(QUrl(url))

    def set_patrol_busy(self, busy: bool) -> None:
        is_hybrid = self._app_mode == "hybrid"
        is_wecom = self._app_mode == "wecom"
        self._main_patrol_btn.setEnabled(not busy)
        self._side_sync_btn.setEnabled(not busy)
        self._main_rescan_btn.setEnabled(not busy)
        self._ai_run_btn.setEnabled(not busy)
        idle_side = "立即三端同步" if is_hybrid else ("立即同步企微" if is_wecom else "立即同步微信")
        self._side_sync_btn.setText("同步中..." if busy else idle_side)
        self._main_patrol_btn.setText(
            "三端同步中..."
            if (busy and is_hybrid)
            else ("企微同步中..." if (busy and is_wecom) else ("微信同步中..." if busy else idle_side))
        )
        self._ai_run_btn.setText("同步中..." if busy else "立即同步一次")

    def _on_sort_changed(self, idx: int) -> None:
        self._sort_mode = "time" if idx == 0 else "priority"
        self.refresh_view()

    def _set_filter(self, key: str) -> None:
        self._filter = key
        for k, b in self._m_filter_btns.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _set_platform_filter(self, platform: str) -> None:
        key = str(platform or "all").strip().lower()
        if key not in self._m_platform_btns:
            key = "all"
        self._platform_filter = key
        for k, b in self._m_platform_btns.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _add_task(self) -> None:
        title = self._m_title.text().strip()
        if not title:
            return
        prio_map = {"高优": "high", "普通": "normal", "低优": "low"}
        self.store.add_task(
            title=title,
            deadline=self._m_deadline.text().strip(),
            priority=prio_map.get(self._m_prio.currentText(), "normal"),
            source_title="桌面软件添加",
            source_platform="manual",
            deduplicate=False,
        )
        self._m_title.clear()
        self._m_deadline.clear()
        self.data_changed.emit()

    def _on_search_text_changed(self, text: str) -> None:
        if not text.strip():
            self._search_timer.stop()
            self.refresh_view()
        else:
            self._search_timer.start()

    def _set_smart_bucket(self, bucket: str) -> None:
        key = str(bucket or "all").strip().lower()
        if key not in self._m_bucket_btns:
            key = "all"
        self._smart_bucket = key
        for k, b in self._m_bucket_btns.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_view()

    def _push_undo(self, kind: str, payload: Any, message: str) -> None:
        self._undo_stack.append({"kind": kind, "payload": payload, "message": message})
        if len(self._undo_stack) > 30:
            self._undo_stack.pop(0)
        self._undo_banner_lbl.setText(f"↩ {message}")
        self._undo_banner.setVisible(True)

    def undo_last_action(self) -> bool:
        if not self._undo_stack:
            return False
        entry = self._undo_stack.pop()
        kind = entry["kind"]
        payload = entry["payload"]
        if kind == "delete":
            with self.store.batch():
                for item in payload:
                    self.store.restore_task(item)
        elif kind == "bulk_toggle":
            ids, prev_done = payload
            self.store.bulk_toggle_tasks(ids, prev_done)
        if not self._undo_stack:
            self._undo_banner.setVisible(False)
        else:
            self._undo_banner_lbl.setText(f"↩ {self._undo_stack[-1]['message']}")
        self.data_changed.emit()
        return True

    def _batch_complete_visible(self) -> int:
        open_ids = [t.id for t in self._last_visible_tasks if t.status != "done"]
        if not open_ids:
            return 0
        changed = self.store.bulk_toggle_tasks(open_ids, True)
        if changed > 0:
            self._push_undo("bulk_toggle", (open_ids, False), f"已批量完成 {changed} 项待办")
            self.data_changed.emit()
        return changed

    def _clear_done(self) -> None:
        done_items = self.store.clear_completed_tasks_with_snapshot()
        if done_items:
            self._push_undo("delete", [t.to_dict() for t in done_items], f"已清理 {len(done_items)} 项已完成待办")
        self.data_changed.emit()

    def _on_toggle(self, task_id: int, done: bool) -> None:
        self.store.toggle_task(task_id, done)
        self.data_changed.emit()

    def _on_delete(self, task_id: int) -> None:
        existing = self.store.get_task(task_id)
        self.store.delete_task(task_id)
        if existing is not None:
            self._push_undo("delete", [existing.to_dict()], f"已删除「{existing.title[:28]}」")
        self.data_changed.emit()

    def _on_edit(self, task_id: int) -> None:
        task = self.store.get_task(task_id)
        if task is None:
            return
        dlg = TaskEditDialog(task, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.values()
            self.store.update_task(
                task_id,
                title=vals["title"],
                deadline=vals["deadline"],
                priority=vals["priority"],
                source_platform=vals["source_platform"],
                detail=vals["detail"],
            )
            self.data_changed.emit()

    def refresh_view(self, snapshot: dict[str, Any] | None = None) -> None:
        t0 = time.perf_counter()
        snap_rev = snapshot.get("rev") if snapshot is not None else None
        tab_idx = self._stack.currentIndex()
        kw_raw = self._m_search.text().strip().lower()
        fast_key = (
            (snap_rev, self._sort_mode, self._filter, self._platform_filter, self._smart_bucket, kw_raw, self._theme_id, tab_idx)
            if (snap_rev is not None and tab_idx != 1)
            else None
        )
        if fast_key is not None and fast_key == self._last_fast_key:
            return
        self._last_fast_key = fast_key
        if snapshot is not None:
            raw_all = snapshot["raw_all"]
            all_tasks = snapshot["sorted_all"] if self._sort_mode == "time" else raw_all
            lead_map = snapshot["lead_map"]
            sync_logs = snapshot["sync_logs"]
        else:
            raw_all = self.store.list_tasks(include_done=True)
            all_tasks = sort_tasks_with_lead_time(raw_all) if self._sort_mode == "time" else raw_all
            lead_map = {t.id: evaluate_task_lead_time(t) for t in raw_all}
            sync_logs = None

        todo_cnt = sum(1 for t in all_tasks if t.status != "done")
        done_cnt = len(all_tasks) - todo_cnt
        high_cnt = sum(1 for t in all_tasks if t.status != "done" and t.priority == "high")
        total = len(all_tasks)
        pct = (done_cnt / total * 100.0) if total else 0.0

        self._kpi_todo_val.setText(str(todo_cnt))
        self._kpi_high_val.setText(str(high_cnt))
        self._kpi_done_val.setText(str(done_cnt))
        self._main_ring.set_percent(pct)
        self._kpi_ratio_lbl.setText(f"{done_cnt} / {total}")

        if self._filter == "todo":
            status_bucket = [t for t in all_tasks if t.status != "done"]
        elif self._filter == "high":
            status_bucket = [t for t in all_tasks if t.status != "done" and t.priority == "high"]
        elif self._filter == "done":
            status_bucket = [t for t in all_tasks if t.status == "done"]
        else:
            status_bucket = all_tasks

        plat_counts = {"all": len(status_bucket), "wechat": 0, "qq": 0, "wecom": 0, "manual": 0}
        bucket_counts = {"all": len(status_bucket), "today": 0, "advance": 0, "overdue": 0, "undated": 0}
        for t in status_bucket:
            plat = t.source_platform
            if plat in plat_counts:
                plat_counts[plat] += 1
            lt = lead_map.get(t.id) or evaluate_task_lead_time(t)
            if not lt.get("has_deadline"):
                bucket_counts["undated"] += 1
            elif t.status != "done":
                if lt.get("is_expired"):
                    bucket_counts["overdue"] += 1
                else:
                    if lt.get("days_left") == 0:
                        bucket_counts["today"] += 1
                    if lt.get("is_in_advance_window"):
                        bucket_counts["advance"] += 1

        for pkey, plabel in PLATFORM_FILTER_OPTIONS:
            self._m_platform_btns[pkey].setText(f"{plabel} ({plat_counts.get(pkey, 0)})")
        if hasattr(self, "_m_bucket_btns"):
            for bkey, blabel in SMART_BUCKET_OPTIONS:
                cnt = bucket_counts.get(bkey, 0)
                self._m_bucket_btns[bkey].setText(f"{blabel}" if bkey == "all" else f"{blabel} ({cnt})")

        if self._platform_filter != "all":
            visible = [t for t in status_bucket if t.source_platform == self._platform_filter]
        else:
            visible = status_bucket

        if self._smart_bucket != "all":
            visible = [
                t
                for t in visible
                if _task_matches_smart_bucket(t, lead_map.get(t.id) or evaluate_task_lead_time(t), self._smart_bucket)
            ]

        kw_tokens = [tok for tok in self._m_search.text().strip().lower().split() if tok]
        if kw_tokens:
            visible = [
                t
                for t in visible
                if all(tok in f"{t.title} {t.detail} {t.source_title} {t.deadline}".lower() for tok in kw_tokens)
            ]
        self._last_visible_tasks = list(visible)

        quick_sig = (
            tuple(
                _task_card_sig(
                    t,
                    lead_map.get(t.id) or evaluate_task_lead_time(t),
                    compact=False,
                    scale=1.0,
                    theme_id=self._theme_id,
                )
                for t in visible
            ),
            bool(visible),
            "没有匹配的待办事项",
            self._theme_id,
            1.0,
            False,
        )
        if quick_sig != self._last_render_sig:
            self._last_render_sig = _sync_task_card_pool(
                self._m_list_lay,
                self._m_list_host,
                self._card_pool,
                visible,
                lead_map,
                compact=False,
                scale=1.0,
                theme_id=self._theme_id,
                empty_text="没有匹配的待办事项",
                empty_style="font-size: 14px; padding: 48px 0; background: transparent;",
                on_toggle=self._on_toggle,
                on_delete=self._on_delete,
                on_edit=self._on_edit,
            )
            self._m_list_lay.activate()
            self._m_list_host.adjustSize()
            self._m_list_host.updateGeometry()

        # Refresh AI config, QQ hybrid config & logs if on AI tab (index 1)
        if self._stack.currentIndex() == 1:
            cfg = self._load_worker_cfg()
            self._load_hybrid_cfg()
            self._refresh_service_status(cfg)
            logs_list = sync_logs if sync_logs is not None else self.store.list_sync_logs(limit=15)
            logs_sig = tuple((lg.id, lg.synced_at, lg.summary) for lg in logs_list)
            if logs_sig != self._last_logs_sig:
                self._last_logs_sig = logs_sig
                while self._logs_lay.count() > 1:
                    item = self._logs_lay.takeAt(0)
                    w = item.widget()
                    if w is not None:
                        w.hide()
                        w.setParent(None)
                        w.deleteLater()
                for idx, log in enumerate(logs_list):
                    row = QFrame()
                    row.setObjectName("PanelCard")
                    rl = QVBoxLayout(row)
                    rl.setContentsMargins(12, 9, 12, 9)
                    rl.setSpacing(3)
                    top_l = QLabel(f"{log.synced_at} · {log.agent_name} · 新增 {log.new_tasks_count} 项")
                    top_l.setObjectName("LogMeta")
                    top_l.setStyleSheet("font-size: 11.5px; font-weight: 700;")
                    sum_l = QLabel(log.summary)
                    sum_l.setWordWrap(True)
                    sum_l.setObjectName("LogBody")
                    sum_l.setStyleSheet("font-size: 12.5px;")
                    rl.addWidget(top_l)
                    rl.addWidget(sum_l)
                    self._logs_lay.insertWidget(idx, row)

        if hasattr(self, "_perf_telemetry_lbl"):
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self._perf_telemetry_lbl.setText(
                f"显示 {len(visible)}/{total} 项 · 刷新 {dt_ms:.1f}ms · Ctrl+K 命令 · Ctrl+Z 撤销"
            )


class DesktopTodoController:
    """Coordinates DesktopMainWindow, FloatingMiniWidget, FloatingPillWidget, tray & live DB watch."""

    def __init__(
        self,
        store: InboxStore | None = None,
        *,
        app_mode: str = "hybrid",
        worker_config_path: Path | None = None,
        hybrid_config_path: Path | None = None,
    ):
        ensure_data_dirs()
        self.app_mode = _normalize_app_mode(app_mode)
        self.store = store or InboxStore()
        self.main_window = DesktopMainWindow(
            self.store,
            worker_config_path=worker_config_path,
            hybrid_config_path=hybrid_config_path,
            app_mode=self.app_mode,
            defer_refresh=True,
        )
        self.floating_widget = FloatingMiniWidget(self.store, app_mode=self.app_mode, defer_refresh=True)
        self.pill_widget = FloatingPillWidget(app_mode=self.app_mode)
        self._patrol_thread: PatrolWorkerThread | None = None
        self._last_db_sig: str = ""
        self._snapshot_cache_key: tuple[str, int] | None = None
        self._snapshot_cache: dict[str, Any] | None = None

        # Wire mode switches
        self.floating_widget.switch_to_main.connect(self.show_main)
        self.floating_widget.collapse_to_pill.connect(self.show_pill)
        self.main_window.switch_to_floating.connect(self.show_floating)
        self.main_window.switch_to_pill.connect(self.show_pill)
        self.pill_widget.clicked_expand.connect(self.show_floating)

        # Wire shared mutations & AI patrol
        self.floating_widget.data_changed.connect(self.refresh_all)
        self.main_window.data_changed.connect(self.refresh_all)
        self.floating_widget.request_patrol.connect(lambda: self.trigger_patrol(force_refresh=True))
        self.floating_widget.request_rescan.connect(lambda: self.trigger_patrol(force_refresh=True, lookback_hours=3))
        self.main_window.request_patrol.connect(lambda: self.trigger_patrol(force_refresh=True))
        self.main_window.request_rescan.connect(lambda: self.trigger_patrol(force_refresh=True, lookback_hours=3))
        self.main_window.worker_config_changed.connect(self._sync_patrol_timer_interval)
        self.main_window.theme_changed.connect(self._apply_theme)

        # Restore saved floating widget position or place comfortably away from corners/taskbar
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            if self.floating_widget.has_saved_position():
                self.floating_widget.restore_saved_position(geo)
            else:
                self.floating_widget.move(
                    max(geo.left() + 48, geo.right() - self.floating_widget.width() - 72),
                    max(geo.top() + 48, geo.top() + (geo.height() - self.floating_widget.height()) // 2),
                )
                self.floating_widget.ensure_inside_screen(geo, margin=36)
            self.pill_widget.move(
                max(geo.left() + 48, geo.right() - self.pill_widget.width() - 64),
                max(geo.top() + 96, geo.top() + int(geo.height() * 0.22)),
            )

        self._setup_tray()
        self._apply_theme(self.main_window.current_theme(), refresh=False)
        self.refresh_all()

        # Live DB watch every 2.5 seconds
        self._watch_timer = QTimer()
        self._watch_timer.setInterval(2500)
        self._watch_timer.timeout.connect(self._poll_db_changes)
        self._watch_timer.start()

        # Built-in background AI patrol timer (respects auto_worker.json interval_minutes)
        self._auto_patrol_timer = QTimer()
        self._auto_patrol_timer.timeout.connect(self.trigger_patrol)
        self._sync_patrol_timer_interval()

    def _apply_theme(self, theme_id: str, *, refresh: bool = True) -> None:
        self.floating_widget.set_theme(theme_id, refresh=refresh)
        self.pill_widget.set_theme(theme_id)

    def _sync_patrol_timer_interval(self) -> None:
        cfg = load_or_create_worker_config()
        if is_local_patrol_disabled(cfg):
            if self._auto_patrol_timer.isActive():
                self._auto_patrol_timer.stop()
            return
        mins = max(5, int(cfg.get("interval_minutes") or 60))
        self._auto_patrol_timer.setInterval(mins * 60 * 1000)
        if not self._auto_patrol_timer.isActive():
            self._auto_patrol_timer.start()

    def _setup_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(make_app_icon())
        is_hybrid = self.app_mode == "hybrid"
        is_wecom = self.app_mode == "wecom"
        tray.setToolTip(
            "微信 + QQ + 企微 待办工作台 · 桌面软件与浮窗"
            if is_hybrid
            else ("企业微信实时待办 · 桌面软件与浮窗" if is_wecom else "微信实时待办 · 桌面软件与浮窗")
        )
        menu = QMenu()
        a_both = QAction("同时显示软件与小浮窗", menu)
        a_both.triggered.connect(self.show_both)
        a_float = QAction("显示置顶小浮窗", menu)
        a_float.triggered.connect(self.show_floating)
        a_main = QAction("打开完整桌面软件", menu)
        a_main.triggered.connect(self.show_main)
        a_pill = QAction("缩为边缘悬浮球", menu)
        a_pill.triggered.connect(self.show_pill)
        a_recenter = QAction("居中找回软件与浮窗", menu)
        a_recenter.triggered.connect(self.recenter_windows)
        a_patrol = QAction(
            "立即同步微信+QQ+企微待办"
            if is_hybrid
            else ("立即同步企业微信待办" if is_wecom else "立即同步微信待办"),
            menu,
        )
        a_patrol.triggered.connect(self.trigger_patrol)
        a_quit = QAction("退出", menu)
        a_quit.triggered.connect(QApplication.quit)

        for act in (a_both, a_float, a_main, a_pill, a_recenter):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(a_patrol)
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

    def _db_signature(self) -> str:
        return self.store.revision

    def _poll_db_changes(self) -> None:
        sig = f"{self._db_signature()}:{int(time.time() // 60)}"
        if sig != self._last_db_sig:
            self._last_db_sig = sig
            self.refresh_all()

    def refresh_all(self) -> None:
        db_sig = self._db_signature()
        minute_bucket = int(time.time() // 60)
        self._last_db_sig = f"{db_sig}:{minute_bucket}"
        cache_key = (db_sig, minute_bucket)
        if self._snapshot_cache is not None and self._snapshot_cache_key == cache_key:
            snapshot = self._snapshot_cache
        else:
            raw_all = self.store.list_tasks(include_done=True)
            sorted_all = sort_tasks_with_lead_time(raw_all)
            lead_map = {t.id: evaluate_task_lead_time(t) for t in raw_all}
            sync_logs = self.store.list_sync_logs(limit=15)
            snapshot = {
                "rev": f"{db_sig}:{minute_bucket}",
                "raw_all": raw_all,
                "sorted_all": sorted_all,
                "lead_map": lead_map,
                "sync_logs": sync_logs,
                "todo_cnt": sum(1 for t in raw_all if t.status != "done"),
            }
            self._snapshot_cache_key = cache_key
            self._snapshot_cache = snapshot
        self.pill_widget.set_todo_count(snapshot["todo_cnt"])
        self.floating_widget.refresh_view(snapshot=snapshot)
        self.main_window.refresh_view(snapshot=snapshot)

    def recenter_windows(self) -> None:
        """Bring main window, floating widget, and pill back to comfortable, easy-to-click positions."""
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            fw = min(self.floating_widget.width(), max(self.floating_widget.MIN_SIZE[0], geo.width() - 96))
            fh = min(self.floating_widget.height(), max(self.floating_widget.MIN_SIZE[1], geo.height() - 96))
            self.floating_widget.resize(fw, fh)
            self.floating_widget.move(
                geo.left() + max(48, (geo.width() - fw) // 2),
                geo.top() + max(48, (geo.height() - fh) // 2),
            )
            self.floating_widget._save_ui_state()
            self.pill_widget.move(
                max(geo.left() + 48, geo.right() - self.pill_widget.width() - 64),
                max(geo.top() + 96, geo.top() + int(geo.height() * 0.22)),
            )
            mw, mh = self.main_window.width(), self.main_window.height()
            self.main_window.move(
                geo.left() + max(32, (geo.width() - mw) // 2),
                geo.top() + max(32, (geo.height() - mh) // 2),
            )
        self.show_both()

    def show_floating(self) -> None:
        self.pill_widget.hide()
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.floating_widget.ensure_inside_screen(screen.availableGeometry(), margin=36)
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

    def trigger_patrol(self, force_refresh: bool = False, lookback_hours: int = 0) -> None:
        if self._patrol_thread is not None and self._patrol_thread.isRunning():
            return
        self.floating_widget.set_patrol_busy(True)
        self.main_window.set_patrol_busy(True)
        t = PatrolWorkerThread(
            force_refresh=force_refresh,
            lookback_hours=lookback_hours,
            app_mode=self.app_mode,
            store=self.store,
            worker_config_path=self.main_window._get_worker_config_path(),
            hybrid_config_path=self.main_window._get_hybrid_config_path(),
        )
        t.finished_result.connect(self._on_patrol_done)
        self._patrol_thread = t
        t.start()

    def _on_patrol_done(self, res: dict[str, Any]) -> None:
        self.floating_widget.set_patrol_busy(False)
        self.main_window.set_patrol_busy(False)
        self.refresh_all()
        if self.tray is not None:
            is_hybrid = self.app_mode == "hybrid"
            is_wecom = self.app_mode == "wecom"
            title = (
                "微信 + QQ + 企微 三端同步"
                if is_hybrid
                else ("企业微信待办同步" if is_wecom else "微信待办同步")
            )
            if res.get("ok"):
                if res.get("summary"):
                    msg = str(res["summary"])
                elif res.get("skipped"):
                    msg = str(res.get("reason") or "自动同步已关闭。")
                else:
                    added = int(res.get("added_count") or 0)
                    completed = int(res.get("completed_count") or 0)
                    parts = []
                    if added:
                        parts.append(f"新增 {added} 条待办")
                    if completed:
                        parts.append(f"自动画勾 {completed} 条已完成")
                    msg = "、".join(parts) + "！" if parts else "本轮同步完成，暂无新增或自动画勾待办。"
                self.tray.showMessage(title, msg, make_app_icon(), 3500)
            else:
                self.tray.showMessage(title, str(res.get("error") or "同步失败"), make_app_icon(), 4000)


# Backwards-compatible controller alias
DesktopAppController = DesktopTodoController


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="desktop-todo-app")
    parser.add_argument(
        "--app",
        choices=["hybrid", "wechat", "wecom"],
        default=_normalize_app_mode(),
        help="应用形态: hybrid(微信+QQ+企微三端混合待办，默认) / wechat(经典纯微信待办) / wecom(企业微信待办)",
    )
    parser.add_argument(
        "--mode",
        choices=["both", "widget", "window", "desktop", "pill"],
        default="both",
        help="启动形态: both(同时打开桌面软件+小浮窗) / widget(仅置顶小浮窗) / desktop|window(仅完整桌面软件) / pill(边缘悬浮球)",
    )
    parser.add_argument("--no-autostart-backend", action="store_true")
    args = parser.parse_args(argv)

    if not args.no_autostart_backend and args.app != "wecom":
        ensure_background_wechat_service()

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(
        "微信 + QQ + 企微 待办工作台"
        if args.app == "hybrid"
        else ("企业微信实时待办助手" if args.app == "wecom" else "微信实时待办助手")
    )
    app.setQuitOnLastWindowClosed(False)
    saved_theme = _normalize_theme_id(
        load_widget_ui_state().get("theme"),
        default=_default_theme_for_app_mode(args.app),
    )
    app.setStyleSheet(build_theme_qss(saved_theme))

    controller = DesktopTodoController(app_mode=args.app)
    if args.mode == "widget":
        controller.show_floating()
    elif args.mode in ("window", "desktop"):
        controller.show_main()
    elif args.mode == "pill":
        controller.show_pill()
    else:
        controller.show_both()

    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
