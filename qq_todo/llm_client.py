"""Stdlib-only multi-backend LLM client for QQ 待办助手 (qq-todo-studio).

Supports:
- Local Ollama (`/api/tags`, `/api/chat`)
- Local OpenAI-compatible servers (LM Studio / vLLM / llama.cpp)
- DeepSeek official API (OpenAI-compatible)
- Custom OpenAI-compatible cloud APIs (SiliconFlow / DashScope / Moonshot / OpenAI)

Features `<think>` block stripping, localhost proxy bypass, and zero secret leaks.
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
        "privacy_hint": "完全在本机运行，QQ 群聊摘要绝不离开你的电脑，无需 API Key 且零费用。",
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
    "deepseek": {
        "label": "DeepSeek 官方 API",
        "default_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "suggested_models": [
            "deepseek-chat",
            "deepseek-reasoner",
        ],
        "requires_api_key": True,
        "privacy_hint": "仅将过滤水群后的精华消息摘要发送至 DeepSeek 官方 API 提炼待办。",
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
    """Safely mask secret API keys for UI display and logs."""
    raw = str(key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 4:
        return "***"
    if len(raw) <= 8:
        return f"{raw[:2]}***{raw[-1:]}"
    return f"{raw[:5]}***{raw[-2:]}"


def _sanitize_error_text(text: str, api_key: str = "") -> str:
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
    url = str(base_url or "").strip().rstrip("/")
    if not url:
        return "", False
    lower = url.lower()
    had_explicit = False
    for suffix in ("/chat/completions", "/models"):
        if lower.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
            lower = url.lower()
            had_explicit = True
            break
    has_version = bool(_VERSION_SUFFIX_RE.search(url))
    return url, (has_version or had_explicit)


def normalize_openai_chat_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL into `.../chat/completions`."""
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().endswith("/chat/completions"):
        return raw
    root, keep_root = _strip_openai_endpoint_tail(raw)
    if not root:
        return ""
    return f"{root}/chat/completions" if keep_root else f"{root}/v1/chat/completions"


def normalize_openai_models_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL into `.../models`."""
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().endswith("/models"):
        return raw
    root, keep_root = _strip_openai_endpoint_tail(raw)
    if not root:
        return ""
    return f"{root}/models" if keep_root else f"{root}/v1/models"


def _opener_for_url(url: str) -> urllib.request.OpenerDirector:
    """Bypass system HTTP proxy for local addresses; keep normal proxy for cloud URLs."""
    try:
        host = (urllib.parse.urlparse(str(url or "")).hostname or "").strip().lower()
    except Exception:
        host = ""
    if host in _LOCAL_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def resolve_llm_settings(config: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize LLM settings from either top-level `config` (`config['llm']`) or flat dict."""
    raw_cfg = dict(config) if isinstance(config, dict) else {}
    cfg = dict(raw_cfg["llm"]) if isinstance(raw_cfg.get("llm"), dict) else raw_cfg

    provider = str(cfg.get("provider") or cfg.get("backend") or "ollama").strip().lower()
    preset = LLM_PROVIDER_PRESETS.get(provider, LLM_PROVIDER_PRESETS["ollama"])

    base_url = str(cfg.get("base_url") or preset["default_url"]).strip()
    model = str(cfg.get("model") or preset["default_model"]).strip()
    api_key = str(cfg.get("api_key") or "").strip()
    if not api_key:
        if provider == "deepseek":
            api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        elif provider == "openai_compatible":
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()

    raw_timeout = cfg.get("timeout_sec")
    default_timeout = 60.0 if provider in ("ollama", "local_openai") else 45.0
    try:
        timeout_sec = float(raw_timeout) if raw_timeout not in (None, "") else default_timeout
    except (TypeError, ValueError):
        timeout_sec = default_timeout
    if timeout_sec <= 0:
        timeout_sec = default_timeout

    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout_sec": timeout_sec,
        "keep_alive": str(cfg.get("keep_alive") or "30s").strip(),
        "requires_api_key": bool(preset.get("requires_api_key", False)),
        "provider_label": str(preset.get("label") or provider),
    }


def strip_thinking_blocks(text: str) -> str:
    """Strip `<think>...</think>` blocks emitted by DeepSeek-R1 / Qwen3 thinking models."""
    cleaned = _THINK_BLOCK_RE.sub("", str(text or ""))
    if re.match(r"^\s*<think\b[^>]*>", cleaned, flags=re.IGNORECASE):
        brace_idx = cleaned.find("{")
        if brace_idx != -1:
            cleaned = cleaned[brace_idx:]
        else:
            cleaned = re.sub(r"^\s*<think\b[^>]*>", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from LLM text, handling `<think>` tags and code fences."""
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
        return exc.read().decode("utf-8", errors="replace").strip()[:300]
    except Exception:
        return ""


def _format_connection_error(exc: Exception, *, api_key: str = "", provider: str = "") -> str:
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
            if provider == "ollama":
                return "连接被拒绝：本地 Ollama 服务未启动（默认端口 11434），请先启动 Ollama。"
            return "连接被拒绝：本地推理服务未启动或端口填写有误，请先启动服务。"
        return f"网络请求失败：{reason_str}"

    msg = _sanitize_error_text(str(exc), api_key)
    if "timed out" in msg.lower():
        return "连接超时，请检查网络、代理设置或目标服务响应状态。"
    return f"请求异常：{msg}"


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


class LLMClient:
    """Unified multi-backend LLM client (`ollama`, `local_openai`, `deepseek`, `openai_compatible`)."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.settings = resolve_llm_settings(config)

    @property
    def provider(self) -> str:
        return str(self.settings["provider"])

    @property
    def base_url(self) -> str:
        return str(self.settings["base_url"])

    @property
    def model(self) -> str:
        return str(self.settings["model"])

    def fetch_models(self, timeout_sec: float = 8.0) -> dict[str, Any]:
        """Query available model names from Ollama `/api/tags` or OpenAI-compatible `/models`."""
        cfg = self.settings
        provider = cfg["provider"]
        base_url = cfg["base_url"]
        api_key = cfg["api_key"]

        if not base_url:
            return {"ok": False, "models": [], "error": "请先填写接口地址（Base URL）。"}

        headers = {"Accept": "application/json"}
        if provider == "ollama":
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
                "error": _format_connection_error(exc, api_key=api_key, provider=provider),
            }

        models: list[str] = []
        seen: set[str] = set()
        if provider == "ollama":
            raw_items = data.get("models") if isinstance(data, dict) else []
            for item in raw_items or []:
                name = str((item or {}).get("name") or "").strip() if isinstance(item, dict) else ""
                if name and name not in seen:
                    seen.add(name)
                    models.append(name)
        else:
            raw_items = (
                data.get("data")
                if isinstance(data, dict)
                else (data if isinstance(data, list) else [])
            )
            for item in raw_items or []:
                mid = (
                    str(item.get("id") or item.get("name") or "").strip()
                    if isinstance(item, dict)
                    else str(item or "").strip()
                )
                if mid and mid not in seen:
                    seen.add(mid)
                    models.append(mid)
        return {"ok": True, "models": models, "error": ""}

    def test_connection(self, timeout_sec: float = 15.0) -> dict[str, Any]:
        """Perform a lightweight real connectivity test for the configured LLM provider."""
        cfg = self.settings
        provider = cfg["provider"]
        base_url = cfg["base_url"]
        model = cfg["model"]
        api_key = cfg["api_key"]
        requires_api_key = bool(cfg["requires_api_key"])

        t0 = time.perf_counter()
        if not base_url:
            return {"ok": False, "latency_ms": 0, "message": "请先填写接口地址（Base URL）。", "models": []}
        if not model:
            return {"ok": False, "latency_ms": 0, "message": "请先填写或选择一个模型名称。", "models": []}

        if provider == "ollama":
            res = self.fetch_models(timeout_sec=timeout_sec)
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
                "message": _format_connection_error(exc, api_key=api_key, provider=provider),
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

        listed = self.fetch_models(timeout_sec=min(5.0, float(timeout_sec)))
        models = listed["models"] if listed.get("ok") else []
        return {
            "ok": True,
            "latency_ms": latency_ms,
            "message": f"连接成功！模型「{model}」响应正常（耗时 {latency_ms} ms）。",
            "models": models,
        }

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.05,
        max_tokens: int = 1024,
        num_ctx: int = 4096,
        ollama_format: Any = None,
    ) -> dict[str, Any]:
        """Call Ollama `/api/chat` or OpenAI-compatible `/chat/completions` and parse JSON."""
        cfg = self.settings
        provider = cfg["provider"]
        base_url = cfg["base_url"]
        model = cfg["model"]
        api_key = cfg["api_key"]
        timeout_sec = float(cfg["timeout_sec"])

        if provider == "ollama":
            url = f"{base_url.rstrip('/')}/api/chat"
            payload: dict[str, Any] = {
                "model": model,
                "stream": False,
                "keep_alive": cfg["keep_alive"],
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
                raise RuntimeError(_format_connection_error(exc, provider="ollama")) from exc
            content = str(((data.get("message") or {}).get("content")) or "")
            return extract_json_object(content)

        if cfg["requires_api_key"] and not api_key:
            raise RuntimeError(f"未配置 {cfg['provider_label']} 的 API Key")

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

        def _post(body_obj: dict[str, Any]) -> dict[str, Any]:
            req = urllib.request.Request(
                chat_url,
                data=json.dumps(body_obj, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with opener.open(req, timeout=timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))

        payload_with_json = dict(base_payload)
        payload_with_json["response_format"] = {"type": "json_object"}
        try:
            data = _post(payload_with_json)
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            err_body = _read_http_error_body(exc).lower()
            should_retry_plain = code in (400, 422) or any(
                tok in err_body
                for tok in ("response_format", "json_object", "not supported", "unsupported")
            )
            if not should_retry_plain:
                raise RuntimeError(
                    _format_connection_error(exc, api_key=api_key, provider=provider)
                ) from exc
            try:
                data = _post(base_payload)
            except Exception as retry_exc:
                raise RuntimeError(
                    _format_connection_error(retry_exc, api_key=api_key, provider=provider)
                ) from retry_exc
        except Exception as exc:
            raise RuntimeError(
                _format_connection_error(exc, api_key=api_key, provider=provider)
            ) from exc

        choices = data.get("choices") or []
        message = (choices[0].get("message") if choices and isinstance(choices[0], dict) else {}) or {}
        content = str(message.get("content") or "").strip()
        if not content and message.get("reasoning_content"):
            content = str(message.get("reasoning_content") or "").strip()
        return extract_json_object(content)


def list_available_models(config: dict[str, Any] | None, timeout_sec: float = 8.0) -> dict[str, Any]:
    return LLMClient(config).fetch_models(timeout_sec=timeout_sec)


def test_llm_connection(config: dict[str, Any] | None, timeout_sec: float = 15.0) -> dict[str, Any]:
    return LLMClient(config).test_connection(timeout_sec=timeout_sec)


def chat_json_completion(
    config: dict[str, Any] | None,
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.05,
    max_tokens: int = 1024,
    num_ctx: int = 4096,
    ollama_format: Any = None,
) -> dict[str, Any]:
    return LLMClient(config).chat_json(
        system_prompt,
        user_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        num_ctx=num_ctx,
        ollama_format=ollama_format,
    )
