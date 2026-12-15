"""Unified WeChat + QQ + WeCom (企业微信) 3-Way Hybrid Sync Engine.

Orchestrates WeChat (`bridge.auto_todo_worker.run_single_cycle`), QQ
(`qq_todo.qq_source.QQSourceManager`), and WeCom (`wecom_todo.wecom_source.WeComMessageSource`)
into the single shared `~/.wechat-agent-bridge/inbox.db` (`InboxStore`), with
independent watermarks (`qq_hybrid_watermarks.json`, `wecom_hybrid_watermarks.json`)
and full partial-failure isolation so any offline source never blocks the others.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import auto_todo_worker, llm_client
from .config import DATA_DIR, ensure_data_dirs
from .storage import InboxStore

HYBRID_CONFIG_PATH = DATA_DIR / "hybrid_sources.json"
QQ_HYBRID_WATERMARKS_PATH = DATA_DIR / "qq_hybrid_watermarks.json"
WECOM_HYBRID_WATERMARKS_PATH = DATA_DIR / "wecom_hybrid_watermarks.json"

DEFAULT_HYBRID_CONFIG: dict[str, Any] = {
    "wechat_enabled": True,
    "qq_enabled": True,
    "wecom_enabled": True,
    "qq_source_mode": "auto",  # "auto" | "local_db" | "onebot"
    "qq_db_path": "",
    "qq_db_key": "",
    "qq_onebot_url": "http://127.0.0.1:3000",
    "qq_onebot_token": "",
    "qq_watch_groups": [],
    "qq_max_groups": 8,
    "qq_lookback_hours": 24,
    "wecom_source_mode": "auto",  # "auto" | "callback" | "local_db" | "uia" | "drop"
    "wecom_callback_host": "127.0.0.1",
    "wecom_callback_port": 18796,
    "wecom_data_dir": "",
    "wecom_db_key": "",
    "wecom_drop_dir": "",
    "wecom_inbox_db_path": "",
    "wecom_watch_groups": [],
    "wecom_max_groups": 8,
    "wecom_lookback_hours": 24,
    "wecom_uia_enabled": False,
    "wecom_clipboard_watch": False,
    "auto_check_updates": True,
}

WECOM_STRONG_SIGNAL_RE = re.compile(
    r"(@所有人|@全体成员|全体成员|通知|公告|截止|DDL|ddl|提交|汇报|周报|日报|月报|"
    r"评审|开会|例会|会议|对齐|上线|发布|审批|打卡|签字|报销|表格|问卷|填报|"
    r"文档|接口|排期|联调|验收|复盘|提醒|务必|之前|前完成|今天|明天|本周|下周|月底|\d{1,2}月\d{1,2}[日号]|\d{1,2}:\d{2})",
    re.IGNORECASE,
)

WECOM_NOISE_EXACT = frozenset(
    {
        "收到",
        "好的",
        "好",
        "ok",
        "OK",
        "1",
        "+1",
        "辛苦了",
        "谢谢",
        "感谢",
        "哈哈",
        "哈哈哈",
        "已阅",
        "了解",
        "明白",
        "👍",
        "👌",
        "[图片]",
        "[表情]",
        "[动画表情]",
        "[语音]",
    }
)

WECOM_EXTRACT_SYSTEM_PROMPT = """你是专业的企业微信（WeCom）职场待办提炼助手。
请从企业微信群聊或私聊消息中提取**真正需要用户本人行动或跟进的待办事项**，严格过滤寒暄、表情、纯“收到/+1”接龙和无关闲聊。
要求：
1. 标题简洁清晰（8-40字），包含具体动作与对象（如“周五前提交支付接口文档”）。
2. 如果消息包含明确时间节点（今天/明天/本周五/18:00/某月某日），务必准确填入 due_text。
3. 优先级仅使用 high / medium / low：临近截止、紧急故障、评审/汇报/领导指派为 high；普通工作协作项为 medium；可选活动/了解类通知为 low（标题前可加“[活动通知/可选] ”）。
4. 已有未完成待办或已完成待办严禁重复输出或重开。
5. 若没有需要执行的待办，返回 {"tasks": []}。
必须仅输出严格合法的 JSON 对象。"""

WECOM_TODO_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "due_text": {"type": "string"},
                    "priority": {"type": "string"},
                    "category": {"type": "string"},
                },
                "required": ["title"],
            },
        }
    },
    "required": ["tasks"],
}


def default_hybrid_config() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_HYBRID_CONFIG)


def _normalize_hybrid_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    data = default_hybrid_config()
    if isinstance(raw, dict):
        for key in DEFAULT_HYBRID_CONFIG:
            if key in raw and raw[key] is not None:
                data[key] = copy.deepcopy(raw[key])

    mode = str(data.get("qq_source_mode") or "auto").strip().lower()
    data["qq_source_mode"] = mode if mode in ("auto", "local_db", "onebot") else "auto"
    data["wechat_enabled"] = bool(data.get("wechat_enabled", True))
    data["qq_enabled"] = bool(data.get("qq_enabled", True))
    data["wecom_enabled"] = bool(data.get("wecom_enabled", True))
    data["auto_check_updates"] = bool(data.get("auto_check_updates", True))
    data["qq_db_path"] = str(data.get("qq_db_path") or "").strip()
    data["qq_db_key"] = str(data.get("qq_db_key") or "").strip()
    data["qq_onebot_url"] = str(data.get("qq_onebot_url") or "http://127.0.0.1:3000").strip()
    data["qq_onebot_token"] = str(data.get("qq_onebot_token") or "").strip()

    watch = data.get("qq_watch_groups")
    if isinstance(watch, str):
        data["qq_watch_groups"] = [x.strip() for x in watch.replace("，", ",").split(",") if x.strip()]
    elif isinstance(watch, list):
        data["qq_watch_groups"] = [str(x).strip() for x in watch if str(x).strip()]
    else:
        data["qq_watch_groups"] = []

    try:
        data["qq_max_groups"] = max(1, min(100, int(data.get("qq_max_groups") or 8)))
    except (TypeError, ValueError):
        data["qq_max_groups"] = 8

    try:
        data["qq_lookback_hours"] = max(1, min(720, int(data.get("qq_lookback_hours") or 24)))
    except (TypeError, ValueError):
        data["qq_lookback_hours"] = 24

    wecom_mode = str(data.get("wecom_source_mode") or "auto").strip().lower()
    data["wecom_source_mode"] = (
        wecom_mode if wecom_mode in ("auto", "callback", "local_db", "uia", "drop") else "auto"
    )
    data["wecom_callback_host"] = str(data.get("wecom_callback_host") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        data["wecom_callback_port"] = max(1, min(65535, int(data.get("wecom_callback_port") or 18796)))
    except (TypeError, ValueError):
        data["wecom_callback_port"] = 18796
    data["wecom_data_dir"] = str(data.get("wecom_data_dir") or "").strip()
    data["wecom_db_key"] = str(data.get("wecom_db_key") or "").strip()
    data["wecom_drop_dir"] = str(data.get("wecom_drop_dir") or "").strip()
    data["wecom_inbox_db_path"] = str(data.get("wecom_inbox_db_path") or "").strip()
    data["wecom_uia_enabled"] = bool(data.get("wecom_uia_enabled", False))
    data["wecom_clipboard_watch"] = bool(data.get("wecom_clipboard_watch", False))

    w_watch = data.get("wecom_watch_groups")
    if isinstance(w_watch, str):
        data["wecom_watch_groups"] = [x.strip() for x in w_watch.replace("，", ",").split(",") if x.strip()]
    elif isinstance(w_watch, list):
        data["wecom_watch_groups"] = [str(x).strip() for x in w_watch if str(x).strip()]
    else:
        data["wecom_watch_groups"] = []

    try:
        data["wecom_max_groups"] = max(1, min(100, int(data.get("wecom_max_groups") or 8)))
    except (TypeError, ValueError):
        data["wecom_max_groups"] = 8

    try:
        data["wecom_lookback_hours"] = max(1, min(720, int(data.get("wecom_lookback_hours") or 24)))
    except (TypeError, ValueError):
        data["wecom_lookback_hours"] = 24

    return data


def save_hybrid_config(
    cfg: dict[str, Any],
    config_path: Path | None = None,
) -> Path:
    """Atomically persist hybrid WeChat+QQ source settings to `hybrid_sources.json`."""
    ensure_data_dirs()
    path = Path(config_path) if config_path is not None else HYBRID_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = _normalize_hybrid_config(cfg)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)
    return path


def load_or_create_hybrid_config(
    config_path: Path | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load `hybrid_sources.json` (creating it with defaults if missing)."""
    ensure_data_dirs()
    path = Path(config_path) if config_path is not None else HYBRID_CONFIG_PATH
    loaded: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                loaded = raw
        except Exception:
            loaded = {}
    merged = _normalize_hybrid_config(loaded)
    if overrides:
        for k, v in overrides.items():
            if v is not None and k in DEFAULT_HYBRID_CONFIG:
                merged[k] = v
        merged = _normalize_hybrid_config(merged)
    if not path.is_file() or overrides:
        save_hybrid_config(merged, config_path=path)
    return merged


def build_qq_source_config(hybrid_cfg: dict[str, Any]) -> dict[str, Any]:
    """Convert flat `hybrid_sources.json` fields into `QQSourceManager`'s config structure."""
    cfg = _normalize_hybrid_config(hybrid_cfg)
    db_path = cfg["qq_db_path"]
    if not db_path:
        try:
            from qq_todo.config import detect_qq_nt_dbs

            detected = detect_qq_nt_dbs()
            if detected:
                db_path = str(detected[0].get("path") or "")
        except Exception:
            db_path = ""

    return {
        "qq_source_mode": cfg["qq_source_mode"],
        "local_db": {
            "db_path": db_path,
            "db_key": cfg["qq_db_key"],
            "header_skip_bytes": 1024,
            "page_size": 4096,
            "kdf_iter": 4000,
            "hmac_alg": "HMAC_SHA1",
            "kdf_alg": "PBKDF2_HMAC_SHA512",
            "include_private_chats": False,
        },
        "onebot": {
            "base_url": cfg["qq_onebot_url"],
            "access_token": cfg["qq_onebot_token"],
            "timeout_sec": 12,
            "max_groups": max(cfg["qq_max_groups"], 20),
            "messages_per_group": 40,
            "include_private_chats": False,
        },
        "sync": {
            "enabled": cfg["qq_enabled"],
            "lookback_hours": cfg["qq_lookback_hours"],
            "group_whitelist": list(cfg["qq_watch_groups"]),
            "group_blacklist": [],
        },
    }


def test_qq_source(
    hybrid_cfg: dict[str, Any] | None = None,
    *,
    qq_manager: Any | None = None,
) -> dict[str, Any]:
    """Probe the configured QQ source (`auto` / `local_db` / `onebot`) cleanly."""
    from qq_todo.qq_source import QQSourceManager

    mgr = qq_manager
    if mgr is None:
        cfg = hybrid_cfg if isinstance(hybrid_cfg, dict) else load_or_create_hybrid_config()
        mgr = QQSourceManager(build_qq_source_config(cfg))
    try:
        return mgr.test_source()
    except Exception as exc:
        return {"ok": False, "source_mode": getattr(mgr, "mode", "auto"), "message": str(exc)}


def build_wecom_source_config(hybrid_cfg: dict[str, Any] | None = None) -> Any:
    """Build a `WeComConfig` (or plain dict fallback) combining persisted WeCom settings and hybrid overrides.

    Preserves user-customized values from `wecom_config.json` and `WECOM_*` environment
    variables whenever `hybrid_sources.json` still carries untouched default placeholders.
    """
    raw_hybrid = hybrid_cfg if isinstance(hybrid_cfg, dict) else load_or_create_hybrid_config()
    hcfg = _normalize_hybrid_config(raw_hybrid)
    try:
        from wecom_todo.config import WeComConfig, load_wecom_config

        base_cfg = load_wecom_config()
        if isinstance(base_cfg, WeComConfig):
            if (
                not os.environ.get("WECOM_SOURCE_MODE")
                and hcfg.get("wecom_source_mode")
                and hcfg["wecom_source_mode"] != DEFAULT_HYBRID_CONFIG["wecom_source_mode"]
            ):
                base_cfg.source_mode = hcfg["wecom_source_mode"]
            if (
                not os.environ.get("WECOM_CALLBACK_HOST")
                and hcfg.get("wecom_callback_host")
                and hcfg["wecom_callback_host"] != DEFAULT_HYBRID_CONFIG["wecom_callback_host"]
            ):
                base_cfg.callback_host = hcfg["wecom_callback_host"]
            if (
                not os.environ.get("WECOM_CALLBACK_PORT")
                and hcfg.get("wecom_callback_port")
                and int(hcfg["wecom_callback_port"]) != int(DEFAULT_HYBRID_CONFIG["wecom_callback_port"])
            ):
                base_cfg.callback_port = int(hcfg["wecom_callback_port"])
            if hcfg.get("wecom_data_dir"):
                base_cfg.wxwork_data_dir = hcfg["wecom_data_dir"]
            if hcfg.get("wecom_db_key"):
                base_cfg.db_key = hcfg["wecom_db_key"]
            if hcfg.get("wecom_drop_dir"):
                base_cfg.drop_dir = hcfg["wecom_drop_dir"]
            if hcfg.get("wecom_inbox_db_path"):
                base_cfg.inbox_db_path = hcfg["wecom_inbox_db_path"]
            if not os.environ.get("WECOM_UIA_ENABLED") and hcfg.get("wecom_uia_enabled"):
                base_cfg.uia_enabled = True
            if not os.environ.get("WECOM_CLIPBOARD_WATCH") and hcfg.get("wecom_clipboard_watch"):
                base_cfg.clipboard_watch = True
            return base_cfg
    except Exception:
        pass

    return {
        "source_mode": hcfg["wecom_source_mode"],
        "callback_host": hcfg["wecom_callback_host"],
        "callback_port": hcfg["wecom_callback_port"],
        "wxwork_data_dir": hcfg["wecom_data_dir"],
        "db_key": hcfg["wecom_db_key"],
        "drop_dir": hcfg["wecom_drop_dir"],
        "inbox_db_path": hcfg["wecom_inbox_db_path"],
        "uia_enabled": hcfg["wecom_uia_enabled"],
        "clipboard_watch": hcfg["wecom_clipboard_watch"],
    }


def _create_wecom_source(hybrid_cfg: dict[str, Any] | None = None) -> Any:
    from wecom_todo.wecom_source import WeComMessageSource

    wcfg = build_wecom_source_config(hybrid_cfg)
    try:
        return WeComMessageSource(wcfg)
    except TypeError:
        return WeComMessageSource(config=wcfg)


def test_wecom_source(
    hybrid_cfg: dict[str, Any] | None = None,
    *,
    wecom_source: Any | None = None,
) -> dict[str, Any]:
    """Probe the configured WeCom (企业微信) read-only message source cleanly."""
    hcfg = _normalize_hybrid_config(hybrid_cfg if isinstance(hybrid_cfg, dict) else load_or_create_hybrid_config())
    try:
        src = wecom_source if wecom_source is not None else _create_wecom_source(hcfg)
    except Exception as exc:
        return {
            "ok": False,
            "source_mode": hcfg["wecom_source_mode"],
            "message": f"企微模块初始化失败：{exc}",
        }

    try:
        if hasattr(src, "test_source") and callable(src.test_source):
            res = src.test_source()
            if isinstance(res, dict):
                res.setdefault("source_mode", getattr(src, "mode", hcfg["wecom_source_mode"]))
                return res
        avail = bool(src.is_available()) if hasattr(src, "is_available") else True
        desc = src.describe() if hasattr(src, "describe") else {}
        if isinstance(desc, dict):
            msg = str(desc.get("summary") or desc.get("message") or desc.get("mode") or "")
            return {
                "ok": avail,
                "source_mode": str(desc.get("source_mode") or desc.get("mode") or hcfg["wecom_source_mode"]),
                "message": msg or ("企微只读源已就绪" if avail else "暂未检测到可用企微数据源（支持回调/导出目录/粘贴提纯）"),
                "details": desc,
            }
        return {
            "ok": avail,
            "source_mode": hcfg["wecom_source_mode"],
            "message": str(desc or ("企微只读源已就绪" if avail else "企微数据源未就绪")),
        }
    except Exception as exc:
        return {
            "ok": False,
            "source_mode": hcfg["wecom_source_mode"],
            "message": str(exc),
        }


def _load_watermarks(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_watermarks(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def _normalize_inbox_priority(raw: str, title: str = "") -> str:
    if title.startswith("[活动通知/可选]"):
        return "low"
    val = str(raw or "normal").strip().lower()
    if val in ("high", "urgent", "p0", "p1"):
        return "high"
    if val in ("low", "p3"):
        return "low"
    return "normal"


def _run_qq_hybrid_source(
    store: InboxStore,
    *,
    worker_cfg: dict[str, Any],
    hybrid_cfg: dict[str, Any],
    qq_manager: Any | None = None,
    watermarks_path: Path = QQ_HYBRID_WATERMARKS_PATH,
    lookback_hours: int = 0,
    llm_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pull incremental QQ messages, filter noise, extract via shared LLM, and save to InboxStore."""
    from qq_todo.auto_todo_worker import (
        EXTRACT_SYSTEM_PROMPT,
        STRONG_SIGNAL_RE,
        TODO_JSON_SCHEMA,
        _format_msg_line,
        is_noise_message,
    )
    from qq_todo.qq_source import QQSourceManager

    t0 = time.perf_counter()
    hcfg = _normalize_hybrid_config(hybrid_cfg)
    mgr = qq_manager or QQSourceManager(build_qq_source_config(hcfg))

    watermarks = _load_watermarks(watermarks_path)
    group_wms = watermarks.get("groups") if isinstance(watermarks.get("groups"), dict) else {}
    now_ts = int(time.time())
    eff_hours = int(lookback_hours) if lookback_hours > 0 else int(hcfg["qq_lookback_hours"])
    fallback_since = max(0, now_ts - eff_hours * 3600)

    if lookback_hours > 0:
        since_ts = fallback_since
    else:
        try:
            global_last_ts = int(watermarks.get("last_message_ts") or 0)
        except (TypeError, ValueError):
            global_last_ts = 0
        since_ts = max(fallback_since, global_last_ts - 60) if global_last_ts > 0 else fallback_since

    try:
        messages, source_meta = mgr.fetch_recent_messages(since_ts=since_ts, limit=600)
    except Exception as exc:
        err_msg = f"QQ 数据源读取失败：{exc}"
        store.record_sync_log(
            trigger_type="hybrid_qq",
            agent_name="QQ 混合同步",
            bundles_scanned=0,
            new_tasks_count=0,
            summary=err_msg,
            status="error",
        )
        return {
            "ok": False,
            "source_mode": getattr(mgr, "mode", hcfg["qq_source_mode"]),
            "fetched_count": 0,
            "filtered_noise_count": 0,
            "groups_evaluated": 0,
            "added_count": 0,
            "completed_count": 0,
            "added_tasks": [],
            "error": err_msg,
        }

    source_mode = str(source_meta.get("source_mode") or getattr(mgr, "mode", "qq"))
    filtered_noise_count = 0
    grouped: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
    candidate_group_wms: dict[str, int] = {}
    prev_global_ts = int(watermarks.get("last_message_ts") or 0)
    max_msg_ts = prev_global_ts

    for msg in messages:
        m_ts = int(getattr(msg, "timestamp", 0) or 0)
        if m_ts > max_msg_ts:
            max_msg_ts = m_ts
        chat_id = str(getattr(msg, "group_id", "") or getattr(msg, "sender_id", "") or "unknown").strip()
        chat_name = str(getattr(msg, "group_name", "") or chat_id or "QQ群").strip()
        chat_type = str(getattr(msg, "chat_type", "group") or "group").strip()

        prev_group_ts = int(group_wms.get(chat_id) or 0)
        if lookback_hours <= 0 and prev_group_ts > 0 and m_ts > 0 and m_ts <= prev_group_ts:
            continue

        if m_ts > int(candidate_group_wms.get(chat_id) or 0):
            candidate_group_wms[chat_id] = m_ts

        if is_noise_message(getattr(msg, "text", "")):
            filtered_noise_count += 1
            continue
        grouped[(chat_type, chat_id, chat_name)].append(msg)

    # Prioritize most recently active chats up to `qq_max_groups`; keep truncated chats out of committed watermarks
    max_groups = int(hcfg["qq_max_groups"])
    ranked_groups = sorted(
        grouped.items(),
        key=lambda item: max((int(getattr(m, "timestamp", 0) or 0) for m in item[1]), default=0),
        reverse=True,
    )
    sorted_groups = ranked_groups[:max_groups]
    truncated_chat_ids = {cid for (_, cid, _), _ in ranked_groups[max_groups:]}

    existing_all = store.list_tasks(include_done=True)
    open_titles = [t.title for t in existing_all if t.status != "done"]
    done_titles = [t.title for t in existing_all if t.status == "done"]
    seen_titles = list(open_titles) + list(done_titles)

    llm_settings = llm_client.resolve_llm_settings(worker_cfg)
    backend = llm_settings["backend"]

    groups_evaluated = 0
    added_tasks: list[dict[str, Any]] = []
    llm_errors: list[str] = []
    failed_chat_ids: set[str] = {str(x).strip() for x in (source_meta.get("failed_groups") or []) if str(x).strip()}
    partial_chat_wms: dict[str, int] = {}
    has_partial_batch = False
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Auto-launch local Ollama if needed and no custom llm_fn injected
    candidate_groups: list[tuple[str, str, str, list[Any]]] = []
    for (chat_type, chat_id, chat_name), chat_msgs in sorted_groups:
        has_signal = any(STRONG_SIGNAL_RE.search(getattr(m, "text", "")) for m in chat_msgs)
        if not has_signal and chat_type == "private":
            has_signal = any(
                (not getattr(m, "is_self", False))
                and any(tok in getattr(m, "text", "") for tok in ("?", "？", "帮", "请", "求"))
                for m in chat_msgs
            )
        if not has_signal:
            filtered_noise_count += len(chat_msgs)
            continue
        candidate_groups.append((chat_type, chat_id, chat_name, chat_msgs))

    if candidate_groups and llm_fn is None and backend == "ollama":
        auto_todo_worker.ensure_ollama_running(
            str(worker_cfg.get("ollama_url") or auto_todo_worker.DEFAULT_OLLAMA_URL),
            ollama_models_dir=str(worker_cfg.get("ollama_models_dir") or ""),
            runtime_dir=str(worker_cfg.get("runtime_dir") or ""),
        )

    existing_block = (
        "\n".join(f"- {t}" for t in open_titles[:30])
        if open_titles
        else "（当前无未完成待办）"
    )
    done_block = (
        "\n".join(f"- {t}" for t in done_titles[:30])
        if done_titles
        else "（无）"
    )

    def _extract_one_qq(entry: tuple[str, str, str, list[Any]]) -> tuple[str, str, dict[str, Any] | None, str, int, bool]:
        chat_type, chat_id, chat_name, chat_msgs = entry
        ordered_msgs = sorted(chat_msgs, key=lambda m: int(getattr(m, "timestamp", 0) or 0))
        delivered_lines: list[str] = []
        delivered_ts = 0
        total_chars = 0
        delivered_count = 0
        for m in ordered_msgs[:28]:
            line = _format_msg_line(m)
            add_len = len(line) + (1 if delivered_lines else 0)
            if delivered_lines and total_chars + add_len > 3600:
                break
            delivered_lines.append(line[:3600] if not delivered_lines else line)
            total_chars += add_len
            delivered_count += 1
            mts = int(getattr(m, "timestamp", 0) or 0)
            if mts > delivered_ts:
                delivered_ts = mts
        was_truncated = delivered_count < len(ordered_msgs)
        digest_body = "\n".join(delivered_lines)
        chat_kind = "群聊" if chat_type == "group" else "私聊"
        user_prompt = (
            f"当前时间：{now_str}\n"
            f"已有未完成待办（请勿重复输出）：\n{existing_block}\n\n"
            f"已完成待办（用户已打勾，严禁重开）：\n{done_block}\n\n"
            f"会话名称：{chat_name}（{chat_kind}）\n"
            f"过滤水群后的最新消息：\n{digest_body}\n\n"
            '请输出严格 JSON：{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}。'
        )
        try:
            if llm_fn is not None:
                parsed = llm_fn(
                    llm_settings,
                    EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=TODO_JSON_SCHEMA,
                )
            else:
                parsed = llm_client.chat_json_completion(
                    llm_settings,
                    EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=TODO_JSON_SCHEMA,
                )
            return chat_id, chat_name, parsed, "", delivered_ts, was_truncated
        except Exception as exc:
            return chat_id, chat_name, None, f"{chat_name}: {exc}", 0, was_truncated

    groups_evaluated = len(candidate_groups)
    # Run cloud LLM calls concurrently (bounded); keep local single-GPU Ollama & injected mocks deterministic
    if llm_fn is None and backend != "ollama" and len(candidate_groups) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(candidate_groups))) as pool:
            extracted_results = list(pool.map(_extract_one_qq, candidate_groups))
    else:
        extracted_results = [_extract_one_qq(entry) for entry in candidate_groups]

    with store.batch():
        for chat_id, chat_name, parsed, err_str, delivered_ts, was_truncated in extracted_results:
            if err_str:
                llm_errors.append(err_str)
                failed_chat_ids.add(chat_id)
                continue
            if was_truncated and delivered_ts > 0:
                partial_chat_wms[chat_id] = delivered_ts
                has_partial_batch = True
            raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else []
            for item in (raw_tasks if isinstance(raw_tasks, list) else [])[:4]:
                if not isinstance(item, dict):
                    continue
                title = " ".join(str(item.get("title") or "").strip().split())
                if len(title) < 4:
                    continue
                if auto_todo_worker.is_fuzzy_duplicate(title, seen_titles):
                    continue

                detail = str(item.get("detail") or "").strip()[:300]
                deadline = str(item.get("due_text") or item.get("deadline") or "").strip()[:40]
                prio = _normalize_inbox_priority(str(item.get("priority") or "normal"), title=title)
                src_title = chat_name if chat_name.lower().startswith("qq") else f"QQ · {chat_name}"

                task, created = store.add_task(
                    title=title[:80],
                    detail=detail,
                    owner="我",
                    deadline=deadline,
                    priority=prio,
                    source_bundle_id=f"qq:{chat_id}",
                    source_title=src_title[:80],
                    source_platform="qq",
                    deduplicate=True,
                )
                seen_titles.append(title)
                if created:
                    open_titles.append(task.title)
                    added_tasks.append({**task.to_dict(), "source_app": task.source_platform})

    # Per-chat safe watermark commit: NEVER advance past failed, quota-truncated, or digest-truncated messages!
    unprocessed_chat_ids = failed_chat_ids | truncated_chat_ids
    next_group_wms = dict(group_wms)
    for cid, cts in candidate_group_wms.items():
        if cid in unprocessed_chat_ids:
            continue
        effective_ts = partial_chat_wms.get(cid, cts)
        if effective_ts > int(next_group_wms.get(cid) or 0):
            next_group_wms[cid] = effective_ts

    all_llm_failed = bool(groups_evaluated > 0 and len(llm_errors) == groups_evaluated)
    if not all_llm_failed:
        safe_global_ts = prev_global_ts if (unprocessed_chat_ids or has_partial_batch) else max_msg_ts
        _save_watermarks(
            watermarks_path,
            {
                "last_message_ts": safe_global_ts,
                "last_sync_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "source_mode": source_mode,
                "groups": next_group_wms,
            },
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    ok = not all_llm_failed
    agent_label = f"QQ 同步 ({llm_settings['model']})"
    if not ok:
        summary = f"QQ 同步 AI 提炼全部失败（保留水位线待重试）：{'; '.join(llm_errors[:2])}"
    elif added_tasks:
        summary = (
            f"QQ 同步完成（{source_mode}）：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条水群，"
            f"评估 {groups_evaluated} 个群，新增 {len(added_tasks)} 项 QQ 待办。"
        )
    else:
        summary = (
            f"QQ 同步完成（{source_mode}）：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条水群，"
            f"暂无新增 QQ 待办。"
        )

    store.record_sync_log(
        trigger_type="hybrid_qq",
        agent_name=agent_label,
        bundles_scanned=groups_evaluated,
        new_tasks_count=len(added_tasks),
        summary=summary,
        status=("success" if added_tasks else "noop") if ok else "error",
    )

    return {
        "ok": ok,
        "source_mode": source_mode,
        "fetched_count": len(messages),
        "filtered_noise_count": filtered_noise_count,
        "groups_evaluated": groups_evaluated,
        "added_count": len(added_tasks),
        "completed_count": 0,
        "added_tasks": added_tasks,
        "llm_errors": llm_errors,
        "elapsed_ms": elapsed_ms,
        "summary": summary,
        "error": "" if ok else summary,
    }


def _msg_get(msg: Any, *keys: str, default: Any = "") -> Any:
    if isinstance(msg, dict):
        for k in keys:
            val = msg.get(k)
            if val is not None and val != "":
                return val
        return default
    for k in keys:
        val = getattr(msg, k, None)
        if val is not None and val != "":
            return val
    return default


def _is_wecom_noise(text: str) -> bool:
    clean = " ".join(str(text or "").strip().split())
    if not clean or len(clean) < 2:
        return True
    if clean in WECOM_NOISE_EXACT or clean.lower() in WECOM_NOISE_EXACT:
        return True
    if re.fullmatch(r"[\[\]（）()0-9+\-!！。.,，~～\s]+", clean):
        return True
    return False


def _format_wecom_msg_line(msg: Any) -> str:
    ts_val = _msg_get(msg, "timestamp", "create_time", default=0)
    try:
        ts_int = int(ts_val or 0)
        ts_str = datetime.fromtimestamp(ts_int).strftime("%m-%d %H:%M") if ts_int > 100000 else str(ts_val or "")
    except Exception:
        ts_str = str(ts_val or "")
    sender = str(_msg_get(msg, "sender_name", "sender", "from_user", default="同事")).strip() or "同事"
    text = " ".join(str(_msg_get(msg, "text", "content", default="")).strip().split())
    return f"[{ts_str}] {sender}: {text}" if ts_str else f"{sender}: {text}"


def _extract_wecom_messages_from_result(raw_result: Any, default_mode: str = "wecom") -> tuple[list[Any], dict[str, Any]]:
    if isinstance(raw_result, tuple) and len(raw_result) == 2:
        msgs, meta = raw_result
        return list(msgs or []), (dict(meta) if isinstance(meta, dict) else {"source_mode": default_mode})
    if isinstance(raw_result, list):
        return list(raw_result), {"source_mode": default_mode}
    return [], {"source_mode": default_mode}


def _run_wecom_hybrid_source(
    store: InboxStore,
    *,
    worker_cfg: dict[str, Any],
    hybrid_cfg: dict[str, Any],
    wecom_source: Any | None = None,
    watermarks_path: Path = WECOM_HYBRID_WATERMARKS_PATH,
    lookback_hours: int = 0,
    llm_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pull incremental WeCom (企业微信) messages, filter noise, extract via shared LLM, and save to InboxStore."""
    t0 = time.perf_counter()
    hcfg = _normalize_hybrid_config(hybrid_cfg)

    try:
        src = wecom_source if wecom_source is not None else _create_wecom_source(hcfg)
    except Exception as exc:
        err_msg = f"企微数据源初始化失败：{exc}"
        store.record_sync_log(
            trigger_type="hybrid_wecom",
            agent_name="企微混合同步",
            bundles_scanned=0,
            new_tasks_count=0,
            summary=err_msg,
            status="error",
        )
        return {
            "ok": False,
            "source_mode": hcfg["wecom_source_mode"],
            "fetched_count": 0,
            "filtered_noise_count": 0,
            "groups_evaluated": 0,
            "added_count": 0,
            "completed_count": 0,
            "added_tasks": [],
            "error": err_msg,
        }

    watermarks = _load_watermarks(watermarks_path)
    group_wms = watermarks.get("groups") if isinstance(watermarks.get("groups"), dict) else {}
    now_ts = int(time.time())
    eff_hours = int(lookback_hours) if lookback_hours > 0 else int(hcfg["wecom_lookback_hours"])
    fallback_since = max(0, now_ts - eff_hours * 3600)

    if lookback_hours > 0:
        since_ts = fallback_since
    else:
        try:
            global_last_ts = int(watermarks.get("last_message_ts") or 0)
        except (TypeError, ValueError):
            global_last_ts = 0
        since_ts = max(fallback_since, global_last_ts - 60) if global_last_ts > 0 else fallback_since

    try:
        raw_fetch = src.fetch_recent_messages(since_ts=since_ts, limit=600)
        messages, source_meta = _extract_wecom_messages_from_result(
            raw_fetch, default_mode=str(getattr(src, "mode", hcfg["wecom_source_mode"]))
        )
    except Exception as exc:
        err_msg = f"企微数据源读取失败：{exc}"
        store.record_sync_log(
            trigger_type="hybrid_wecom",
            agent_name="企微混合同步",
            bundles_scanned=0,
            new_tasks_count=0,
            summary=err_msg,
            status="error",
        )
        return {
            "ok": False,
            "source_mode": getattr(src, "mode", hcfg["wecom_source_mode"]),
            "fetched_count": 0,
            "filtered_noise_count": 0,
            "groups_evaluated": 0,
            "added_count": 0,
            "completed_count": 0,
            "added_tasks": [],
            "error": err_msg,
        }

    source_mode = str(source_meta.get("source_mode") or getattr(src, "mode", hcfg["wecom_source_mode"]) or "wecom")
    watch_whitelist = {x.strip() for x in (hcfg.get("wecom_watch_groups") or []) if x.strip()}
    filtered_noise_count = 0
    grouped: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
    candidate_group_wms: dict[str, int] = {}
    prev_global_ts = int(watermarks.get("last_message_ts") or 0)
    max_msg_ts = prev_global_ts

    for msg in messages:
        try:
            m_ts = int(_msg_get(msg, "timestamp", "create_time", default=0) or 0)
        except (TypeError, ValueError):
            m_ts = 0
        if m_ts > max_msg_ts:
            max_msg_ts = m_ts
        chat_id = str(
            _msg_get(msg, "chat_id", "group_id", "room_id", "sender_id", "from_user", default="wecom_default")
        ).strip()
        chat_name = str(
            _msg_get(msg, "chat_name", "group_name", "session_name", default=chat_id or "企业微信群聊")
        ).strip()
        chat_type = str(_msg_get(msg, "chat_type", default="group")).strip().lower()

        if watch_whitelist and not ({chat_id, chat_name} & watch_whitelist):
            continue

        prev_group_ts = int(group_wms.get(chat_id) or 0)
        if lookback_hours <= 0 and prev_group_ts > 0 and m_ts > 0 and m_ts <= prev_group_ts:
            continue

        if m_ts > int(candidate_group_wms.get(chat_id) or 0):
            candidate_group_wms[chat_id] = m_ts

        msg_text = str(_msg_get(msg, "text", "content", default="")).strip()
        if _is_wecom_noise(msg_text):
            filtered_noise_count += 1
            continue
        grouped[(chat_type, chat_id, chat_name)].append(msg)

    max_groups = int(hcfg["wecom_max_groups"])
    ranked_groups = sorted(
        grouped.items(),
        key=lambda item: max((int(_msg_get(m, "timestamp", "create_time", default=0) or 0) for m in item[1]), default=0),
        reverse=True,
    )
    sorted_groups = ranked_groups[:max_groups]
    truncated_chat_ids = {cid for (_, cid, _), _ in ranked_groups[max_groups:]}

    existing_all = store.list_tasks(include_done=True)
    open_titles = [t.title for t in existing_all if t.status != "done"]
    done_titles = [t.title for t in existing_all if t.status == "done"]
    seen_titles = list(open_titles) + list(done_titles)

    llm_settings = llm_client.resolve_llm_settings(worker_cfg)
    backend = llm_settings["backend"]

    groups_evaluated = 0
    added_tasks: list[dict[str, Any]] = []
    llm_errors: list[str] = []
    failed_chat_ids: set[str] = {str(x).strip() for x in (source_meta.get("failed_groups") or []) if str(x).strip()}
    partial_chat_wms: dict[str, int] = {}
    has_partial_batch = False
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    candidate_groups: list[tuple[str, str, str, list[Any]]] = []
    for (chat_type, chat_id, chat_name), chat_msgs in sorted_groups:
        has_signal = any(WECOM_STRONG_SIGNAL_RE.search(str(_msg_get(m, "text", "content", default=""))) for m in chat_msgs)
        if not has_signal and chat_type == "private":
            has_signal = any(
                (not bool(_msg_get(m, "is_self", default=False)))
                and any(tok in str(_msg_get(m, "text", "content", default="")) for tok in ("?", "？", "帮", "请", "麻烦", "同步"))
                for m in chat_msgs
            )
        if not has_signal:
            filtered_noise_count += len(chat_msgs)
            continue
        candidate_groups.append((chat_type, chat_id, chat_name, chat_msgs))

    if candidate_groups and llm_fn is None and backend == "ollama":
        auto_todo_worker.ensure_ollama_running(
            str(worker_cfg.get("ollama_url") or auto_todo_worker.DEFAULT_OLLAMA_URL),
            ollama_models_dir=str(worker_cfg.get("ollama_models_dir") or ""),
            runtime_dir=str(worker_cfg.get("runtime_dir") or ""),
        )

    existing_block = (
        "\n".join(f"- {t}" for t in open_titles[:30])
        if open_titles
        else "（当前无未完成待办）"
    )
    done_block = (
        "\n".join(f"- {t}" for t in done_titles[:30])
        if done_titles
        else "（无）"
    )

    def _extract_one_wecom(entry: tuple[str, str, str, list[Any]]) -> tuple[str, str, dict[str, Any] | None, str, int, bool]:
        chat_type, chat_id, chat_name, chat_msgs = entry
        ordered_msgs = sorted(
            chat_msgs,
            key=lambda m: int(_msg_get(m, "timestamp", "create_time", default=0) or 0),
        )
        delivered_lines: list[str] = []
        delivered_ts = 0
        total_chars = 0
        delivered_count = 0
        for m in ordered_msgs[:28]:
            line = _format_wecom_msg_line(m)
            add_len = len(line) + (1 if delivered_lines else 0)
            if delivered_lines and total_chars + add_len > 3600:
                break
            delivered_lines.append(line[:3600] if not delivered_lines else line)
            total_chars += add_len
            delivered_count += 1
            mts = int(_msg_get(m, "timestamp", "create_time", default=0) or 0)
            if mts > delivered_ts:
                delivered_ts = mts
        was_truncated = delivered_count < len(ordered_msgs)
        digest_body = "\n".join(delivered_lines)
        chat_kind = "企微群聊" if chat_type == "group" else "企微私聊"
        user_prompt = (
            f"当前时间：{now_str}\n"
            f"已有未完成待办（请勿重复输出）：\n{existing_block}\n\n"
            f"已完成待办（用户已打勾，严禁重开）：\n{done_block}\n\n"
            f"会话名称：{chat_name}（{chat_kind}）\n"
            f"过滤水群后的最新消息：\n{digest_body}\n\n"
            '请输出严格 JSON：{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}。'
        )
        try:
            if llm_fn is not None:
                parsed = llm_fn(
                    llm_settings,
                    WECOM_EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=WECOM_TODO_JSON_SCHEMA,
                )
            else:
                parsed = llm_client.chat_json_completion(
                    llm_settings,
                    WECOM_EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=WECOM_TODO_JSON_SCHEMA,
                )
            return chat_id, chat_name, parsed, "", delivered_ts, was_truncated
        except Exception as exc:
            return chat_id, chat_name, None, f"{chat_name}: {exc}", 0, was_truncated

    groups_evaluated = len(candidate_groups)
    if llm_fn is None and backend != "ollama" and len(candidate_groups) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(candidate_groups))) as pool:
            extracted_results = list(pool.map(_extract_one_wecom, candidate_groups))
    else:
        extracted_results = [_extract_one_wecom(entry) for entry in candidate_groups]

    with store.batch():
        for chat_id, chat_name, parsed, err_str, delivered_ts, was_truncated in extracted_results:
            if err_str:
                llm_errors.append(err_str)
                failed_chat_ids.add(chat_id)
                continue
            if was_truncated and delivered_ts > 0:
                partial_chat_wms[chat_id] = delivered_ts
                has_partial_batch = True
            raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else []
            for item in (raw_tasks if isinstance(raw_tasks, list) else [])[:4]:
                if not isinstance(item, dict):
                    continue
                title = " ".join(str(item.get("title") or "").strip().split())
                if len(title) < 4:
                    continue
                if auto_todo_worker.is_fuzzy_duplicate(title, seen_titles):
                    continue

                detail = str(item.get("detail") or "").strip()[:300]
                deadline = str(item.get("due_text") or item.get("deadline") or "").strip()[:40]
                prio = _normalize_inbox_priority(str(item.get("priority") or "normal"), title=title)
                src_title = chat_name if chat_name.startswith(("企微", "企业微信")) else f"企微 · {chat_name}"

                task, created = store.add_task(
                    title=title[:80],
                    detail=detail,
                    owner="我",
                    deadline=deadline,
                    priority=prio,
                    source_bundle_id=f"wecom:{chat_id}",
                    source_title=src_title[:80],
                    source_platform="wecom",
                    deduplicate=True,
                )
                seen_titles.append(title)
                if created:
                    open_titles.append(task.title)
                    added_tasks.append({**task.to_dict(), "source_app": task.source_platform})

    # Per-chat safe watermark commit: NEVER advance past failed, quota-truncated, or digest-truncated messages!
    unprocessed_chat_ids = failed_chat_ids | truncated_chat_ids
    next_group_wms = dict(group_wms)
    for cid, cts in candidate_group_wms.items():
        if cid in unprocessed_chat_ids:
            continue
        effective_ts = partial_chat_wms.get(cid, cts)
        if effective_ts > int(next_group_wms.get(cid) or 0):
            next_group_wms[cid] = effective_ts

    all_llm_failed = bool(groups_evaluated > 0 and len(llm_errors) == groups_evaluated)
    if not all_llm_failed:
        safe_global_ts = prev_global_ts if (unprocessed_chat_ids or has_partial_batch) else max_msg_ts
        _save_watermarks(
            watermarks_path,
            {
                "last_message_ts": safe_global_ts,
                "last_sync_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "source_mode": source_mode,
                "groups": next_group_wms,
            },
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    ok = not all_llm_failed
    agent_label = f"企微同步 ({llm_settings['model']})"
    if not ok:
        summary = f"企微同步 AI 提炼全部失败（保留水位线待重试）：{'; '.join(llm_errors[:2])}"
    elif added_tasks:
        summary = (
            f"企微同步完成（{source_mode}）：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条噪音，"
            f"评估 {groups_evaluated} 个会话，新增 {len(added_tasks)} 项企微待办。"
        )
    else:
        summary = (
            f"企微同步完成（{source_mode}）：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条噪音，"
            f"暂无新增企微待办。"
        )

    store.record_sync_log(
        trigger_type="hybrid_wecom",
        agent_name=agent_label,
        bundles_scanned=groups_evaluated,
        new_tasks_count=len(added_tasks),
        summary=summary,
        status=("success" if added_tasks else "noop") if ok else "error",
    )

    return {
        "ok": ok,
        "source_mode": source_mode,
        "fetched_count": len(messages),
        "filtered_noise_count": filtered_noise_count,
        "groups_evaluated": groups_evaluated,
        "added_count": len(added_tasks),
        "completed_count": 0,
        "added_tasks": added_tasks,
        "llm_errors": llm_errors,
        "elapsed_ms": elapsed_ms,
        "summary": summary,
        "error": "" if ok else summary,
    }


def _parse_wecom_pasted_messages(raw_text: str, default_chat: str = "企业微信消息") -> list[dict[str, Any]]:
    text = str(raw_text or "").strip()
    if not text:
        return []
    try:
        from wecom_todo.wecom_uia_reader import parse_wecom_clipboard_text

        parsed = parse_wecom_clipboard_text(text, default_chat=default_chat)
        if parsed:
            out: list[dict[str, Any]] = []
            for item in parsed:
                if isinstance(item, dict):
                    out.append(item)
                else:
                    out.append(
                        {
                            "chat_name": str(_msg_get(item, "chat_name", "group_name", default=default_chat)),
                            "sender_name": str(_msg_get(item, "sender_name", "sender", default="同事")),
                            "text": str(_msg_get(item, "text", "content", default="")).strip(),
                            "timestamp": _msg_get(item, "timestamp", default=int(time.time())),
                        }
                    )
            if out:
                return out
    except Exception:
        pass

    try:
        from .parser import parse_wechat_chat_text

        msgs = parse_wechat_chat_text(text)
        if msgs:
            return [
                {
                    "chat_name": default_chat,
                    "sender_name": m.sender or "同事",
                    "text": m.content.strip(),
                    "timestamp": m.timestamp or "",
                }
                for m in msgs
                if m.content.strip()
            ]
    except Exception:
        pass

    return [
        {
            "chat_name": default_chat,
            "sender_name": "企微消息",
            "text": text,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    ]


def ingest_wecom_text(
    raw_text: str,
    *,
    store: InboxStore | None = None,
    chat_name: str = "企业微信消息",
    source_platform: str = "wecom",
    worker_cfg: dict[str, Any] | None = None,
    llm_fn: Callable[..., dict[str, Any]] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Quick-ingest copied/pasted or file-imported chat blocks into `InboxStore` with AI + rule fallback.

    Supports `wecom` (default), `wechat`, `qq`, and `manual` source tags so both zero-admin
    WeCom users and macOS / cross-platform manual-import users can extract structured DDLs in one click.
    """
    ensure_data_dirs()
    st = store or InboxStore()
    plat = str(source_platform or "wecom").strip().lower()
    if plat not in ("wecom", "wechat", "qq", "manual"):
        plat = "wecom"
    plat_zh = {"wecom": "企微", "wechat": "微信", "qq": "QQ", "manual": "手动"}[plat]
    default_chat_label = {"wecom": "企业微信消息", "wechat": "微信粘贴导入", "qq": "QQ 粘贴导入", "manual": "手动导入消息"}[plat]

    text = str(raw_text or "").strip()
    if not text:
        return {
            "ok": False,
            "messages_parsed": 0,
            "added_count": 0,
            "added_tasks": [],
            "extractor": "none",
            "error": f"粘贴内容为空，请先复制{plat_zh}聊天记录或导入文本文件。",
            "summary": "粘贴内容为空。",
        }

    messages = _parse_wecom_pasted_messages(text, default_chat=chat_name)
    effective_chat = str(chat_name or "").strip() or "企业微信消息"
    for m in messages:
        cand = str(m.get("chat_name") or "").strip()
        if cand and cand != "企业微信消息":
            effective_chat = cand
            break

    w_cfg = worker_cfg if isinstance(worker_cfg, dict) else auto_todo_worker.load_or_create_worker_config()
    existing_all = st.list_tasks(include_done=True)
    open_titles = [t.title for t in existing_all if t.status != "done"]
    done_titles = [t.title for t in existing_all if t.status == "done"]
    seen_titles = list(open_titles) + list(done_titles)

    extracted: list[dict[str, Any]] = []
    extractor_used = "rules"
    llm_error = ""

    if use_llm and (llm_fn is not None or not auto_todo_worker.is_local_patrol_disabled(w_cfg)):
        llm_settings = llm_client.resolve_llm_settings(w_cfg)
        digest_lines = [_format_wecom_msg_line(m) for m in messages[-32:]]
        digest_body = "\n".join(digest_lines)[:3600]
        existing_block = "\n".join(f"- {t}" for t in open_titles[:30]) if open_titles else "（当前无未完成待办）"
        done_block = "\n".join(f"- {t}" for t in done_titles[:30]) if done_titles else "（无）"
        user_prompt = (
            f"当前时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            f"已有未完成待办（请勿重复输出）：\n{existing_block}\n\n"
            f"已完成待办（用户已打勾，严禁重开）：\n{done_block}\n\n"
            f"会话名称：{effective_chat}（企微粘贴导入）\n"
            f"用户粘贴的企微聊天记录：\n{digest_body}\n\n"
            '请输出严格 JSON：{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}。'
        )
        try:
            if llm_fn is not None:
                parsed = llm_fn(
                    llm_settings,
                    WECOM_EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=WECOM_TODO_JSON_SCHEMA,
                )
            else:
                if llm_settings["backend"] == "ollama":
                    ollama_url = str(w_cfg.get("ollama_url") or llm_settings.get("base_url") or auto_todo_worker.DEFAULT_OLLAMA_URL)
                    auto_todo_worker.ensure_ollama_running(
                        ollama_url,
                        ollama_models_dir=str(w_cfg.get("ollama_models_dir") or ""),
                        runtime_dir=str(w_cfg.get("runtime_dir") or ""),
                    )
                parsed = llm_client.chat_json_completion(
                    llm_settings,
                    WECOM_EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=WECOM_TODO_JSON_SCHEMA,
                )
            raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else []
            if isinstance(raw_tasks, list):
                extracted = [item for item in raw_tasks if isinstance(item, dict)]
                extractor_used = "llm"
        except Exception as exc:
            llm_error = str(exc)

    if not extracted and (extractor_used != "llm"):
        from .parser import ChatMessage, ParsedBundle
        from .sync_engine import extract_tasks_by_rules

        bundle_msgs = [
            ChatMessage(
                sender=str(m.get("sender_name") or "同事"),
                timestamp=str(m.get("timestamp") or ""),
                content=str(m.get("text") or ""),
            )
            for m in messages
            if str(m.get("text") or "").strip()
        ]
        pseudo = ParsedBundle(
            bundle_id=f"wecom_paste_{hashlib.sha1(text.encode('utf-8', errors='ignore')).hexdigest()[:10]}",
            title=effective_chat,
            source="wecom_paste",
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            bundle_dir="",
            markdown_path="",
            plain_text=text,
            markdown_text=text,
            messages=bundle_msgs,
            participants=sorted({m.sender for m in bundle_msgs if m.sender}),
            attachments=[],
            urls=[],
            original_archives=[],
        )
        _rule_summary, rule_tasks = extract_tasks_by_rules([pseudo])
        if rule_tasks:
            extracted = [
                {
                    "title": rt.get("title", ""),
                    "detail": rt.get("detail", ""),
                    "due_text": rt.get("deadline", ""),
                    "priority": rt.get("priority", "normal"),
                }
                for rt in rule_tasks
            ]
        else:
            # Fallback: create a single actionable card from concise pasted notice
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip() and not _is_wecom_noise(ln)), "")
            if len(first_line) >= 4:
                extracted = [
                    {
                        "title": first_line[:60],
                        "detail": text[:280] if len(text) > len(first_line) else "",
                        "due_text": "",
                        "priority": "high" if any(k in text for k in ("紧急", "今天", "截止", "DDL", "务必")) else "normal",
                    }
                ]

    paste_hash = hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()[:10]
    prefixes = {
        "wecom": ("企微", "企业微信"),
        "wechat": ("微信",),
        "qq": ("QQ", "qq"),
        "manual": ("手动",),
    }[plat]
    eff_clean = effective_chat if (effective_chat and effective_chat != "企业微信消息") else default_chat_label
    src_title = eff_clean if eff_clean.startswith(prefixes) else f"{plat_zh} · {eff_clean}"
    added_tasks: list[dict[str, Any]] = []

    for item in extracted[:8]:
        title = " ".join(str(item.get("title") or "").strip().split())
        if len(title) < 4:
            continue
        if auto_todo_worker.is_fuzzy_duplicate(title, seen_titles):
            continue
        detail = str(item.get("detail") or "").strip()[:300]
        deadline = str(item.get("due_text") or item.get("deadline") or "").strip()[:40]
        prio = _normalize_inbox_priority(str(item.get("priority") or "normal"), title=title)
        task, created = st.add_task(
            title=title[:80],
            detail=detail,
            owner="我",
            deadline=deadline,
            priority=prio,
            source_bundle_id=f"{plat}:paste:{paste_hash}",
            source_title=src_title[:80],
            source_platform=plat,
            deduplicate=True,
        )
        seen_titles.append(title)
        if created:
            added_tasks.append({**asdict(task), "source_app": task.source_platform})

    mode_zh = "AI 提纯" if extractor_used == "llm" else "本地规则提纯"
    summary = (
        f"{plat_zh}粘贴{mode_zh}完成：解析 {len(messages)} 条消息，新增 {len(added_tasks)} 项{plat_zh}待办。"
        if added_tasks
        else f"{plat_zh}粘贴{mode_zh}完成：解析 {len(messages)} 条消息，暂无新增待办（或已去重）。"
    )
    st.record_sync_log(
        trigger_type=f"{plat}_paste",
        agent_name=f"企微粘贴{mode_zh}",
        bundles_scanned=len(messages),
        new_tasks_count=len(added_tasks),
        summary=summary,
        status="success" if added_tasks else "noop",
    )
    return {
        "ok": True,
        "messages_parsed": len(messages),
        "added_count": len(added_tasks),
        "added_tasks": added_tasks,
        "extractor": extractor_used,
        "llm_fallback_reason": llm_error,
        "summary": summary,
        "error": "",
    }


def run_hybrid_cycle(
    store: InboxStore | None = None,
    *,
    sources: tuple[str, ...] | list[str] = ("wechat", "qq", "wecom"),
    force: bool = True,
    worker_cfg: dict[str, Any] | None = None,
    hybrid_cfg: dict[str, Any] | None = None,
    qq_manager: Any | None = None,
    qq_watermarks_path: Path | None = None,
    wecom_source: Any | None = None,
    wecom_watermarks_path: Path | None = None,
    wechat_runner: Callable[..., dict[str, Any]] | None = None,
    llm_fn: Callable[..., dict[str, Any]] | None = None,
    lookback_hours: int = 0,
) -> dict[str, Any]:
    """Run one unified WeChat + QQ + WeCom 3-way sync cycle with full partial-failure isolation."""
    ensure_data_dirs()
    st = store or InboxStore()
    w_cfg = worker_cfg if isinstance(worker_cfg, dict) else auto_todo_worker.load_or_create_worker_config()
    h_cfg = _normalize_hybrid_config(
        hybrid_cfg if isinstance(hybrid_cfg, dict) else load_or_create_hybrid_config()
    )
    req_sources = tuple(str(s).strip().lower() for s in sources if str(s).strip())

    wechat_res: dict[str, Any] | None = None
    qq_res: dict[str, Any] | None = None
    wecom_res: dict[str, Any] | None = None
    errors: list[str] = []
    attempted = 0
    succeeded = 0

    def _run_wechat_task() -> dict[str, Any]:
        try:
            runner = wechat_runner or auto_todo_worker.run_single_cycle
            return runner(
                w_cfg,
                store=st,
                force_refresh=force,
                ignore_quiet_hours=force,
                lookback_hours=lookback_hours,
            )
        except Exception as exc:
            return {"ok": False, "error": f"微信同步异常：{exc}", "added_count": 0, "completed_count": 0}

    def _run_qq_task() -> dict[str, Any]:
        try:
            return _run_qq_hybrid_source(
                st,
                worker_cfg=w_cfg,
                hybrid_cfg=h_cfg,
                qq_manager=qq_manager,
                watermarks_path=qq_watermarks_path or QQ_HYBRID_WATERMARKS_PATH,
                lookback_hours=lookback_hours,
                llm_fn=llm_fn,
            )
        except Exception as exc:
            return {"ok": False, "error": f"QQ 同步异常：{exc}", "added_count": 0, "completed_count": 0}

    def _run_wecom_task() -> dict[str, Any]:
        try:
            return _run_wecom_hybrid_source(
                st,
                worker_cfg=w_cfg,
                hybrid_cfg=h_cfg,
                wecom_source=wecom_source,
                watermarks_path=wecom_watermarks_path or WECOM_HYBRID_WATERMARKS_PATH,
                lookback_hours=lookback_hours,
                llm_fn=llm_fn,
            )
        except Exception as exc:
            return {"ok": False, "error": f"企微同步异常：{exc}", "added_count": 0, "completed_count": 0}

    active_jobs: list[tuple[str, Callable[[], dict[str, Any]]]] = []
    if "wechat" in req_sources:
        if not h_cfg["wechat_enabled"]:
            wechat_res = {"ok": True, "skipped": True, "reason": "微信同步已在混合配置中关闭", "added_count": 0, "completed_count": 0}
        else:
            active_jobs.append(("wechat", _run_wechat_task))
    if "qq" in req_sources:
        if not h_cfg["qq_enabled"]:
            qq_res = {"ok": True, "skipped": True, "reason": "QQ 同步已在混合配置中关闭", "added_count": 0, "completed_count": 0}
        else:
            active_jobs.append(("qq", _run_qq_task))
    if "wecom" in req_sources:
        if not h_cfg["wecom_enabled"]:
            wecom_res = {"ok": True, "skipped": True, "reason": "企业微信同步已在混合配置中关闭", "added_count": 0, "completed_count": 0}
        else:
            active_jobs.append(("wecom", _run_wecom_task))

    attempted = len(active_jobs)
    job_outputs: dict[str, dict[str, Any]] = {}
    if len(active_jobs) <= 1:
        for name, fn in active_jobs:
            job_outputs[name] = fn()
    else:
        # Execute WeChat / QQ / WeCom concurrently so a slow/offline source never stalls healthy ones
        with ThreadPoolExecutor(max_workers=len(active_jobs)) as pool:
            fut_map = {pool.submit(fn): name for name, fn in active_jobs}
            for fut in as_completed(fut_map):
                name = fut_map[fut]
                try:
                    job_outputs[name] = fut.result()
                except Exception as exc:
                    job_outputs[name] = {"ok": False, "error": str(exc), "added_count": 0, "completed_count": 0}

    if "wechat" in job_outputs:
        wechat_res = job_outputs["wechat"]
        if wechat_res.get("ok"):
            succeeded += 1
        else:
            errors.append(f"WeChat: {wechat_res.get('error') or '同步失败'}")
    if "qq" in job_outputs:
        qq_res = job_outputs["qq"]
        if qq_res.get("ok"):
            succeeded += 1
        else:
            errors.append(f"QQ: {qq_res.get('error') or '同步失败'}")
    if "wecom" in job_outputs:
        wecom_res = job_outputs["wecom"]
        if wecom_res.get("ok"):
            succeeded += 1
        else:
            errors.append(f"WeCom: {wecom_res.get('error') or '同步失败'}")

    wechat_added = int((wechat_res or {}).get("added_count") or 0)
    qq_added = int((qq_res or {}).get("added_count") or 0)
    wecom_added = int((wecom_res or {}).get("added_count") or 0)
    wechat_completed = int((wechat_res or {}).get("completed_count") or 0)
    qq_completed = int((qq_res or {}).get("completed_count") or 0)
    wecom_completed = int((wecom_res or {}).get("completed_count") or 0)
    total_added = wechat_added + qq_added + wecom_added
    total_completed = wechat_completed + qq_completed + wecom_completed

    overall_ok = (attempted == 0) or (succeeded > 0)
    partial_failure = bool(errors and succeeded > 0)

    parts: list[str] = []
    if wechat_res is not None:
        if wechat_res.get("skipped"):
            parts.append("微信已跳过")
        elif wechat_res.get("ok"):
            parts.append(f"微信 +{wechat_added}")
        else:
            parts.append("微信离线/失败")
    if qq_res is not None:
        if qq_res.get("skipped"):
            parts.append("QQ已跳过")
        elif qq_res.get("ok"):
            parts.append(f"QQ +{qq_added}")
        else:
            parts.append("QQ离线/失败")
    if wecom_res is not None:
        if wecom_res.get("skipped"):
            parts.append("企微已跳过")
        elif wecom_res.get("ok"):
            parts.append(f"企微 +{wecom_added}")
        else:
            parts.append("企微离线/失败")

    summary = f"混合同步完成（{' | '.join(parts)}），共新增 {total_added} 项待办"
    if total_completed:
        summary += f"、自动画勾 {total_completed} 项"
    summary += "。"
    if errors:
        summary += " 注意：" + "；".join(errors)

    return {
        "ok": overall_ok,
        "partial_failure": partial_failure,
        "sources_requested": list(req_sources),
        "added_count": total_added,
        "completed_count": total_completed,
        "wechat_added": wechat_added,
        "qq_added": qq_added,
        "wecom_added": wecom_added,
        "wechat": wechat_res,
        "qq": qq_res,
        "wecom": wecom_res,
        "errors": errors,
        "error": "" if overall_ok else "；".join(errors),
        "summary": summary,
    }


class HybridAutoTodoWorker:
    """Object-oriented 3-way (WeChat + QQ + WeCom) Hybrid Todo Sync Worker."""

    def __init__(
        self,
        store: InboxStore | None = None,
        *,
        worker_cfg: dict[str, Any] | None = None,
        hybrid_cfg: dict[str, Any] | None = None,
        sources: tuple[str, ...] | list[str] = ("wechat", "qq", "wecom"),
        qq_manager: Any | None = None,
        wecom_source: Any | None = None,
        wechat_runner: Callable[..., dict[str, Any]] | None = None,
        llm_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.store = store or InboxStore()
        self.worker_cfg = worker_cfg
        self.hybrid_cfg = hybrid_cfg
        self.sources = tuple(sources)
        self.qq_manager = qq_manager
        self.wecom_source = wecom_source
        self.wechat_runner = wechat_runner
        self.llm_fn = llm_fn

    def run_once(
        self,
        *,
        sources: tuple[str, ...] | list[str] | None = None,
        force: bool = True,
        lookback_hours: int = 0,
        qq_watermarks_path: Path | None = None,
        wecom_watermarks_path: Path | None = None,
    ) -> dict[str, Any]:
        return run_hybrid_cycle(
            store=self.store,
            sources=sources if sources is not None else self.sources,
            force=force,
            worker_cfg=self.worker_cfg,
            hybrid_cfg=self.hybrid_cfg,
            qq_manager=self.qq_manager,
            qq_watermarks_path=qq_watermarks_path,
            wecom_source=self.wecom_source,
            wecom_watermarks_path=wecom_watermarks_path,
            wechat_runner=self.wechat_runner,
            llm_fn=self.llm_fn,
            lookback_hours=lookback_hours,
        )

    def ingest_wecom_text(
        self,
        raw_text: str,
        *,
        chat_name: str = "企业微信消息",
        use_llm: bool = True,
    ) -> dict[str, Any]:
        return ingest_wecom_text(
            raw_text,
            store=self.store,
            chat_name=chat_name,
            worker_cfg=self.worker_cfg,
            llm_fn=self.llm_fn,
            use_llm=use_llm,
        )

    def test_sources(self) -> dict[str, dict[str, Any]]:
        return {
            "qq": test_qq_source(self.hybrid_cfg, qq_manager=self.qq_manager),
            "wecom": test_wecom_source(self.hybrid_cfg, wecom_source=self.wecom_source),
        }
