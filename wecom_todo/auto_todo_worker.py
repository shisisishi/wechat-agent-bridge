"""Automated WeCom (企业微信) AI To-Do Extraction Worker.

Mirrors `qq_todo/auto_todo_worker.py` and reuses `bridge.storage.InboxStore` +
`bridge.llm_client.chat_json_completion` so standalone WeCom mode and 3-way hybrid mode
share the exact same SQLite todo store (`~/.wechat-agent-bridge/inbox.db`) and LLM config.
"""

from __future__ import annotations

import argparse
import re
import time
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from typing import Any, Callable

from .config import WeComConfig, load_wecom_config
from .wecom_source import WeComMessage, WeComMessageSource

# Enterprise & campus chat noise filter (drops pure acknowledgements / stickers / filler)
WECOM_NOISE_EXACT_RE = re.compile(
    r"^(?:"
    r"(?:\[[^\]]{1,12}\]\s*)+|"
    r"(?:\+\s*1|1+|2+|6+|ok+|okay|yes|no|kk+|roger|copy|noted|done|好|好的|好滴|好嘞|行|可以|没问题|"
    r"收到|收到啦|收到！|收到谢谢|收到了|已收到|已看|已阅|已悉|辛苦|辛苦了|谢谢|感谢|多谢|赞|棒|加油|"
    r"嗯+|哦+|啊+|哈哈+|呵呵+|好的收到|收到好的|明白|了解|懂了|知道了)"
    r"[\s！!。，,？?~～\.…]*)$",
    re.IGNORECASE,
)

# Actionability signals tuned for workplace & project teams on WeCom
WECOM_STRONG_SIGNAL_RE = re.compile(
    r"(@所有人|@全体成员|@全体|群公告|通知|公告|务必|必须|记得|抓紧|尽快|截止|ddl|DDL|"
    r"周报|日报|月报|接口文档|需求|评审|排期|上线|发版|联调|提测|回归|复盘|方案|合同|报价|"
    r"审批|报销|请假|值班|打卡|考勤|签到|汇报|答辩|PPT|ppt|报告|文档|提交|上交|上传|填表|问卷|收集表|接龙|"
    r"开会|会议|例会|站会|晨会|对齐|同步|讨论|面试|宣讲|培训|讲座|活动|报名|确认|核对|发给|发我|帮忙|"
    r"今天|今晚|明天|明晚|后天|本周|下周|月底|周五前|周[一二三四五六日天]|星期[一二三四五六日天]|"
    r"\d{1,2}月\d{1,2}[日号]?|\d{1,2}[:：]\d{2}|\[文件)",
    re.IGNORECASE,
)

WECOM_EXTRACT_SYSTEM_PROMPT = """你是一个精准的中文企业微信（WeCom）群聊与消息待办提炼助手。从单个企业微信群聊、应用通知或私聊的最新消息中，提炼需要本人办理、提交、评审、回复或参会的待办事项。

必须提炼的三类事项：
1. 【工作/研发/业务硬性待办】接口文档、周报、需求评审、提测上线、审批报销、表单填报、会议参会、客户跟进等，务必保留明确截止时间。
2. 【协作约定与跟进】同事/主管明确委托或约定的交付、核对、同步、面试、值班等事项。
3. 【可选宣讲/培训/通知】非强制的内部培训、分享会、活动等，标为 `priority="low"`，标题以 `[活动通知/可选] ` 开头。

必须严格遵守的红线：
- 严禁重复输出「已有未完成待办」中已存在的事项；
- 严禁重开或再次输出「已完成待办」列表中的任何事项；
- 忽略纯“收到/+1/好的/辛苦了”、表情包、闲聊与无关转发；
- 截止时间 `due_text` 忠实于原文（有具体日期优先标准化为 `YYYY-MM-DD HH:MM` 或 `YYYY-MM-DD`，无则 `""`）；
- `priority` 仅限 `"high"` | `"medium"` | `"low"`；
- 只输出严格 JSON：`{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}`。无真实待办时返回 `{"tasks": []}`。"""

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
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "category": {"type": "string"},
                },
                "required": ["title", "detail", "due_text", "priority"],
            },
        }
    },
    "required": ["tasks"],
}


def is_wecom_noise_message(text: str) -> bool:
    """Return True if a WeCom message is pure filler/acknowledgement noise."""
    cleaned = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if not cleaned:
        return True
    if WECOM_NOISE_EXACT_RE.match(cleaned):
        return True
    if len(cleaned) <= 2 and not WECOM_STRONG_SIGNAL_RE.search(cleaned):
        return True
    return False


def format_wecom_msg_line(msg: WeComMessage) -> str:
    ts_str = (
        datetime.fromtimestamp(msg.timestamp).strftime("%m-%d %H:%M")
        if msg.timestamp > 0
        else "--:--"
    )
    role = "[我]" if msg.is_self else f"[{msg.sender_name or msg.sender_id or '企业成员'}]"
    body = " ".join(msg.text.replace("\r", " ").replace("\n", " ").split())[:280]
    return f"[{ts_str}] {role}: {body}"


def _normalize_priority(raw: str, title: str = "") -> str:
    if title.startswith("[活动通知/可选]"):
        return "low"
    val = str(raw or "normal").strip().lower()
    if val in ("high", "urgent", "p0", "p1"):
        return "high"
    if val in ("low", "p3"):
        return "low"
    return "normal"


class WeComAutoTodoWorker:
    """Orchestrates incremental WeCom scanning, noise filtering, LLM extraction & InboxStore upsert."""

    def __init__(
        self,
        config: WeComConfig | dict[str, Any] | None = None,
        *,
        source: WeComMessageSource | None = None,
        store: Any | None = None,
        worker_cfg: dict[str, Any] | None = None,
        llm_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.config = (
            config
            if isinstance(config, WeComConfig)
            else WeComConfig.from_dict(config) if isinstance(config, dict) else load_wecom_config()
        )
        self.source = source or WeComMessageSource(self.config)
        self._store = store
        self._worker_cfg = worker_cfg
        self._llm_fn = llm_fn

    def _get_store(self) -> Any:
        if self._store is None:
            from bridge.storage import InboxStore

            self._store = InboxStore()
        return self._store

    def _get_worker_cfg(self) -> dict[str, Any]:
        if self._worker_cfg is None:
            from bridge.auto_todo_worker import load_or_create_worker_config

            self._worker_cfg = load_or_create_worker_config()
        return self._worker_cfg

    def run_once(
        self,
        *,
        lookback_hours: float | None = None,
        dry_run: bool = False,
        limit: int = 500,
    ) -> dict[str, Any]:
        """Run one scan -> noise filter -> LLM extraction -> InboxStore commit cycle."""
        from bridge import auto_todo_worker as bridge_worker
        from bridge import llm_client as bridge_llm

        t0 = time.perf_counter()
        hours = float(lookback_hours if lookback_hours is not None else self.config.lookback_hours)
        since_ts = max(0, int(time.time()) - int(hours * 3600)) if hours > 0 else 0

        try:
            messages, source_meta = self.source.fetch_recent_messages(since_ts=since_ts, limit=limit)
        except Exception as exc:
            return {
                "ok": False,
                "platform": "wecom",
                "source_mode": self.source.mode,
                "fetched_count": 0,
                "filtered_noise_count": 0,
                "groups_evaluated": 0,
                "added_count": 0,
                "added_tasks": [],
                "error": str(exc),
                "message": f"读取企业微信消息失败：{exc}",
            }

        source_mode = str(source_meta.get("source_mode") or f"wecom_{self.source.mode}")
        filtered_noise_count = 0
        grouped: dict[tuple[str, str, str], list[WeComMessage]] = defaultdict(list)

        for msg in messages:
            if is_wecom_noise_message(msg.text):
                filtered_noise_count += 1
                continue
            key = (msg.chat_type, msg.group_id, msg.group_name or msg.group_id or "企微群聊")
            grouped[key].append(msg)

        store = self._get_store()
        existing_all = store.list_tasks(include_done=True)
        open_titles = [t.title for t in existing_all if t.status != "done"]
        done_titles = [t.title for t in existing_all if t.status == "done"]
        seen_titles = list(open_titles) + list(done_titles)

        worker_cfg = self._get_worker_cfg()
        llm_settings = bridge_llm.resolve_llm_settings(worker_cfg)

        groups_evaluated = 0
        added_tasks: list[dict[str, Any]] = []
        llm_errors: list[str] = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        ollama_checked = False

        for (chat_type, chat_id, chat_name), chat_msgs in grouped.items():
            has_signal = any(WECOM_STRONG_SIGNAL_RE.search(m.text) for m in chat_msgs)
            if not has_signal and chat_type == "private":
                has_signal = any(
                    (not m.is_self) and any(tok in m.text for tok in ("?", "？", "帮", "请", "麻烦"))
                    for m in chat_msgs
                )
            if not has_signal:
                filtered_noise_count += len(chat_msgs)
                continue

            groups_evaluated += 1
            if self._llm_fn is None and llm_settings["backend"] == "ollama" and not ollama_checked:
                ollama_checked = True
                ollama_url = str(
                    worker_cfg.get("ollama_url")
                    or llm_settings.get("base_url")
                    or bridge_worker.DEFAULT_OLLAMA_URL
                )
                bridge_worker.ensure_ollama_running(
                    ollama_url,
                    ollama_models_dir=str(worker_cfg.get("ollama_models_dir") or ""),
                    runtime_dir=str(worker_cfg.get("runtime_dir") or ""),
                )
            digest = "\n".join(format_wecom_msg_line(m) for m in chat_msgs[-28:])
            if len(digest) > 3600:
                digest = digest[-3600:]
            chat_kind = {"group": "群聊", "private": "私聊", "app": "应用通知"}.get(chat_type, "群聊")

            existing_block = "\n".join(f"- {t}" for t in open_titles[:30]) if open_titles else "（无）"
            done_block = "\n".join(f"- {t}" for t in done_titles[:30]) if done_titles else "（无）"
            user_prompt = (
                f"当前时间：{now_str}\n"
                f"已有未完成待办（请勿重复输出）：\n{existing_block}\n\n"
                f"已完成待办（用户已打勾，严禁重开）：\n{done_block}\n\n"
                f"企业微信会话：{chat_name}（{chat_kind}）\n"
                f"最新消息：\n{digest}\n\n"
                '请输出严格 JSON：{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}。'
            )

            try:
                if self._llm_fn is not None:
                    parsed = self._llm_fn(
                        llm_settings,
                        WECOM_EXTRACT_SYSTEM_PROMPT,
                        user_prompt,
                        temperature=0.05,
                        max_tokens=900,
                        ollama_format=WECOM_TODO_JSON_SCHEMA,
                    )
                else:
                    parsed = bridge_llm.chat_json_completion(
                        llm_settings,
                        WECOM_EXTRACT_SYSTEM_PROMPT,
                        user_prompt,
                        temperature=0.05,
                        max_tokens=900,
                        ollama_format=WECOM_TODO_JSON_SCHEMA,
                    )
            except Exception as exc:
                llm_errors.append(f"{chat_name}: {exc}")
                continue

            raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else []
            for item in (raw_tasks if isinstance(raw_tasks, list) else [])[:5]:
                if not isinstance(item, dict):
                    continue
                title = " ".join(str(item.get("title") or "").strip().split())
                if len(title) < 4:
                    continue
                if bridge_worker.is_fuzzy_duplicate(title, seen_titles):
                    continue

                detail = str(item.get("detail") or "").strip()[:300]
                deadline = str(item.get("due_text") or item.get("deadline") or "").strip()[:40]
                prio = _normalize_priority(str(item.get("priority") or "normal"), title=title)
                src_title = chat_name if chat_name.startswith("企微") else f"企微 · {chat_name}"

                if dry_run:
                    added_tasks.append(
                        {
                            "title": title[:80],
                            "detail": detail,
                            "deadline": deadline,
                            "priority": prio,
                            "source_platform": "wecom",
                            "source_title": src_title[:80],
                        }
                    )
                    seen_titles.append(title)
                else:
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
                        added_tasks.append(asdict(task))

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        ok = not (llm_errors and groups_evaluated > 0 and len(llm_errors) == groups_evaluated)
        summary = (
            f"企业微信扫描完成（{source_mode}）：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条噪音，"
            f"评估 {groups_evaluated} 个会话，新增 {len(added_tasks)} 项待办（耗时 {elapsed_ms} ms）。"
        )
        if not dry_run:
            store.record_sync_log(
                trigger_type="wecom_worker",
                agent_name=f"企微同步 ({llm_settings['model']})",
                bundles_scanned=groups_evaluated,
                new_tasks_count=len(added_tasks),
                summary=summary,
                status=("success" if added_tasks else "noop") if ok else "error",
            )

        return {
            "ok": ok,
            "platform": "wecom",
            "source_mode": source_mode,
            "fetched_count": len(messages),
            "filtered_noise_count": filtered_noise_count,
            "groups_evaluated": groups_evaluated,
            "added_count": len(added_tasks),
            "added_tasks": added_tasks,
            "llm_errors": llm_errors,
            "elapsed_ms": elapsed_ms,
            "dry_run": dry_run,
            "message": summary,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="企业微信 (WeCom) AI 待办自动巡检 Worker")
    parser.add_argument("--once", action="store_true", help="仅执行一次扫描并退出")
    parser.add_argument("--dry-run", action="store_true", help="演练模式（不写入待办库）")
    parser.add_argument("--lookback-hours", type=float, default=None, help="回溯小时数")
    parser.add_argument("--interval-minutes", type=int, default=15, help="循环巡检间隔（分钟）")
    args = parser.parse_args(argv)

    worker = WeComAutoTodoWorker()
    if args.once:
        res = worker.run_once(lookback_hours=args.lookback_hours, dry_run=args.dry_run)
        print(res.get("message", ""))
        return 0 if res.get("ok") else 1

    interval_min = max(1, int(args.interval_minutes or 15))
    print(f"[wecom-todo] 企业微信 AI 自动巡检已启动：每 {interval_min} 分钟扫描一次（Ctrl+C 停止）")
    try:
        while True:
            worker.config = load_wecom_config()
            worker.source = WeComMessageSource(worker.config)
            res = worker.run_once(lookback_hours=args.lookback_hours, dry_run=args.dry_run)
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[{ts}] {res.get('message', '')}")
            time.sleep(interval_min * 60)
    except KeyboardInterrupt:
        print("\n[wecom-todo] 企业微信自动巡检已停止。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
