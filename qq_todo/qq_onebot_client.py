"""Strictly Read-Only Local OneBot 11 / NapCat HTTP Client.

Security & safety invariant (enforced by design):
- Contains ONLY read-only GET/POST query endpoints (`/get_login_info`, `/get_group_list`,
  `/get_group_msg_history`, optional `/get_friend_list`, `/get_friend_msg_history`).
- ZERO message-sending or account-mutation methods exist in this module.
- Bypasses system HTTP proxy automatically for localhost (`127.0.0.1` / `localhost`).
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .qq_source import QQMessage

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
_CQ_CODE_RE = re.compile(r"\[CQ:([a-zA-Z0-9_\-]+)(?:,([^\]]*))?\]")


def _opener_for_url(url: str) -> urllib.request.OpenerDirector:
    try:
        host = (urllib.parse.urlparse(str(url or "")).hostname or "").strip().lower()
    except Exception:
        host = ""
    if host in _LOCAL_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _parse_cq_params(raw_params: str) -> dict[str, str]:
    params: dict[str, str] = {}
    if not raw_params:
        return params
    for item in raw_params.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            params[k.strip()] = html.unescape(v.strip())
    return params


def parse_onebot_message_text(message: Any, raw_message: str = "") -> str:
    """Convert OneBot 11 array segments or CQ-code string into clean readable text."""
    parts: list[str] = []

    if isinstance(message, list):
        for seg in message:
            if not isinstance(seg, dict):
                continue
            seg_type = str(seg.get("type") or "").strip().lower()
            data = seg.get("data") if isinstance(seg.get("data"), dict) else {}
            if seg_type == "text":
                txt = str(data.get("text") or "")
                if txt:
                    parts.append(txt)
            elif seg_type == "at":
                qq = str(data.get("qq") or "").strip()
                name = str(data.get("name") or "").strip()
                if qq == "all":
                    parts.append("@全体成员")
                elif name:
                    parts.append(f"@{name}")
                elif qq:
                    parts.append(f"@{qq}")
            elif seg_type == "image":
                summary = str(data.get("summary") or "").strip()
                parts.append(summary or "[图片]")
            elif seg_type == "file":
                fname = str(data.get("name") or data.get("file") or "").strip()
                parts.append(f"[文件: {fname}]" if fname else "[文件]")
            elif seg_type == "face":
                parts.append("[表情]")
            elif seg_type == "reply":
                continue
            elif seg_type in ("record", "voice"):
                parts.append("[语音]")
            elif seg_type == "video":
                parts.append("[视频]")
            elif seg_type == "json":
                raw_json = str(data.get("data") or "").strip()
                try:
                    obj = json.loads(raw_json)
                    prompt = str(obj.get("prompt") or "").strip() if isinstance(obj, dict) else ""
                    if prompt:
                        parts.append(prompt)
                except Exception:
                    pass
            elif seg_type == "forward":
                parts.append("[合并转发]")
        joined = "".join(parts).strip()
        if joined:
            return joined

    source_str = str(message if isinstance(message, str) and message else raw_message or "")
    if not source_str:
        return ""

    def _replace_cq(match: re.Match[str]) -> str:
        cq_type = (match.group(1) or "").strip().lower()
        params = _parse_cq_params(match.group(2) or "")
        if cq_type == "at":
            qq = params.get("qq", "")
            name = params.get("name", "")
            if qq == "all":
                return "@全体成员"
            return f"@{name or qq}" if (name or qq) else ""
        if cq_type == "image":
            return params.get("summary") or "[图片]"
        if cq_type == "file":
            fname = params.get("name") or params.get("file") or ""
            return f"[文件: {fname}]" if fname else "[文件]"
        if cq_type == "face":
            return "[表情]"
        if cq_type == "reply":
            return ""
        if cq_type in ("record", "voice"):
            return "[语音]"
        if cq_type == "video":
            return "[视频]"
        if cq_type == "forward":
            return "[合并转发]"
        return ""

    cleaned = _CQ_CODE_RE.sub(_replace_cq, source_str)
    return html.unescape(cleaned).strip()


class QQOneBotClient:
    """Read-only HTTP client for local OneBot 11 / NapCat instances."""

    # Explicitly allowlisted read-only OneBot endpoints
    _READ_ONLY_ENDPOINTS = frozenset(
        {
            "/get_login_info",
            "/get_group_list",
            "/get_group_msg_history",
            "/get_friend_list",
            "/get_friend_msg_history",
        }
    )

    def __init__(self, onebot_config: dict[str, Any] | None = None) -> None:
        cfg = dict(onebot_config) if isinstance(onebot_config, dict) else {}
        self.base_url = str(cfg.get("base_url") or "http://127.0.0.1:3000").strip().rstrip("/")
        self.access_token = str(cfg.get("access_token") or "").strip()
        self.timeout_sec = float(cfg.get("timeout_sec") or 12.0)
        self.max_groups = max(1, int(cfg.get("max_groups") or 40))
        self.messages_per_group = max(1, int(cfg.get("messages_per_group") or 40))
        self.include_private_chats = bool(cfg.get("include_private_chats", False))

    def _call_readonly(self, endpoint: str, payload: dict[str, Any] | None = None) -> Any:
        if endpoint not in self._READ_ONLY_ENDPOINTS:
            raise PermissionError(f"安全策略拦截：仅允许只读 OneBot 接口，拒绝调用 {endpoint}")
        if not self.base_url:
            raise ValueError("请先配置 OneBot HTTP 地址（例如 http://127.0.0.1:3000）。")

        url = f"{self.base_url}{endpoint}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"

        body_bytes = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        opener = _opener_for_url(url)
        with opener.open(req, timeout=self.timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))

        if isinstance(data, dict):
            if data.get("status") == "failed" or (
                "retcode" in data and int(data.get("retcode") or 0) not in (0, 1)
            ):
                msg = str(data.get("message") or data.get("wording") or f"retcode={data.get('retcode')}")
                raise RuntimeError(f"OneBot 接口返回错误：{msg}")
            return data.get("data")
        return data

    def list_groups(self) -> list[dict[str, Any]]:
        """List joined QQ groups via `/get_group_list`."""
        data = self._call_readonly("/get_group_list", {})
        if not isinstance(data, list):
            return []
        groups: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            gid = str(item.get("group_id") or "").strip()
            if not gid:
                continue
            groups.append(
                {
                    "group_id": gid,
                    "group_name": str(item.get("group_name") or f"QQ群 {gid}").strip(),
                    "member_count": int(item.get("member_count") or 0),
                }
            )
        return groups

    def test_connection(self) -> dict[str, Any]:
        """Call `/get_login_info` + `/get_group_list` and report latency & group count."""
        t0 = time.perf_counter()
        try:
            info = self._call_readonly("/get_login_info", {}) or {}
            groups = self.list_groups()
        except Exception as exc:
            return {
                "ok": False,
                "source_mode": "onebot",
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "message": f"OneBot 只读接口连接失败：{exc}",
            }

        latency_ms = int((time.perf_counter() - t0) * 1000)
        nickname = str(info.get("nickname") or "").strip()
        user_id = str(info.get("user_id") or "").strip()
        who = f"{nickname} ({user_id})" if nickname and user_id else (nickname or user_id or "已登录实例")
        return {
            "ok": True,
            "source_mode": "onebot",
            "user_id": user_id,
            "nickname": nickname,
            "group_count": len(groups),
            "latency_ms": latency_ms,
            "message": f"连接成功！OneBot 实例「{who}」在线，可读 {len(groups)} 个群（耗时 {latency_ms} ms）。",
        }

    def fetch_recent_messages(
        self,
        since_ts: int,
        limit_per_group: int | None = None,
        *,
        group_whitelist: set[str] | None = None,
        group_blacklist: set[str] | None = None,
    ) -> list[QQMessage]:
        """Pull recent group messages (and optionally private messages) since `since_ts` concurrently."""
        since_val = int(since_ts or 0)
        per_group = int(limit_per_group or self.messages_per_group)
        wl = {str(x).strip() for x in (group_whitelist or set()) if str(x).strip()}
        bl = {str(x).strip() for x in (group_blacklist or set()) if str(x).strip()}

        self_uid = ""
        try:
            login_info = self._call_readonly("/get_login_info", {}) or {}
            self_uid = str(login_info.get("user_id") or "").strip()
        except Exception:
            pass

        raw_groups = self.list_groups()
        filtered_groups: list[dict[str, Any]] = []
        for grp in raw_groups:
            keys = {str(grp["group_id"]).strip(), str(grp["group_name"]).strip()}
            if wl and not (keys & wl):
                continue
            if bl and (keys & bl):
                continue
            filtered_groups.append(grp)
        groups = filtered_groups[: self.max_groups]
        self.last_failed_groups: set[str] = set()
        self.last_fetch_errors: list[str] = []
        messages: list[QQMessage] = []

        def _fetch_group(grp: dict[str, Any]) -> tuple[str, list[QQMessage], str]:
            gid = grp["group_id"]
            gname = grp["group_name"]
            out: list[QQMessage] = []
            try:
                hist = self._call_readonly(
                    "/get_group_msg_history",
                    {"group_id": int(gid) if gid.isdigit() else gid, "count": per_group},
                )
            except Exception as exc:
                return gid, out, f"{gname}({gid}): {exc}"
            raw_msgs = hist.get("messages") if isinstance(hist, dict) else (hist if isinstance(hist, list) else [])
            for item in raw_msgs or []:
                if not isinstance(item, dict):
                    continue
                ts = int(item.get("time") or 0)
                if ts and ts < since_val:
                    continue
                text = parse_onebot_message_text(
                    item.get("message"),
                    str(item.get("raw_message") or ""),
                )
                if not text:
                    continue
                sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
                sender_id = str(item.get("user_id") or sender.get("user_id") or "").strip()
                sender_name = (
                    str(sender.get("card") or "").strip()
                    or str(sender.get("nickname") or "").strip()
                    or sender_id
                    or "群成员"
                )
                msg_id = str(item.get("message_id") or item.get("message_seq") or f"{gid}_{ts}")
                out.append(
                    QQMessage(
                        msg_id=f"ob_g_{msg_id}",
                        source_mode="qq_onebot",
                        chat_type="group",
                        group_id=gid,
                        group_name=gname,
                        sender_id=sender_id,
                        sender_name=sender_name,
                        timestamp=ts,
                        text=text,
                        is_self=bool(self_uid and sender_id == self_uid),
                    )
                )
            return gid, out, ""

        if len(groups) <= 1:
            for grp in groups:
                gid, chunk, err = _fetch_group(grp)
                if err:
                    self.last_failed_groups.add(gid)
                    self.last_fetch_errors.append(err)
                messages.extend(chunk)
        else:
            with ThreadPoolExecutor(max_workers=min(6, len(groups))) as pool:
                futs = {pool.submit(_fetch_group, grp): grp["group_id"] for grp in groups}
                for fut in as_completed(futs):
                    gid = futs[fut]
                    try:
                        rgid, chunk, err = fut.result()
                        if err:
                            self.last_failed_groups.add(rgid)
                            self.last_fetch_errors.append(err)
                        messages.extend(chunk)
                    except Exception as exc:
                        self.last_failed_groups.add(gid)
                        self.last_fetch_errors.append(f"{gid}: {exc}")

        if self.include_private_chats:
            try:
                friends = self._call_readonly("/get_friend_list", {}) or []
            except Exception:
                friends = []
            for fr in (friends if isinstance(friends, list) else [])[: self.max_groups]:
                if not isinstance(fr, dict):
                    continue
                uid = str(fr.get("user_id") or "").strip()
                if not uid:
                    continue
                fname = str(fr.get("remark") or fr.get("nickname") or f"QQ好友 {uid}").strip()
                try:
                    hist = self._call_readonly(
                        "/get_friend_msg_history",
                        {"user_id": int(uid) if uid.isdigit() else uid, "count": min(per_group, 20)},
                    )
                except Exception:
                    continue
                raw_msgs = hist.get("messages") if isinstance(hist, dict) else (hist if isinstance(hist, list) else [])
                for item in raw_msgs or []:
                    if not isinstance(item, dict):
                        continue
                    ts = int(item.get("time") or 0)
                    if ts and ts < since_val:
                        continue
                    text = parse_onebot_message_text(
                        item.get("message"),
                        str(item.get("raw_message") or ""),
                    )
                    if not text:
                        continue
                    sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
                    sender_id = str(item.get("user_id") or sender.get("user_id") or uid).strip()
                    sender_name = str(sender.get("nickname") or fname).strip()
                    msg_id = str(item.get("message_id") or f"{uid}_{ts}")
                    messages.append(
                        QQMessage(
                            msg_id=f"ob_c_{msg_id}",
                            source_mode="qq_onebot",
                            chat_type="private",
                            group_id=uid,
                            group_name=fname,
                            sender_id=sender_id,
                            sender_name=sender_name,
                            timestamp=ts,
                            text=text,
                            is_self=bool(self_uid and sender_id == self_uid),
                        )
                    )

        messages.sort(key=lambda m: (m.timestamp, m.msg_id))
        return messages
