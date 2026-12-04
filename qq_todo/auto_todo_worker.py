"""Automated QQ Group AI To-Do Extraction & Auto-Completion Worker.

Workflow (`QQAutoTodoWorker.run_once`):
1. Pull incremental QQ messages via `QQSourceManager` (local_db / onebot / auto).
2. Apply smart Chinese campus/group noise filtering (drops "收到", "+1", "1", "好的",
   "[图片]", stickers, pure filler) and count filtered noise messages.
3. Group remaining messages by chat, evaluate strong actionability signals, and send
   compact digests to the configured LLM (`LLMClient`) for structured JSON extraction.
4. Optionally check open tasks against completion evidence in new messages (`auto_complete_from_chat`).
5. Upsert tasks into `TodoStore` (never reopening completed tasks!) and record sync metrics.
"""

from __future__ import annotations

import argparse
import re
import time
from collections import defaultdict
from datetime import datetime
from typing import Any

from .config import load_config
from .llm_client import LLMClient
from .qq_source import QQMessage, QQSourceManager
from .storage import TodoStore

# Smart Chinese campus / QQ group noise filter
NOISE_EXACT_RE = re.compile(
    r"^(?:"
    r"(?:\[[^\]]{1,12}\]\s*)+|"
    r"(?:\+\s*1|1+|2+|6+|ok+|okay|yes|no|kk+|好|好的|好滴|好嘞|好哒|行|行吧|可以|没问题|嗯+|哦+|啊+|"
    r"收到|收到啦|收到！|收到谢谢|收到了|已收到|已看|已阅|已填|已交|已报名|谢谢|感谢|谢谢老师|谢谢学长|谢谢大佬|"
    r"辛苦了|老师辛苦了|赞|厉害|牛|nb|tql|笑死|哈哈+|呵呵+|嘿嘿+|呜呜+|泪目|加油|冲|"
    r"同问|蹲|蹲一个|dd|顶|帮顶|插眼|马住|mark|收藏|对|是的|确实|没错|明白|了解|懂了|知道|知道了)"
    r"[\s！!。，,？?~～\.…]*)$",
    re.IGNORECASE,
)

# Strong actionability keywords for QQ class/team/campus/work groups
STRONG_SIGNAL_RE = re.compile(
    r"(@全体成员|@所有人|@全体|群公告|通知|公告|务必|必须|记得|抓紧|尽快|截止|ddl|DDL|"
    r"作业|实验|报告|论文|PPT|ppt|汇报|答辩|presentation|提交|上交|上传|打印|填表|问卷|收集表|接龙|"
    r"考试|测验|月考|期中|期末|四级|六级|CET|口语|上机|补考|选课|抢课|调课|补课|停课|签到|考勤|打卡|"
    r"报名|比赛|竞赛|大赛|挑战杯|蓝桥杯|美赛|三创赛|黑客松|夏令营|冬令营|面试|宣讲|讲座|分享会|开会|会议|例会|讨论|"
    r"缴费|续费|审批|请假|核对|确认|发给|发我|帮忙|约好|见面|"
    r"今天|今晚|明天|明晚|后天|本周|下周|周[一二三四五六日天]|星期[一二三四五六日天]|"
    r"\d{1,2}月\d{1,2}[日号]?|\d{1,2}[:：]\d{2}|\[文件)",
    re.IGNORECASE,
)

# Evidence signals that an open task may already be completed or cancelled
COMPLETION_SIGNAL_RE = re.compile(
    r"(已交|交完了|已提交|提交完了|已上传|发过去了|已发送|搞定了|弄好了|完成了|已完成|解决了|"
    r"已报名|已填好|已填完|已打卡|已核对|已缴费|取消了|不用交了|不用了|改期了|作废了)",
    re.IGNORECASE,
)

EXTRACT_SYSTEM_PROMPT = """你是一个精准的中文 QQ 群聊与消息待办提炼助手。从单个 QQ 群或私聊的最新消息中，提炼需要本人亲自办理、提交、参加或记住截止时间的待办事项。

必须提炼的三类事项：
1. 【课程/学业/工作硬性待办】作业、实验报告、论文、PPT、表单填报、收集表、缴费、考试、签到、答辩、开会、调课通知等，务必保留明确截止时间。
2. 【竞赛/项目/个人约定】比赛报名、作品截稿、面试、远程协作、明确约定的见面/讨论时间。
3. 【可选校园活动/讲座通知】非强制的讲座、宣讲、社团活动等，标为 `priority="low"`，且标题以 `[活动通知/可选] ` 开头。

必须严格遵守的红线：
- 严禁重复输出「已有未完成待办」中已存在的事项；
- **严禁重开或再次输出「已完成待办」列表中的任何事项**；
- 忽略水群闲聊、复读、表情包、纯“收到/+1”、转发广告、失物招领、与他人无关的个人私事；
- 截止时间 `due_text` 必须忠实于原文（有具体日期优先标准化为 `YYYY-MM-DD HH:MM` 或 `YYYY-MM-DD`，无则 `""`）；
- `priority` 仅限 `"high"` | `"medium"` | `"low"`；
- `category` 简洁归类（如 `"课程作业"` / `"竞赛提交"` / `"会议通知"` / `"报名考试"` / `"活动通知"` / `"QQ 群通知"`）；
- 只输出严格 JSON：`{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}`。无真实待办时返回 `{"tasks": []}`。"""

COMPLETION_SYSTEM_PROMPT = """你是一个极其严谨的中文待办核对助手。给你一个 QQ 会话的最新消息和相关的「未完成待办列表」。
你的唯一任务是判断：最新消息中是否有【明确、直接的证据】表明某条待办已经被本人完成，或群通知已明确取消该事项。

严格规则（宁漏勿误）：
1. 仅当本人 `[我]` 明确表示已提交/已完成/已办理，或通知明确宣布取消该事项时，才把对应整数 id 放入 `completed`。
2. 群里其他同学说“已交/收到”，绝不代表本人已完成，严禁误勾！
3. 只能输出列表里给出的整数 id，并附 10~40 字原因。无确凿证据时返回 `{"completed": []}`。"""

TODO_JSON_SCHEMA: dict[str, Any] = {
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

COMPLETION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "completed": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "reason"],
            },
        }
    },
    "required": ["completed"],
}


def is_noise_message(text: str) -> bool:
    """Return True if a QQ chat message is pure water/filler noise."""
    cleaned = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if not cleaned:
        return True
    if NOISE_EXACT_RE.match(cleaned):
        return True
    # Drop single-character non-informative replies unless it looks like a file or @mention
    if len(cleaned) <= 2 and not STRONG_SIGNAL_RE.search(cleaned):
        return True
    return False


def _format_msg_line(msg: QQMessage) -> str:
    ts_str = (
        datetime.fromtimestamp(msg.timestamp).strftime("%m-%d %H:%M")
        if msg.timestamp > 0
        else "--:--"
    )
    role = "[我]" if msg.is_self else f"[{msg.sender_name or msg.sender_id or '群成员'}]"
    body = " ".join(msg.text.replace("\r", " ").replace("\n", " ").split())[:260]
    return f"[{ts_str}] {role}: {body}"


def _normalize_entity(text: str) -> str:
    return re.sub(r"[\s·()（）\[\]【】<>《》「」“”\"'_\-]+", "", str(text or "").strip().lower())


class QQAutoTodoWorker:
    """Orchestrates incremental QQ message scanning, noise filtering, and AI todo extraction."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        store: TodoStore | None = None,
        *,
        source_manager: QQSourceManager | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.config = config if isinstance(config, dict) else load_config()
        self.store = store if store is not None else TodoStore()
        self.source_manager = source_manager or QQSourceManager(self.config)
        self.llm_client = llm_client or LLMClient(self.config)

    def _compute_since_ts(self, lookback_hours: float | None = None) -> int:
        sync_cfg = self.config.get("sync") or {}
        hours = float(
            lookback_hours
            if lookback_hours is not None
            else (sync_cfg.get("lookback_hours") or 24)
        )
        now_ts = int(time.time())
        fallback_since = max(0, now_ts - int(hours * 3600))
        if lookback_hours is not None:
            return fallback_since
        try:
            watermark = int(self.store.get_sync_meta("last_message_ts", "0") or 0)
        except ValueError:
            watermark = 0
        if watermark > 0:
            # Small 60s overlap to avoid boundary misses; deduplication handles repeats cleanly
            return max(fallback_since, watermark - 60)
        return fallback_since

    def _find_related_open_tasks(
        self,
        chat_name: str,
        group_id: str,
        open_tasks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        norm_chat = _normalize_entity(chat_name)
        norm_gid = _normalize_entity(group_id)
        matched: list[dict[str, Any]] = []
        for task in open_tasks:
            src_norm = _normalize_entity(task.get("source_chat") or "")
            title_norm = _normalize_entity(task.get("title") or "")
            if src_norm and (
                (norm_chat and (src_norm == norm_chat or src_norm in norm_chat or norm_chat in src_norm))
                or (norm_gid and norm_gid in src_norm)
            ):
                matched.append(task)
            elif norm_chat and len(norm_chat) >= 2 and norm_chat in title_norm:
                matched.append(task)
        return matched[:8]

    def run_once(
        self,
        lookback_hours: float | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Run one full scan -> noise filter -> LLM extract -> TodoStore commit cycle."""
        t0 = time.perf_counter()
        since_ts = self._compute_since_ts(lookback_hours=lookback_hours)

        try:
            messages, source_meta = self.source_manager.fetch_recent_messages(since_ts=since_ts)
        except Exception as exc:
            return {
                "ok": False,
                "source_mode": self.source_manager.mode,
                "fetched_count": 0,
                "filtered_noise_count": 0,
                "groups_evaluated": 0,
                "added_count": 0,
                "completed_count": 0,
                "added_tasks": [],
                "completed_ids": [],
                "dry_run": dry_run,
                "error": str(exc),
                "message": f"读取 QQ 消息失败：{exc}",
            }

        source_mode = str(source_meta.get("source_mode") or "qq_local_db")
        filtered_noise_count = 0
        grouped: dict[tuple[str, str, str], list[QQMessage]] = defaultdict(list)
        max_msg_ts = 0

        for msg in messages:
            if msg.timestamp > max_msg_ts:
                max_msg_ts = msg.timestamp
            if is_noise_message(msg.text):
                filtered_noise_count += 1
                continue
            key = (msg.chat_type, msg.group_id, msg.group_name or msg.group_id or "QQ群")
            grouped[key].append(msg)

        existing_all = self.store.list_tasks(include_done=True)
        pending_tasks = [t for t in existing_all if t["status"] != "done"]
        done_tasks = [t for t in existing_all if t["status"] == "done"]
        pending_titles = [t["title"] for t in pending_tasks]
        done_titles = [t["title"] for t in done_tasks]

        auto_complete = bool((self.config.get("sync") or {}).get("auto_complete_from_chat", True))
        groups_evaluated = 0
        added_tasks: list[dict[str, Any]] = []
        completed_ids: list[int] = []
        llm_errors: list[str] = []

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        for (chat_type, group_id, group_name), chat_msgs in grouped.items():
            # Require at least one actionable signal (or substantive private question)
            has_signal = any(STRONG_SIGNAL_RE.search(m.text) for m in chat_msgs)
            if not has_signal and chat_type == "private":
                has_signal = any(
                    (not m.is_self) and any(tok in m.text for tok in ("?", "？", "帮", "请", "求"))
                    for m in chat_msgs
                )
            if not has_signal:
                filtered_noise_count += len(chat_msgs)
                continue

            groups_evaluated += 1
            digest_lines = [_format_msg_line(m) for m in chat_msgs[-28:]]
            digest_body = "\n".join(digest_lines)
            if len(digest_body) > 3600:
                digest_body = digest_body[-3600:]
            chat_kind = "群聊" if chat_type == "group" else "私聊"

            existing_block = (
                "\n".join(f"- {t}" for t in pending_titles[:30])
                if pending_titles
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
                f"会话名称：{group_name}（{chat_kind}）\n"
                f"过滤水群后的最新消息：\n{digest_body}\n\n"
                '请输出严格 JSON：{"tasks": [{"title": "...", "detail": "...", "due_text": "...", "priority": "high|medium|low", "category": "..."}]}。'
            )

            try:
                parsed = self.llm_client.chat_json(
                    EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.05,
                    max_tokens=900,
                    ollama_format=TODO_JSON_SCHEMA,
                )
            except Exception as exc:
                llm_errors.append(f"{group_name}: {exc}")
                continue

            raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else []
            for item in raw_tasks if isinstance(raw_tasks, list) else []:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                detail = str(item.get("detail") or "").strip()
                due_text = str(item.get("due_text") or item.get("deadline") or "").strip()
                priority = str(item.get("priority") or "medium").strip().lower()
                category = str(item.get("category") or "QQ 群通知").strip() or "QQ 群通知"

                if dry_run:
                    added_tasks.append(
                        {
                            "title": title,
                            "detail": detail,
                            "due_text": due_text,
                            "priority": "medium" if priority == "normal" else priority,
                            "category": category,
                            "source_type": source_mode,
                            "source_chat": group_name,
                        }
                    )
                    pending_titles.append(title)
                else:
                    saved, created = self.store.upsert_ai_task(
                        title=title,
                        detail=detail,
                        priority=priority,
                        due_text=due_text,
                        category=category,
                        source_type=source_mode,
                        source_chat=group_name,
                        source_msg_id=chat_msgs[-1].msg_id,
                    )
                    if created:
                        added_tasks.append(saved)
                        pending_titles.append(saved["title"])

            # Optional conservative auto-completion audit
            if auto_complete and pending_tasks and any(
                COMPLETION_SIGNAL_RE.search(m.text) for m in chat_msgs
            ):
                related = self._find_related_open_tasks(group_name, group_id, pending_tasks)
                if related:
                    allowed_ids = {int(t["id"]) for t in related}
                    task_lines = "\n".join(
                        f"- id={t['id']} | {t['title']} | 截止={t['due_text'] or '无'}"
                        for t in related
                    )
                    comp_prompt = (
                        f"会话：{group_name}（{chat_kind}）\n"
                        f"相关未完成待办：\n{task_lines}\n\n"
                        f"最新聊天记录：\n{digest_body}\n\n"
                        '如存在明确完成或取消证据，返回 {"completed": [{"id": 123, "reason": "..."}]}，否则返回 {"completed": []}。'
                    )
                    try:
                        comp_res = self.llm_client.chat_json(
                            COMPLETION_SYSTEM_PROMPT,
                            comp_prompt,
                            temperature=0.0,
                            max_tokens=400,
                            ollama_format=COMPLETION_JSON_SCHEMA,
                        )
                    except Exception:
                        comp_res = {}
                    raw_comp = comp_res.get("completed") if isinstance(comp_res, dict) else []
                    for citem in raw_comp if isinstance(raw_comp, list) else []:
                        if not isinstance(citem, dict):
                            continue
                        try:
                            cid = int(citem.get("id"))
                        except (TypeError, ValueError):
                            continue
                        if cid not in allowed_ids or cid in completed_ids:
                            continue
                        if not dry_run:
                            updated = self.store.set_task_status(cid, "done")
                            if updated is not None:
                                completed_ids.append(cid)
                        else:
                            completed_ids.append(cid)

        if not dry_run:
            try:
                prev_noise = int(self.store.get_sync_meta("filtered_noise_count", "0") or 0)
            except ValueError:
                prev_noise = 0
            self.store.set_sync_meta("filtered_noise_count", prev_noise + filtered_noise_count)
            self.store.set_sync_meta("last_sync_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            self.store.set_sync_meta("last_source_mode", source_mode)
            if max_msg_ts > 0:
                self.store.set_sync_meta("last_message_ts", max_msg_ts)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        ok = not (llm_errors and groups_evaluated > 0 and len(llm_errors) == groups_evaluated)
        summary = (
            f"扫描完成：拉取 {len(messages)} 条消息，过滤 {filtered_noise_count} 条水群噪音，"
            f"提炼 {len(added_tasks)} 条新待办，自动画勾 {len(completed_ids)} 条（耗时 {elapsed_ms} ms）。"
        )
        if llm_errors:
            summary += f" 部分群组 AI 调用失败：{'; '.join(llm_errors[:2])}"

        return {
            "ok": ok,
            "source_mode": source_mode,
            "fetched_count": len(messages),
            "filtered_noise_count": filtered_noise_count,
            "groups_evaluated": groups_evaluated,
            "added_count": len(added_tasks),
            "completed_count": len(completed_ids),
            "added_tasks": added_tasks,
            "completed_ids": completed_ids,
            "llm_errors": llm_errors,
            "elapsed_ms": elapsed_ms,
            "dry_run": dry_run,
            "message": summary,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QQ 待办助手自动巡检后台 Worker")
    parser.add_argument("--once", action="store_true", help="仅执行一次扫描并退出")
    parser.add_argument("--dry-run", action="store_true", help="演练模式（不写入数据库）")
    parser.add_argument("--lookback-hours", type=float, default=None, help="回溯小时数")
    parser.add_argument("--interval-minutes", type=int, default=None, help="循环巡检间隔（分钟）")
    args = parser.parse_args(argv)

    cfg = load_config()
    worker = QQAutoTodoWorker(config=cfg)

    if args.once:
        res = worker.run_once(lookback_hours=args.lookback_hours, dry_run=args.dry_run)
        print(res.get("message", ""))
        return 0 if res.get("ok") else 1

    interval_min = max(
        1,
        int(args.interval_minutes or (cfg.get("sync") or {}).get("interval_minutes") or 15),
    )
    print(f"[qq-todo-studio] 自动巡检已启动：每 {interval_min} 分钟巡检一次 QQ 群聊（Ctrl+C 停止）")
    try:
        while True:
            worker.config = load_config()
            worker.source_manager = QQSourceManager(worker.config)
            worker.llm_client = LLMClient(worker.config)
            res = worker.run_once(lookback_hours=args.lookback_hours, dry_run=args.dry_run)
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[{ts}] {res.get('message', '')}")
            time.sleep(interval_min * 60)
    except KeyboardInterrupt:
        print("\n[qq-todo-studio] 自动巡检已停止。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
