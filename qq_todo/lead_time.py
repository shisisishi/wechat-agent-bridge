"""Unified Lead-Time Advance Alert & Deadline Intelligence Engine for QQ 待办助手.

Prevents high-value competitions, camps, registrations, exams, and submissions from
hiding in future buckets until deadline day:
- Parses real deadlines from `due_text` / `title` / `detail`
  (YYYY-MM-DD HH:MM, YYYY-MM-DD, MM-DD, M月D日(HH:MM), ranges, relative Chinese dates).
- Computes category-based advance warning lead days:
  * 7 days: competitions, submissions, camps, applications, reports, PPT/Presentation, theses.
  * 3 days: registrations, interviews, exams (CET/oral/lab), ticketing, forms, payments, defenses.
  * 1 day: all other dated tasks.
- Produces exact `due_ts`, `advance_badge`, `is_in_advance_window`, `is_expired`, and sort keys.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable

WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "末": 5}
CN_DIGIT_MAP = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

# 7-day lead time: competitions, submissions, camps, applications, reports, presentations, theses
LEAD_7_KEYWORDS: tuple[str, ...] = (
    "[竞赛/活动]",
    "大赛",
    "竞赛",
    "冬令营",
    "夏令营",
    "创业营",
    "申请",
    "作品",
    "截稿",
    "提交",
    "调研报告",
    "实践报告",
    "实验报告",
    "报告",
    "presentation",
    "ppt",
    "论文",
    "蓝桥杯",
    "美赛",
    "kaggle",
    "挑战杯",
    "三创赛",
    "黑客松",
    "hackathon",
)

# 3-day lead time: registrations, interviews, exams, ticketing, renewals, printing, forms, payments
LEAD_3_KEYWORDS: tuple[str, ...] = (
    "报名",
    "面试",
    "考试",
    "cet",
    "四级",
    "六级",
    "口语",
    "上机",
    "抢票",
    "抢课",
    "选课",
    "续费",
    "到期",
    "打印",
    "汇报",
    "填表",
    "补录",
    "缴费",
    "答辩",
    "测验",
    "月考",
    "期中",
    "期末",
    "笔试",
)

_NON_DEADLINE_AFTER_RE = re.compile(
    r"^\s*(?:刚)?(?:发布|推送|上传|刚发|通知|反馈|转账|激活|已交|刚上传|开放|开启|启动|开赛|发来|公示|预告|已咨询)",
)
_NON_DEADLINE_BEFORE_RE = re.compile(r"(?:已于|于|参考上届|往届|上届|去年)[（(]?\s*$")
_NON_DATE_UNIT_AFTER_RE = re.compile(
    r"^\s*(?:月|年|万|元|块|人|小时|h\b|次|天|%|折|页|题|篇|组|周|届)", re.IGNORECASE
)


@dataclass
class LeadTimeInfo:
    has_deadline: bool
    deadline_iso: str
    deadline_date: str
    deadline_time: str
    deadline_display: str
    due_ts: int | None
    lead_days: int
    lead_category: str  # competition | registration | standard | none
    early_start_date: str
    days_left: int | None
    hours_left: float | None
    is_expired: bool
    is_in_advance_window: bool
    advance_badge: str
    effective_action_date: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_cn_number(token: str) -> int | None:
    token = token.strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in CN_DIGIT_MAP:
        return CN_DIGIT_MAP[token]
    if token.startswith("十") and len(token) == 2 and token[1] in CN_DIGIT_MAP:
        return 10 + CN_DIGIT_MAP[token[1]]
    if len(token) == 2 and token[1] == "十" and token[0] in CN_DIGIT_MAP:
        return CN_DIGIT_MAP[token[0]] * 10
    if len(token) == 3 and token[1] == "十" and token[0] in CN_DIGIT_MAP and token[2] in CN_DIGIT_MAP:
        return CN_DIGIT_MAP[token[0]] * 10 + CN_DIGIT_MAP[token[2]]
    return None


def _parse_created_date(created_at: str) -> date | None:
    m = re.search(r"(20\d{2})-(\d{1,2})-(\d{1,2})", created_at or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _infer_year(month: int, day: int, ref_date: date) -> date | None:
    year = ref_date.year
    try:
        cand = date(year, month, day)
    except ValueError:
        return None
    diff = (cand - ref_date).days
    if diff < -180:
        try:
            return date(year + 1, month, day)
        except ValueError:
            return cand
    if diff > 180:
        try:
            return date(year - 1, month, day)
        except ValueError:
            return cand
    return cand


def _is_non_deadline_context(text: str, start: int, end: int) -> bool:
    after = text[end : end + 16]
    after_skip_time = re.sub(r"^\s*\d{1,2}[:：]\d{2}", "", after)
    if _NON_DEADLINE_AFTER_RE.match(after) or _NON_DEADLINE_AFTER_RE.match(after_skip_time):
        return True
    before = text[max(0, start - 10) : start]
    if _NON_DEADLINE_BEFORE_RE.search(before):
        if re.search(r"(?:参考上届|往届|上届|去年)", before):
            return True
        if re.search(r"(上传|发布|推送|提交|婉拒|回复|转出|转账)", text[end : end + 28]):
            return True
    return False


def _extract_time_pair(text: str) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    if not text:
        return None, None

    m = re.search(
        r"(上午|早上|中午|下午|晚上|今晚|明晚|晚间)?\s*(\d{1,2})\s*[:：]\s*(\d{2})\s*[-~～至到]\s*(\d{1,2})\s*[:：]\s*(\d{2})",
        text,
    )
    if m:
        period = m.group(1) or ""
        sh, sm = int(m.group(2)), int(m.group(3))
        eh, em = int(m.group(4)), int(m.group(5))
        if period in ("下午", "晚上", "今晚", "明晚", "晚间") and 1 <= sh <= 11:
            sh += 12
            if 1 <= eh <= 11:
                eh += 12
        if period == "中午" and 1 <= sh <= 5:
            sh += 12
        if eh == 24 and em == 0:
            eh, em = 23, 59
        if 0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 23 and 0 <= em <= 59:
            return (sh, sm), (eh, em)

    for m in re.finditer(r"(上午|早上|中午|下午|晚上|今晚|明晚|晚间)?\s*(\d{1,2})\s*[:：]\s*(\d{2})", text):
        after = text[m.end() : m.end() + 10]
        if re.match(r"^\s*(?:刚)?(?:上传|发|说|提醒|推送|发布|预告|回复|激活)", after):
            continue
        period = m.group(1) or ""
        h, mi = int(m.group(2)), int(m.group(3))
        if h == 24 and mi == 0:
            return (23, 59), (23, 59)
        if period in ("下午", "晚上", "今晚", "明晚", "晚间") and 1 <= h <= 11:
            h += 12
        if period == "中午" and 1 <= h <= 5:
            h += 12
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return (h, mi), (h, mi)

    m = re.search(
        r"(上午|早上|中午|下午|晚上|今晚|明晚|晚间)?\s*([一二三四五六七八九十两\d]{1,3})\s*点(半|([一二三四五六七八九十\d]{1,2})分?)?",
        text,
    )
    if m:
        period = m.group(1) or ""
        h = _parse_cn_number(m.group(2))
        if h is not None:
            mi = 30 if m.group(3) == "半" else (_parse_cn_number(m.group(4)) or 0 if m.group(4) else 0)
            if period in ("下午", "晚上", "今晚", "明晚", "晚间") and 1 <= h <= 11:
                h += 12
            if period == "中午" and 1 <= h <= 5:
                h += 12
            if 0 <= h <= 23 and 0 <= mi <= 59:
                return (h, mi), (h, mi)

    return None, None


def _extract_date_from_text(
    text: str,
    *,
    ref_date: date,
    rel_ref_date: date,
    range_mode: str = "start",
) -> tuple[date | None, str]:
    if not text:
        return None, ""

    iso_pat = re.compile(
        r"(?<!\d)(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?"
        r"(?:\s*[~～\-至到]\s*(?:(20\d{2})\s*[-/.年]\s*)?(?:(\d{1,2})\s*[-/.月]\s*)?(\d{1,2})\s*日?)?"
    )
    for m in iso_pat.finditer(text):
        if _is_non_deadline_context(text, m.start(), m.end()):
            continue
        try:
            start_d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        chosen = start_d
        if range_mode == "end" and m.group(6):
            ey = int(m.group(4)) if m.group(4) else start_d.year
            em = int(m.group(5)) if m.group(5) else start_d.month
            ed = int(m.group(6))
            try:
                end_d = date(ey, em, ed)
                if end_d >= start_d:
                    chosen = end_d
            except ValueError:
                pass
        snippet = text[m.start() : min(len(text), m.end() + 26)]
        return chosen, snippet

    cn_pat = re.compile(
        r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?"
        r"(?:\s*[~～\-至到]\s*(?:(\d{1,2})\s*月\s*)?(\d{1,2})\s*[日号]?)?"
    )
    for m in cn_pat.finditer(text):
        if _is_non_deadline_context(text, m.start(), m.end()):
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= da <= 31):
            continue
        start_d = _infer_year(mo, da, ref_date)
        if start_d is None:
            continue
        chosen = start_d
        if range_mode == "end" and m.group(4):
            em = int(m.group(3)) if m.group(3) else mo
            ed = int(m.group(4))
            end_d = _infer_year(em, ed, ref_date)
            if end_d is not None and end_d >= start_d:
                chosen = end_d
        snippet = text[m.start() : min(len(text), m.end() + 26)]
        return chosen, snippet

    md_pat = re.compile(
        r"(?<!\d)(?<!-)(?<!/)(\d{1,2})[-/](\d{1,2})"
        r"(?:\s*[~～]\s*(?:(\d{1,2})[-/])?(\d{1,2}))?(?!\d)"
    )
    for m in md_pat.finditer(text):
        if _NON_DATE_UNIT_AFTER_RE.match(text[m.end() : m.end() + 8]):
            continue
        if _is_non_deadline_context(text, m.start(), m.end()):
            continue
        if text[m.end() : m.end() + 1] in ("-", "/"):
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= da <= 31):
            continue
        start_d = _infer_year(mo, da, ref_date)
        if start_d is None:
            continue
        chosen = start_d
        if range_mode == "end" and m.group(4):
            em = int(m.group(3)) if m.group(3) else mo
            ed = int(m.group(4))
            end_d = _infer_year(em, ed, ref_date)
            if end_d is not None and end_d >= start_d:
                chosen = end_d
        snippet = text[m.start() : min(len(text), m.end() + 24)]
        return chosen, snippet

    if re.search(r"(今天|今晚|今日|今早|今下午|当天)", text):
        return rel_ref_date, text
    if re.search(r"(明天|明晚|明日|明早)", text):
        return rel_ref_date + timedelta(days=1), text
    if "大后天" in text:
        return rel_ref_date + timedelta(days=3), text
    if "后天" in text:
        return rel_ref_date + timedelta(days=2), text

    m_wd = re.search(r"(本|这|下)?(?:周|星期)([一二三四五六日天])", text)
    if m_wd:
        prefix = m_wd.group(1) or ""
        target_wd = WEEKDAY_MAP[m_wd.group(2)]
        monday = rel_ref_date - timedelta(days=rel_ref_date.weekday())
        if prefix in ("本", "这"):
            return monday + timedelta(days=target_wd), text
        if prefix == "下":
            return monday + timedelta(days=7 + target_wd), text
        diff = (target_wd - rel_ref_date.weekday()) % 7
        return rel_ref_date + timedelta(days=diff), text

    return None, ""


def parse_deadline_datetime(
    due_text: str = "",
    title: str = "",
    detail: str = "",
    *,
    now: datetime | None = None,
    created_at: str = "",
    range_mode: str = "start",
) -> tuple[date | None, datetime | None, datetime | None, str]:
    """Parse `(deadline_date, deadline_dt, expiry_dt, time_str)` from task text."""
    cur_now = now or datetime.now()
    today = cur_now.date()
    created_date = _parse_created_date(created_at) or today
    rel_ref = created_date

    due_d: date | None = None
    snippet = ""
    source_used = ""

    for src_name, txt in (("due", due_text), ("title", title), ("detail", detail)):
        if not txt or not str(txt).strip():
            continue
        d, snip = _extract_date_from_text(
            str(txt).strip(),
            ref_date=today,
            rel_ref_date=rel_ref,
            range_mode=range_mode,
        )
        if d is not None:
            due_d = d
            snippet = snip
            source_used = src_name
            break

    if due_d is None:
        return None, None, None, ""

    start_hm, end_hm = _extract_time_pair(snippet)
    if start_hm is None and due_text:
        start_hm, end_hm = _extract_time_pair(due_text)
    if start_hm is None and title and source_used != "detail":
        start_hm, end_hm = _extract_time_pair(title)

    if start_hm is not None:
        sh, sm = start_hm
        eh, em = end_hm if end_hm is not None else start_hm
        dl_dt = datetime(due_d.year, due_d.month, due_d.day, sh, sm, 0)
        exp_dt = datetime(due_d.year, due_d.month, due_d.day, eh, em, 0)
        if exp_dt < dl_dt:
            exp_dt = dl_dt
        return due_d, dl_dt, exp_dt, f"{sh:02d}:{sm:02d}"

    eod = datetime(due_d.year, due_d.month, due_d.day, 23, 59, 59)
    return due_d, eod, eod, ""


def classify_lead_days(
    *,
    title: str = "",
    detail: str = "",
    due_text: str = "",
    category: str = "",
    has_deadline: bool = True,
) -> tuple[int, str]:
    """Return `(lead_days, lead_category)` according to task nature."""
    if not has_deadline:
        return 0, "none"

    primary_blob = f"{title} {due_text} {category}".strip().lower()
    if any(kw in primary_blob for kw in LEAD_7_KEYWORDS):
        return 7, "competition"
    if any(kw in primary_blob for kw in LEAD_3_KEYWORDS):
        return 3, "registration"
    return 1, "standard"


def _normalize_task_dict(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(task.get("id") or 0),
        "title": str(task.get("title") or "").strip(),
        "detail": str(task.get("detail") or "").strip(),
        "due_text": str(task.get("due_text") or task.get("deadline") or "").strip(),
        "priority": str(task.get("priority") or "medium").strip().lower(),
        "status": str(task.get("status") or "pending").strip().lower(),
        "category": str(task.get("category") or "").strip(),
        "created_at": str(task.get("created_at") or "").strip(),
    }


def evaluate_task_lead_time(
    task: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute structured lead-time advance-alert metadata for a task dict."""
    cur_now = now or datetime.now()
    today = cur_now.date()
    f = _normalize_task_dict(task)

    due_d, dl_dt, exp_dt, time_str = parse_deadline_datetime(
        due_text=f["due_text"],
        title=f["title"],
        detail=f["detail"],
        now=cur_now,
        created_at=f["created_at"],
        range_mode="start",
    )

    if due_d is None or dl_dt is None or exp_dt is None:
        return LeadTimeInfo(
            has_deadline=False,
            deadline_iso="",
            deadline_date="",
            deadline_time="",
            deadline_display="",
            due_ts=None,
            lead_days=0,
            lead_category="none",
            early_start_date="",
            days_left=None,
            hours_left=None,
            is_expired=False,
            is_in_advance_window=False,
            advance_badge="",
            effective_action_date="",
        ).to_dict()

    lead_days, lead_cat = classify_lead_days(
        title=f["title"],
        detail=f["detail"],
        due_text=f["due_text"],
        category=f["category"],
        has_deadline=True,
    )

    early_start = due_d - timedelta(days=lead_days)
    days_left = (due_d - today).days
    hours_left = round((exp_dt - cur_now).total_seconds() / 3600.0, 1)
    is_expired = cur_now > exp_dt
    is_done = f["status"] == "done"
    is_in_advance_window = (not is_done) and (not is_expired) and (today >= early_start)

    deadline_date = due_d.isoformat()
    deadline_iso = dl_dt.isoformat(timespec="seconds") if time_str else deadline_date
    deadline_display = f"{deadline_date} {time_str}" if time_str else deadline_date
    due_ts = int(dl_dt.timestamp())

    if is_done:
        advance_badge = ""
    elif is_expired:
        advance_badge = "⛔ 已截止"
    elif days_left == 0:
        if hours_left >= 1.0:
            advance_badge = f"🚨 今天截止 · 剩 {int(round(hours_left))} 小时"
        elif hours_left > 0:
            mins = max(1, int(round(hours_left * 60)))
            advance_badge = f"🚨 今天截止 · 剩 {mins} 分钟"
        else:
            advance_badge = "🚨 今天截止"
    elif is_in_advance_window:
        advance_badge = f"⏰ 提前预警 · 剩 {days_left} 天（提前{lead_days}天置顶）"
    else:
        advance_badge = f"📅 剩 {days_left} 天（{early_start.strftime('%m-%d')}起提前提醒）"

    effective_action_date = today.isoformat() if is_in_advance_window else deadline_date

    return LeadTimeInfo(
        has_deadline=True,
        deadline_iso=deadline_iso,
        deadline_date=deadline_date,
        deadline_time=time_str,
        deadline_display=deadline_display,
        due_ts=due_ts,
        lead_days=lead_days,
        lead_category=lead_cat,
        early_start_date=early_start.isoformat(),
        days_left=days_left,
        hours_left=hours_left,
        is_expired=is_expired,
        is_in_advance_window=is_in_advance_window,
        advance_badge=advance_badge,
        effective_action_date=effective_action_date,
    ).to_dict()


def task_lead_sort_key(
    task: dict[str, Any],
    *,
    now: datetime | None = None,
    lead_time: dict[str, Any] | None = None,
) -> tuple[Any, ...]:
    """Sort key keeping pending tasks prioritized by lead-time urgency and completed tasks at bottom."""
    cur_now = now or datetime.now()
    f = _normalize_task_dict(task)
    lt = lead_time if lead_time is not None else evaluate_task_lead_time(task, now=cur_now)

    prio_rank = {"high": 0, "medium": 1, "normal": 1, "low": 2}.get(f["priority"], 1)
    tid = f["id"]

    if f["status"] == "done":
        return (5, "9999-99-99", 9999, prio_rank, -tid)

    if lt["has_deadline"]:
        dl_date = lt["deadline_date"] or "9999-99-99"
        if lt["deadline_time"]:
            hh, mm = map(int, lt["deadline_time"].split(":"))
            time_min = hh * 60 + mm
        else:
            time_min = 1440

        if lt["is_expired"]:
            days_past = abs(int(lt["days_left"] or 0))
            return (4, f"{days_past:06d}", time_min, prio_rank, -tid)

        if lt["is_in_advance_window"]:
            days_left = int(lt["days_left"] or 0)
            if days_left == 0:
                return (0, dl_date, time_min, prio_rank, -tid)
            return (1, dl_date, time_min, -int(lt["lead_days"] or 0), prio_rank, -tid)

        return (2, dl_date, time_min, prio_rank, -tid)

    urgent_undated = 0 if ("尽快" in f["due_text"] or f["priority"] == "high") else 1
    return (3, f"{urgent_undated}", 9999, prio_rank, -tid)


def sort_tasks_with_lead_time(
    tasks: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    cur_now = now or datetime.now()
    return sorted(tasks, key=lambda t: task_lead_sort_key(t, now=cur_now))
