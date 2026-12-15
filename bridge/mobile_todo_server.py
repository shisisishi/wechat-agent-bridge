"""Isolated High-Performance Mobile To-Do Sync Server (port 5201).

Security architecture:
- Completely isolated from chat databases (WeChat 5200 / QQ / WeCom never leave 127.0.0.1).
- Reads/writes ONLY curated to-do items and sanitized sync summaries in ~/.wechat-agent-bridge/inbox.db.
- Enforces secret access token authentication via HttpOnly cookie or Bearer header
  with timing-safe comparison and bounded per-IP failed-attempt rate limiting.

Performance architecture (v3.2):
- Revision-keyed pre-serialized JSON & Gzip response cache (zero DB query / zero JSON encoding on cache hit).
- Strong ETag / If-None-Match 304 Not Modified conditional responses.
- In-memory cached PWA HTML shell (mtime-checked, zero per-request disk reads).
- Live Server-Sent Events (`/api/events`) push with graceful fallback to conditional polling.
- Full mobile CRUD: add, toggle, inline PATCH edit, delete, restore (Undo), and bulk-toggle.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import DATA_DIR, ensure_data_dirs
from .lead_time import evaluate_task_lead_time, sort_tasks_with_lead_time
from .storage import InboxStore

MOBILE_SYNC_STATE_PATH = DATA_DIR / "mobile_sync.json"
MOBILE_UI_HTML_PATH = Path(__file__).resolve().parent / "mobile_ui.html"
COOKIE_NAME = "wcb_mobile_auth"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5201

_SANITIZE_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\(?:[^\\/:*?\"<>|\r\n,，。；;]+\\)*[^\\/:*?\"<>|\r\n,，。；;]+|/(?:Users|home|var|tmp)/[^\r\n,，。；;]+)"
)

APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#07c160"/>
      <stop offset="50%" stop-color="#0ea5e9"/>
      <stop offset="100%" stop-color="#2563eb"/>
    </linearGradient>
  </defs>
  <rect width="128" height="128" rx="30" fill="url(#g)"/>
  <path d="M36 66 L56 86 L94 44" fill="none" stroke="#ffffff" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""
_APP_ICON_BYTES = APP_ICON_SVG.encode("utf-8")

MANIFEST_JSON = {
    "name": "微信 + QQ + 企微 实时待办",
    "short_name": "三端待办",
    "description": "微信 + QQ + 企业微信三端融合实时待办清单（手机与电脑双向同步）",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#070b14",
    "theme_color": "#07c160",
    "icons": [
        {
            "src": "/icon.svg",
            "sizes": "any",
            "type": "image/svg+xml",
            "purpose": "any maskable",
        }
    ],
}
_MANIFEST_BYTES = json.dumps(MANIFEST_JSON, ensure_ascii=False).encode("utf-8")


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_or_create_mobile_state(
    state_path: Path = MOBILE_SYNC_STATE_PATH,
    *,
    rotate_token: bool = False,
    port: int = DEFAULT_PORT,
) -> dict[str, Any]:
    ensure_data_dirs()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    if rotate_token or not str(data.get("token") or "").strip():
        data["token"] = secrets.token_urlsafe(18)
        data["token_created_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data["port"] = int(port)
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _atomic_write_json(state_path, data)
    return data


def update_public_url(
    public_url: str,
    state_path: Path = MOBILE_SYNC_STATE_PATH,
) -> dict[str, Any]:
    data = load_or_create_mobile_state(state_path)
    data["public_url"] = public_url.rstrip("/")
    data["magic_url"] = f"{data['public_url']}/?k={data['token']}"
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _atomic_write_json(state_path, data)
    return data


class _RateLimiter:
    """Bounded per-IP sliding-window failed auth limiter."""

    def __init__(self, max_failures: int = 10, window_sec: float = 300.0, max_keys: int = 2048):
        self.max_failures = max_failures
        self.window_sec = window_sec
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def _evict_if_needed(self, now: float) -> None:
        if len(self._hits) <= self.max_keys:
            return
        stale = [k for k, v in self._hits.items() if not v or (now - v[-1]) >= self.window_sec]
        for k in stale:
            self._hits.pop(k, None)
        if len(self._hits) > self.max_keys:
            oldest = sorted(self._hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0)
            for k, _ in oldest[: len(self._hits) - self.max_keys // 2]:
                self._hits.pop(k, None)

    def is_blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            arr = [t for t in self._hits.get(key, []) if now - t < self.window_sec]
            if arr:
                self._hits[key] = arr
            else:
                self._hits.pop(key, None)
            return len(arr) >= self.max_failures

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._evict_if_needed(now)
            arr = [t for t in self._hits.get(key, []) if now - t < self.window_sec]
            arr.append(now)
            self._hits[key] = arr

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


def _sanitize_log_summary(text: str) -> str:
    return _SANITIZE_PATH_RE.sub("<local-path>", str(text or ""))[:220]


def _tasks_payload(store: InboxStore) -> dict[str, Any]:
    raw_tasks = sort_tasks_with_lead_time(store.list_tasks(include_done=True))
    now_dt = datetime.now()
    tasks: list[dict[str, Any]] = []
    todo_cnt = 0
    done_cnt = 0
    high_cnt = 0
    platform_counts = {"all": len(raw_tasks), "wechat": 0, "qq": 0, "wecom": 0, "manual": 0}
    for t in raw_tasks:
        lt = evaluate_task_lead_time(t, now=now_dt)
        d = t.to_dict()
        d["lead_badge"] = lt.get("advance_badge") or ""
        d["is_expired"] = bool(lt.get("is_expired"))
        d["is_in_advance_window"] = bool(lt.get("is_in_advance_window"))
        d["days_left"] = lt.get("days_left")
        tasks.append(d)
        if t.status == "done":
            done_cnt += 1
        else:
            todo_cnt += 1
            if t.priority == "high":
                high_cnt += 1
        plat = t.source_platform or "wechat"
        platform_counts[plat] = platform_counts.get(plat, 0) + 1

    logs = [
        {
            "id": lg.id,
            "synced_at": lg.synced_at,
            "trigger_type": lg.trigger_type,
            "agent_name": lg.agent_name,
            "bundles_scanned": lg.bundles_scanned,
            "new_tasks_count": lg.new_tasks_count,
            "summary": _sanitize_log_summary(lg.summary),
            "status": lg.status,
        }
        for lg in store.list_sync_logs(limit=10)
    ]
    return {
        "ok": True,
        "rev": store.revision,
        "server_time": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "tasks": tasks,
        "sync_logs": logs,
        "counts": {
            "todo": todo_cnt,
            "done": done_cnt,
            "high": high_cnt,
            "total": len(tasks),
        },
        "platform_counts": platform_counts,
    }


class _SnapshotCache:
    """Revision-keyed pre-serialized JSON + Gzip + ETag cache for sub-millisecond `/api/tasks`."""

    def __init__(self, store: InboxStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._rev: str = ""
        self._minute_bucket: int = -1
        self._last_check_mono: float = 0.0
        self._json_bytes: bytes = b""
        self._gzip_bytes: bytes = b""
        self._etag: str = ""
        store.add_change_listener(self.invalidate)

    def invalidate(self) -> None:
        with self._lock:
            self._last_check_mono = 0.0
            self._rev = ""

    def get_bundle(self) -> tuple[bytes, bytes, str, str]:
        now_mono = time.monotonic()
        minute_bucket = int(time.time() // 60)
        with self._lock:
            # Fast-path: within 50ms of last stat check (and no in-process write), return pre-serialized bytes in O(1)
            if (
                self._json_bytes
                and self._rev
                and self._minute_bucket == minute_bucket
                and (now_mono - self._last_check_mono) < 0.05
            ):
                return self._json_bytes, self._gzip_bytes, self._etag, self._rev

            rev = self._store.revision
            self._last_check_mono = now_mono
            if self._json_bytes and self._rev == rev and self._minute_bucket == minute_bucket:
                return self._json_bytes, self._gzip_bytes, self._etag, rev
            payload = _tasks_payload(self._store)
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            gz = gzip.compress(raw, compresslevel=5) if len(raw) >= 1024 else b""
            etag = f'W/"{hashlib.sha1(raw).hexdigest()[:16]}"'
            self._rev = rev
            self._minute_bucket = minute_bucket
            self._json_bytes = raw
            self._gzip_bytes = gz
            self._etag = etag
            return raw, gz, etag, rev


class _HtmlShellCache:
    """Caches mobile_ui.html in memory with mtime-based reload."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._mtime_ns: int = -1
        self._authed_bytes: bytes = b""
        self._unauthed_bytes: bytes = b""

    def render(self, *, authed: bool) -> bytes:
        try:
            mtime_ns = os.stat(self._path).st_mtime_ns
        except OSError:
            mtime_ns = 0
        with self._lock:
            if mtime_ns != self._mtime_ns or not self._authed_bytes:
                raw_text = self._path.read_text(encoding="utf-8")
                self._authed_bytes = raw_text.replace("__INITIAL_AUTH__", "true").encode("utf-8")
                self._unauthed_bytes = raw_text.replace("__INITIAL_AUTH__", "false").encode("utf-8")
                self._mtime_ns = mtime_ns
            return self._authed_bytes if authed else self._unauthed_bytes


def create_mobile_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    token: str,
    store: InboxStore | None = None,
    ui_html_path: Path = MOBILE_UI_HTML_PATH,
) -> ThreadingHTTPServer:
    inbox_store = store or InboxStore()
    limiter = _RateLimiter()
    expected_token = token.strip()
    if not expected_token:
        raise ValueError("Mobile sync server requires a non-empty access token")
    snap_cache = _SnapshotCache(inbox_store)
    html_cache = _HtmlShellCache(Path(ui_html_path))

    # Event condition for instant SSE wake-up when store mutates in-process
    sse_cond = threading.Condition()
    stop_evt = threading.Event()

    def _wake_sse() -> None:
        with sse_cond:
            sse_cond.notify_all()

    inbox_store.add_change_listener(_wake_sse)

    class _MobileHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

        def shutdown(self) -> None:
            stop_evt.set()
            _wake_sse()
            inbox_store.remove_change_listener(_wake_sse)
            super().shutdown()

    class MobileTodoHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _client_ip(self) -> str:
            forwarded = self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For")
            if forwarded:
                return forwarded.split(",")[0].strip()
            return self.client_address[0] if self.client_address else "unknown"

        def _is_https(self) -> bool:
            proto = (self.headers.get("X-Forwarded-Proto") or "").lower()
            cf_visitor = (self.headers.get("CF-Visitor") or "").lower()
            return proto == "https" or '"https"' in cf_visitor

        def _valid_token(self, candidate: str) -> bool:
            if not candidate:
                return False
            return hmac.compare_digest(candidate.encode("utf-8"), expected_token.encode("utf-8"))

        def _extract_auth_token(self) -> str:
            auth_hdr = self.headers.get("Authorization") or ""
            if auth_hdr.startswith("Bearer "):
                return auth_hdr[7:].strip()
            cookie_hdr = self.headers.get("Cookie") or ""
            if cookie_hdr:
                jar = cookies.SimpleCookie()
                try:
                    jar.load(cookie_hdr)
                    if COOKIE_NAME in jar:
                        return jar[COOKIE_NAME].value.strip()
                except Exception:
                    pass
            return ""

        def _is_authenticated(self) -> bool:
            return self._valid_token(self._extract_auth_token())

        def _make_cookie_header(self, value: str, *, clear: bool = False) -> str:
            parts = [f"{COOKIE_NAME}={value}", "Path=/", "HttpOnly", "SameSite=Lax"]
            if clear:
                parts.append("Max-Age=0")
            else:
                parts.append("Max-Age=2592000")  # 30 days
            if self._is_https():
                parts.append("Secure")
            return "; ".join(parts)

        def _accepts_gzip(self) -> bool:
            return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra_headers: dict[str, str] | None = None,
            *,
            cache_control: str = "no-store",
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", cache_control)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _send_json(
            self,
            status: int,
            payload: dict[str, Any],
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8", extra_headers)

        def _read_json_body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                return {}
            if length <= 0 or length > 65536:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

        def _require_auth(self) -> bool:
            if self._is_authenticated():
                return True
            self._send_json(401, {"ok": False, "error": "Unauthorized"})
            return False

        def _handle_sse_events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            last_rev = inbox_store.revision
            try:
                init_msg = f"event: rev\ndata: {json.dumps({'rev': last_rev})}\n\n".encode("utf-8")
                self.wfile.write(init_msg)
                self.wfile.flush()
                while not stop_evt.is_set():
                    with sse_cond:
                        sse_cond.wait_for(
                            lambda: stop_evt.is_set() or inbox_store.revision != last_rev,
                            timeout=15.0,
                        )
                    if stop_evt.is_set():
                        break
                    cur_rev = inbox_store.revision
                    if cur_rev != last_rev:
                        last_rev = cur_rev
                        chunk = f"event: rev\ndata: {json.dumps({'rev': cur_rev})}\n\n".encode("utf-8")
                    else:
                        chunk = b": keepalive\n\n"
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json(200, {"ok": True, "service": "mobile-todo-sync"})
                return

            if path == "/manifest.webmanifest":
                self._send_bytes(
                    200,
                    _MANIFEST_BYTES,
                    "application/manifest+json; charset=utf-8",
                    cache_control="public, max-age=3600",
                )
                return

            if path == "/icon.svg":
                self._send_bytes(
                    200,
                    _APP_ICON_BYTES,
                    "image/svg+xml; charset=utf-8",
                    cache_control="public, max-age=86400",
                )
                return

            if path in ("/", "/index.html"):
                magic_k = (qs.get("k") or [""])[0].strip()
                if magic_k:
                    ip = self._client_ip()
                    if not limiter.is_blocked(ip) and self._valid_token(magic_k):
                        limiter.clear(ip)
                        self.send_response(302)
                        self.send_header("Location", "/")
                        self.send_header("Set-Cookie", self._make_cookie_header(expected_token))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Referrer-Policy", "no-referrer")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    limiter.record_failure(ip)

                html_bytes = html_cache.render(authed=self._is_authenticated())
                self._send_bytes(200, html_bytes, "text/html; charset=utf-8")
                return

            if path == "/api/events":
                if not self._require_auth():
                    return
                self._handle_sse_events()
                return

            if path == "/api/tasks":
                if not self._require_auth():
                    return
                raw_json, gz_json, etag, _rev = snap_cache.get_bundle()
                inm = (self.headers.get("If-None-Match") or "").strip()
                if inm and inm == etag:
                    self._send_bytes(
                        304,
                        b"",
                        "application/json; charset=utf-8",
                        extra_headers={"ETag": etag, "Vary": "Accept-Encoding"},
                        cache_control="private, no-cache",
                    )
                    return

                extra = {"ETag": etag, "Vary": "Accept-Encoding"}
                if gz_json and self._accepts_gzip():
                    extra["Content-Encoding"] = "gzip"
                    self._send_bytes(
                        200,
                        gz_json,
                        "application/json; charset=utf-8",
                        extra_headers=extra,
                        cache_control="private, no-cache",
                    )
                    return

                self._send_bytes(
                    200,
                    raw_json,
                    "application/json; charset=utf-8",
                    extra_headers=extra,
                    cache_control="private, no-cache",
                )
                return

            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/auth":
                ip = self._client_ip()
                if limiter.is_blocked(ip):
                    self._send_json(429, {"ok": False, "error": "尝试次数过多，请 5 分钟后再试"})
                    return
                body = self._read_json_body()
                candidate = str(body.get("token") or "").strip()
                if self._valid_token(candidate):
                    limiter.clear(ip)
                    self._send_json(
                        200,
                        {"ok": True},
                        extra_headers={"Set-Cookie": self._make_cookie_header(expected_token)},
                    )
                    return
                limiter.record_failure(ip)
                self._send_json(401, {"ok": False, "error": "访问口令不正确"})
                return

            if path == "/api/logout":
                self._send_json(
                    200,
                    {"ok": True},
                    extra_headers={"Set-Cookie": self._make_cookie_header("", clear=True)},
                )
                return

            if not self._require_auth():
                return

            if path == "/api/tasks":
                body = self._read_json_body()
                title = str(body.get("title") or "").strip()
                if not title:
                    self._send_json(400, {"ok": False, "error": "待办标题不能为空"})
                    return
                priority = str(body.get("priority") or "normal").strip().lower()
                if priority not in ("high", "normal", "low"):
                    priority = "normal"
                source_platform = str(body.get("source_platform") or "manual").strip().lower()
                task, created = inbox_store.add_task(
                    title=title,
                    detail=str(body.get("detail") or "").strip(),
                    deadline=str(body.get("deadline") or "").strip(),
                    priority=priority,
                    source_title=str(body.get("source_title") or "手机端添加").strip(),
                    source_platform=source_platform,
                    deduplicate=False,
                )
                self._send_json(200, {"ok": True, "created": created, "task": task.to_dict()})
                return

            if path == "/api/tasks/restore":
                body = self._read_json_body()
                task_data = body.get("task") if isinstance(body.get("task"), dict) else body
                if not str(task_data.get("title") or "").strip():
                    self._send_json(400, {"ok": False, "error": "待恢复的待办标题不能为空"})
                    return
                restored = inbox_store.restore_task(task_data)
                self._send_json(200, {"ok": True, "task": restored.to_dict()})
                return

            if path == "/api/tasks/bulk-toggle":
                body = self._read_json_body()
                raw_ids = body.get("ids") if isinstance(body.get("ids"), list) else []
                try:
                    ids = [int(x) for x in raw_ids]
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid task ids"})
                    return
                done = bool(body.get("done", True))
                changed = inbox_store.bulk_toggle_tasks(ids, done)
                self._send_json(200, {"ok": True, "changed": changed, "done": done})
                return

            if path == "/api/tasks/clear-done":
                removed = inbox_store.clear_completed_tasks()
                self._send_json(200, {"ok": True, "removed": removed})
                return

            # /api/tasks/<id>/toggle
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and parts[3] == "toggle":
                try:
                    task_id = int(parts[2])
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid task id"})
                    return
                body = self._read_json_body()
                done = bool(body.get("done", True))
                inbox_store.toggle_task(task_id, done)
                self._send_json(200, {"ok": True, "id": task_id, "done": done})
                return

            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_PATCH(self) -> None:
            if not self._require_auth():
                return
            parsed = urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "tasks":
                try:
                    task_id = int(parts[2])
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid task id"})
                    return
                body = self._read_json_body()
                try:
                    updated = inbox_store.update_task(
                        task_id,
                        title=body.get("title") if "title" in body else None,
                        detail=body.get("detail") if "detail" in body else None,
                        deadline=body.get("deadline") if "deadline" in body else None,
                        priority=body.get("priority") if "priority" in body else None,
                        source_platform=body.get("source_platform") if "source_platform" in body else None,
                        status=body.get("status") if "status" in body else None,
                    )
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
                if updated is None:
                    self._send_json(404, {"ok": False, "error": "Task not found"})
                    return
                self._send_json(200, {"ok": True, "task": updated.to_dict()})
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_DELETE(self) -> None:
            if not self._require_auth():
                return
            parsed = urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "tasks":
                try:
                    task_id = int(parts[2])
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid task id"})
                    return
                deleted = inbox_store.get_task(task_id)
                inbox_store.delete_task(task_id)
                self._send_json(
                    200,
                    {"ok": True, "id": task_id, "deleted": deleted.to_dict() if deleted else None},
                )
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

    return _MobileHTTPServer((host, int(port)), MobileTodoHandler)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(prog="mobile-todo-server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rotate-token", action="store_true")
    parser.add_argument("--show-token", action="store_true")
    args = parser.parse_args(argv)

    state = load_or_create_mobile_state(rotate_token=args.rotate_token, port=args.port)
    token = str(state["token"])

    if args.show_token:
        print(json.dumps({"ok": True, "port": args.port, "token": token, "public_url": state.get("public_url", "")}, ensure_ascii=False))
        return 0

    server = create_mobile_server(host=args.host, port=args.port, token=token)
    print(f"Mobile To-Do Sync Server running at http://{args.host}:{args.port}", flush=True)
    print(f"Protected by secret token (saved in {MOBILE_SYNC_STATE_PATH})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
