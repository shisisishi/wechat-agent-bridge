import { getConfig } from "../config.js";

export interface AiChatMessage {
  role: "system" | "user" | "assistant";
  content: string;
}

const VERSION_OR_SUBPATH_RE = /\/(?:v\d+(?:beta)?(?:\/openai)?|openai)$/i;

export function maskSecretToken(token: string): string {
  const raw = (token || "").trim();
  if (!raw) return "";
  if (raw.length <= 4) return "***";
  if (raw.length <= 8) return `${raw.slice(0, 2)}***${raw.slice(-1)}`;
  return `${raw.slice(0, 5)}***${raw.slice(-2)}`;
}

export function sanitizeAiErrorText(text: string, apiKey = ""): string {
  let cleaned = String(text || "");
  const secret = String(apiKey || "").trim();
  if (secret) {
    cleaned = cleaned.split(secret).join(maskSecretToken(secret));
  }
  cleaned = cleaned.replace(/(Bearer\s+)([A-Za-z0-9._\-]{6,})/gi, (_m, prefix, tok) => {
    return `${prefix}${maskSecretToken(tok)}`;
  });
  cleaned = cleaned.replace(/\b(sk-[A-Za-z0-9._\-]{6,})\b/g, (tok) => maskSecretToken(tok));
  return cleaned.replace(/\s+/g, " ").trim().slice(0, 200);
}

export function normalizeAiChatUrl(rawUrl: string): string {
  let url = String(rawUrl || "").trim().replace(/\/+$/, "");
  if (!url) return "";
  if (url.toLowerCase().endsWith("/chat/completions")) {
    return url;
  }
  let keepRoot = false;
  if (url.toLowerCase().endsWith("/models")) {
    url = url.slice(0, -"/models".length).replace(/\/+$/, "");
    keepRoot = true;
  }
  if (!url) return "";
  if (keepRoot || VERSION_OR_SUBPATH_RE.test(url)) {
    return `${url}/chat/completions`;
  }
  return `${url}/v1/chat/completions`;
}

export async function callAi(
  messages: AiChatMessage[],
  options?: { temperature?: number; maxTokens?: number }
): Promise<string> {
  const config = getConfig();
  if (!config.aiEnabled || !config.aiApiUrl || !config.aiApiKey) {
    throw new Error("AI 功能未配置");
  }

  const url = normalizeAiChatUrl(config.aiApiUrl);
  const body: Record<string, unknown> = {
    model: config.aiModel || "gpt-4o-mini",
    messages,
    temperature: options?.temperature ?? 0.7,
    max_tokens: options?.maxTokens ?? 2000,
  };

  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${config.aiApiKey}`,
      },
      body: JSON.stringify(body),
    });
  } catch (err) {
    const detail = sanitizeAiErrorText(err instanceof Error ? err.message : String(err), config.aiApiKey);
    throw new Error(`AI 请求失败: ${detail || "网络异常"}`);
  }

  if (!res.ok) {
    const rawText = await res.text();
    const safeText = sanitizeAiErrorText(rawText, config.aiApiKey);
    throw new Error(safeText ? `AI API 错误 ${res.status}: ${safeText}` : `AI API 错误 ${res.status}`);
  }

  const data = await res.json();
  const msg = data.choices?.[0]?.message;
  return msg?.content || msg?.reasoning_content || "";
}

export function isAiEnabled(): boolean {
  const config = getConfig();
  return config.aiEnabled && !!config.aiApiUrl && !!config.aiApiKey;
}

export function extractAiJson<T = Record<string, unknown>>(raw: string): T | null {
  const codeBlock = raw.match(/```(?:json)?\s*\n?([\s\S]*?)\n?```/);
  const candidate = codeBlock ? codeBlock[1].trim() : raw.trim();
  const jsonMatch = candidate.match(/\{[\s\S]*\}/);
  if (!jsonMatch) return null;
  try {
    return JSON.parse(jsonMatch[0]) as T;
  } catch {
    try {
      return JSON.parse(candidate) as T;
    } catch {
      return null;
    }
  }
}
