"""Unified QQ message model and dual-mode read-only source dispatcher."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .config import load_config


@dataclass
class QQMessage:
    """Normalized read-only QQ message across Local DB and OneBot sources."""

    msg_id: str
    source_mode: str  # "qq_local_db" | "qq_onebot"
    chat_type: str  # "group" | "private"
    group_id: str
    group_name: str
    sender_id: str
    sender_name: str
    timestamp: int
    text: str
    is_self: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class QQSourceManager:
    """Dispatch read-only QQ message retrieval across `local_db`, `onebot`, or `auto`."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config if isinstance(config, dict) else load_config()
        self._local_reader: Any | None = None

    @property
    def mode(self) -> str:
        raw = str(self.config.get("qq_source_mode") or "local_db").strip().lower()
        return raw if raw in ("local_db", "onebot", "auto") else "local_db"

    def _make_local_reader(self):
        from .qq_local_db import QQLocalDBReader

        if self._local_reader is None:
            self._local_reader = QQLocalDBReader(self.config.get("local_db") or {})
        return self._local_reader

    def _make_onebot_client(self):
        from .qq_onebot_client import QQOneBotClient

        return QQOneBotClient(self.config.get("onebot") or {})

    def test_source(self) -> dict[str, Any]:
        """Test connectivity/readability of the configured QQ source mode."""
        mode = self.mode
        if mode == "local_db":
            res = self._make_local_reader().test_connection()
            res.setdefault("source_mode", "local_db")
            return res

        if mode == "onebot":
            res = self._make_onebot_client().test_connection()
            res.setdefault("source_mode", "onebot")
            return res

        # auto: prefer local_db, fall back to onebot
        local_res = self._make_local_reader().test_connection()
        if local_res.get("ok"):
            local_res["source_mode"] = "local_db"
            local_res["resolved_from"] = "auto"
            return local_res

        onebot_res = self._make_onebot_client().test_connection()
        if onebot_res.get("ok"):
            onebot_res["source_mode"] = "onebot"
            onebot_res["resolved_from"] = "auto"
            onebot_res["local_db_note"] = local_res.get("message", "")
            return onebot_res

        return {
            "ok": False,
            "source_mode": "auto",
            "message": (
                f"自动模式检测失败：\n"
                f"1) 本地数据库：{local_res.get('message', '不可用')}\n"
                f"2) OneBot 接口：{onebot_res.get('message', '不可用')}"
            ),
            "local_db": local_res,
            "onebot": onebot_res,
        }

    def fetch_recent_messages(
        self,
        since_ts: int,
        *,
        limit: int = 500,
    ) -> tuple[list[QQMessage], dict[str, Any]]:
        """Fetch recent messages according to `qq_source_mode` with group whitelist/blacklist filtering."""
        mode = self.mode
        sync_cfg = self.config.get("sync") or {}
        whitelist = {str(x).strip() for x in (sync_cfg.get("group_whitelist") or []) if str(x).strip()}
        blacklist = {str(x).strip() for x in (sync_cfg.get("group_blacklist") or []) if str(x).strip()}

        def _filter_groups(messages: list[QQMessage]) -> list[QQMessage]:
            if not whitelist and not blacklist:
                return messages
            filtered: list[QQMessage] = []
            for m in messages:
                if m.chat_type != "group":
                    filtered.append(m)
                    continue
                keys = {m.group_id.strip(), m.group_name.strip()}
                if whitelist and not (keys & whitelist):
                    continue
                if blacklist and (keys & blacklist):
                    continue
                filtered.append(m)
            return filtered

        if mode == "local_db":
            reader = self._make_local_reader()
            msgs = _filter_groups(reader.fetch_recent_messages(since_ts=since_ts, limit=limit))
            return msgs, {"source_mode": "qq_local_db", "raw_count": len(msgs), "ok": True}

        if mode == "onebot":
            client = self._make_onebot_client()
            per_group = int((self.config.get("onebot") or {}).get("messages_per_group") or 40)
            msgs = _filter_groups(
                client.fetch_recent_messages(
                    since_ts=since_ts,
                    limit_per_group=per_group,
                    group_whitelist=whitelist,
                    group_blacklist=blacklist,
                )
            )
            return msgs[:limit], {
                "source_mode": "qq_onebot",
                "raw_count": len(msgs),
                "ok": True,
                "failed_groups": sorted(getattr(client, "last_failed_groups", set())),
                "fetch_errors": list(getattr(client, "last_fetch_errors", [])),
            }

        # auto mode: directly fetch from cached local_db reader (avoids double decrypt/copy!)
        local_err = ""
        try:
            reader = self._make_local_reader()
            msgs = _filter_groups(reader.fetch_recent_messages(since_ts=since_ts, limit=limit))
            return msgs, {
                "source_mode": "qq_local_db",
                "resolved_from": "auto",
                "raw_count": len(msgs),
                "ok": True,
            }
        except Exception as exc:
            local_err = str(exc)

        client = self._make_onebot_client()
        per_group = int((self.config.get("onebot") or {}).get("messages_per_group") or 40)
        msgs = _filter_groups(
            client.fetch_recent_messages(
                since_ts=since_ts,
                limit_per_group=per_group,
                group_whitelist=whitelist,
                group_blacklist=blacklist,
            )
        )
        return msgs[:limit], {
            "source_mode": "qq_onebot",
            "resolved_from": "auto",
            "fallback_reason": local_err,
            "raw_count": len(msgs),
            "ok": True,
            "failed_groups": sorted(getattr(client, "last_failed_groups", set())),
            "fetch_errors": list(getattr(client, "last_fetch_errors", [])),
        }
