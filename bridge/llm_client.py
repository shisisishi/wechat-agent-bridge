"""Stdlib-only multi-backend LLM client for WeChat Agent Bridge.

Supports:
- Local Ollama (`/api/tags`, `/api/chat`)
- DeepSeek official API (OpenAI-compatible)
- Local OpenAI-compatible servers (LM Studio / vLLM / llama.cpp)
- Custom OpenAI-compatible cloud APIs (SiliconFlow / DashScope / Moonshot / OpenAI)

Zero external pip dependencies. Never leaks raw API keys in logs or exceptions.
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

# Remember endpoints/models that reject OpenAI `response_format: json_object` so we never waste an extra 400 roundtrip
_NO_JSON_MODE_ENDPOINTS: dict[tuple[str, str], bool] = {}

LLM_PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "本地部署 · Ollama（完全离线免费）",
        "default_url": "http://127.0.0.1:11434",
        "default_model": "qwen2.5:7b",
        "suggested_models": [
            "qwen2.5:7b",
            "qwen3:8b",
            "deepseek-r1:8b",
            "llama3.1:8b",
        ],
        "requires_api_key": False,
        "privacy_hint": "完全在本机运行，聊天记录绝不离开你的电脑，无需 API Key 且零费用。",
    },
    "deepseek": {
        "label": "DeepSeek 官方 API",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "suggested_models": [
            "deepseek-chat",
            "deepseek-reasoner",
        ],
        "requires_api_key": True,
        "privacy_hint": "仅将过滤后的新消息摘要加密发送至 DeepSeek 官方 API 提炼待办，按量计费。",
    },
    "local_openai": {
        "label": "本地部署 · LM Studio / vLLM（OpenAI 兼容）",
        "default_url": "http://127.0.0.1:1234/v1",
        "default_model": "qwen2.5-7b-instruct",
        "suggested_models": [
            "qwen2.5-7b-instruct",
            "qwen3-8b",
            "deepseek-r1-distill-qwen-7b",
            "llama-3.1-8b-instruct",
        ],
        "requires_api_key": False,
        "privacy_hint": "连接本机或局域网 OpenAI 兼容推理服务，数据不出内网，API Key 选填。",
    },
    "openai_compatible": {
        "label": "自定义 OpenAI 兼容 API（硅基流动/通义/Kimi等）",
        "default_url": "https://api.openai.com/v1",
        "default_model": "deepseek-chat",
        "suggested_models": [
            "deepseek-chat",
            "Qwen/Qwen2.5-7B-Instruct",
            "qwen-plus",
            "moonshot-v1-8k",
            "gpt-4o-mini",
        ],
        "requires_api_key": True,
        "privacy_hint": "仅将过滤后的新消息摘要发送至你配置的自定义云端 API 服务商。",
    },
}

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})
_THINK_BLOCK_RE = re.compile(r"<think\b[^>]*>.*?</think>", flags=re.IGNORECASE | re.DOTALL)
_VERSION_SUFFIX_RE = re.compile(r"/v\d+$", flags=re.IGNORECASE)


def mask_api_key(key: str) -> str:
    """Safely mask secret API keys (e.g. `key-a***9f`) for UI display and logs."""
    raw = str(key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 4:
        return "***"
    if len(raw) <= 8:
        return f"{raw[:2]}***{raw[-1:]}"
    return f"{raw[:5]}***{raw[-2:]}"


def _sanitize_error_text(text: str, api_key: str = "") -> str:
    """Remove any raw API key or Bearer secret from error messages."""
    cleaned = str(text or "")
    secret = str(api_key or "").strip()
    if secret:
        cleaned = cleaned.replace(secret, mask_api_key(secret))
    cleaned = re.sub(
        r"(Bearer\s+)([A-Za-z0-9._\-]{6,})",
        lambda m: f"{m.group(1)}{mask_api_key(m.group(2))}",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned


def _strip_openai_endpoint_tail(base_url: str) -> tuple[str, bool]:
    """Strip trailing `/chat/completions` or `/models` and report whether a version path exists."""
    url = str(base_url or "").strip().rstrip("/")
    if not url:
        return "", False
    lower = url.lower()
    had_explicit_endpoint = False
    for suffix in ("/chat/completions", "/models"):
        if lower.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            lower = url.lower()
            had_explicit_endpoint = True
            break
    has_version = bool(_VERSION_SUFFIX_RE.search(url))
    return url, (has_version or had_explicit_endpoint)


def normalize_openai_chat_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL into `.../chat/completions` without double `/v1`."""
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().endswith("/chat/completions"):
        return raw
    root, keep_root = _strip_openai_endpoint_tail(raw)
    if not root:
        return ""
    if keep_root:
        return f"{root}/chat/completions"
    return f"{root}/v1/chat/completions"


def normalize_openai_models_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL into `.../models` without double `/v1`."""
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().endswith("/models"):
        return raw
    root, keep_root = _strip_openai_endpoint_tail(raw)
    if not root:
        return ""
    if keep_root:
        return f"{root}/models"
    return f"{root}/v1/models"


def _opener_for_url(url: str) -> urllib.request.OpenerDirector:
    """Bypass system HTTP proxy for local addresses; keep normal proxy/HTTPS for cloud URLs."""
    try:
        host = (urllib.parse.urlparse(str(url or "")).hostname or "").strip().lower()
    except Exception:
        host = ""
    if host in _LOCAL_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def resolve_llm_settings(config: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve effective LLM settings from `auto_worker.json` with env fallbacks."""
    cfg = dict(config) if isinstance(config, dict) else {}
    backend = str(cfg.get("backend") or "ollama").strip().lower()
    preset = LLM_PROVIDER_PRESETS.get(backend)
    ollama_models_dir = str(cfg.get("ollama_models_dir") or os.environ.get("OLLAMA_MODELS", "")).strip()
    keep_alive = str(cfg.get("keep_alive") or "30s").strip()

    raw_timeout = cfg.get("timeout_sec")
    default_timeout = 90.0 if backend in ("ollama", "local_openai") else 45.0
    try:
        timeout_sec = float(raw_timeout) if raw_timeout not in (None, "") else default_timeout
    except (TypeError, ValueError):
        timeout_sec = default_timeout
    if timeout_sec <= 0:
        timeout_sec = default_timeout

    if backend == "deepseek":
        p = LLM_PROVIDER_PRESETS["deepseek"]
        base_url = str(cfg.get("deepseek_url") or p["default_url"]).strip()
        model = str(cfg.get("deepseek_model") or p["default_model"]).strip()
        api_key = (
            str(cfg.get("deepseek_api_key") or "").strip()
            or os.environ.get("DEEPSEEK_API_KEY", "").strip()
        )
        requires_api_key = bool(p["requires_api_key"])
        provider_label = str(p["label"])
    elif backend == "local_openai":
        p = LLM_PROVIDER_PRESETS["local_openai"]
        base_url = str(cfg.get("api_base_url") or p["default_url"]).strip()
        model = str(cfg.get("api_model") or p["default_model"]).strip()
        api_key = str(cfg.get("api_key") or "").strip()
        requires_api_key = bool(p["requires_api_key"])
        provider_label = str(p["label"])
    elif backend == "openai_compatible":
        p = LLM_PROVIDER_PRESETS["openai_compatible"]
        base_url = str(cfg.get("api_base_url") or p["default_url"]).strip()
        model = str(cfg.get("api_model") or p["default_model"]).strip()
        api_key = (
            str(cfg.get("api_key") or "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        requires_api_key = bool(p["requires_api_key"])
        provider_label = str(p["label"])
    elif backend == "ollama":
        p = LLM_PROVIDER_PRESETS["ollama"]
        base_url = str(cfg.get("ollama_url") or p["default_url"]).strip()
        model = str(cfg.get("model") or p["default_model"]).strip()
        api_key = ""
        requires_api_key = bool(p["requires_api_key"])
        provider_label = str(p["label"])
    else:
        p = preset or LLM_PROVIDER_PRESETS["ollama"]
        base_url = str(cfg.get("api_base_url") or cfg.get("ollama_url") or p["default_url"]).strip()
        model = str(cfg.get("model") or cfg.get("api_model") or p["default_model"]).strip()
        api_key = str(cfg.get("api_key") or "").strip()
        requires_api_key = bool(p.get("requires_api_key", False))
        provider_label = str(p.get("label") or backend)

    return {
        "backend": backend,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout_sec": timeout_sec,
        "ollama_models_dir": ollama_models_dir,
        "requires_api_key": requires_api_key,
        "provider_label": provider_label,
        "keep_alive": keep_alive,
    }


def _ensure_resolved(settings: dict[str, Any] | None) -> dict[str, Any]:
    if isinstance(settings, dict) and "base_url" in settings and "backend" in settings and "model" in settings:
        resolved = dict(settings)
        backend = str(resolved.get("backend") or "ollama").strip().lower()
        preset = LLM_PROVIDER_PRESETS.get(backend, {})
        resolved["backend"] = backend
        resolved.setdefault("api_key", "")
        resolved.setdefault("timeout_sec", 90.0 if backend in ("ollama", "local_openai") else 45.0)
        resolved.setdefault("requires_api_key", bool(preset.get("requires_api_key", False)))
        resolved.setdefault("provider_label", str(preset.get("label") or backend))
        resolved.setdefault("ollama_models_dir", os.environ.get("OLLAMA_MODELS", "").strip())
        resolved.setdefault("keep_alive", "30s")
        return resolved
    return resolve_llm_settings(settings)


def strip_thinking_blocks(text: str) -> str:
    """Strip `<think>...</think>` blocks emitted by DeepSeek-R1 / Qwen3 thinking models."""
    cleaned = _THINK_BLOCK_RE.sub("", str(text or ""))
    # Handle truncated unclosed `<think>` prefix if JSON appears after or no closing tag exists
    if re.match(r"^\s*<think\b[^>]*>", cleaned, flags=re.IGNORECASE):
        brace_idx = cleaned.find("{")
        if brace_idx != -1:
            cleaned = cleaned[brace_idx:]
        else:
            cleaned = re.sub(r"^\s*<think\b[^>]*>", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from LLM text, safely handling `<think>` tags and code fences."""
    text = strip_thinking_blocks(raw_text)
    if not text:
        return {}
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return {"tasks": parsed}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {}


def _read_http_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace").strip()
    except Exception:
        body = ""
    return body[:300]


def _format_connection_error(exc: Exception, *, api_key: str = "", backend: str = "") -> str:
    """Convert network/HTTP exceptions into concise Chinese diagnostics without leaking secrets."""
    if isinstance(exc, urllib.error.HTTPError):
        code = int(getattr(exc, "code", 0) or 0)
        body = _sanitize_error_text(_read_http_error_body(exc), api_key)
        if code == 401:
            return "API Key 无效或未授权（HTTP 401），请检查密钥是否正确。"
        if code == 402:
            return "账户余额不足（HTTP 402），请先前往服务商控制台充值。"
        if code == 403:
            return "无权访问该接口或模型（HTTP 403），请检查 API Key 权限。"
        if code == 404:
            return "接口地址或模型名称错误（HTTP 404），请检查 Base URL 与模型名。"
        if code == 429:
            return "请求过于频繁或配额受限（HTTP 429），请稍后再试。"
        detail = f"：{body}" if body else ""
        return f"接口返回异常（HTTP {code}）{detail}"

    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "连接超时，请检查网络、代理设置或目标服务响应状态。"

    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            return "连接超时，请检查网络、代理设置或目标服务响应状态。"
        reason_str = _sanitize_error_text(str(reason), api_key)
        lower = reason_str.lower()
        if "refused" in lower or "10061" in lower or "actively refused" in lower:
            if backend == "ollama":
                return "连接被拒绝：本地 Ollama 服务未启动（默认端口 11434），请先启动 Ollama。"
            return "连接被拒绝：本地推理服务未启动或端口填写有误，请先启动服务。"
        return f"网络请求失败：{reason_str}"

    msg = _sanitize_error_text(str(exc), api_key)
    if "timed out" in msg.lower():
        return "连接超时，请检查网络、代理设置或目标服务响应状态。"
    return f"请求异常：{msg}"


def list_available_models(settings: dict[str, Any], timeout_sec: float = 8.0) -> dict[str, Any]:
    """Query available model names from Ollama `/api/tags` or OpenAI-compatible `/models`."""
    cfg = _ensure_resolved(settings)
    backend = cfg["backend"]
    base_url = str(cfg.get("base_url") or "").strip()
    api_key = str(cfg.get("api_key") or "").strip()

    if not base_url:
        return {"ok": False, "models": [], "error": "请先填写接口地址（Base URL）。"}

    headers = {"Accept": "application/json"}
    if backend == "ollama":
        url = f"{base_url.rstrip('/')}/api/tags"
    else:
        url = normalize_openai_models_url(base_url)
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = _opener_for_url(url)
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return {
            "ok": False,
            "models": [],
            "error": _format_connection_error(exc, api_key=api_key, backend=backend),
        }

    models: list[str] = []
    seen: set[str] = set()
    if backend == "ollama":
        raw_items = data.get("models") if isinstance(data, dict) else []
        for item in raw_items or []:
            name = str((item or {}).get("name") or "").strip() if isinstance(item, dict) else ""
            if name and name not in seen:
                seen.add(name)
                models.append(name)
    else:
        raw_items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for item in raw_items or []:
            if isinstance(item, dict):
                mid = str(item.get("id") or item.get("name") or "").strip()
            else:
                mid = str(item or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)
    return {"ok": True, "models": models, "error": ""}


def _ollama_model_installed(target_model: str, installed_models: list[str]) -> bool:
    target = str(target_model or "").strip().lower()
    if not target:
        return False
    lowered = {m.strip().lower() for m in installed_models if m}
    if target in lowered:
        return True
    if ":" not in target and f"{target}:latest" in lowered:
        return True
    return False


def test_llm_connection(settings: dict[str, Any], timeout_sec: float = 15.0) -> dict[str, Any]:
    """Perform a lightweight real connectivity test for the configured LLM provider."""
    cfg = _ensure_resolved(settings)
    backend = cfg["backend"]
    base_url = str(cfg.get("base_url") or "").strip()
    model = str(cfg.get("model") or "").strip()
    api_key = str(cfg.get("api_key") or "").strip()
    requires_api_key = bool(cfg.get("requires_api_key"))

    t0 = time.perf_counter()
    if not base_url:
        return {"ok": False, "latency_ms": 0, "message": "请先填写接口地址（Base URL）。", "models": []}
    if not model:
        return {"ok": False, "latency_ms": 0, "message": "请先填写或选择一个模型名称。", "models": []}

    if backend == "ollama":
        res = list_available_models(cfg, timeout_sec=timeout_sec)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if not res["ok"]:
            return {"ok": False, "latency_ms": latency_ms, "message": res["error"], "models": []}
        models = res["models"]
        if _ollama_model_installed(model, models):
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "message": f"连接成功！Ollama 已就绪，模型「{model}」已安装（共 {len(models)} 个本地模型）。",
                "models": models,
            }
        installed_hint = "、".join(models[:6]) if models else "（当前尚未拉取任何模型）"
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "message": f"Ollama 服务已运行，但未找到模型「{model}」。请先运行 `ollama pull {model}`，或选择已安装模型：{installed_hint}。",
            "models": models,
        }

    if requires_api_key and not api_key:
        return {
            "ok": False,
            "latency_ms": 0,
            "message": "请先填写 API Key（或配置对应环境变量）后再测试连接。",
            "models": [],
        }

    chat_url = normalize_openai_chat_url(base_url)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK"}],
        "max_tokens": 8,
    }
    req = urllib.request.Request(
        chat_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    opener = _opener_for_url(chat_url)
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "message": _format_connection_error(exc, api_key=api_key, backend=backend),
            "models": [],
        }

    latency_ms = int((time.perf_counter() - t0) * 1000)
    if not isinstance(body, dict) or not (body.get("choices") or body.get("id")):
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "message": "接口已响应，但返回格式不符合 OpenAI Chat Completions 协议。",
            "models": [],
        }

    listed = list_available_models(cfg, timeout_sec=min(5.0, float(timeout_sec)))
    models = listed["models"] if listed.get("ok") else []
    return {
        "ok": True,
        "latency_ms": latency_ms,
        "message": f"连接成功！模型「{model}」响应正常（耗时 {latency_ms} ms）。",
        "models": models,
    }


def chat_json_completion(
    settings: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.05,
    max_tokens: int = 1024,
    num_ctx: int = 4096,
    ollama_format: Any = None,
) -> dict[str, Any]:
    """Call Ollama `/api/chat` or OpenAI-compatible `/chat/completions` and return parsed JSON dict."""
    cfg = _ensure_resolved(settings)
    backend = cfg["backend"]
    base_url = str(cfg.get("base_url") or "").strip()
    model = str(cfg.get("model") or "").strip()
    api_key = str(cfg.get("api_key") or "").strip()
    timeout_sec = float(cfg.get("timeout_sec") or (90.0 if backend in ("ollama", "local_openai") else 45.0))

    if backend == "ollama":
        url = f"{base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "keep_alive": str(cfg.get("keep_alive") or "30s"),
            "format": ollama_format if ollama_format is not None else "json",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": num_ctx,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = _opener_for_url(url)
        try:
            with opener.open(req, timeout=timeout_sec) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            raise RuntimeError(_format_connection_error(exc, backend="ollama")) from exc
        content = str(((data.get("message") or {}).get("content")) or "")
        return extract_json_object(content)

    if cfg.get("requires_api_key") and not api_key:
        raise RuntimeError(f"未配置 {cfg.get('provider_label') or backend} 的 API Key")

    chat_url = normalize_openai_chat_url(base_url)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    base_payload: dict[str, Any] = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    opener = _opener_for_url(chat_url)
    cap_key = (chat_url, model)
    no_json_mode = _NO_JSON_MODE_ENDPOINTS.get(cap_key, False)

    def _post(body_obj: dict[str, Any]) -> dict[str, Any]:
        raw_body = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
        last_exc: Exception | None = None
        for attempt in range(2):
            req = urllib.request.Request(
                chat_url,
                data=raw_body,
                headers=headers,
                method="POST",
            )
            try:
                with opener.open(req, timeout=timeout_sec) as resp:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as exc:
                code = int(getattr(exc, "code", 0) or 0)
                if attempt == 0 and code in (429, 502, 503, 504):
                    last_exc = exc
                    time.sleep(0.4)
                    continue
                raise
            except Exception as exc:
                last_exc = exc
                raise
        raise last_exc  # pragma: no cover

    if no_json_mode:
        try:
            data = _post(base_payload)
        except Exception as exc:
            raise RuntimeError(_format_connection_error(exc, api_key=api_key, backend=backend)) from exc
    else:
        payload_with_json = dict(base_payload)
        payload_with_json["response_format"] = {"type": "json_object"}
        try:
            data = _post(payload_with_json)
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            err_body = _read_http_error_body(exc).lower()
            capability_hint = any(
                tok in err_body for tok in ("response_format", "json_object", "not supported", "unsupported", "schema")
            )
            should_retry_plain = code in (400, 422) or capability_hint
            if not should_retry_plain:
                raise RuntimeError(_format_connection_error(exc, api_key=api_key, backend=backend)) from exc
            try:
                data = _post(base_payload)
            except Exception as retry_exc:
                raise RuntimeError(_format_connection_error(retry_exc, api_key=api_key, backend=backend)) from retry_exc
            if capability_hint or code in (400, 422):
                _NO_JSON_MODE_ENDPOINTS[cap_key] = True
        except Exception as exc:
            raise RuntimeError(_format_connection_error(exc, api_key=api_key, backend=backend)) from exc

    choices = data.get("choices") or []
    message = (choices[0].get("message") if choices and isinstance(choices[0], dict) else {}) or {}
    content = str(message.get("content") or "").strip()
    if not content and message.get("reasoning_content"):
        content = str(message.get("reasoning_content") or "").strip()
    return extract_json_object(content)
