# AGENTS.md — AI Agent Runbook for `wechat-agent-bridge`

> **Purpose**: High-signal technical reference for any AI Coding Agent (**Claude Code / Cursor / Codex / Antigravity / Windsurf / Cline / OpenClaw**) cloning or working inside this repository on another Windows machine.

---

## 1. Repository Map

```text
wechat-agent-bridge/
├── run.py                          # Unified CLI & GUI entry point (--app hybrid|wechat|qq|wecom, --wecom-callback, --detect, --update, --setup-mcp)
├── launch_desktop.pyw              # Windowless Windows GUI launcher wrapper
├── requirements.txt                # Pure-wheel Python deps: PySide6, Pillow, pywin32, cryptography (no C compiler needed)
├── bridge/                         # Core unified workbench, storage, LLM client, 3-way hybrid sync & updater
│   ├── config.py                   # Runtime data dir (~/.wechat-agent-bridge) & BridgeConfig
│   ├── storage.py                  # Shared SQLite WAL inbox.db (persistent pool, batch(), add_tasks_batch(), update/restore/bulk ops, versioned read cache)
│   ├── llm_client.py               # Stdlib-only multi-backend LLM client (Ollama / DeepSeek / LM Studio / OpenAI-compatible, 429/5xx retry + json_mode fallback cache)
│   ├── lead_time.py                # Precompiled & LRU-cached deadline parser & 3-day / 7-day early pin rules
│   ├── auto_todo_worker.py         # WeChat incremental noise filter, lossless bigram-pruned fuzzy dedup & LLM extraction worker
│   ├── hybrid_worker.py            # Parallel 3-way WeChat + QQ + WeCom orchestrator with per-chat safe watermarks & concurrent LLM calls
│   ├── desktop_todo_app.py         # PySide6 Studio + Floating Mini-Widget + Edge Pill + 6 skins + Ctrl+K palette + Smart Buckets + Inline Edit + Ctrl+Z Undo + diffed card pool
│   ├── mobile_todo_server.py       # Isolated port-5201 mobile PWA sync (to-do table + sanitized sync summaries only, chat paths 404, ETag/304, Gzip, SSE /api/events, PATCH/restore/bulk-toggle)
│   ├── updater.py                  # GitHub release checker & safe Git/ZIP updater (protects .env, *.db, user configs)
│   └── wechat_db_client.py         # Local WeChat 4.x path discovery, wechat-cli bridge, MCP registration helper
├── qq_todo/                        # Standalone QQNT read-only package (pure-Python SQLCipher 4 + read-only OneBot 11)
│   ├── config.py                   # Isolated ~/.qq-todo-studio config & QQNT nt_msg.db auto-discovery
│   ├── qq_local_db.py              # Pure-Python SQLCipher 4 reader (zero C compiler on Windows)
│   ├── qq_onebot_client.py         # Strictly read-only OneBot 11 HTTP client (zero send endpoints)
│   ├── qq_source.py                # Unified QQSourceManager (auto / local_db / onebot)
│   └── desktop_todo_app.py         # Standalone QQ Desktop Studio launcher
├── wecom_todo/                     # Enterprise WeChat (WeCom / WXWork) 3-pathway read-only package
│   ├── config.py                   # WeComConfig & env/JSON loader (callback / local_db / uia / drop / auto)
│   ├── wecom_crypto.py             # Spec-compliant WXBizMsgCrypt (SHA1 + AES-256-CBC with stdlib fallback)
│   ├── wecom_callback.py           # Threaded HTTP read-only callback/webhook receiver + SQLite inbox
│   ├── wecom_local_db.py           # Read-only WXWork data discovery, immutable DB snapshot & wecom_drop parser
│   ├── wecom_uia_reader.py         # Zero-admin clipboard chat parser & opt-in read-only UIA text reader
│   ├── wecom_source.py             # Unified WeComMessageSource (auto-merges callback + local/drop + clipboard/UIA)
│   └── desktop_todo_app.py         # Standalone WeCom Desktop Studio wrapper
├── third_party/wechat-cli/         # Bundled MIT-licensed local WeChat 4.x decoder & 14-tool MCP server (Node.js 18+)
├── tests/                          # Full automated test suite (unittest / pytest compatible)
└── docs/                           # GitHub Pages promo page, Manual Setup Guides (CN/EN) & Cross-PC Agent Prompts (CN/EN)
```

---

## 2. Hard Safety & Compliance Rules (MUST FOLLOW)

1. **Strictly Read-Only**: NEVER add message-sending APIs, third-party protocol logins, DLL injection, or memory/process hooking for WeChat, QQ, or WeCom (`WXWork.exe`).
2. **Never Mutate Live Client Databases**: Always read WeChat, QQNT (`nt_msg.db`), and WXWork databases strictly read-only (immutable copy / `mode=ro`), including `InboxStore.import_from_qq_store()` (never `CREATE INDEX` or write to external source DBs).
3. **Preserve Per-Chat Watermarks on Errors**: In `bridge/hybrid_worker.py`, advance watermarks ONLY for chats that succeeded or contained only noise; never advance watermarks for failed or `max_groups`-truncated chats.
4. **Never Leak or Commit Secrets**:
   - Never hardcode or commit API keys, `CorpID`, `Token`, `EncodingAESKey`, `webhook_secret`, or personal Windows paths.
   - User runtime data lives outside the repo in `~/.wechat-agent-bridge/` (unified inbox, AI & hybrid configs), `~/.wechat_agent_bridge/` (WeCom `wecom_config.json`, `wecom_drop/`, `wecom_inbox.db`, overridable via `WECOM_TODO_HOME`), and `~/.qq-todo-studio/` (standalone QQ).
   - Always mask keys/tokens when printing diagnostics.
4. **Preserve User Data During Updates**: `bridge/updater.py` protects `.env`, `*.db`, `config.json`, `auto_worker.json`, `hybrid_sources.json`, and `wecom_config.json`. Keep those protections intact when modifying updater logic.

---

## 3. Common CLI Flags & Verification Commands

### Environment Inspection
```powershell
python run.py --detect
```

### Launching Desktop Modes
```powershell
# 3-in-1 Hybrid (WeChat + QQ + WeCom) Studio + Floating Widget (default)
python run.py --app hybrid --mode both

# Single-platform modes
python run.py --app wechat --mode both
python run.py --app qq --mode both
python run.py --app wecom --mode both

# View modes: both | desktop | widget | pill
python run.py --app hybrid --mode widget
python run.py --app hybrid --mode pill

# WeCom Official Callback / JSON Webhook Read-Only Gateway
# (supports --wecom-host, --wecom-port, --wecom-mode, and positional alias `wecom-gateway`)
python run.py --wecom-callback --wecom-port 18796
python run.py --app wecom --wecom-mode drop --mode both
```

### Updates & MCP Setup
```powershell
python run.py --check-update
python run.py --update
python run.py --setup-mcp all        # choices: claude | codex | antigravity | all
python run.py --remove-mcp all
```

### Running the Automated Test Suite (Headless Qt)
```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -p "test_*.py" -v
# Optional if pytest is installed:
pytest -v
```

---

## 4. Extending the Workbench

### Adding a New Theme Skin (7th+ Skin)
1. Edit `THEME_OPTIONS` and `_THEME_PALETTES` in `bridge/desktop_todo_app.py` (existing 6 keys: `obsidian`, `porcelain`, `aurora`, `warm_paper`, `qq_midnight`, `wecom-indigo`).
2. Ensure every required palette token (`bg`, `sidebar`, `border`, `text`, `title`, `muted`, `done`, `accent`, `card_bg`, `card_hover`, `shell_bg`, `header_bg`, etc.) is populated so Desktop Studio, Floating Widget, and Edge Pill all render harmoniously.
3. Add coverage in `tests/test_desktop_todo_app.py` and run headless Qt tests (`QT_QPA_PLATFORM=offscreen`).

### Adding a New Chat Message Source (e.g., Feishu / DingTalk / Email)
1. Mirror the `qq_todo/` and `wecom_todo/` package layout: implement `is_available()`, `describe()`, `fetch_recent_messages(since_ts=..., limit=...)`, and `list_sessions()`.
2. Wire the source into `bridge/hybrid_worker.py` with independent watermarks and partial-failure isolation so an offline source never interrupts other platforms.
3. Register its normalized platform tag in `bridge/storage.py` and add its filter chip & badge color in `bridge/desktop_todo_app.py`.
4. Add unit tests covering message normalization, deduplication, and offline fallback.
