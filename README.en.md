<div align="center">

# 🟩 WeChat Agent Bridge v2.0 — Local WeChat To-Do Studio

**Never miss an important task buried in WeChat groups.**
100% open-source, local-first Windows WeChat to-do desktop studio & AI bridge

<p>
  <a href="https://github.com/shisisishi/wechat-agent-bridge/releases/tag/v2.0.0"><img src="https://img.shields.io/badge/release-v2.0.0-10b981?style=flat-square" alt="Release v2.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11-0078d4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PySide6%20%C2%B7%204%20Skins-8b5cf6?style=flat-square" alt="PySide6 4 Skins" />
  <img src="https://img.shields.io/badge/AI-Ollama%20%7C%20LM%20Studio%20%7C%20DeepSeek-f59e0b?style=flat-square" alt="Multi-LLM" />
</p>

[🎬 **Watch Official 40s Promo Video (1080p60)**](https://shisisishi.github.io/wechat-agent-bridge/) · [✨ Features](#-highlights) · [🚀 Quick Start](#-quick-start) · [🛠️ DIY Map](#-modular-diy-guide) · [💬 Contact & Sponsor](#-community--support) · [中文文档](README.md)

</div>

---

> 👋 **Hi, I'm a college freshman!**
> Right after starting university, I got flooded by dozens of course, club, and announcement WeChat groups where real homework deadlines constantly got buried under "+1 / Received" replies. I didn't want to upload my private chats to any cloud or hand my WeChat login to a third-party bot — so I built this **100% local, open-source WeChat To-Do Desktop Studio** with read-only local decoding, Local LLM / DeepSeek extraction, 4 synchronized skins, and an always-on-top floating mini-widget.
>
> Everything is MIT open-source — feel free to **Star**, open an Issue, or fork and DIY it into your own workflow!

https://github.com/user-attachments/assets/43dee6b7-0cfc-4b80-b699-b4435e4bf807

---

## ✨ Highlights

| Area | Pain Point Solved | How v2.0 Solves It |
| :--- | :--- | :--- |
| 🔒 **Local Privacy** | Fear of bans, cloud leaks, or tedious exports | **Read-only local decoding**: auto-detects PC WeChat 4.x local DB with zero account login, zero DLL injection, and zero manual history export |
| 🤖 **Multi-LLM Engine** | Endless group chats; need offline privacy or high accuracy | **One-click switching** between local **Ollama / LM Studio / vLLM** (auto VRAM release) and **DeepSeek / OpenAI-compatible APIs** |
| 🖥️ **3 Desktop Modes** | Constant window switching causes missed deadlines | **Desktop Studio + Always-On-Top Floating Widget + Edge Pill**, live-synced via local SQLite with completed items auto-settling at the bottom |
| 🎨 **4 Curated Skins** | Harsh UIs that don't fit day/night desk setups | **Obsidian Jade / Porcelain Mist / Aurora Cyber / Warm Paper** synced across every window and persisted automatically |
| ⏰ **Lead-Time Alerts** | Seeing an assignment notice on its due date is too late | Smart Chinese/ISO deadline parser pins competitions/reports **7 days early** and exams/registrations **3 days early** |
| 🧩 **Modular DIY** | Every student/developer has a different workflow | Clean decoupled Python architecture + **14 native MCP tools** + optional air-gapped **HTTPS mobile sync** |

---

## 🎨 4 Synchronized Skins & 3 Form Factors

| Skin | Palette | Best For |
| :--- | :--- | :--- |
| **Obsidian Jade** | Deep charcoal + emerald accents | Late-night coding & dark setups |
| **Porcelain Mist** | Crisp morning white + mint green | Bright daytime study & crisp legibility |
| **Aurora Cyber** | Midnight indigo + neon cyan | Dual-monitor desk aesthetic |
| **Warm Paper** | Soft parchment + warm amber | Long reading & low-glare study sessions |

- **📋 Desktop Studio (`--mode desktop`)**: Focused 2-tab layout (**Daily To-Dos** + **WeChat Sync & AI**) with animated progress rings, KPI cards, live search, and instant Enter-to-add.
- **📌 Always-On-Top Floating Widget (`--mode widget`)**: Frameless translucent panel with 8-way resizing, 3 size presets, `Ctrl + Scroll / ± / 0` UI zoom, and geometry persistence.
- **🟢 Edge Pill (`--mode pill`)**: Collapses cleanly to a minimal status badge (`● 微信待办 · N`).

---

## 🤖 Multi-LLM Backends

Configure visually inside **WeChat Sync & AI** with model auto-discovery, live connection latency tests, masked API keys, and clear data-flow hints:

| Backend | Example Models | Data Flow | Best For |
| :--- | :--- | :--- | :--- |
| **Local · Ollama** | `qwen2.5:7b` / `qwen3:8b` | 100% Offline (`127.0.0.1`) | Zero cost, max privacy, 30s auto VRAM release |
| **Local · LM Studio / vLLM** | Any GGUF / OpenAI-compatible | Localhost / LAN only | Existing local inference servers |
| **DeepSeek Official API** | `deepseek-chat` / `deepseek-reasoner` | Filtered incremental digests only | Ultrabooks without dGPU; auto-strips `<think>` blocks |
| **Custom OpenAI-Compatible** | SiliconFlow / DashScope / Moonshot | Filtered incremental digests only | Bring any compatible endpoint |

---

## 🏗️ Architecture

```mermaid
flowchart LR
    WC["PC WeChat 4.x Local DB<br/>(SQLCipher 4)"] -->|Read-Only Key Extraction · No Login| DEC["Local Read-Only Cache<br/>127.0.0.1:5200"]
    DEC --> WORKER["AI To-Do Extractor<br/>auto_todo_worker + llm_client"]
    DEC --> MCP["14 Native MCP Tools<br/>Claude / Codex / Antigravity"]
    DEC --> WEB["Local Web Analytics<br/>http://127.0.0.1:5200"]
    LLM["Local Ollama / LM Studio<br/>or DeepSeek API"] <--> WORKER
    WORKER -->|Dedupe · Lead-Time Alerts · Auto-Tick| DB[("Local SQLite Inbox<br/>~/.wechat-agent-bridge/inbox.db")]
    DB <--> UI["PySide6 Desktop Studio / Floating Widget / Edge Pill<br/>4 Synchronized Skins"]
    DB -.->|Air-Gapped Port 5201<br/>To-Dos ONLY| MOBILE["Optional: Mobile HTTPS PWA Sync"]
```

---

## 🚀 Quick Start

### Prerequisites

- **OS**: Windows 10 / 11 (64-bit) with PC WeChat 4.x signed in
- **Runtime**: Python 3.10+, Node.js 18+
- **AI Backend (pick any)**: Local [Ollama](https://ollama.com/) (`ollama pull qwen2.5:7b`), LM Studio, or DeepSeek / OpenAI-compatible API key
- **Optional**: [`cloudflared`](https://github.com/cloudflare/cloudflared/releases) (`winget install Cloudflare.cloudflared`) for isolated mobile sync

### 3-Step Setup

```powershell
# 1. Clone and install Python dependencies (includes PySide6)
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
pip install -r requirements.txt

# 2. Build bundled wechat-cli local reader
cd third_party\wechat-cli
npm install && npm run build
cd ..\..

# 3. Launch v2.0 Desktop Studio + Floating Widget
python run.py --mode both
```

> Or double-click `启动_桌面待办软件与浮窗.bat` for silent single-instance startup on Windows.

### Launchers & Tests

| Launcher / Command | Purpose |
| :--- | :--- |
| `启动_桌面待办软件与浮窗.bat` / `python run.py --mode both` | Desktop Studio + always-on-top Floating Widget (default) |
| `启动_仅桌面待办小浮窗.bat` / `python run.py --mode widget` | Translucent Floating Mini-Widget only |
| `python run.py --mode desktop` / `--mode pill` | Desktop Studio only / Compact Edge Pill |
| `启动_离线AI自动巡检.bat` | Background periodic AI todo extraction worker |
| `启动_微信统计Web面板.bat` | Local analytics dashboard (`http://127.0.0.1:5200`) |
| `配置_Agent_MCP直连.bat` / `python run.py --setup-mcp all` | Register 14 WeChat MCP tools for local AI Agents |
| `启动_手机在线同步.bat` | Air-gapped `5201` server + Cloudflare HTTPS mobile sync |
| `启动_宣传动画预览.bat` | Play the official v2.0 40s 1080p60 promo video locally |

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

---

## 🛠️ Modular DIY Guide

| Module | Role | DIY Ideas |
| :--- | :--- | :--- |
| `bridge/desktop_todo_app.py` | Main window, Floating Widget, Edge Pill & 4 skins | Add a 5th skin, custom sidebar panels, or card layouts |
| `bridge/llm_client.py` | Zero-dependency multi-backend HTTP client | Plug in custom LLM gateways or retry logic |
| `bridge/auto_todo_worker.py` | Incremental scan, rule denoising & AI prompts | Tune prompts for research/work teams or group filters |
| `bridge/lead_time.py` | Deadline parsing & early pin rules | Customize advance-warning days per category |
| `bridge/storage.py` | Local SQLite task persistence | Add tags, subtasks, or Notion/Obsidian exporters |
| `bridge/agents/` | Local AI Agent & MCP adapters | Connect custom agents or webhook notifications |

---

## ❓ FAQ

<details>
<summary><b>Q1: Does it log into my WeChat account or inject into WeChat?</b></summary>

No. It never logs into any third-party protocol and performs zero DLL injection. It only reads local PC WeChat 4.x database files cached on your own disk, bound strictly to `127.0.0.1`.
</details>

<details>
<summary><b>Q2: What if my laptop doesn't have a dedicated GPU for local models?</b></summary>

Switch the backend to **DeepSeek API** (or any OpenAI-compatible provider) inside the **WeChat Sync & AI** tab, paste your key, and click **Test Connection**.
</details>

<details>
<summary><b>Q3: How is privacy protected?</b></summary>

- Local Ollama / LM Studio runs 100% offline with zero telemetry.
- Cloud APIs only receive pre-filtered incremental message digests.
- Optional mobile sync on port `5201` is air-gapped from chat databases (chat paths strictly return `404`).
</details>

---

## 📜 Credits & License

- Built on top of and hardened from [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli) (MIT License preserved in `third_party/wechat-cli/LICENSE`).
- Released under the [MIT License](LICENSE). Stars, forks, and PRs are always welcome!

---

## 💬 Community & Support

If this freshman-built open-source tool saves you from missing deadlines, scan to chat about DIY ideas on WeChat or buy me a coffee:

<div align="center">

| Add on WeChat | Sponsor via WeChat Pay |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="WeChat Contact QR Code" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="WeChat Pay Sponsor QR Code" width="220" /> |

</div>
