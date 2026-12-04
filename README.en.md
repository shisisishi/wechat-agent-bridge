<div align="center">

# 🟩🐧 WeChat + QQ Agent Bridge v3.0 — Unified WeChat + QQ To-Do Studio

**Never miss a deadline buried in WeChat or QQ groups again.**
100% open-source, local-first Windows **WeChat + QQ hybrid** to-do desktop studio & AI bridge

<p>
  <a href="https://github.com/shisisishi/wechat-agent-bridge/releases/tag/v3.0.0"><img src="https://img.shields.io/badge/release-v3.0.0-10b981?style=flat-square" alt="Release v3.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11-0078d4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Mode-Hybrid%20%7C%20WeChat%20%7C%20QQ-0ea5e9?style=flat-square" alt="Hybrid WeChat QQ" />
  <img src="https://img.shields.io/badge/UI-PySide6%20%C2%B7%205%20Skins-8b5cf6?style=flat-square" alt="PySide6 5 Skins" />
  <img src="https://img.shields.io/badge/Updater-GitHub%20One--Click-f59e0b?style=flat-square" alt="GitHub Auto Updater" />
</p>

[🐧 **QQ Community Group**](#-qq-community-group) · [🎬 **Watch 40s Promo Video (1080p60)**](https://shisisishi.github.io/wechat-agent-bridge/) · [✨ Highlights](#-highlights) · [🔄 One-Click Updater](#-built-in-github-update-checker--safe-updater) · [🚀 Quick Start](#-quick-start) · [🛠️ DIY Map](#-modular-diy-guide) · [💬 Contact & Sponsor](#-community--support) · [中文文档](README.md)

</div>

---

> 👋 **Hi, I'm a college freshman!**
> Right after starting university, I got flooded by dozens of WeChat and QQ course, class, club, and competition groups where real homework deadlines constantly got buried under "+1 / Received" replies. I didn't want to upload my private chats to any cloud or hand my accounts to a third-party bot — so I built this **100% local, open-source WeChat + QQ Hybrid To-Do Desktop Studio**. Now in **v3.0**, one unified repo supports **WeChat + QQ Hybrid / WeChat-Only / QQ-Only** modes, 5 synchronized skins, an always-on-top floating mini-widget, and a **built-in GitHub one-click safe updater**!
>
> Everything is MIT open-source — feel free to **Star**, join the QQ group to chat about setup or new features, or fork and DIY it into your own workflow!

## 🐧 QQ Community Group

<div align="center">

**QQ Community Group (Wechat-agent-bridge)**
Scan to join for setup tips, bug reports, custom DIY skins, and feature ideas!

<img src="docs/assets/qq_group_qr.jpg" width="230" alt="QQ 交流群 Wechat-agent-bridge" />

</div>

<!-- V3_INLINE_VIDEO_URL -->
[![🎬 Watch v3.0 WeChat + QQ Hybrid 40s Promo Video (1080p60)](docs/assets/promo_v3_cover_16x9.png)](https://shisisishi.github.io/wechat-agent-bridge/)

---

## ✨ Highlights

| Area | Pain Point Solved | How v3.0 Solves It |
| :--- | :--- | :--- |
| 🧩 **3 Modes in 1 Repo** | Some use WeChat only, some QQ only, most students juggle both | Switch freely between **WeChat + QQ Hybrid (recommended default)**, **WeChat-Only**, and **QQ-Only** (`--app hybrid\|wechat\|qq` or double-click the matching `.bat`) |
| 🔒 **Dual Read-Only Local Engines** | Fear of account bans, cloud leaks, or fighting C compilers on Windows | **PC WeChat 4.x local read-only decoder** + **pure-Python SQLCipher 4 `nt_msg.db` local reader** (zero C compiler needed) + optional **read-only OneBot 11 / NapCat** (zero send-message endpoints) |
| 🔄 **GitHub Safe One-Click Updater** | Re-downloading new releases manually or risking `.env` / DB overwrites | Silent startup version check with top banner, in-app one-click update, CLI `--check-update` / `--update`, and `检查更新并一键更新.bat` — works for both **Git clones** and **Release ZIPs** |
| 🤖 **Multi-LLM Engine** | Endless group chatter; need offline privacy or ultrabook accuracy | One-click switching between local **Ollama / LM Studio / vLLM** (30s auto VRAM release) and **DeepSeek / OpenAI-compatible APIs** |
| 🎨 **5 Synchronized Skins & 3 Views** | Harsh UIs and missed tasks while switching windows | **Obsidian Jade / Porcelain Mist / Aurora Cyber / Warm Paper / QQ Midnight** synced across Desktop Studio, Floating Mini-Widget, and Edge Pill |
| ⏰ **Smart Lead-Time & DIY** | Seeing deadlines on the due date is too late; every workflow differs | Auto-pins competitions/reports **7 days early** and exams/registrations **3 days early**; includes **14 native MCP tools** & isolated **HTTPS mobile PWA sync** |

---

## 🧩 3 App Modes & Dual Read-Only QQ Engine

### One Repository, Three Ways to Run

| Mode | CLI Command | Windows Double-Click Launcher | Best For |
| :--- | :--- | :--- | :--- |
| **WeChat + QQ Hybrid (Default)** | `python run.py --app hybrid --mode both` | `启动_微信QQ混合待办.bat` / `启动_桌面待办软件与浮窗.bat` | Students & developers active in both WeChat and QQ groups, with per-source badges & filters |
| **WeChat-Only Mode** | `python run.py --app wechat --mode both` | `python run.py --app wechat` | Users who only want PC WeChat 4.x to-do tracking |
| **Standalone QQ Mode** | `python run.py --app qq --mode both` | `启动_QQ待办软件与浮窗.bat` | Dedicated QQNT to-do desktop studio & floating widget |

### Pure-Local Read-Only QQ Engine

1. **Zero-Compiler Pure-Python SQLCipher 4 Reader**: Uses `cryptography` to read local QQNT `nt_msg.db` / `nt_msg_plain.db` databases and parse Protobuf group messages completely read-only — no C build tools on Windows and no third-party QQ login.
2. **Optional Read-Only OneBot 11 / NapCat**: Connects to a local `127.0.0.1` OneBot 11 HTTP endpoint using read-only history/group APIs exclusively (**zero message-sending endpoints exist in the codebase**).

---

## 🔄 Built-In GitHub Update Checker & Safe Updater

Already downloaded an earlier version (via `git clone` or a Release ZIP)? Upgrade painlessly without losing your setup:

- **Automatic Desktop Notification**: Silently checks GitHub Releases on launch and shows a non-intrusive top update bar when a newer release is available. You can also click **Check for Updates / One-Click Safe Update** inside the Sync & AI settings tab.
- **One-Click Script / CLI**: Double-click **`检查更新并一键更新.bat`**, or run:
  ```powershell
  python run.py --check-update   # Show local version, latest GitHub release & release notes
  python run.py --update         # Pull and apply updates safely
  ```
- **Safe for Both Git & ZIP Installs**:
  - **Git Clone Users**: Runs `git fetch` + `git pull --ff-only`; automatically pauses if local DIY modifications are detected so your edits are never overwritten.
  - **Release ZIP Users**: Downloads the official archive with **SHA-256 verification** and strict Zip-Slip protection, backs up changed files to `.update_backup/`, and preserves `.env`, `*.db` databases, API keys, and `~/.wechat-agent-bridge/` user settings.

---

## 🎨 5 Synchronized Skins & 3 Form Factors

<div align="center">
  <img src="docs/assets/v3_hybrid_preview.png" alt="WeChat + QQ Agent Bridge v3.0 Hybrid Desktop Studio Preview" width="900" />
</div>

| Skin | Palette | Best For |
| :--- | :--- | :--- |
| **Obsidian Jade** | Deep charcoal + emerald accents | Late-night coding & dark setups |
| **Porcelain Mist** | Crisp morning white + mint green | Bright daytime study & crisp legibility |
| **Aurora Cyber** | Midnight indigo + neon cyan | Dual-monitor desk aesthetic |
| **Warm Paper** | Soft parchment + warm amber | Long reading & low-glare study sessions |
| **QQ Midnight** `New in v3.0` | Starry navy + penguin ice-blue | Dedicated WeChat + QQ hybrid & QQ studio vibe |

- **📋 Desktop Studio (`--mode desktop`)**: Focused 2-tab layout (**Daily To-Dos** + **Dual Sync, AI & Updater**) with All / WeChat / QQ source filter chips, live progress ring, KPI cards, instant search, and Enter-to-add.
- **📌 Always-On-Top Floating Widget (`--mode widget`)**: Frameless translucent panel with 8-way resizing, 3 size presets, `Ctrl + Scroll / ± / 0` UI zoom, and geometry persistence.
- **🔵 Edge Pill (`--mode pill`)**: Collapses cleanly to a minimal status capsule (`● 微信+QQ待办 · N`).

---

## 🤖 Multi-LLM Backends

Configure visually inside **Sync & AI** with model auto-discovery, live latency testing, and masked API keys:

| Backend | Example Models | Data Flow | Best For |
| :--- | :--- | :--- | :--- |
| **Local · Ollama** | `qwen2.5:7b` / `qwen3:8b` | 100% Offline (`127.0.0.1`) | Zero cost, zero external requests, 30s auto VRAM release |
| **Local · LM Studio / vLLM** | Any GGUF / OpenAI-compatible | Localhost / LAN only | Existing local inference servers |
| **DeepSeek Official API** | `deepseek-chat` / `deepseek-reasoner` | Filtered incremental digests only | Ultrabooks without dGPU; auto-strips `<think>` blocks |
| **Custom OpenAI-Compatible** | SiliconFlow / DashScope / Moonshot | Filtered incremental digests only | Bring any compatible endpoint |

---

## 🏗️ Architecture

```mermaid
flowchart LR
    WC["PC WeChat 4.x Local DB<br/>(SQLCipher 4)"] -->|Read-Only Local Decode · No Login| DEC["wechat-cli Local Cache<br/>127.0.0.1:5200"]
    QQ["PC QQNT nt_msg.db<br/>or Read-Only OneBot 11"] -->|Pure-Python SQLCipher 4<br/>Zero Send APIs| QQSRC["Dual Read-Only QQ Reader<br/>qq_todo/qq_source.py"]

    DEC --> HYBRID["Hybrid AI To-Do Extractor<br/>hybrid_worker + auto_todo_worker"]
    QQSRC --> HYBRID
    LLM["Local Ollama / LM Studio<br/>or DeepSeek API"] <--> HYBRID

    DEC --> MCP["14 Native MCP Tools<br/>Claude / Codex / Antigravity"]
    DEC --> WEB["Local Web Analytics<br/>http://127.0.0.1:5200"]

    HYBRID -->|Dedupe · Source Tags · Lead-Time| DB[("Unified SQLite Inbox<br/>~/.wechat-agent-bridge/inbox.db")]
    DB <--> UI["PySide6 Desktop / Floating Widget / Edge Pill<br/>Hybrid · WeChat · QQ Modes · 5 Skins"]
    UPD["GitHub Auto-Checker & Safe Updater<br/>bridge/updater.py"] <--> UI
    DB -.->|Isolated Port 5201<br/>To-Dos ONLY| MOBILE["Optional: Mobile HTTPS PWA Sync"]
```

---

## 🚀 Quick Start

### Prerequisites

- **OS**: Windows 10 / 11 (64-bit) with PC WeChat 4.x and/or PC QQNT installed
- **Runtime**: Python 3.10+ (no C compiler required); Node.js 18+ if using the bundled WeChat 4.x local decoder
- **AI Backend (pick any)**: Local [Ollama](https://ollama.com/) (`ollama pull qwen2.5:7b`), LM Studio, or DeepSeek / OpenAI-compatible API key
- **Optional**: [`cloudflared`](https://github.com/cloudflare/cloudflared/releases) (`winget install Cloudflare.cloudflared`) for mobile HTTPS sync

### 3-Step Setup

```powershell
# 1. Clone and install Python dependencies (includes PySide6 & pure-Python cryptography)
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
pip install -r requirements.txt

# 2. Build bundled wechat-cli local reader (skip if using QQ-only mode)
cd third_party\wechat-cli
npm install && npm run build
cd ..\..

# 3. Launch v3.0 WeChat + QQ Hybrid Studio + Floating Widget
python run.py --app hybrid --mode both
```

> Or double-click **`启动_微信QQ混合待办.bat`** for silent single-instance startup on Windows (or **`启动_QQ待办软件与浮窗.bat`** for standalone QQ mode).

### Launchers & Tests

| Launcher / Command | Purpose |
| :--- | :--- |
| `启动_微信QQ混合待办.bat` / `python run.py --app hybrid --mode both` | **WeChat + QQ Hybrid** Studio + Floating Widget (default) |
| `启动_桌面待办软件与浮窗.bat` / `python run.py --mode both` | Same default hybrid launcher |
| `启动_QQ待办软件与浮窗.bat` / `python run.py --app qq --mode both` | **Standalone QQ** To-Do Studio + Floating Widget |
| `python run.py --app wechat --mode both` | **WeChat-Only** Studio + Floating Widget |
| `启动_仅桌面待办小浮窗.bat` / `python run.py --mode widget` | Translucent Floating Mini-Widget only |
| `python run.py --mode desktop` / `--mode pill` | Desktop Studio only / Compact Edge Pill |
| `检查更新并一键更新.bat` / `python run.py --check-update` / `--update` | Check GitHub releases & apply safe one-click update |
| `python run.py --detect` | Inspect WeChat 4.x, QQNT DBs, MCP & local AI agents |
| `启动_离线AI自动巡检.bat` | Background periodic AI todo extraction worker |
| `启动_微信统计Web面板.bat` | Local analytics dashboard (`http://127.0.0.1:5200`) |
| `配置_Agent_MCP直连.bat` / `python run.py --setup-mcp all` | Register 14 WeChat MCP tools for local AI Agents |
| `启动_手机在线同步.bat` | Isolated port `5201` + Cloudflare HTTPS mobile sync |
| `启动_宣传动画预览.bat` | Play the official v3.0 40s 1080p60 promo video locally |

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 🛠️ Modular DIY Guide

| Module | Role | DIY Ideas |
| :--- | :--- | :--- |
| `bridge/desktop_todo_app.py` | Hybrid/WeChat Studio, Floating Widget, Edge Pill & 5 skins | Add a 6th skin, custom sidebar cards, or quick actions |
| `bridge/hybrid_worker.py` | Dual-source WeChat + QQ scheduler & deduplication | Plug in Feishu, DingTalk, or email as a 3rd source |
| `qq_todo/qq_local_db.py` & `qq_protobuf.py` | Pure-Python SQLCipher 4 reader & QQNT Protobuf parser | Extend attachment/file parsing or custom group filters |
| `qq_todo/qq_onebot_client.py` | Strictly read-only OneBot 11 / NapCat client | Connect custom local read-only endpoints |
| `qq_todo/desktop_todo_app.py` | Standalone QQ To-Do Studio UI | Customize standalone QQ layouts and filter pills |
| `bridge/updater.py` | GitHub release checker & Git/ZIP safe updater | Point to your own fork for personal one-click updates |
| `bridge/llm_client.py` | Zero-dependency multi-backend HTTP client | Plug in custom LLM gateways or retry logic |
| `bridge/lead_time.py` | Deadline parsing & early pin rules | Customize advance-warning days per category |
| `bridge/storage.py` | Unified local SQLite task persistence | Add tags, subtasks, or Notion/Obsidian exporters |

---

## ❓ FAQ

<details>
<summary><b>Q1: Does it log into my WeChat or QQ accounts, or inject into client processes?</b></summary>

No. It never logs into any third-party WeChat or QQ protocol and performs zero DLL injection. Both WeChat and QQ local modes only read local databases already on your disk, and the optional OneBot 11 client strictly calls read-only fetch APIs with zero message-sending code.
</details>

<details>
<summary><b>Q2: I already installed v2.0 — how do I upgrade without losing my tasks or API keys?</b></summary>

Your personal data stays untouched:
- If you cloned with Git, run `git pull` and `pip install -r requirements.txt`. From v3.0 onward, just click **One-Click Update** in the app or double-click `检查更新并一键更新.bat`.
- If you download Release ZIPs, the built-in updater verifies SHA-256 checksums, backs up replaced files into `.update_backup/`, and protects `.env`, `*.db` databases, and `~/.wechat-agent-bridge/` user config.
</details>

<details>
<summary><b>Q3: What if my laptop doesn't have a dedicated GPU for local models?</b></summary>

Switch the backend to **DeepSeek API** (or any OpenAI-compatible provider) inside the **Sync & AI** tab, paste your key, and click **Test Connection**.
</details>

<details>
<summary><b>Q4: Will my chat history ever be uploaded to the cloud?</b></summary>

- With local **Ollama / LM Studio**, everything runs 100% offline on `127.0.0.1` with zero external requests.
- With **DeepSeek / custom APIs**, only pre-filtered incremental message digests are sent; your local databases never leave your disk.
- Optional mobile sync on port `5201` exposes only the to-do table and stays completely separated from chat databases (chat paths return `404`).
</details>

---

## 📜 Credits & License

- Built on top of and hardened from [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli) (MIT License preserved in `third_party/wechat-cli/LICENSE`).
- Released under the [MIT License](LICENSE). Stars, forks, and PRs are always welcome!

---

## 💬 Community & Support

If this freshman-built open-source tool saves you from missing deadlines, join our **QQ Community Group** above, scan to chat about DIY ideas on WeChat, or buy me a coffee:

<div align="center">

| Add on WeChat | Sponsor via WeChat Pay |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="WeChat Contact QR Code" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="WeChat Pay Sponsor QR Code" width="220" /> |

</div>
