"""Unified WeChat + QQ Hybrid Dual-Source Sync Engine.

Orchestrates both WeChat (via `bridge.auto_todo_worker.run_single_cycle`) and QQ
(via `qq_todo.qq_source.QQSourceManager` + `bridge.llm_client.chat_json_completion`)
into the single shared `~/.wechat-agent-bridge/inbox.db` (`InboxStore`), with
independent watermarks (`qq_hybrid_watermarks.json`) and full partial-failure isolation
so one offline source never blocks the other.
"""

from __future__ import annotations

import copy
import json
import os
import time
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import auto_todo_worker, llm_client
from .config import DATA_DIR, ensure_data_dirs
from .storage import InboxStore

HYBRID_CONFIG_PATH = DATA_DIR / "hybrid_sources.json"
QQ_HYBRID_WATERMARKS_PATH = DATA_DIR / "qq_hybrid_watermarks.json"

DEFAULT_HYBRID_CONFIG: dict[str, Any] = {
    "wechat_enabled": True,
    "qq_enabled": True,
    "qq_source_mode": "auto",  # "auto" | "local_db" | "onebot"
    "qq_db_path": "",
    "qq_db_key": "",
    "qq_onebot_url": "http://127.0.0.1:3000",
    "qq_onebot_token": "",
    "qq_watch_groups": [],
    "qq_max_groups": 8,
    "qq_lookback_hours": 24,
    "auto_check_updates": True,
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
    next_group_wms = dict(group_wms)
    max_msg_ts = int(watermarks.get("last_message_ts") or 0)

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

        if m_ts > int(next_group_wms.get(chat_id) or 0):
            next_group_wms[chat_id] = m_ts

        if is_noise_message(getattr(msg, "text", "")):
            filtered_noise_count += 1
            continue
        grouped[(chat_type, chat_id, chat_name)].append(msg)

    # Prioritize most recently active chats up to `qq_max_groups`
    max_groups = int(hcfg["qq_max_groups"])
    sorted_groups = sorted(
        grouped.items(),
        key=lambda item: max((int(getattr(m, "timestamp", 0) or 0) for m in item[1]), default=0),
        reverse=True,
    )[:max_groups]

    existing_all = store.list_tasks(include_done=True)
    open_titles = [t.title for t in existing_all if t.status != "done"]
    done_titles = [t.title for t in existing_all if t.status == "done"]
    seen_titles = list(open_titles) + list(done_titles)

    llm_settings = llm_client.resolve_llm_settings(worker_cfg)
    backend = llm_settings["backend"]

    groups_evaluated = 0
    added_tasks: list[dict[str, Any]] = []
    llm_errors: list[str] = []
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

    for chat_type, chat_id, chat_name, chat_msgs in candidate_groups:
        groups_evaluated += 1
        digest_lines = [_format_msg_line(m) for m in chat_msgs[-28:]]
        digest_body = "\n".join(digest_lines)
        if len(digest_body) > 3600:
            digest_body = digest_body[-3600:]
        chat_kind = "群聊" if chat_type == "group" else "私聊"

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
        except Exception as exc:
            llm_errors.append(f"{chat_name}: {exc}")
            continue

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
                added_tasks.append(asdict(task))

    all_llm_failed = bool(groups_evaluated > 0 and len(llm_errors) == groups_evaluated)
    if not all_llm_failed:
        _save_watermarks(
            watermarks_path,
            {
                "last_message_ts": max_msg_ts,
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


def run_hybrid_cycle(
    store: InboxStore | None = None,
    *,
    sources: tuple[str, ...] | list[str] = ("wechat", "qq"),
    force: bool = True,
    worker_cfg: dict[str, Any] | None = None,
    hybrid_cfg: dict[str, Any] | None = None,
    qq_manager: Any | None = None,
    qq_watermarks_path: Path | None = None,
    wechat_runner: Callable[..., dict[str, Any]] | None = None,
    llm_fn: Callable[..., dict[str, Any]] | None = None,
    lookback_hours: int = 0,
) -> dict[str, Any]:
    """Run one unified WeChat + QQ sync cycle with full partial-failure isolation."""
    ensure_data_dirs()
    st = store or InboxStore()
    w_cfg = worker_cfg if isinstance(worker_cfg, dict) else auto_todo_worker.load_or_create_worker_config()
    h_cfg = _normalize_hybrid_config(
        hybrid_cfg if isinstance(hybrid_cfg, dict) else load_or_create_hybrid_config()
    )
    req_sources = tuple(str(s).strip().lower() for s in sources if str(s).strip())

    wechat_res: dict[str, Any] | None = None
    qq_res: dict[str, Any] | None = None
    errors: list[str] = []
    attempted = 0
    succeeded = 0

    # 1. WeChat source
    if "wechat" in req_sources:
        if not h_cfg["wechat_enabled"]:
            wechat_res = {"ok": True, "skipped": True, "reason": "微信同步已在混合配置中关闭", "added_count": 0, "completed_count": 0}
        else:
            attempted += 1
            try:
                runner = wechat_runner or auto_todo_worker.run_single_cycle
                wechat_res = runner(
                    w_cfg,
                    store=st,
                    force_refresh=force,
                    ignore_quiet_hours=force,
                    lookback_hours=lookback_hours,
                )
            except Exception as exc:
                wechat_res = {"ok": False, "error": f"微信同步异常：{exc}", "added_count": 0, "completed_count": 0}

            if wechat_res.get("ok"):
                succeeded += 1
            else:
                errors.append(f"WeChat: {wechat_res.get('error') or '同步失败'}")

    # 2. QQ source (completely isolated from WeChat failures)
    if "qq" in req_sources:
        if not h_cfg["qq_enabled"]:
            qq_res = {"ok": True, "skipped": True, "reason": "QQ 同步已在混合配置中关闭", "added_count": 0, "completed_count": 0}
        else:
            attempted += 1
            try:
                qq_res = _run_qq_hybrid_source(
                    st,
                    worker_cfg=w_cfg,
                    hybrid_cfg=h_cfg,
                    qq_manager=qq_manager,
                    watermarks_path=qq_watermarks_path or QQ_HYBRID_WATERMARKS_PATH,
                    lookback_hours=lookback_hours,
                    llm_fn=llm_fn,
                )
            except Exception as exc:
                qq_res = {"ok": False, "error": f"QQ 同步异常：{exc}", "added_count": 0, "completed_count": 0}

            if qq_res.get("ok"):
                succeeded += 1
            else:
                errors.append(f"QQ: {qq_res.get('error') or '同步失败'}")

    wechat_added = int((wechat_res or {}).get("added_count") or 0)
    qq_added = int((qq_res or {}).get("added_count") or 0)
    wechat_completed = int((wechat_res or {}).get("completed_count") or 0)
    qq_completed = int((qq_res or {}).get("completed_count") or 0)
    total_added = wechat_added + qq_added
    total_completed = wechat_completed + qq_completed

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
        "wechat": wechat_res,
        "qq": qq_res,
        "errors": errors,
        "error": "" if overall_ok else "；".join(errors),
        "summary": summary,
    }
