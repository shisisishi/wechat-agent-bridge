import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";
import { describe, it, expect, afterEach } from "vitest";
import initSqlJs from "sql.js";
import { initConfig } from "../config.js";
import { closeAll } from "../db/manager.js";
import { clearShardCache, getMessages } from "../db/query-messages.js";
import { getChatStats } from "../db/stats.js";
import { callAi, normalizeAiChatUrl, sanitizeAiErrorText } from "../server/ai.js";
import { app, buildExportHtml } from "../server/api.js";

function md5Hex(s: string): string {
  return crypto.createHash("md5").update(s).digest("hex");
}

const tempDirs: string[] = [];
const origFetch = globalThis.fetch;

afterEach(() => {
  closeAll();
  clearShardCache();
  globalThis.fetch = origFetch;
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop()!;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

describe("Issue #3 regressions", () => {
  it("normalizes OpenAI-compatible chat URLs without missing /v1 or duplicating suffixes", () => {
    expect(normalizeAiChatUrl("https://example.invalid")).toBe(
      "https://example.invalid/v1/chat/completions"
    );
    expect(normalizeAiChatUrl("https://example.invalid/")).toBe(
      "https://example.invalid/v1/chat/completions"
    );
    expect(normalizeAiChatUrl("https://example.invalid/v1")).toBe(
      "https://example.invalid/v1/chat/completions"
    );
    expect(normalizeAiChatUrl("https://example.invalid/v1/chat/completions")).toBe(
      "https://example.invalid/v1/chat/completions"
    );
    expect(normalizeAiChatUrl("https://example.invalid/v1/models")).toBe(
      "https://example.invalid/v1/chat/completions"
    );
    expect(normalizeAiChatUrl("https://open.bigmodel.cn/api/paas/v4")).toBe(
      "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    );
    expect(
      normalizeAiChatUrl("https://generativelanguage.googleapis.com/v1beta/openai")
    ).toBe("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions");
  });

  it("callAi uses standard OpenAI fields without vendor thinking field and sanitizes errors", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wechat-cli-ai-"));
    tempDirs.push(dir);
    initConfig({
      dataDir: dir,
      aiEnabled: true,
      aiApiUrl: "https://example.invalid",
      aiApiKey: "sk-secret-test-123456",
      aiModel: "gpt-4o-mini",
    });

    let seenUrl = "";
    let seenBody: Record<string, unknown> = {};
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      seenUrl = String(input);
      seenBody = JSON.parse(String(init?.body || "{}"));
      return new Response(
        JSON.stringify({
          error: {
            message: "bad key Bearer sk-secret-test-123456 rejected",
          },
        }),
        { status: 401, headers: { "Content-Type": "application/json" } }
      );
    }) as typeof fetch;

    await expect(callAi([{ role: "user", content: "hi" }])).rejects.toThrow(/401/);
    expect(seenUrl).toBe("https://example.invalid/v1/chat/completions");
    expect(Object.prototype.hasOwnProperty.call(seenBody, "thinking")).toBe(false);
    expect(sanitizeAiErrorText("Bearer sk-secret-test-123456 failed", "sk-secret-test-123456")).not.toContain(
      "sk-secret-test-123456"
    );
  });

  it("prioritizes Name2Id real_sender_id mapping for messages, stats, and TXT/HTML export even when status=3", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wechat-cli-sender-"));
    tempDirs.push(dir);
    const msgDir = path.join(dir, "message");
    fs.mkdirSync(msgDir, { recursive: true });

    const SQL = await initSqlJs();
    const db = new SQL.Database();
    const selfWxid = "wxid_self_owner";
    const peerWxid = "wxid_peer_alice";
    const tableName = `Msg_${md5Hex(peerWxid)}`;

    db.run("CREATE TABLE Name2Id (user_name TEXT, is_session INTEGER)");
    db.run("INSERT INTO Name2Id (user_name, is_session) VALUES (?, 0)", [selfWxid]);
    db.run("INSERT INTO Name2Id (user_name, is_session) VALUES (?, 1)", [peerWxid]);

    db.run(`
      CREATE TABLE "${tableName}" (
        local_id INTEGER PRIMARY KEY AUTOINCREMENT,
        sort_seq INTEGER,
        create_time INTEGER,
        local_type INTEGER,
        message_content TEXT,
        compress_content TEXT,
        status INTEGER,
        source TEXT,
        packed_info_data BLOB,
        real_sender_id INTEGER
      )
    `);
    // Both messages share status=3; mapping rowid=1 => self, rowid=2 => peer
    db.run(
      `INSERT INTO "${tableName}" (sort_seq, create_time, local_type, message_content, compress_content, status, source, packed_info_data, real_sender_id)
       VALUES (1, 1700000100, 1, 'hello from self', NULL, 3, '', NULL, 1)`
    );
    db.run(
      `INSERT INTO "${tableName}" (sort_seq, create_time, local_type, message_content, compress_content, status, source, packed_info_data, real_sender_id)
       VALUES (2, 1700000200, 1, 'hello from peer', NULL, 3, '', NULL, 2)`
    );

    fs.writeFileSync(path.join(msgDir, "message_0.db"), Buffer.from(db.export()));
    db.close();

    initConfig({ dataDir: dir, selfWxid });

    const messages = await getMessages(dir, peerWxid, { limit: 20, reverse: false });
    expect(messages).toHaveLength(2);
    expect(messages[0].content).toBe("hello from self");
    expect(messages[0].isSelf).toBe(true);
    expect(messages[1].content).toBe("hello from peer");
    expect(messages[1].isSelf).toBe(false);
    expect(messages[1].sender).toBe(peerWxid);

    const stats = await getChatStats(dir, peerWxid, selfWxid);
    expect(stats).not.toBeNull();
    expect(stats!.myMessages).toBe(1);
    expect(stats!.theirMessages).toBe(1);

    const txtRes = await app.request(`/api/export?talker=${encodeURIComponent(peerWxid)}&format=txt`);
    expect(txtRes.status).toBe(200);
    const txtBody = await txtRes.text();
    const lines = txtBody.trim().split("\n");
    expect(lines[0]).toContain("我: hello from self");
    expect(lines[0]).not.toContain(peerWxid);
    expect(lines[1]).toContain(`${peerWxid}: hello from peer`);

    const htmlBody = buildExportHtml(peerWxid, messages);
    expect(htmlBody).toContain('<span class="sender">我</span>');
  });

  it("falls back to status === 2 when Name2Id/real_sender_id mapping is absent", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wechat-cli-fallback-"));
    tempDirs.push(dir);
    const msgDir = path.join(dir, "message");
    fs.mkdirSync(msgDir, { recursive: true });

    const SQL = await initSqlJs();
    const db = new SQL.Database();
    const peerWxid = "wxid_legacy_peer";
    const tableName = `Msg_${md5Hex(peerWxid)}`;

    db.run(`
      CREATE TABLE "${tableName}" (
        sort_seq INTEGER,
        create_time INTEGER,
        local_type INTEGER,
        message_content TEXT,
        compress_content TEXT,
        status INTEGER,
        source TEXT,
        packed_info_data BLOB
      )
    `);
    db.run(
      `INSERT INTO "${tableName}" (sort_seq, create_time, local_type, message_content, compress_content, status, source, packed_info_data)
       VALUES (1, 1700000100, 1, 'legacy self', NULL, 2, '', NULL)`
    );
    db.run(
      `INSERT INTO "${tableName}" (sort_seq, create_time, local_type, message_content, compress_content, status, source, packed_info_data)
       VALUES (2, 1700000200, 1, 'legacy other', NULL, 3, '', NULL)`
    );

    fs.writeFileSync(path.join(msgDir, "message_0.db"), Buffer.from(db.export()));
    db.close();

    initConfig({ dataDir: dir, selfWxid: "" });

    const messages = await getMessages(dir, peerWxid, { limit: 20, reverse: false });
    expect(messages[0].isSelf).toBe(true);
    expect(messages[1].isSelf).toBe(false);

    const stats = await getChatStats(dir, peerWxid);
    expect(stats!.myMessages).toBe(1);
    expect(stats!.theirMessages).toBe(1);
  });

  it("keeps settings page polling guard and extracts API error details in web UI", () => {
    const htmlPath = path.resolve(process.cwd(), "src/web/index.html");
    const html = fs.readFileSync(htmlPath, "utf-8");
    expect(html).toContain("else if (state.page !== 'settings')");
    expect(html).toContain("parsed.error");
  });
});
