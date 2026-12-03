# WeChat Agent Bridge v2.0 — Local WeChat To-Do Studio

> **Never miss an important task buried in WeChat groups** — a 100% open-source, local-first Windows desktop to-do studio and AI bridge for PC WeChat 4.x. Features **zero-login read-only local decoding (no manual export, chats stay on your PC)**, a **native PySide6 Pure-Todo Desktop Studio + always-on-top Floating Widget + Edge Pill**, **4 curated skins**, **seamless switching between local LLMs (Ollama / LM Studio) and DeepSeek / OpenAI-compatible APIs**, **14 native MCP tools**, and **air-gapped HTTPS mobile sync**.

[🎬 **Watch the Live 60fps WebGL Promo Film**](https://shisisishi.github.io/wechat-agent-bridge/) · [中文文档](README.md) · [MIT License](LICENSE)

<p align="center">
  <img src="docs/assets/v2_desktop_preview.png" alt="WeChat Agent Bridge v2.0 Pure-Todo Desktop Studio and Floating Widget" width="100%" />
</p>

---

## What's New in v2.0

1. **Local Read-Only Decoding · Zero WeChat Login · No Manual Export**
   - Automatically locates Windows PC WeChat 4.x storage (`xwechat_files\*\db_storage`) and uses read-only memory inspection (`ReadProcessMemory`) for local SQLCipher 4 decryption — no third-party login protocol, no DLL injection, and no chat history leaves your machine.
   - Bundles a hardened [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli) strictly bound to `127.0.0.1:5200`.
2. **Pure-Todo Desktop Studio + Always-On-Top Floating Widget + Edge Pill**
   - **Focused 2-Tab Desktop Studio**: Streamlined into **Daily To-Dos** and **WeChat Sync & AI** with animated progress rings, KPI cards, live keyword search, and instant task entry.
   - **Always-On-Top Floating Mini-Widget**: Frameless translucent panel supporting 8-way edge/corner resizing, 3 size presets, `Ctrl + Scroll / ± / 0` UI zoom, and automatic geometry persistence.
   - **Draggable Edge Pill**: Collapses into a minimal status badge (`● 微信待办 · N`) and keeps every view live-synced via shared local SQLite.
3. **4 Synchronized Skins (Light & Dark)**
   - Switch instantly between **Obsidian Jade**, **Porcelain Mist**, **Aurora Cyber**, and **Warm Paper** from the sidebar — applied live across the Desktop Studio, Floating Widget, Progress Ring, and Edge Pill.
4. **Multi-LLM Engine: Local Models + DeepSeek / OpenAI-Compatible APIs**
   - Zero-dependency unified client (`bridge/llm_client.py`) configurable directly inside the desktop UI:
     - **Local Ollama**: 100% offline & free (`qwen2.5:7b` default, automatic VRAM release via `keep_alive: "30s"`).
     - **Local LM Studio / vLLM**: Local or LAN OpenAI-compatible inference servers.
     - **DeepSeek Official API**: Supports `deepseek-chat` and `deepseek-reasoner` (automatically strips `<think>` blocks).
     - **Custom OpenAI-Compatible APIs**: Works with SiliconFlow, DashScope, Moonshot, OpenAI, and more.
   - Includes one-click model discovery, real connection latency testing, masked API keys, conservative auto-completion ticking from chat evidence, and strict protection against reopening completed tasks.
5. **Lead-Time Advance Alerts & Completed-at-Bottom Sorting**
   - Deadline intelligence (`bridge/lead_time.py`) parses natural Chinese/ISO dates and hour-minute ranges, automatically promoting competitions/reports/submissions 7 days early and registrations/exams/interviews 3 days early.
   - Checked items automatically settle cleanly at the bottom so urgent active to-dos always stay front and center.
6. **Modular DIY Architecture + 14 Native MCP Tools + Air-Gapped Mobile Sync**
   - Clean separation across `wechat_db_client`, `storage`, `lead_time`, `llm_client`, `auto_todo_worker`, `desktop_todo_app`, and `mobile_todo_server` makes it straightforward to customize themes, prompts, or custom modules.
   - Ships with 14 WeChat MCP tools for **Claude Code**, **Codex**, and **Antigravity**, plus an optional air-gapped `127.0.0.1:5201` Cloudflare HTTPS mobile sync PWA.

---

## Modular Architecture

```text
PC WeChat 4.x (SQLCipher 4, Local Disk)
        │  [Read-Only Memory Scan · Zero DLL Injection · No Account Login]
        ▼
Local Decrypted Cache (127.0.0.1:5200 · Localhost Only)
   ├──► Multi-LLM Auto-Todo Worker (bridge/auto_todo_worker.py + bridge/llm_client.py)
   │       ├── Local Ollama / LM Studio / vLLM (100% Offline, 30s VRAM Auto-Free)
   │       └── DeepSeek API / Custom OpenAI-Compatible API
   ├──► 14 Native MCP Tools ──► Claude Code / Codex / Antigravity / Obsidian
   └──► Liquid Glass Web Analytics Dashboard (http://127.0.0.1:5200)
                │
                ▼  (Curated To-Dos ONLY · Lead-Time Alerts · Completed-at-Bottom)
        Shared Local SQLite Inbox (~/.wechat-agent-bridge/inbox.db)
                ├──► Native PySide6 Desktop Studio + Floating Widget + Edge Pill (4 Skins)
                └──► [Optional] Air-Gapped Port 5201 + Cloudflare HTTPS Mobile PWA Sync
```

---

## Prerequisites

- **OS**: Windows 10 / 11 (64-bit) with PC WeChat 4.x signed in
- **Python**: 3.10+ (`PySide6` for the native desktop UI; core LLM client uses Python stdlib only)
- **Node.js**: 18+ (for building/running bundled `third_party/wechat-cli`)
- **AI Backend (pick any)**:
  - **100% Local Offline**: [Ollama](https://ollama.com/) (`ollama pull qwen2.5:7b`) or LM Studio / vLLM
  - **Cloud API**: DeepSeek API Key or any OpenAI-compatible API key
- **Optional**: [`cloudflared`](https://github.com/cloudflare/cloudflared/releases) (`winget install Cloudflare.cloudflared`) for isolated HTTPS mobile todo sync

---

## Quick Start

```powershell
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge

# 1. Install Python dependencies (including PySide6)
pip install -r requirements.txt

# 2. Build bundled wechat-cli
cd third_party\wechat-cli
npm install
npm run build
cd ..\..

# 3. Launch v2.0 Desktop Studio + Floating Widget
python run.py --mode both      # Studio + always-on-top Floating Widget
python run.py --mode widget    # Floating Mini-Widget only
python run.py --mode desktop   # Desktop Studio window only
python run.py --mode pill      # Compact draggable Edge Pill

# 4. Detect WeChat storage & register 14 MCP tools (optional)
python run.py --detect
python run.py --setup-mcp all

# 5. Run the unit & headless Qt test suite
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

### One-Click Windows Launchers

| Launcher | Description |
| :--- | :--- |
| `启动_桌面待办软件与浮窗.bat` | Silently launch the v2.0 Desktop Studio + Floating Widget (single-instance) |
| `启动_仅桌面待办小浮窗.bat` | Launch only the always-on-top translucent Floating Mini-Widget |
| `启动_离线AI自动巡检.bat` | Run the background periodic AI todo worker (Ollama / LM Studio / DeepSeek) |
| `启动_微信统计Web面板.bat` | Open the local Liquid Glass Web Analytics Dashboard (`http://127.0.0.1:5200`) |
| `配置_Agent_MCP直连.bat` | Register 14 WeChat MCP tools for Claude Code / Codex / Antigravity |
| `启动_手机在线同步.bat` | Start the isolated `5201` mobile todo server + auto-healing Cloudflare HTTPS tunnel |
| `启动_宣传动画预览.bat` | Preview the 6-Act 60fps WebGL promo film locally (`http://127.0.0.1:8765/`) |

---

## Privacy & Security

- **Local-First by Design**: WeChat database decryption, search, analytics, and Ollama / LM Studio inference stay strictly on `127.0.0.1` with zero telemetry. When using a cloud API such as DeepSeek, only pre-filtered incremental message digests are sent to your configured endpoint.
- **Air-Gapped Mobile Sync**: Port `5201` exposes only the local todo table, returns `404` on any chat endpoints, and supports token authentication.
- **Intended Use**: Built for personal productivity, personal backup, and local analytics on your own account. Please comply with applicable laws and platform terms.

---

## Credits & License

- Built on top of and hardened from [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli) (MIT License preserved in `third_party/wechat-cli/LICENSE`).
- Released under the [MIT License](LICENSE). Contributions, forks, and custom DIY modules are welcome.

---

## Community & Support

Scan to connect on WeChat for DIY ideas & feedback, or buy the author a coffee to support continued open-source updates:

<div align="center">

| Add on WeChat | Sponsor via WeChat Pay |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="WeChat Contact QR Code" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="WeChat Pay Sponsor QR Code" width="220" /> |

</div>
