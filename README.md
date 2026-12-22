<div align="center">

# 🟩🐧🏢 WeChat + QQ + WeCom Agent Bridge v3.2 — 微信 + QQ + 企业微信三端融合待办助手

**微信群、QQ 群、企业微信群再多，也不怕漏事。**
本地优先、严格只读、MIT 开源的 **微信 + QQ + 企业微信三端融合**极速待办工作台与 AI 桥接工具（Windows 10/11 + macOS）

<p>
  <a href="https://github.com/shisisishi/wechat-agent-bridge/releases/tag/v3.2.0"><img src="https://img.shields.io/badge/release-v3.2.0-10b981?style=flat-square" alt="Release v3.2.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11%20%7C%20macOS%20(Apple%20Silicon)-0078d4?style=flat-square" alt="Windows 10/11 & macOS Apple Silicon" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Mode-Hybrid%20%7C%20WeChat%20%7C%20QQ%20%7C%20WeCom-2563eb?style=flat-square" alt="3-in-1 Hybrid WeChat QQ WeCom" />
  <img src="https://img.shields.io/badge/UI-PySide6%20%C2%B7%206%20Skins%20%C2%B7%20Ctrl%2BK-8b5cf6?style=flat-square" alt="PySide6 6 Skins Ctrl+K" />
  <img src="https://img.shields.io/badge/Updater-GitHub%20One--Click-f59e0b?style=flat-square" alt="GitHub Auto Updater" />
</p>

[📖 **保姆级手动部署指引**](docs/MANUAL_SETUP_GUIDE.md) · [🤖 **换台电脑 AI 一键部署提示词**](docs/AGENT_DEPLOY_PROMPTS.md) · [🐧 **QQ 交流群**](#-qq-交流群) · [🎬 **在线高清宣传视频**](https://shisisishi.github.io/wechat-agent-bridge/) · [⚡ v3.2 核心升级](#-核心亮点) · [🔄 一键安全更新](#-内置-github-一键检测与安全更新) · [🛠️ 自由 DIY](#-模块化自由-diy) · [English](README.en.md)

</div>

---

> 👋 **欢迎来到 v3.2 极速引擎与全键盘工作台版！**
> 无论是大学里的几十个微信课程群、QQ 班群与竞赛通知群，还是实习/职场里高频刷屏的企业微信项目群，重要 DDL 和评审节点总是被「收到」淹没。**v3.2** 在保留**全平台严格只读、零发消息接口**架构的同时，对底层存储、解密缓存、并发同步与 Qt 界面引擎完成深度提速（核心读写、导入、去重与视图刷新提升 **30×–1000×+**），并全新上线 **`Ctrl+K` 命令面板、智能时间分桶、卡片双击/行内编辑、`Ctrl+Z` 撤销条、一键批量完成**，以及支持 **三平台筛选 + SSE 实时推送** 的新版手机端 PWA！
>
> 项目全部 MIT 开源，欢迎点个 **Star** 鼓励，也欢迎进群聊配置、提需求或直接 Fork 自由 DIY！

---

## 🧭 新手快速入口（2 种方式任选）

| 你的使用方式 | 推荐入口 | 耗时 |
| :--- | :--- | :--- |
| 📖 **不用 AI 工具，自己按步骤手动安装** | 👉 [**保姆级手动部署与使用指引（中文）**](docs/MANUAL_SETUP_GUIDE.md) · [English](docs/MANUAL_SETUP_GUIDE.en.md)<br>覆盖 Python 环境、Ollama / DeepSeek 配置、微信 / QQ / 企微 3 条路线与排障表 | 约 5 分钟 |
| 🤖 **换了一台电脑，想让 AI Agent 帮你全自动装好** | 👉 [**其他电脑 AI Agent 一键部署提示词大全（6 大场景）**](docs/AGENT_DEPLOY_PROMPTS.md) · [English](docs/AGENT_DEPLOY_PROMPTS.en.md)<br>适配 Claude Code / Cursor / Codex / Antigravity / Windsurf / Cline / OpenClaw，复制即跑 | 复制粘贴 1 次 |

### 🤖 换台电脑？复制这段提示词给 AI Agent 一键部署

直接把下面整段发给目标 Windows 电脑上的任意 AI 编程助手（完整 6 场景提示词见 [`docs/AGENT_DEPLOY_PROMPTS.md`](docs/AGENT_DEPLOY_PROMPTS.md)，仓库根目录也内置了 [`AGENTS.md`](AGENTS.md) 供 Agent 自动阅读）：

```text
请在这台 Windows 电脑上帮我全自动部署并验证开源项目 wechat-agent-bridge（微信 + QQ + 企业微信三端融合本地待办工作台）：
1. 检查 Windows、Python 3.10+、Git、pip（以及可选 Node.js 18+ 和 Ollama），克隆 https://github.com/shisisishi/wechat-agent-bridge.git 并先阅读 AGENTS.md。
2. 创建隔离虚拟环境 .venv 并安装 requirements.txt；若需微信 4.x 本地解码且本机有 Node.js，编译 third_party\wechat-cli。
3. 以严格只读方式运行 .venv\Scripts\python.exe run.py --detect，探测本机微信 4.x、QQNT、企业微信与 Ollama 状态（严禁登录账号、严禁注入进程或修改原库）。
4. 只向我确认 2 个问题：(a) 启用哪些平台（微信 / QQ / 企业微信 / 三端融合）；(b) 选择本地免费 Ollama 还是 DeepSeek / OpenAI 兼容 API。
5. 按我的回复写入本地只读配置（密钥不提交 Git、不明文打印），设置 $env:QT_QPA_PLATFORM="offscreen" 运行 python -m unittest discover -s tests -p "test_*.py" 验证全绿。
6. 启动桌面工作台与置顶小浮窗（如 python run.py --app hybrid --mode both），并告诉我下次双击哪个 .bat 启动及如何一键检查更新。
```

---

## 🐧 QQ 交流群

<div align="center">

**QQ 交流群（Wechat-agent-bridge）**
欢迎进群交流安装配置、反馈 Bug、分享 DIY 皮肤或一起提需求！

<img src="docs/assets/qq_group_qr.jpg" width="230" alt="QQ 交流群 Wechat-agent-bridge" />

</div>

https://github.com/user-attachments/assets/7730e0b4-52b3-4a2e-9af7-6ffc2c8d52cc

---

## ✨ 核心亮点

| 维度 | 解决什么痛点 | v3.2 实现方式 |
| :--- | :--- | :--- |
| ⚡ **v3.2 极速引擎重构** `v3.2 新增` | 任务增多后刷新卡顿、重复解密慢、多源同步串行等待 | **SQLite WAL 持久连接池 + 原子批量事务**、**SQLCipher 4 KDF 与解密快照缓存**、**三源并行巡检 + 有界并发 LLM 提纯**、**Qt 卡片对象池差异复用 + O(1) 刷新短路**，实测读写/导入/刷新提速 **30×–1000×+** |
| ⌨️ **全键盘高效工作台** `v3.2 新增` | 找任务、改截止时间、误删撤回和批量清理操作繁琐 | 新增 **`Ctrl+K` 命令面板**、**智能时间分桶（今日到期 / 提前预警 / 已逾期 / 无日期）**、**卡片行内编辑（`✎` / 双击）**、**`Ctrl+Z` 撤销条**、**一键批量完成当前列表** 与完整快捷键（`Ctrl+F/N/K/Z`、`F5`、`Ctrl+1..6`） |
| 📱 **三端融合手机 PWA** `v3.2 升级` | 手机端只看总表不够方便、频繁轮询费流量 | 隔离端口 `5201` 升级为 **三平台筛选 + 实时搜索 + 预警徽章 + 乐观操作与撤销条**，内置 **ETag/304 + Gzip 压缩 + SSE `/api/events` 实时推送**，待办勾选秒级同步桌面 |
| 🧩 **三端融合 · 四形态任选** | 校园用微信 + QQ，实习与职场又多了企业微信，多头切换容易漏事 | 一仓全覆盖，自由切换 **`三端融合（默认推荐）`**、**`纯微信`**、**`独立 QQ`**、**`独立企业微信`**（`--app hybrid\|wechat\|qq\|wecom` 或双击对应 `.bat`） |
| 🏢 **企业微信 3 路线合规只读** | 管理员想实时自动同步，实习生/打工人没管理员权限又怕违规 | **路线 A**：官方 `WXBizMsgCrypt` 加密回调 + JSON Webhook 只读网关（`127.0.0.1:18796`）<br>**路线 B**：本地 `WXWork` 目录 / `wecom_drop/` 导出文件只读解析<br>**路线 C**：零管理员一键粘贴企微群通知提纯 + 可选只读 UIA 快照 |
| 🔒 **全平台本地只读 · 零发消息** | 怕封号、怕篡改原库、Windows 装 C 编译器太折腾 | **微信 4.x 本地只读解码** + **QQ 零 C 编译器纯 Python SQLCipher 4 / 只读 OneBot 11** + **企微合规只读三路线**，不登第三方协议、零发消息接口；水位线仅对成功会话推进，失败会话自动保留重试 |
| 🔄 **GitHub 一键安全更新** | 升级要重新下载、担心覆盖 `.env` 和本地待办库 | 桌面启动静默检测新版，支持设置页一键更新、`--check-update` / `--update` 与 **`检查更新并一键更新.bat`**，兼容 Git Clone 与 Release ZIP |
| 🤖 **多引擎 AI 提炼** | 群聊太长看不完，既想离线免费又想轻薄本高精准 | **本地模型 + 云端 API 一键切换**：本机 **Ollama / LM Studio / vLLM**（30s 自动释显存）或 **DeepSeek / 任意 OpenAI 兼容 API**（内置 429/5xx 退避重试与 JSON 模式自动回退） |
| 🎨 **6 套同步皮肤 + 三形态** | 界面单调刺眼、切窗口总忘今天还剩什么 | 内置 **黑曜翡翠 / 瓷白晨雾 / 极光赛博 / 暖纸自习 / 企鹅星蓝 / 企微靛蓝** 6 套皮肤，主工作台、置顶小浮窗、边缘悬浮球实时联动，支持 `全部 / 微信 / QQ / 企微 / 手动` 一键筛选 |
| ⏰ **智能预警 + 自由 DIY** | 截止当天才看到来不及、想按个人习惯二次开发 | 自动提前 **7 天（竞赛/项目/报告）** / **3 天（考试/评审/报名）**置顶；自带 **14 个原生微信 MCP 工具**与清晰模块结构 |

---

## 🧩 一仓四形态 & 三平台只读架构

### 四种启动形态，按需随手切

| 启动形态 | 命令行参数 | Windows 一键双击脚本 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **微信 + QQ + 企微三端融合（推荐）** | `python run.py --app hybrid --mode both` | `启动_三端混合待办_微信QQ企微.bat` / `启动_桌面待办软件与浮窗.bat` | 同时盯微信群、QQ 群和企业微信通知，来源徽章一键筛选 |
| **独立企业微信模式** `v3.1 新增` | `python run.py --app wecom --mode both` | `启动_企业微信待办软件与浮窗.bat` | 职场办公/实习生专属企微待办工作台（默认「企微靛蓝」主题） |
| **企微回调只读网关** `v3.1 新增` | `python run.py --wecom-callback --wecom-port 18796` | `启动_企微回调只读网关.bat` | 接收企业微信官方加密回调（`/wecom/callback`）与 JSON Webhook（`/wecom/webhook`） |
| **独立 QQ 模式** | `python run.py --app qq --mode both` | `启动_QQ待办软件与浮窗.bat` | 仅监控 QQNT 班群/社团通知的独立 QQ 待办工作台 |
| **独立微信模式** | `python run.py --app wechat --mode both` | `python run.py --app wechat --mode both` | 仅监控 PC 微信 4.x 群聊待办的纯微信用户 |

### 三平台严格只读引擎

1. **微信 4.x（含 4.2.x 自动探测与密钥复用）**：内置本地只读解码器（`127.0.0.1:5200`），直读 `Weixin.exe` PE 版本号并按实际消息库/WAL 写入时间自动选中活跃主账号；升级至微信 4.1.12+ / 4.2.x 后支持自动校验复用已有 `all_keys.json` 与通过 64 位主密钥（`--passphrase` / `WECHAT_DB_PASSPHRASE`）本地派生全部库密钥，零解密场景也可随时使用「粘贴/文件导入提纯」。
2. **QQ（QQNT）**：纯 Python SQLCipher 4 本地直读 `nt_msg.db` / `nt_msg_plain.db`（Windows 零 C 编译器），可选严格只读 OneBot 11 / NapCat HTTP 接口（零发消息接口）。
3. **企业微信（WeCom / WXWork）**：
   - **路线 A（官方回调 / Webhook）**：标准 `WXBizMsgCrypt`（SHA1 + AES-256-CBC，含纯 Python 兜底实现），配合 `cloudflared` / `Tailscale Funnel` / `frp` 即享秒级实时入库。
   - **路线 B（本地目录 / 导出拖拽）**：只读发现 `Documents\WXWork\<uid>\Data`、明文/解密 SQLite 镜像与 `~/.wechat_agent_bridge/wecom_drop/` 导出目录（`.txt / .json / .jsonl / .csv`）。
   - **路线 C（零管理员安全模式）**：无需管理员权限，直接复制企微群消息一键粘贴提纯，或按需手动开启只读 UIA 桌面文本快照（默认关闭，零注入）。

---

## 🔄 内置 GitHub 一键检测与安全更新

已经装过旧版本（无论是 `git clone` 还是直接下载的 Release 压缩包）？不用手动删目录重装：

- **桌面端自动提醒**：启动时后台静默检查新版，顶部弹出温和提示条；也可在「同步与 AI」设置页点击 **「检查更新」 / 「一键安全更新」**。
- **一键脚本 / 命令行**：直接双击 **`检查更新并一键更新.bat`**，或运行：
  ```powershell
  python run.py --check-update   # 查看当前版本、远端最新版本与更新说明
  python run.py --update         # 安全拉取并应用更新
  ```
- **个人数据铁律保护**：
  - **Git Clone 用户**：执行 `git fetch` + `git pull --ff-only`，检测到本地 DIY 改动会自动暂停，绝不强行覆盖。
  - **Release ZIP 用户**：自动完成 **SHA-256 校验** 与 Zip-Slip 防护，先备份至 `.update_backup/` 再更新，严格保留 `.env`、`*.db` 本地数据库、API Key 以及 `~/.wechat-agent-bridge/` 用户目录配置。

---

## 🎨 6 套同步皮肤与桌面三形态

<div align="center">
  <img src="docs/assets/v3_hybrid_preview.png" alt="WeChat + QQ + WeCom Agent Bridge v3.1 三端融合待办工作台预览" width="900" />
</div>

| 主题皮肤 | 视觉风格 | 推荐场景 |
| :--- | :--- | :--- |
| **黑曜翡翠（Obsidian Jade）** | 深邃墨黑 + 翡翠高光 | 夜间自习、深色桌面极客风 |
| **瓷白晨雾（Porcelain Mist）** | 通透晨白 + 清爽薄荷绿 | 白天学习办公、高对比度清晰护眼 |
| **极光赛博（Aurora Cyber）** | 午夜蓝紫 + 极光霓虹青 | 双屏沉浸、赛博氛围桌面 |
| **暖纸自习（Warm Paper）** | 复古米纸 + 温润琥珀棕 | 长时间阅读、温和低蓝光自习 |
| **企鹅星蓝（QQ Midnight）** | 星夜深蓝 + 企鹅冰蓝高光 | QQ 群高频协作与沉浸深蓝桌面 |
| **企微靛蓝（WeCom Indigo）** `v3.1 新增` | 商务深邃靛蓝 + 晴空蓝高光 | 企业微信工作台与职场办公专属质感 |

- **📋 极简桌面工作台（`--mode desktop`）**：双标签聚焦「日常待办」与「三端同步 / AI / 更新」，顶部提供 **全部 / 微信 / QQ / 企微 / 手动** 来源筛选与「粘贴/导入企微消息提纯」快捷入口。
- **📌 常驻置顶小浮窗（`--mode widget`）**：8 向自由拖拽缩放、3 档尺寸预设、`Ctrl + 滚轮 / ± / 0` 缩放与位置记忆。
- **🔵 边缘悬浮球（`--mode pill`）**：一键折叠为极简状态胶囊，贴边不遮挡任何学习、开会或编码画面。

---

## 🤖 多引擎 AI 配置

在软件内 **「同步与 AI」** 设置页即可可视化配置，支持一键获取模型列表、一键测连延迟与掩码保护 API Key：

| 引擎类型 | 典型模型 | 数据流向 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **本地部署 · Ollama** | `qwen2.5:7b` / `qwen3:8b` | 100% 本机离线（`127.0.0.1`） | 完全免费、零联网，跑完 30s 自动卸载显存 |
| **本地部署 · LM Studio / vLLM** | 任意 GGUF / OpenAI 兼容模型 | 本机或局域网内网 | 已有本地推理服务或 GPU 主机 |
| **DeepSeek 官方 API** | `deepseek-chat` / `deepseek-reasoner` | 仅向用户配置的 API 发送去噪后的增量消息片段与现有待办标题（用于提炼与去重） | 轻薄本无独显、追求极高提炼精度（自动剥离 `<think>`） |
| **自定义 OpenAI 兼容 API** | 通义千问 / 硅基流动 / Kimi 等 | 仅向用户配置的 API 发送去噪后的增量消息片段与现有待办标题（聊天数据库本身始终留在本地） | 自由接入你手头的任意兼容 API 服务商 |

---

## 🏗️ 系统架构

```mermaid
flowchart LR
    WC["PC 微信 4.x 本地数据库<br/>(SQLCipher 4)"] -->|只读本地解码 · 不登账号| DEC["wechat-cli 本地缓存<br/>127.0.0.1:5200"]
    QQ["PC QQNT nt_msg.db<br/>或只读 OneBot 11"] -->|纯 Python SQLCipher 4<br/>零发消息接口| QQSRC["QQ 双源只读读取器<br/>qq_todo/qq_source.py"]
    WECOM["企业微信 WeCom<br/>官方回调 / wecom_drop / 粘贴"] -->|WXBizMsgCrypt &<br/>合规只读 3 路线| WCSRC["企微三路线只读源<br/>wecom_todo/wecom_source.py"]

    DEC --> HYBRID["三端融合提炼引擎<br/>bridge/hybrid_worker.py"]
    QQSRC --> HYBRID
    WCSRC --> HYBRID
    LLM["本地 Ollama / LM Studio<br/>或 DeepSeek / OpenAI API"] <--> HYBRID

    DEC --> MCP["14 个原生微信 MCP 工具<br/>Claude / Codex / Antigravity"]
    DEC --> WEB["本地统计 Web 面板<br/>http://127.0.0.1:5200"]

    HYBRID -->|去重 · 平台徽章 · 提前预警| DB[("统一本地 SQLite 待办库<br/>~/.wechat-agent-bridge/inbox.db")]
    DB <--> UI["PySide6 桌面端 / 置顶浮窗 / 悬浮球<br/>Hybrid · WeChat · QQ · WeCom · 6 套皮肤"]
    UPD["GitHub 自动检测与安全更新<br/>bridge/updater.py"] <--> UI
    DB -.->|隔离端口 5201<br/>仅暴露待办表| MOBILE["可选：手机端 HTTPS PWA 同步"]
```

---

## 🚀 快速开始

> 想要每一步截图级详解与完整 JSON 配置示例？请直接查看 [**📖 保姆级手动部署指引**](docs/MANUAL_SETUP_GUIDE.md)；想让 AI 自动装好，请查看 [**🤖 AI Agent 一键部署提示词**](docs/AGENT_DEPLOY_PROMPTS.md)。

### 3 步跑起来

```powershell
# 1. 克隆仓库并安装 Python 依赖（无需安装 C 编译器）
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
pip install -r requirements.txt

# 2. 编译内置 wechat-cli 本地解码服务（若仅用 QQ 或企业微信模式可跳过此步）
cd third_party\wechat-cli
npm install && npm run build
cd ..\..

# 3. 启动 v3.2 微信 + QQ + 企业微信三端融合工作台 + 置顶小浮窗
python run.py --app hybrid --mode both
```

### 常用命令与一键脚本

| 命令 / 双击脚本 | 功能说明 |
| :--- | :--- |
| `启动_三端混合待办_微信QQ企微.bat` / `python run.py --app hybrid --mode both` | 启动 **微信 + QQ + 企业微信三端融合** 工作台 + 置顶浮窗（默认推荐） |
| `启动_企业微信待办软件与浮窗.bat` / `python run.py --app wecom --mode both` | 启动 **独立企业微信** 待办工作台 + 置顶浮窗（默认「企微靛蓝」） |
| `启动_企微回调只读网关.bat` / `python run.py --wecom-callback --wecom-port 18796` | 启动本机 `127.0.0.1:18796` 企微官方加密回调与 JSON Webhook 只读网关 |
| `启动_QQ待办软件与浮窗.bat` / `python run.py --app qq --mode both` | 启动 **独立 QQ** 待办工作台 + 置顶浮窗 |
| `启动_微信QQ混合待办.bat` / `启动_桌面待办软件与浮窗.bat` | 兼容旧习惯的一键静默启动脚本 |
| `python run.py --app wechat --mode both` | 仅启动 **纯微信** 待办工作台 + 浮窗 |
| `启动_仅桌面待办小浮窗.bat` / `python run.py --mode widget` | 仅启动轻量透明置顶小浮窗（`--mode desktop` / `--mode pill` 同理） |
| `检查更新并一键更新.bat` / `python run.py --check-update` / `--update` | 检测 GitHub 最新版本并安全一键更新（保留个人配置与数据库，并自动同步桌面快捷方式） |
| `创建或更新桌面快捷方式.bat` / `python run.py --install-shortcuts` | 在 Windows 桌面一键创建或修复「微信实时待办」「微信待办小浮窗」无黑框快捷方式（可用 `--remove-shortcuts` 移除） |
| `python run.py --detect` | 一键自检微信 4.x、QQNT、企业微信、MCP 与本机 AI Agent 状态 |
| `启动_离线AI自动巡检.bat` | 启动后台定时巡检（自动提炼新群聊待办） |
| `启动_微信统计Web面板.bat` | 打开本地 `http://127.0.0.1:5200` 微信统计与导出面板 |
| `配置_Agent_MCP直连.bat` / `python run.py --setup-mcp all` | 一键为 Claude Code / Codex / Antigravity 注册 14 个微信 MCP 工具 |
| `启动_手机在线同步.bat` | 启动隔离端口 `5201` + Cloudflare HTTPS 手机端待办同步 |
| `启动_宣传动画预览.bat` | 本地 `http://127.0.0.1:8765/` 高清播放官方宣传视频 |

### 运行自动化测试

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -p "test_*.py" -v
```

---

### 🍎 macOS（Apple Silicon M1–M4 / Intel）快速开始

响应社区 [Issue #2](https://github.com/shisisishi/wechat-agent-bridge/issues/2)，**v3.1.1 起原生支持 macOS 桌面端基础版与手动/回调导入**（`requirements.txt` 已自动按平台隔离 `pywin32`，Apple Silicon 无需额外编译）：

```bash
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 启动三端融合待办工作台 + 置顶浮窗（或在访达双击 启动_macOS桌面待办工作台.command）
python3 run.py --app hybrid --mode both
```

- **macOS 当前开箱即用**：完整 PySide6 桌面待办工作台、6 套高定皮肤、置顶小浮窗与边缘悬浮球、**微信 / QQ / 企微一键粘贴 & 访达导入聊天记录文件（`.txt/.json/.csv/.md`）AI/规则提纯**、本地 Ollama（自动识别 Homebrew `/opt/homebrew/bin/ollama`）或 DeepSeek/OpenAI API、企业微信官方加密回调网关与 `wecom_drop` 拖拽、QQ 只读 OneBot 11、GitHub 一键安全更新。
- **暂仅限 Windows 的平台特性**：PC 微信 4.x 本地 SQLCipher 密钥直读（`wechat-cli`）与 Windows 右键 `SendTo` / ShareTarget 分享扩展。

---

## 🛠️ 模块化自由 DIY

这个项目的初衷就是**清爽、解耦、好魔改**，你可以直接挑对应模块动手扩展（或把 [`docs/AGENT_DEPLOY_PROMPTS.md`](docs/AGENT_DEPLOY_PROMPTS.md#prompt-6排障自愈--换肤-diy-二次开发提示词) 交给 AI 帮你改）：

| 模块文件 | 职责 | 你可以怎么 DIY |
| :--- | :--- | :--- |
| `bridge/desktop_todo_app.py` | 三端融合主工作台、置顶浮窗、悬浮球与 6 套主题 | 调色板新增第 7 套专属皮肤、扩展快捷卡片 |
| `bridge/hybrid_worker.py` | 微信 + QQ + 企业微信三源调度与去重合并 | 继续接入飞书 / 钉钉 / 邮箱作为第 4 个消息源 |
| `wecom_todo/` | 企微 `WXBizMsgCrypt` 回调网关、本地只读、`wecom_drop` 与粘贴提纯 | 自定义企业通知路由规则或接入 n8n 工作流 |
| `qq_todo/` | 纯 Python SQLCipher 4 解密、QQNT 解析与只读 OneBot 11 | 扩展图片/文件通知识别或自定义群过滤白名单 |
| `bridge/updater.py` | GitHub 版本检测与 Git/ZIP 安全更新器 | 指向你自己的 Fork 仓库实现私人一键更新 |
| `bridge/llm_client.py` | 零依赖多后端 LLM HTTP 客户端 | 接入自定义模型网关、调整超时与重试策略 |
| `bridge/lead_time.py` | 中文/ISO 截止时间解析与提前预警规则 | 自定义考试 / 项目评审 / 竞赛的提前置顶天数 |
| `bridge/storage.py` | 本地 SQLite 统一待办库与来源平台字段 | 增加标签、子任务或导出到 Notion / Obsidian |

---

## ❓ 常见问题

<details>
<summary><b>Q1：会登录我的微信、QQ 或企业微信账号吗？有封号或合规风险吗？</b></summary>

不会登录任何第三方微信、QQ 或企业微信协议，也不会做 DLL 注入或内存 Hook。微信与 QQ 本地模式仅只读本机硬盘数据库；企业微信全面支持官方开放平台 `WXBizMsgCrypt` 回调、本地只读导出目录以及零管理员粘贴提纯，不含任何主动发消息接口。
</details>

<details>
<summary><b>Q2：公司电脑没有企业微信管理员权限，实习生/打工人能用吗？</b></summary>

完全可以！直接使用 **企微路线 C（零管理员安全模式）** 或 **路线 B（`wecom_drop` 导出目录）**：复制企微群通知粘贴到工作台即可秒提结构化待办，不碰公司数据库、不装高危插件，零合规风险。详见 [保姆级手动部署指引](docs/MANUAL_SETUP_GUIDE.md#33-企业微信wecom--wxwork手动接入3-条路线任选)。
</details>

<details>
<summary><b>Q3：之前装过 v2.0 / v3.0 / v3.1，升级到 v3.2 会清掉我的待办和 API Key 吗？</b></summary>

不会！无论是 `git pull` 还是双击 `检查更新并一键更新.bat`，内置安全更新器都会先在 `.update_backup/` 备份并严格保护 `.env`、`*.db` 本地数据库与 `~/.wechat-agent-bridge/` 用户配置。
</details>

<details>
<summary><b>Q4：电脑没有独显，或者不想折腾本地模型怎么办？</b></summary>

打开软件的「同步与 AI」设置页，将后端切到 **DeepSeek 官方 API**（或通义千问 / 硅基流动等任意 OpenAI 兼容 API），填入 Key 点「测试连接」即可秒出结果；希望 100% 离线零费用时，安装本机 Ollama 拉取 `qwen2.5:7b` 即可。
</details>

---

## 📜 致谢与许可

- 本项目内置并加固了 [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli)（MIT License，完整上游许可保留于 `third_party/wechat-cli/LICENSE`）。
- 本项目基于 [MIT License](LICENSE) 开源，欢迎 Star、Fork 与 PR！

---

## 💬 交流与支持

如果这个开源小工具帮你少漏了几件重要事情，欢迎加入上方 **QQ 交流群**，也可以扫码加微信交流 DIY 想法，或者请作者喝杯咖啡支持持续迭代：

<div align="center">

| 微信交流 | 赞赏支持 |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="微信交流二维码" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="微信赞赏二维码" width="220" /> |

</div>
