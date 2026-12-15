"""Standalone Offline AI Auto-Todo Worker (Ollama / DeepSeek / OpenAI-compatible).

Runs independently in the background every N minutes (default: 60m, quiet 23:00-06:00):
1. Checks local wechat-cli (http://127.0.0.1:5200) and pulls ONLY incremental new messages
   with accurate `isSelf` speaker roles (`[我]` vs `[对方: xxx]`).
2. Applies deterministic noise filtering (skips ads, stickers, pure banter, essay floods).
3. Sends each candidate conversation individually to the configured LLM (local Ollama,
   LM Studio / vLLM, DeepSeek API, or custom OpenAI-compatible API) using strict JSON
   structured output and `keep_alive: "30s"` so local VRAM is freed right after each cycle.
4. Deduplicates and commits curated to-dos directly to ~/.wechat-agent-bridge/inbox.db
   without reopening `status='done'` tasks.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import DATA_DIR, ensure_data_dirs
from .hourly_todo_runner import (
    AGENT_WATERMARKS_PATH,
    PENDING_WATERMARKS_PATH,
    commit_reviewed_todos,
    pull_new_messages_for_review,
)
from .llm_client import (
    chat_json_completion,
    normalize_openai_chat_url,
    resolve_llm_settings,
    strip_thinking_blocks,
)
from .storage import InboxStore

WORKER_CONFIG_PATH = DATA_DIR / "auto_worker.json"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:7b"
DEFAULT_OLLAMA_MODELS_DIR = ""
DEFAULT_RUNTIME_DIR = str(DATA_DIR / "runtime")
DEFAULT_INTERVAL_MINUTES = 60
DEFAULT_QUIET_HOURS_START = 23
DEFAULT_QUIET_HOURS_END = 6
DEFAULT_DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_WECHAT_URL = "http://127.0.0.1:5200"

# Strong actionability keywords (personal appointments + school/work/deadlines/meetings/mentions)
STRONG_SIGNAL_RE = re.compile(
    r"(@所有人|@全体|约定|约个|约好|见面|晚上见|明天见|几点|[一二三四五六七八九十两\d]+点|"
    r"远程|安装|帮忙|帮你|给你|发你|发给|联系|审批|请假|"
    r"作业|截止|ddl|DDL|考试|月考|期中|期末|测验|自测|签到|考勤|调课|补课|停课|"
    r"提交|上交|打印|报告|论文|PPT|ppt|汇报|答辩|presentation|开会|会议|讨论会|讲座|辅导|"
    r"报名|接龙|招募|复习|预习|实验|必修|选修|学分|通知|公告|务必|必须|记得|"
    r"上午|中午|下午|晚上|今晚|明晚|明天|后天|本周|下周|周[一二三四五六日天]|星期[一二三四五六日天]|"
    r"\d{1,2}月\d{1,2}日|\d{1,2}[:：]\d{2}|\[文件\])",
    re.IGNORECASE,
)

# Noise-only messages to strip before evaluating a conversation
NOISE_LINE_RE = re.compile(
    r"^(\[[^\]]{1,12}\]\s*)+$|^(ok|okk|okok|好的|好滴|收到|谢谢|感谢|嗯|嗯嗯|哈哈+|呵+|行|行吧|可以|对|是的|哦|哦哦|[？?！!。，,\.]+)$",
    re.IGNORECASE,
)

AD_SENDER_KEYWORDS = ("优惠券", "福利官", "客服", "商城", "秒杀", "返现", "点单", "会员日")

# Signals indicating a previously tracked task may now be finished, resolved, or cancelled
COMPLETION_SIGNAL_RE = re.compile(
    r"(已交|交了|交完|交上去|已提交|提交了|发你了|发过去了|已发|已转|转账|收到转账|收到了|已收到|"
    r"搞定|弄好了|做好了|办好了|完成了|已完成|解决了|修好了|已登录|拿到了|取到了|已还|还给你|"
    r"算了|算了吧|真没事|不用了|不用啦|取消了|先停|先不续|改天再续|之后再续|已续费|续好了|"
    r"已报名|已打卡|已核对|已修改|已改名|开好了|发票发|已开票|已发送)",
    re.IGNORECASE,
)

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

COMPLETION_SYSTEM_PROMPT = """你是一个极其严谨的中文待办核对助手。给你一个微信会话的最新消息，以及与该会话可能相关的「未完成待办列表」。
聊天记录中每条消息都已基于真实发件人准确标注了角色：`[我]` 表示本人发送，`[对方: 姓名]` 表示他人发送，请严格区分发言者身份。
你的唯一任务是判断：最新消息中是否有【明确、直接的证据】表明其中某条待办已经完成、已沟通结清、或对方已取消/暂缓不再需要执行。

严格规则（宁漏勿误）：
1. 只有当最新聊天直接指向该待办内容，且确认已经办完、已交付/已发送/已提交、或双方达成「算了/不用了/取消」等结清结论时，才把该条目的 id 放入 completed。
2. 如果只是闲聊无关话题、只是约定「明天/之后再办」、或者仅是群里其他人（`[对方: ...]`）完成了而非 `[我]` 完成，绝对不要勾选！
3. 只能输出「未完成待办列表」中给出的整数 id，并用 15~45 字写清聊天证据 reason。没有任何确凿证据时返回 {"completed": []}。"""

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
                    "deadline": {"type": "string"},
                    "priority": {"type": "string", "enum": ["high", "normal", "low"]},
                },
                "required": ["title", "detail", "deadline", "priority"],
            },
        }
    },
    "required": ["tasks"],
}

SYSTEM_PROMPT = """你是一个精准的中文个人待办提炼助手。从单个微信会话的最新消息中，提炼需要「我」亲自去办、参加、赴约或记住截止时间的事项。
聊天记录中每条消息均已根据真实发件人标注角色：`[我]` 代表本人发出的消息，`[对方: 姓名]` 代表对方发出的消息，请严格区分谁提出要求、谁做出承诺、谁已经回复完成。

必须提炼的三类事项：
1. 【个人约定与承诺】私聊或群聊中，`[我]` 与 `[对方: ...]` 约定了时间见面、远程协助/安装、办事、开会、吃饭，或 `[我]` 答应给对方发资料/帮忙处理某事，或 `[对方: ...]` 明确向 `[我]` 发起待办请求且 `[我]` 尚未办完。
2. 【学习/课程/工作通知】课程作业、考试/月考、调课、上课签到、小组汇报/讨论会、老师或同学明确要求 `[我]` 提交/打印/下载/审批/回复的事项。
3. 【可选校园活动/讲座通知】校园讲座、读书分享会、社团/志愿报名等非强制活动通知：若对本人有参考价值，必须保留为 `priority="low"`，且标题统一以 `[活动通知/可选] ` 开头，绝不要标成 `high`。

必须严格遵守的红线与噪音过滤：
- 严禁重复输出「已有未完成待办」中已存在的事项，更**严禁重开或再次输出「已完成待办」列表里的任何事项**！
- 忽略纯闲聊吐槽、表情包、转发短视频/新闻/播客、广告优惠券、物业维修或失物招领、别人之间的换班请假、以及 `[我]` 已经彻底办完结清的事情。
- 只提炼待办 JSON，不生成额外回复文本。

输出示例：
- 输入私聊含 `[对方: 小明]: 周六下午三点半怎么样`、`[我]: 可以，提前下个远程工具` -> {"tasks":[{"title":"周六15:30远程帮小明安装配置","detail":"已约定周六下午三点半远程协助安装配置","deadline":"周六 15:30","priority":"high"}]}
- 输入群聊含 `[对方: 社团]: 周二17:00举办秋季读书分享会，欢迎扫码报名` -> {"tasks":[{"title":"[活动通知/可选] 秋季读书分享会报名","detail":"群通知校园分享会，可按需自愿报名","deadline":"周二 17:00","priority":"low"}]}
- 输入群聊含 `[对方: 同学A]: 食堂鸡排好吃`、`[对方: 宿管]: 走廊灯泡维修通知` -> {"tasks":[]}

字段要求：title 简洁明确（10~36字）；detail 补充关键人名/时间/地点/工具；deadline 必须严格忠实原文时间（严禁编造或套用示例时间，原文写八点半就写20:30，无明确时间则""）；遇到比赛、报名、提交、考试等带截止日期事项时，务必输出标准最终截止时间 `YYYY-MM-DD HH:MM` 或 `YYYY-MM-DD` 以便 `lead_time.py` 自动提前 3–7 天置顶预警；priority 仅限 high / normal / low。无真实事项时返回 {"tasks": []}。"""


def load_or_create_worker_config(
    config_path: Path = WORKER_CONFIG_PATH,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_data_dirs()
    defaults: dict[str, Any] = {
        "enabled": True,
        "backend": "ollama",
        "model": DEFAULT_OLLAMA_MODEL,
        "ollama_url": DEFAULT_OLLAMA_URL,
        "keep_alive": "30s",
        "interval_minutes": DEFAULT_INTERVAL_MINUTES,
        "quiet_hours_start": DEFAULT_QUIET_HOURS_START,
        "quiet_hours_end": DEFAULT_QUIET_HOURS_END,
        "draft_reply_enabled": False,
        "ollama_models_dir": DEFAULT_OLLAMA_MODELS_DIR,
        "runtime_dir": DEFAULT_RUNTIME_DIR,
        "max_sessions": 25,
        "wechat_url": DEFAULT_WECHAT_URL,
        "deepseek_url": DEFAULT_DEEPSEEK_URL,
        "deepseek_model": DEFAULT_DEEPSEEK_MODEL,
        "deepseek_api_key": "",
        "api_base_url": "",
        "api_key": "",
        "api_model": "",
    }
    data = dict(defaults)
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                data[k] = v
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def is_local_patrol_disabled(config: dict[str, Any] | None) -> bool:
    """Return True when local/API patrol (Ollama/DeepSeek/OpenAI-compatible) is disabled or delegated to Swarm."""
    if not isinstance(config, dict):
        return False
    if config.get("enabled") is False:
        return True
    backend = str(config.get("backend") or "ollama").strip().lower()
    return backend in ("swarm", "disabled", "none")


def is_in_quiet_hours(
    config: dict[str, Any] | None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Return (is_quiet, reason) when current local hour falls inside quiet_hours_start..quiet_hours_end.

    Supports cross-midnight windows such as 23..6 (23:00-05:59 quiet, 06:00-22:59 active).
    If quiet_hours_start or quiet_hours_end is not set in `config`, returns (False, "").
    """
    if not isinstance(config, dict):
        return False, ""
    raw_start = config.get("quiet_hours_start")
    raw_end = config.get("quiet_hours_end")
    if raw_start is None or raw_end is None or raw_start == "" or raw_end == "":
        return False, ""
    try:
        start_h = int(raw_start) % 24
        end_h = int(raw_end) % 24
    except (TypeError, ValueError):
        return False, ""
    if start_h == end_h:
        return False, ""
    current = now or datetime.now()
    hour = current.hour
    if start_h > end_h:
        in_quiet = hour >= start_h or hour < end_h
    else:
        in_quiet = start_h <= hour < end_h
    if in_quiet:
        return True, f"夜间静默时段（{start_h:02d}:00–{end_h:02d}:00，当前 {current.strftime('%H:%M')}），本轮跳过本地巡检"
    return False, ""


def format_message_role_label(msg: dict[str, Any]) -> tuple[bool, str]:
    """Normalize speaker role using 5200 `isSelf`/`is_self` so local models never mix roles."""
    is_self_raw = msg.get("isSelf") if "isSelf" in msg else msg.get("is_self")
    sender = str(msg.get("sender") or "").strip()
    if is_self_raw is True or sender in ("我", "[我]"):
        return True, "[我]"
    other_name = sender if sender and sender not in ("[对方]", "对方") else "对方"
    if other_name.startswith("[对方:") and other_name.endswith("]"):
        return False, other_name
    return False, f"[对方: {other_name}]"


def _build_ollama_subprocess_env(
    ollama_models_dir: str = "",
    runtime_dir: str = "",
) -> dict[str, str]:
    """Build subprocess env honoring optional custom Ollama models & runtime temp directory."""
    env = os.environ.copy()
    models_dir = str(ollama_models_dir or env.get("OLLAMA_MODELS") or DEFAULT_OLLAMA_MODELS_DIR).strip()
    if models_dir:
        env["OLLAMA_MODELS"] = models_dir
    rt_dir = str(runtime_dir or DEFAULT_RUNTIME_DIR).strip()
    if rt_dir:
        tmp_dir = Path(rt_dir) / "tmp"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        env["TMP"] = str(tmp_dir)
        env["TEMP"] = str(tmp_dir)
    return env


class PatrolFileLock:
    """Cross-process non-blocking file lock shared by desktop app and background patrol worker."""

    def __init__(self, lock_path: Path | None) -> None:
        self.lock_path = Path(lock_path) if lock_path else None
        self._fh: Any | None = None
        self.acquired = False

    def acquire(self) -> bool:
        if self.lock_path is None:
            self.acquired = True
            return True
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                if fh.tell() == 0 and self.lock_path.stat().st_size == 0:
                    fh.write(b" ")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fh.seek(0)
            fh.truncate()
            meta = json.dumps(
                {"pid": os.getpid(), "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                ensure_ascii=False,
            )
            fh.write((meta + "\n").encode("utf-8"))
            fh.flush()
            self._fh = fh
            self.acquired = True
            return True
        except OSError:
            try:
                fh.close()
            except OSError:
                pass
            self._fh = None
            self.acquired = False
            return False

    def release(self) -> None:
        if self._fh is None:
            self.acquired = False
            return
        fh = self._fh
        self._fh = None
        self.acquired = False
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                fh.close()
            except OSError:
                pass

    def __enter__(self) -> PatrolFileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


def _write_runtime_patrol_record(config: dict[str, Any], result: dict[str, Any]) -> None:
    """Persist cycle snapshot & compact rotated log inside runtime_dir/logs."""
    runtime_dir = str(config.get("runtime_dir") or "").strip()
    if not runtime_dir:
        return
    try:
        logs_dir = Path(runtime_dir) / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        snapshot = {
            "timestamp": now_str,
            "ok": bool(result.get("ok")),
            "skipped": bool(result.get("skipped", False)),
            "skip_code": str(result.get("skip_code") or ""),
            "reason": str(result.get("reason") or ""),
            "error": str(result.get("error") or ""),
            "model": str(config.get("model") or ""),
            "backend": str(config.get("backend") or ""),
            "draft_reply_enabled": bool(config.get("draft_reply_enabled", False)),
            "drafts_created": int(result.get("drafts_created", 0) or 0),
            "added_count": int(result.get("added_count", 0) or 0),
            "completed_count": int(result.get("completed_count", 0) or 0),
            "candidates_sent_to_llm": int(result.get("candidates_sent_to_llm", 0) or 0),
            "total_new_messages": int(result.get("total_new_messages", 0) or 0),
            "summary": str(((result.get("log") or {}).get("summary")) or result.get("reason") or result.get("error") or ""),
        }
        status_path = logs_dir / "last_cycle_status.json"
        tmp_status = logs_dir / f"last_cycle_status.{os.getpid()}.tmp"
        tmp_status.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_status, status_path)

        log_file = logs_dir / "patrol_cycles.log"
        if log_file.is_file() and log_file.stat().st_size > 5 * 1024 * 1024:
            backup = logs_dir / "patrol_cycles.log.1"
            os.replace(log_file, backup)
        tag = "SKIP" if snapshot["skipped"] else ("OK" if snapshot["ok"] else "ERR")
        line = (
            f"[{now_str}] {tag} | model={snapshot['model']} | added={snapshot['added_count']} | "
            f"done={snapshot['completed_count']} | drafts={snapshot['drafts_created']} | {snapshot['summary']}\n"
        )
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_ad_or_ignored_conversation(conv: dict[str, Any]) -> bool:
    talker = str(conv.get("talker") or "").strip().lower()
    name = str(conv.get("name") or "").strip()
    if talker.endswith("@openim") or talker.startswith("gh_"):
        return True
    if any(k in name for k in AD_SENDER_KEYWORDS):
        return True
    return False


def compact_conversation_for_llm(conv: dict[str, Any]) -> tuple[bool, str]:
    """Deterministically pre-filter a conversation and format a compact digest for small LLMs.

    Returns (should_send_to_llm, formatted_text).
    """
    if is_ad_or_ignored_conversation(conv):
        return False, ""

    name = str(conv.get("name") or conv.get("talker") or "未知会话").strip()
    is_group = bool(conv.get("is_group", False))
    msgs = conv.get("messages") or []
    if not msgs:
        return False, ""

    # Compress homework-submission floods (e.g. classmates posting long essays starting with "作业")
    hw_msgs = [m for m in msgs if re.match(r"^\s*作业\s*[:：]", str(m.get("text") or ""))]
    non_hw_msgs = [m for m in msgs if m not in hw_msgs]

    lines: list[str] = []
    has_strong_signal = False

    if len(hw_msgs) >= 3:
        self_submitted = any(format_message_role_label(m)[0] for m in hw_msgs)
        has_strong_signal = not self_submitted
        lines.append(
            f"[系统摘要] 群内有 {len(hw_msgs)} 条同学提交的「作业：...」长文本，本人(我)在此批消息中是否已提交: {'是' if self_submitted else '否'}"
        )
        candidate_msgs = non_hw_msgs
    else:
        candidate_msgs = msgs

    meaningful_non_self = 0
    for m in candidate_msgs:
        is_self, role_label = format_message_role_label(m)
        raw = str(m.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
        if not raw:
            continue
        if raw.startswith("[视频号直播]") or raw.startswith("[服务通知] 当前微信版本不支持"):
            continue
        if NOISE_LINE_RE.match(raw):
            continue
        if any(ad in raw for ad in ("返现 ¥", "立即购买", "免单券", "官方点单小程序")):
            continue

        if STRONG_SIGNAL_RE.search(raw):
            has_strong_signal = True
        if not is_self:
            meaningful_non_self += 1

        clipped = raw[:240] + ("…" if len(raw) > 240 else "")
        ts = str(m.get("t") or "").strip()
        lines.append(f"[{ts}] {role_label}: {clipped}")

    if not lines:
        return False, ""

    # Private 1-on-1 message from someone else with substantive text or question -> evaluate
    if not is_group and meaningful_non_self > 0:
        joined = " ".join(lines)
        if "?" in joined or "？" in joined or "求" in joined or "帮" in joined or "请" in joined or has_strong_signal:
            has_strong_signal = True

    if not has_strong_signal:
        return False, ""

    # Keep total context crisp for local 7B models (last 24 informative lines, <= 3200 chars)
    selected = lines[-24:]
    body = "\n".join(selected)
    if len(body) > 3200:
        body = body[-3200:]
    conv_type = "群聊" if is_group else "私聊"
    header = f"会话名称：{name}（{conv_type}）\n最新消息（已按真实发件人标明 [我] 与 [对方: ...]）："
    return True, f"{header}\n{body}"


def ensure_ollama_running(
    ollama_url: str = DEFAULT_OLLAMA_URL,
    wait_sec: float = 12.0,
    *,
    ollama_models_dir: str = "",
    runtime_dir: str = "",
) -> bool:
    opener = _no_proxy_opener()
    tags_url = f"{ollama_url.rstrip('/')}/api/tags"
    try:
        with opener.open(tags_url, timeout=3) as resp:
            if resp.status == 200:
                return True
    except Exception:
        pass

    ollama_bin = shutil.which("ollama")
    if not ollama_bin:
        for candidate in (
            Path("/opt/homebrew/bin/ollama"),
            Path("/usr/local/bin/ollama"),
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path.home() / "AppData/Local/Programs/Ollama/ollama.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe",
        ):
            if candidate.is_file():
                ollama_bin = str(candidate)
                break
    if not ollama_bin:
        return False

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = _build_ollama_subprocess_env(
        ollama_models_dir=ollama_models_dir,
        runtime_dir=runtime_dir,
    )
    try:
        subprocess.Popen(
            [ollama_bin, "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
    except Exception:
        return False

    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        time.sleep(0.8)
        try:
            with opener.open(tags_url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            continue
    return False


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = strip_thinking_blocks(raw_text)
    if not text:
        return {"tasks": []}
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"tasks": parsed}
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {"tasks": []}


def call_ollama_extract(
    conv_digest: str,
    existing_titles: list[str],
    *,
    done_titles: list[str] | None = None,
    model: str = DEFAULT_OLLAMA_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    keep_alive: str = "30s",
    timeout_sec: float = 90.0,
) -> list[dict[str, Any]]:
    existing_block = (
        "\n".join(f"- {t}" for t in existing_titles[:25])
        if existing_titles
        else "（当前无未完成待办）"
    )
    done_block = (
        "\n".join(f"- {t}" for t in (done_titles or [])[:25])
        if done_titles
        else "（无）"
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    user_msg = (
        f"当前时间：{now_str}\n"
        f"已有未完成待办列表（请勿重复输出以下内容）：\n{existing_block}\n\n"
        f"已完成待办列表（用户已打勾，严禁重开或再次提醒）：\n{done_block}\n\n"
        f"{conv_digest}\n\n"
        "请只输出严格 JSON：{\"tasks\": [{\"title\": \"...\", \"detail\": \"...\", \"deadline\": \"...\", \"priority\": \"high|normal|low\"}]}。"
        "不要生成微信回复草稿。如无需要「我」赴约或执行的真实事项，返回 {\"tasks\": []}。"
    )
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": keep_alive,
        "format": TODO_JSON_SCHEMA,
        "options": {
            "temperature": 0.1,
            "num_predict": 512,
            "num_ctx": 4096,
        },
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    }
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = _no_proxy_opener()
    with opener.open(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    content = str(((data.get("message") or {}).get("content")) or "")
    parsed = _extract_json_object(content)
    tasks = parsed.get("tasks") or []
    return [t for t in tasks if isinstance(t, dict)]


def call_deepseek_extract(
    conv_digest: str,
    existing_titles: list[str],
    *,
    done_titles: list[str] | None = None,
    api_key: str,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    api_url: str = DEFAULT_DEEPSEEK_URL,
    timeout_sec: float = 45.0,
) -> list[dict[str, Any]]:
    existing_block = (
        "\n".join(f"- {t}" for t in existing_titles[:30])
        if existing_titles
        else "（当前无待办）"
    )
    done_block = (
        "\n".join(f"- {t}" for t in (done_titles or [])[:25])
        if done_titles
        else "（无）"
    )
    user_msg = (
        f"已有未完成待办列表（请勿重复输出）：\n{existing_block}\n\n"
        f"已完成待办列表（严禁重开）：\n{done_block}\n\n"
        f"{conv_digest}\n\n"
        "严格返回 JSON 对象 {\"tasks\": [{\"title\": \"...\", \"detail\": \"...\", \"deadline\": \"...\", \"priority\": \"high|normal|low\"}]}。不要生成回复草稿。"
    )
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    }
    req = urllib.request.Request(
        normalize_openai_chat_url(api_url),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    choices = data.get("choices") or []
    content = str((((choices[0].get("message") if choices else {}) or {}).get("content")) or "")
    parsed = _extract_json_object(content)
    tasks = parsed.get("tasks") or []
    return [t for t in tasks if isinstance(t, dict)]


def call_openai_compatible_extract(
    conv_digest: str,
    existing_titles: list[str],
    *,
    done_titles: list[str] | None = None,
    settings: dict[str, Any],
    timeout_sec: float | None = None,
) -> list[dict[str, Any]]:
    existing_block = (
        "\n".join(f"- {t}" for t in existing_titles[:30])
        if existing_titles
        else "（当前无待办）"
    )
    done_block = (
        "\n".join(f"- {t}" for t in (done_titles or [])[:25])
        if done_titles
        else "（无）"
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    user_msg = (
        f"当前时间：{now_str}\n"
        f"已有未完成待办列表（请勿重复输出）：\n{existing_block}\n\n"
        f"已完成待办列表（严禁重开）：\n{done_block}\n\n"
        f"{conv_digest}\n\n"
        "严格返回 JSON 对象 {\"tasks\": [{\"title\": \"...\", \"detail\": \"...\", \"deadline\": \"...\", \"priority\": \"high|normal|low\"}]}。不要生成回复草稿。"
    )
    eff = dict(settings)
    if timeout_sec is not None:
        eff["timeout_sec"] = timeout_sec
    parsed = chat_json_completion(
        eff,
        SYSTEM_PROMPT,
        user_msg,
        temperature=0.1,
        max_tokens=1024,
    )
    tasks = parsed.get("tasks") or []
    return [t for t in tasks if isinstance(t, dict)]


def _normalize_entity(text: str) -> str:
    return re.sub(r"[\s·()（）\[\]【】<>《》「」“”\"'_\-]+", "", str(text or "").strip().lower())


def find_related_open_tasks_for_conversation(
    conv: dict[str, Any],
    existing_tasks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Find open tasks strongly associated with this conversation for completion auditing."""
    if is_ad_or_ignored_conversation(conv):
        return []
    conv_name = str(conv.get("name") or "").strip()
    conv_norm = _normalize_entity(conv_name)
    if not conv_norm:
        return []

    matched: list[dict[str, Any]] = []
    for t in existing_tasks:
        if str(t.get("status") or "todo") == "done":
            continue
        tid = t.get("id")
        if not tid:
            continue

        src = str(t.get("source_title") or "")
        owner = str(t.get("owner") or "")
        title = str(t.get("title") or "")
        detail = str(t.get("detail") or "")

        # Build candidate entity tokens from the task
        tokens: set[str] = set()
        for raw in (src, owner):
            if raw and raw not in ("桌面小浮窗", "桌面工作台", "桌面软件添加", "手动添加", "我"):
                for part in re.split(r"[/｜|、,，]", raw):
                    norm = _normalize_entity(part)
                    if norm:
                        tokens.add(norm)
        for qm in re.findall(r"[「《“]([^」》”]{1,24})[」》”]", f"{title} {detail}"):
            norm = _normalize_entity(qm)
            if norm:
                tokens.add(norm)

        hit = False
        for tok in tokens:
            if tok == conv_norm:
                hit = True
                break
            if len(tok) >= 2 and len(conv_norm) >= 2 and (tok in conv_norm or conv_norm in tok):
                hit = True
                break
        if not hit and len(conv_norm) >= 2 and conv_norm not in ("微信", "群聊", "通知", "官方"):
            if conv_norm in _normalize_entity(title):
                hit = True
        if hit:
            matched.append(t)
    return matched[:6]


def format_conversation_for_completion_check(conv: dict[str, Any]) -> str:
    name = str(conv.get("name") or conv.get("talker") or "未知会话").strip()
    kind = "群聊" if conv.get("is_group") else "私聊"
    lines: list[str] = []
    for m in (conv.get("messages") or [])[-16:]:
        txt = " ".join(str(m.get("text") or "").split()).strip()
        if not txt:
            continue
        t_str = str(m.get("t") or "")
        _, role_label = format_message_role_label(m)
        prefix = f"[{t_str}] " if t_str else ""
        lines.append(f"{prefix}{role_label}: {txt[:180]}")
    return f"会话：{name}（{kind}）\n" + "\n".join(lines)


def _validate_completion_items(raw_items: Any, related_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    allowed_ids = {int(t["id"]) for t in related_tasks if t.get("id")}
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    if not isinstance(raw_items, list):
        return out
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            tid = int(item.get("id") or 0)
        except (TypeError, ValueError):
            continue
        reason = " ".join(str(item.get("reason") or "").split()).strip()
        if tid in allowed_ids and tid not in seen and reason:
            seen.add(tid)
            out.append({"id": tid, "reason": reason[:120]})
    return out


def call_ollama_check_completions(
    conv_digest: str,
    related_tasks: list[dict[str, Any]],
    *,
    model: str = DEFAULT_OLLAMA_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    keep_alive: str = "30s",
    timeout_sec: float = 75.0,
) -> list[dict[str, Any]]:
    tasks_block = "\n".join(
        f"- id={t['id']} | 标题={t.get('title','')} | 截止={t.get('deadline','')} | 详情={str(t.get('detail',''))[:100]}"
        for t in related_tasks
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    user_msg = (
        f"当前时间：{now_str}\n"
        f"与该会话相关的未完成待办列表：\n{tasks_block}\n\n"
        f"最新聊天记录：\n{conv_digest}\n\n"
        "请严格返回 JSON：{\"completed\": [{\"id\": 整数, \"reason\": \"简明聊天证据\"}]}。无确凿证据请返回 {\"completed\": []}。"
    )
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": keep_alive,
        "format": COMPLETION_JSON_SCHEMA,
        "options": {"temperature": 0.05, "num_predict": 320, "num_ctx": 4096},
        "messages": [
            {"role": "system", "content": COMPLETION_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    }
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = _no_proxy_opener()
    with opener.open(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    content = str(((data.get("message") or {}).get("content")) or "")
    parsed = _extract_json_object(content)
    return _validate_completion_items(parsed.get("completed"), related_tasks)


def call_deepseek_check_completions(
    conv_digest: str,
    related_tasks: list[dict[str, Any]],
    *,
    api_key: str,
    model: str = DEFAULT_DEEPSEEK_MODEL,
    api_url: str = DEFAULT_DEEPSEEK_URL,
    timeout_sec: float = 45.0,
) -> list[dict[str, Any]]:
    tasks_block = "\n".join(
        f"- id={t['id']} | 标题={t.get('title','')} | 截止={t.get('deadline','')} | 详情={str(t.get('detail',''))[:100]}"
        for t in related_tasks
    )
    user_msg = (
        f"与该会话相关的未完成待办列表：\n{tasks_block}\n\n"
        f"最新聊天记录：\n{conv_digest}\n\n"
        "严格返回 JSON：{\"completed\": [{\"id\": 整数, \"reason\": \"简明聊天证据\"}]}。"
    )
    payload = {
        "model": model,
        "temperature": 0.05,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": COMPLETION_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    }
    req = urllib.request.Request(
        normalize_openai_chat_url(api_url),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    choices = data.get("choices") or []
    content = str((((choices[0].get("message") if choices else {}) or {}).get("content")) or "")
    parsed = _extract_json_object(content)
    return _validate_completion_items(parsed.get("completed"), related_tasks)


def call_openai_compatible_check_completions(
    conv_digest: str,
    related_tasks: list[dict[str, Any]],
    *,
    settings: dict[str, Any],
    timeout_sec: float | None = None,
) -> list[dict[str, Any]]:
    tasks_block = "\n".join(
        f"- id={t['id']} | 标题={t.get('title','')} | 截止={t.get('deadline','')} | 详情={str(t.get('detail',''))[:100]}"
        for t in related_tasks
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    user_msg = (
        f"当前时间：{now_str}\n"
        f"与该会话相关的未完成待办列表：\n{tasks_block}\n\n"
        f"最新聊天记录：\n{conv_digest}\n\n"
        "严格返回 JSON：{\"completed\": [{\"id\": 整数, \"reason\": \"简明聊天证据\"}]}。"
    )
    eff = dict(settings)
    if timeout_sec is not None:
        eff["timeout_sec"] = timeout_sec
    parsed = chat_json_completion(
        eff,
        COMPLETION_SYSTEM_PROMPT,
        user_msg,
        temperature=0.05,
        max_tokens=512,
    )
    return _validate_completion_items(parsed.get("completed"), related_tasks)


_FUZZY_STRIP_RE = re.compile(r"[\s《》【】\[\]()（）:：,，。！？!?·\-_]+")
_FUZZY_INDEX_CACHE: dict[int, tuple[int, str, str, set[str], list[tuple[str, int, dict[str, int], frozenset[str]]], list[str], dict[str, list[int]]]] = {}


def _normalize_fuzzy_title(raw: str) -> str:
    return _FUZZY_STRIP_RE.sub("", str(raw or "").lower())


def _char_counts(s: str) -> dict[str, int]:
    d: dict[str, int] = {}
    for ch in s:
        d[ch] = d.get(ch, 0) + 1
    return d


def _get_fuzzy_index(existing_titles: list[str]):
    """Build or reuse a lossless bigram + char-set index for ultra-fast candidate pruning."""
    n = len(existing_titles)
    first = existing_titles[0] if n else ""
    last = existing_titles[-1] if n else ""
    lid = id(existing_titles)
    cached = _FUZZY_INDEX_CACHE.get(lid)
    if cached is not None and cached[0] == n and cached[1] == first and cached[2] == last:
        return cached

    if len(_FUZZY_INDEX_CACHE) > 32:
        _FUZZY_INDEX_CACHE.clear()

    exact_set: set[str] = set()
    entries: list[tuple[str, int, dict[str, int], frozenset[str]]] = []
    short_entries: list[str] = []
    bigram_sets: dict[str, set[int]] = {}

    for old in existing_titles:
        old_clean = _normalize_fuzzy_title(old)
        if not old_clean or old_clean in exact_set:
            continue
        exact_set.add(old_clean)
        olen = len(old_clean)
        if olen < 4:
            short_entries.append(old_clean)
            continue
        idx = len(entries)
        cc = _char_counts(old_clean)
        entries.append((old_clean, olen, cc, frozenset(cc.keys())))
        for i in range(olen - 1):
            bg = old_clean[i : i + 2]
            bucket = bigram_sets.get(bg)
            if bucket is None:
                bigram_sets[bg] = {idx}
            else:
                bucket.add(idx)

    bigram_idx = {bg: list(ids) for bg, ids in bigram_sets.items()}
    entry = (n, first, last, exact_set, entries, short_entries, bigram_idx)
    _FUZZY_INDEX_CACHE[lid] = entry
    return entry


def is_fuzzy_duplicate(title: str, existing_titles: list[str], threshold: float = 0.68) -> bool:
    clean = _normalize_fuzzy_title(title)
    clen = len(clean)
    if clen < 4:
        return True
    if not existing_titles:
        return False

    _, _, _, exact_set, entries, short_entries, bigram_idx = _get_fuzzy_index(existing_titles)
    if clean in exact_set:
        return True

    for sc in short_entries:
        if sc in clean:
            return True

    c_counts = _char_counts(clean)
    c_charset = frozenset(c_counts.keys())
    min_olen = int((clen * threshold) / max(0.01, (2.0 - threshold)))
    max_olen = int((clen * (2.0 - threshold)) / max(0.01, threshold)) + 1
    matcher = difflib.SequenceMatcher(None, clean, "")

    def _matches_entry(idx: int) -> bool:
        old_clean, olen, o_counts, o_charset = entries[idx]
        if clean in old_clean or old_clean in clean:
            return True
        if olen < min_olen or olen > max_olen:
            return False
        denom = clen + olen
        need = threshold * denom
        # Fast unique-char overlap precheck before full multiset sum
        common_chars = c_charset & o_charset
        if not common_chars:
            return False
        overlap = 0
        for ch in common_chars:
            cc = c_counts[ch]
            oc = o_counts[ch]
            overlap += cc if cc < oc else oc
        if (2.0 * overlap) < need:
            return False
        matcher.set_seq2(old_clean)
        return matcher.ratio() >= threshold

    # Lossless two-phase probing:
    # Phase 1: probe candidates sharing the rarest bigrams first for O(1) duplicate hits.
    # Phase 2: scan any remaining candidates with exact length + char-multiset upper bounds
    #          (mathematically guaranteed >= SequenceMatcher.ratio(), so zero false negatives
    #          even for 0-shared-bigram interleaved matches like "abcde" vs "axbxcxdxe").
    seen_ids: set[int] = set()
    if len(entries) > 16:
        postings: list[list[int]] = []
        seen_bg: set[str] = set()
        for i in range(clen - 1):
            bg = clean[i : i + 2]
            if bg in seen_bg:
                continue
            seen_bg.add(bg)
            bucket = bigram_idx.get(bg)
            if bucket is not None:
                postings.append(bucket)
        if postings:
            postings.sort(key=len)
            for bucket in postings:
                for idx in bucket:
                    if idx in seen_ids:
                        continue
                    seen_ids.add(idx)
                    if _matches_entry(idx):
                        return True

    for idx in range(len(entries)):
        if idx in seen_ids:
            continue
        if _matches_entry(idx):
            return True
    return False


def _find_node_binary() -> str:
    from .wechat_db_client import find_node_executable

    return find_node_executable()


def ensure_wechat_cli_running(wechat_url: str = DEFAULT_WECHAT_URL, wait_sec: float = 8.0) -> tuple[bool, bool]:
    """Ensure local wechat-cli (5200) is alive; auto-launch with DEVNULL stdio if down."""
    alive, fresh = _is_wechat_cli_fresh(wechat_url)
    if alive:
        return True, fresh

    project_root = Path(__file__).resolve().parent.parent
    wechat_dir = project_root / "third_party" / "wechat-cli"
    dist_entry = wechat_dir / "dist" / "index.js"
    node_bin = _find_node_binary()
    if not dist_entry.is_file() or not node_bin:
        return False, False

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
        return False, False

    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        time.sleep(0.5)
        alive, fresh = _is_wechat_cli_fresh(wechat_url)
        if alive:
            return True, fresh
    return False, False


def _is_wechat_cli_fresh(wechat_url: str) -> tuple[bool, bool]:
    """Returns (is_alive, recently_refreshed)."""
    opener = _no_proxy_opener()
    try:
        with opener.open(f"{wechat_url.rstrip('/')}/api/health", timeout=4) as r:
            if r.status != 200:
                return False, False
    except Exception:
        return False, False
    try:
        with opener.open(f"{wechat_url.rstrip('/')}/api/last-refresh", timeout=4) as r:
            lr = json.loads(r.read().decode("utf-8", "replace")).get("lastRefresh")
            return True, bool(lr)
    except Exception:
        return True, False


def run_single_cycle(
    config: dict[str, Any],
    *,
    store: InboxStore | None = None,
    watermarks_path: Path = AGENT_WATERMARKS_PATH,
    pending_path: Path = PENDING_WATERMARKS_PATH,
    extractor_fn: Any | None = None,
    completion_checker_fn: Any | None = None,
    force_refresh: bool = False,
    lookback_hours: int = 0,
    now: datetime | None = None,
    ignore_quiet_hours: bool = False,
    lock_path: Path | None = None,
) -> dict[str, Any]:
    draft_reply_enabled = bool(config.get("draft_reply_enabled", False))
    if is_local_patrol_disabled(config):
        res = {
            "ok": True,
            "skipped": True,
            "skip_code": "disabled",
            "reason": "Swarm 托管巡查已接管，本地小模型巡检已关闭",
            "added_count": 0,
            "completed_count": 0,
            "draft_reply_enabled": draft_reply_enabled,
            "drafts_created": 0,
        }
        _write_runtime_patrol_record(config, res)
        return res

    if not ignore_quiet_hours:
        in_quiet, quiet_reason = is_in_quiet_hours(config, now=now)
        if in_quiet:
            res = {
                "ok": True,
                "skipped": True,
                "skip_code": "quiet_hours",
                "reason": quiet_reason,
                "added_count": 0,
                "completed_count": 0,
                "draft_reply_enabled": draft_reply_enabled,
                "drafts_created": 0,
            }
            _write_runtime_patrol_record(config, res)
            return res

    effective_lock_path = lock_path
    if effective_lock_path is None:
        rt_dir = str(config.get("runtime_dir") or "").strip()
        if rt_dir:
            effective_lock_path = Path(rt_dir) / "patrol.lock"

    file_lock = PatrolFileLock(effective_lock_path)
    if not file_lock.acquire():
        res = {
            "ok": True,
            "skipped": True,
            "skip_code": "locked",
            "reason": "另一巡检进程正在运行（patrol.lock 已占用），本轮跳过防撞车",
            "added_count": 0,
            "completed_count": 0,
            "draft_reply_enabled": draft_reply_enabled,
            "drafts_created": 0,
        }
        _write_runtime_patrol_record(config, res)
        return res

    try:
        return _run_single_cycle_unlocked(
            config,
            store=store,
            watermarks_path=watermarks_path,
            pending_path=pending_path,
            extractor_fn=extractor_fn,
            completion_checker_fn=completion_checker_fn,
            force_refresh=force_refresh,
            lookback_hours=lookback_hours,
            draft_reply_enabled=draft_reply_enabled,
        )
    finally:
        file_lock.release()


def _run_single_cycle_unlocked(
    config: dict[str, Any],
    *,
    store: InboxStore | None,
    watermarks_path: Path,
    pending_path: Path,
    extractor_fn: Any | None,
    completion_checker_fn: Any | None,
    force_refresh: bool,
    lookback_hours: int,
    draft_reply_enabled: bool,
) -> dict[str, Any]:
    wechat_url = str(config.get("wechat_url") or DEFAULT_WECHAT_URL)
    llm_settings = resolve_llm_settings(config)
    backend = llm_settings["backend"]
    model = str(config.get("model") or DEFAULT_OLLAMA_MODEL)
    max_sessions = int(config.get("max_sessions") or 25)
    ollama_models_dir = str(config.get("ollama_models_dir") or DEFAULT_OLLAMA_MODELS_DIR)
    runtime_dir = str(config.get("runtime_dir") or "")

    alive, has_auto_refresh = _is_wechat_cli_fresh(wechat_url)
    if not alive:
        alive, has_auto_refresh = ensure_wechat_cli_running(wechat_url, wait_sec=8.0)
    if not alive:
        res = {"ok": False, "error": f"wechat-cli ({wechat_url}) 未运行且自动拉起失败，请检查 5200 端口"}
        _write_runtime_patrol_record(config, res)
        return res

    # Avoid double-decrypt contention when 60s auto-refresh is already active unless force_refresh is requested
    do_refresh = force_refresh or (not has_auto_refresh)
    pull_kwargs: dict[str, Any] = {
        "base_url": wechat_url,
        "max_sessions": max_sessions,
        "do_refresh": do_refresh,
        "watermarks_path": watermarks_path,
        "pending_path": pending_path,
        "store": store,
    }
    if lookback_hours > 0:
        pull_kwargs["lookback_hours"] = lookback_hours
    pulled = pull_new_messages_for_review(**pull_kwargs)
    if not pulled.get("ok"):
        res = {"ok": False, "error": str(pulled.get("error") or "pull failed")}
        _write_runtime_patrol_record(config, res)
        return res

    convs = pulled.get("new_conversations") or []
    existing_tasks = pulled.get("existing_tasks") or []
    open_titles = [
        str(t.get("title") or "")
        for t in existing_tasks
        if t.get("title") and str(t.get("status") or "todo") != "done"
    ]
    done_titles = [
        str(t.get("title") or "")
        for t in existing_tasks
        if t.get("title") and str(t.get("status") or "") == "done"
    ]
    existing_titles = open_titles + done_titles

    # Stage 1: Deterministic pre-filter
    candidates: list[tuple[str, str]] = []
    for conv in convs:
        keep, digest = compact_conversation_for_llm(conv)
        if keep and digest:
            candidates.append((str(conv.get("name") or conv.get("talker") or ""), digest))

    curated: list[dict[str, Any]] = []
    llm_errors: list[str] = []

    if candidates:
        if extractor_fn is None and backend == "ollama":
            if not ensure_ollama_running(
                str(config.get("ollama_url") or DEFAULT_OLLAMA_URL),
                ollama_models_dir=ollama_models_dir,
                runtime_dir=runtime_dir or DEFAULT_RUNTIME_DIR,
            ):
                res = {"ok": False, "error": "本地 Ollama 服务未启动且自动拉起失败"}
                _write_runtime_patrol_record(config, res)
                return res

        seen_titles = list(existing_titles)
        for source_name, digest in candidates:
            try:
                if extractor_fn is not None:
                    raw_items = extractor_fn(digest, seen_titles)
                elif backend == "deepseek":
                    api_key = llm_settings["api_key"]
                    if not api_key:
                        raise RuntimeError("未配置 DeepSeek API Key（请在设置中填写或配置 DEEPSEEK_API_KEY 环境变量）")
                    raw_items = call_deepseek_extract(
                        digest,
                        open_titles,
                        done_titles=done_titles,
                        api_key=api_key,
                        model=llm_settings["model"],
                        api_url=normalize_openai_chat_url(llm_settings["base_url"]),
                        timeout_sec=llm_settings["timeout_sec"],
                    )
                elif backend in ("local_openai", "openai_compatible"):
                    raw_items = call_openai_compatible_extract(
                        digest,
                        open_titles,
                        done_titles=done_titles,
                        settings=llm_settings,
                    )
                else:
                    raw_items = call_ollama_extract(
                        digest,
                        open_titles,
                        done_titles=done_titles,
                        model=model,
                        ollama_url=str(config.get("ollama_url") or DEFAULT_OLLAMA_URL),
                        keep_alive=str(config.get("keep_alive") or "30s"),
                    )
            except Exception as exc:
                llm_errors.append(f"{source_name}: {exc}")
                continue

            for item in raw_items[:3]:
                title = " ".join(str(item.get("title") or "").strip().split())
                if len(title) < 4:
                    continue
                if is_fuzzy_duplicate(title, seen_titles):
                    continue
                prio = str(item.get("priority") or "normal").strip().lower()
                if prio not in ("high", "normal", "low"):
                    prio = "normal"
                if title.startswith("[活动通知/可选]"):
                    prio = "low"
                seen_titles.append(title)
                curated.append(
                    {
                        "title": title[:80],
                        "detail": str(item.get("detail") or "").strip()[:280],
                        "owner": "我",
                        "deadline": str(item.get("deadline") or "").strip()[:40],
                        "priority": prio,
                        "source_title": source_name[:80],
                    }
                )

    # Stage 2: Conservative auto-completion check for open tasks whose chats received resolution signals
    completion_candidates: list[tuple[str, str, list[dict[str, Any]]]] = []
    for conv in convs:
        related = find_related_open_tasks_for_conversation(conv, existing_tasks)
        if not related:
            continue
        blob = " ".join(str(m.get("text") or "") for m in (conv.get("messages") or []))
        if not COMPLETION_SIGNAL_RE.search(blob):
            continue
        completion_candidates.append(
            (str(conv.get("name") or conv.get("talker") or ""), format_conversation_for_completion_check(conv), related)
        )

    auto_completed: list[dict[str, Any]] = []
    completion_errors: list[str] = []
    if completion_candidates:
        use_llm_completion = completion_checker_fn is None and extractor_fn is None
        if use_llm_completion and backend == "ollama":
            ensure_ollama_running(
                str(config.get("ollama_url") or DEFAULT_OLLAMA_URL),
                ollama_models_dir=ollama_models_dir,
                runtime_dir=runtime_dir or DEFAULT_RUNTIME_DIR,
            )
        seen_done_ids: set[int] = set()
        for source_name, c_digest, related in completion_candidates:
            try:
                if completion_checker_fn is not None:
                    raw_done = completion_checker_fn(c_digest, related)
                    valid_done = _validate_completion_items(raw_done, related)
                elif not use_llm_completion:
                    valid_done = []
                elif backend == "deepseek":
                    api_key = llm_settings["api_key"]
                    if not api_key:
                        continue
                    valid_done = call_deepseek_check_completions(
                        c_digest,
                        related,
                        api_key=api_key,
                        model=llm_settings["model"],
                        api_url=normalize_openai_chat_url(llm_settings["base_url"]),
                        timeout_sec=llm_settings["timeout_sec"],
                    )
                elif backend in ("local_openai", "openai_compatible"):
                    valid_done = call_openai_compatible_check_completions(
                        c_digest,
                        related,
                        settings=llm_settings,
                    )
                else:
                    valid_done = call_ollama_check_completions(
                        c_digest,
                        related,
                        model=model,
                        ollama_url=str(config.get("ollama_url") or DEFAULT_OLLAMA_URL),
                        keep_alive=str(config.get("keep_alive") or "30s"),
                    )
            except Exception as exc:
                completion_errors.append(f"check-done({source_name}): {exc}")
                continue
            for item in valid_done:
                if item["id"] not in seen_done_ids:
                    seen_done_ids.add(item["id"])
                    auto_completed.append(item)

    # Separate extraction errors from completion-check errors so completion checks never skew failure detection
    if candidates and llm_errors and len(llm_errors) == len(candidates):
        res = {
            "ok": False,
            "error": "本地模型提炼全部失败，保留水位线待下轮重试: " + "; ".join(llm_errors[:3]),
        }
        _write_runtime_patrol_record(config, res)
        return res
    all_llm_errors = list(llm_errors) + completion_errors

    sessions_checked = int(pulled.get("sessions_checked") or 0)
    sessions_with_new = int(pulled.get("sessions_with_new") or 0)
    total_new_msgs = int(pulled.get("total_new_messages") or 0)
    if backend == "ollama":
        agent_label = f"本地模型 ({model})"
    elif backend == "deepseek":
        agent_label = f"DeepSeek ({llm_settings['model']})"
    elif backend == "local_openai":
        agent_label = f"本地 OpenAI 兼容 ({llm_settings['model']})"
    elif backend == "openai_compatible":
        agent_label = f"自定义 API ({llm_settings['model']})"
    else:
        agent_label = f"{backend} ({llm_settings['model']})"

    if curated or auto_completed:
        act_parts = []
        if curated:
            act_parts.append(f"新增 {len(curated)} 项待办")
        if auto_completed:
            act_parts.append(f"自动画勾 {len(auto_completed)} 项已完成")
        summary = (
            f"静默巡检 {sessions_checked} 个会话（{sessions_with_new} 个有新消息共 {total_new_msgs} 条），"
            f"{agent_label} " + "、".join(act_parts) + "。"
        )
    elif total_new_msgs > 0:
        summary = (
            f"静默巡检 {sessions_checked} 个会话（{sessions_with_new} 个有新消息共 {total_new_msgs} 条，"
            f"候选 {len(candidates)} 个），无新增或自动画勾待办。"
        )
    else:
        summary = f"静默巡检 {sessions_checked} 个活跃会话，暂无新消息。"

    committed = commit_reviewed_todos(
        {
            "sessions_scanned": sessions_checked,
            "summary": summary,
            "new_tasks": curated,
            "completed_tasks": auto_completed,
        },
        trigger_type="auto_worker",
        agent_name=agent_label,
        watermarks_path=watermarks_path,
        pending_path=pending_path,
        store=store,
    )
    committed["candidates_sent_to_llm"] = len(candidates)
    committed["total_new_messages"] = total_new_msgs
    committed["llm_errors"] = all_llm_errors
    committed["draft_reply_enabled"] = draft_reply_enabled
    committed["drafts_created"] = 0
    _write_runtime_patrol_record(config, committed)
    return committed


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(prog="auto-todo-worker")
    parser.add_argument("--once", action="store_true", help="Run one cycle and exit")
    parser.add_argument("--interval-minutes", type=int, default=None)
    parser.add_argument(
        "--backend",
        choices=["ollama", "deepseek", "local_openai", "openai_compatible", "swarm", "disabled", "none"],
        default=None,
    )
    parser.add_argument("--model", default=None)
    parser.add_argument("--force-refresh", action="store_true")
    parser.add_argument("--ignore-quiet-hours", action="store_true")
    args = parser.parse_args(argv)

    cfg = load_or_create_worker_config(
        overrides={
            "interval_minutes": args.interval_minutes,
            "backend": args.backend,
            "model": args.model,
        }
    )

    interval_min = max(1, int(cfg.get("interval_minutes") or DEFAULT_INTERVAL_MINUTES))
    model_name = resolve_llm_settings(cfg)["model"]
    qs = cfg.get("quiet_hours_start", DEFAULT_QUIET_HOURS_START)
    qe = cfg.get("quiet_hours_end", DEFAULT_QUIET_HOURS_END)
    print(
        f"[AutoTodoWorker] 启动离线静默巡检 | 引擎={cfg['backend']}:{model_name} | "
        f"间隔={interval_min}分钟 | 夜间静默={qs}:00–{qe}:00 | 自动草稿={'开' if cfg.get('draft_reply_enabled') else '关'} | "
        f"显存释放={cfg.get('keep_alive', '30s')}",
        flush=True,
    )

    if args.once:
        res = run_single_cycle(
            cfg,
            force_refresh=args.force_refresh,
            ignore_quiet_hours=args.ignore_quiet_hours,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
        return 0 if res.get("ok") else 1

    try:
        while True:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                res = run_single_cycle(
                    cfg,
                    force_refresh=args.force_refresh,
                    ignore_quiet_hours=args.ignore_quiet_hours,
                )
                if res.get("ok"):
                    if res.get("skipped"):
                        print(f"[{ts}] SKIP | {res.get('reason')}", flush=True)
                    else:
                        log_summary = ((res.get("log") or {}).get("summary")) or ""
                        print(
                            f"[{ts}] OK | added={res.get('added_count', 0)} | todo={res.get('todo_total', '?')} | {log_summary}",
                            flush=True,
                        )
                else:
                    print(f"[{ts}] WARN | {res.get('error')}", flush=True)
            except Exception as exc:
                print(f"[{ts}] ERROR | {exc}", flush=True)
            time.sleep(interval_min * 60)
    except KeyboardInterrupt:
        print("[AutoTodoWorker] 已停止。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
