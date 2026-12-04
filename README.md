<div align="center">

# 🟩🐧 WeChat + QQ Agent Bridge v3.0 — 微信 + QQ 混合待办助手

**微信群 + QQ 群再多，也不怕漏事。**
100% 本地开源的 Windows **微信 + QQ 双源合体**实时待办工作台与 AI 桥接工具

<p>
  <a href="https://github.com/shisisishi/wechat-agent-bridge/releases/tag/v3.0.0"><img src="https://img.shields.io/badge/release-v3.0.0-10b981?style=flat-square" alt="Release v3.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11-0078d4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Mode-Hybrid%20%7C%20WeChat%20%7C%20QQ-0ea5e9?style=flat-square" alt="Hybrid WeChat QQ" />
  <img src="https://img.shields.io/badge/UI-PySide6%20%C2%B7%205%20Skins-8b5cf6?style=flat-square" alt="PySide6 5 Skins" />
  <img src="https://img.shields.io/badge/Updater-GitHub%20One--Click-f59e0b?style=flat-square" alt="GitHub Auto Updater" />
</p>

[🐧 **QQ 交流群**](#-qq-交流群) · [🎬 **在线高清播放 40s 宣传视频**](https://shisisishi.github.io/wechat-agent-bridge/) · [✨ v3.0 核心亮点](#-核心亮点) · [🔄 一键安全更新](#-内置-github-一键检测与安全更新) · [🚀 3 分钟上手](#-快速开始) · [🛠️ 自由 DIY](#-模块化自由-diy) · [💬 微信与赞赏](#-交流与支持) · [English](README.en.md)

</div>

---

> 👋 **你好，我是一名大一学生！**
> 刚上大学就被几十个微信课程群、QQ 班群、社团和竞赛通知群刷屏淹没，作业 DDL 和报名表天天被「收到」顶没。既不想把私人聊天上传云端，也不想把账号交给第三方工具，于是自己动手写了这个 **100% 本地开源的微信 + QQ 混合待办工作台**——现在升级到 **v3.0 单仓合体版**，一份代码同时支持 **微信 + QQ 混合待办 / 纯微信 / 独立 QQ** 三种形态，配了 5 套同步皮肤、桌面置顶小浮窗，还内置了 **GitHub 自动检测与一键安全更新**！
>
> 项目代码全部 MIT 开源，欢迎点个 **Star** 鼓励，也欢迎进群聊配置、提需求或直接 Fork 自由 DIY！

## 🐧 QQ 交流群

<div align="center">

**QQ 交流群（Wechat-agent-bridge）**
欢迎进群交流安装配置、反馈 Bug、分享 DIY 皮肤或一起提需求！

<img src="docs/assets/qq_group_qr.jpg" width="230" alt="QQ 交流群 Wechat-agent-bridge" />

</div>

<!-- V3_INLINE_VIDEO_URL -->
[![🎬 点击观看 v3.0 微信 + QQ 双源合体 40s 高清宣传视频](docs/assets/promo_v3_cover_16x9.png)](https://shisisishi.github.io/wechat-agent-bridge/)

---

## ✨ 核心亮点

| 维度 | 解决什么痛点 | v3.0 实现方式 |
| :--- | :--- | :--- |
| 🧩 **单仓三形态任选** | 有人只用微信，有人只用 QQ，更多同学两边都在刷屏 | 一仓管全套，自由切换 **`微信 + QQ 混合待办（默认推荐）`**、**`独立微信模式`**、**`独立 QQ 模式`**（`--app hybrid\|wechat\|qq` 或直接双击对应 `.bat`） |
| 🔒 **双源本地只读** | 怕封号、怕聊天记录泄露、Windows 装 C 编译器太麻烦 | **微信 4.x 本地只读解码** + **QQ 零 C 编译器纯 Python SQLCipher 4 `nt_msg.db` 本地只读解码** + 可选**严格只读 OneBot 11 / NapCat**（零发消息接口），不登账号、聊天不出本机 |
| 🔄 **GitHub 一键安全更新** | 之前下载过旧版本，更新还要重新下载、担心覆盖 `.env` 和待办库 | 桌面启动自动静默检测新版，支持设置页一键更新、CLI `--check-update` / `--update` 与双击 **`检查更新并一键更新.bat`**，同时兼容 Git Clone 与 Release ZIP 用户 |
| 🤖 **多引擎 AI 提炼** | 群聊太长看不完，既想离线免费又想轻薄本高精准 | **本地模型 + 云端 API 一键切换**：支持本机 **Ollama / LM Studio / vLLM**（跑完自动释显存），或直连 **DeepSeek / 任意 OpenAI 兼容 API** |
| 🎨 **5 套同步皮肤 + 三形态** | 界面单调刺眼、切窗口总忘今天还剩什么 | 内置 **黑曜翡翠 / 瓷白晨雾 / 极光赛博 / 暖纸自习 / 企鹅星蓝** 5 套浅深皮肤，桌面工作台、常驻置顶小浮窗、边缘悬浮球实时同步 |
| ⏰ **智能预警 + 自由 DIY** | 截止当天才看到通知来不及、想按自己习惯魔改 | 截止时间解析引擎自动提前 **7 天（竞赛/报告）** / **3 天（考试/报名）**置顶；保留 **14 个原生 MCP 工具**与物理隔离 **手机端 HTTPS PWA 同步** |

---

## 🧩 单仓三形态 & QQ 双源只读引擎

### 一仓三形态，随手切换

| 启动形态 | 命令行参数 | 一键启动脚本 | 适用人群 |
| :--- | :--- | :--- | :--- |
| **微信 + QQ 混合待办（默认推荐）** | `python run.py --app hybrid --mode both` | `启动_微信QQ混合待办.bat` / `启动_桌面待办软件与浮窗.bat` | 微信群、QQ 群都有课程与通知的同学，来源徽章一键筛选 |
| **独立微信模式** | `python run.py --app wechat --mode both` | `python run.py --app wechat` | 仅需监控微信 4.x 群聊待办的纯微信用户 |
| **独立 QQ 模式** | `python run.py --app qq --mode both` | `启动_QQ待办软件与浮窗.bat` | 仅需监控 QQNT 班群/社团通知的独立 QQ 待办工作台 |

### QQ 双源纯本地只读架构

1. **纯 Python SQLCipher 4 本地直读（Windows 零 C 编译器依赖）**：基于 `cryptography` 在纯 Python 中解密本机 QQNT `nt_msg.db` / `nt_msg_plain.db` 并解析 Protobuf 群消息，只读不写原库，不登录任何 QQ 协议。
2. **可选严格只读 OneBot 11 / NapCat 接入**：支持连接本机 `127.0.0.1` 的 OneBot 11 HTTP 服务（仅调用 `get_login_info`、`get_group_list`、`get_group_msg_history` 等只读拉取接口，**彻底移除所有发消息接口**）。

---

## 🔄 内置 GitHub 一键检测与安全更新

已经下载过旧版本（无论是 `git clone` 还是直接下的 Release 压缩包）？不用手动删目录重装，v3.0 内置了全自动安全更新器：

- **桌面端自动提醒**：打开软件后后台静默检测 GitHub 最新版本，有新版时顶部弹出更新提示条；在「同步与 AI」设置页点 **「检查更新」** 或 **「一键安全更新」** 即可完成升级。
- **一键脚本 / 命令行**：直接双击根目录 **`检查更新并一键更新.bat`**，或在终端运行：
  ```powershell
  python run.py --check-update   # 查看当前版本、远端最新版本与更新说明
  python run.py --update         # 安全拉取并应用更新
  ```
- **双通道无缝兼容 + 个人数据保护**：
  - **Git Clone 用户**：执行 `git fetch` + `git pull --ff-only`；如果检测到你自己 DIY 改过代码，会自动暂停并提示，绝不强行覆盖你的改动。
  - **Release ZIP 用户**：自动下载官方归档、进行 **SHA-256 完整性校验**与防 Zip-Slip 路径检查，先在 `.update_backup/` 做好备份再增量更新，严格保留 `.env`、`*.db` 本地数据库、API Key 以及 `~/.wechat-agent-bridge/` 用户目录配置。

---

## 🎨 5 套同步皮肤与桌面三形态

<div align="center">
  <img src="docs/assets/v3_hybrid_preview.png" alt="WeChat + QQ Agent Bridge v3.0 混合待办工作台预览" width="900" />
</div>

| 主题皮肤 | 视觉风格 | 推荐场景 |
| :--- | :--- | :--- |
| **黑曜翡翠（Obsidian Jade）** | 深邃墨黑 + 翡翠高光 | 夜间自习、深色桌面极客风 |
| **瓷白晨雾（Porcelain Mist）** | 通透晨白 + 清爽薄荷绿 | 白天学习办公、高对比度清晰护眼 |
| **极光赛博（Aurora Cyber）** | 午夜蓝紫 + 极光霓虹青 | 双屏沉浸、赛博氛围桌面 |
| **暖纸自习（Warm Paper）** | 复古米纸 + 温润琥珀棕 | 长时间阅读、温和低蓝光自习 |
| **企鹅星蓝（QQ Midnight）** `v3.0 新增` | 星夜深蓝 + 企鹅冰蓝高光 | 微信 + QQ 混合与 QQ 工作台专属沉浸感 |

- **📋 极简桌面工作台（`--mode desktop`）**：双标签聚焦「日常待办」与「双源同步 / AI / 更新」，带来源筛选芯片（全部 / 微信 / QQ）、实时完成率圆环、KPI 统计卡、关键词检索与回车速记。
- **📌 常驻置顶小浮窗（`--mode widget`）**：支持 8 向自由拖拽缩放、3 档尺寸预设、`Ctrl + 滚轮 / ± / 0` 字体缩放与位置记忆，贴在屏幕边缘随时勾选。
- **🔵 边缘悬浮球（`--mode pill`）**：一键折叠为极简状态胶囊（`● 微信+QQ待办 · N`），不遮挡任何学习或游戏画面。

---

## 🤖 多引擎 AI 配置

在软件内 **「同步与 AI」** 设置页即可可视化配置，支持一键获取模型列表、一键测连延迟与掩码保护 API Key：

| 引擎类型 | 典型模型 | 数据流向 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **本地部署 · Ollama** | `qwen2.5:7b` / `qwen3:8b` | 100% 本机离线（`127.0.0.1`） | 完全免费、零联网，跑完 30s 自动卸载显存 |
| **本地部署 · LM Studio / vLLM** | 任意 GGUF / OpenAI 兼容模型 | 本机或局域网内网 | 已有本地推理服务或 GPU 主机 |
| **DeepSeek 官方 API** | `deepseek-chat` / `deepseek-reasoner` | 仅发送去噪后的增量摘要 | 轻薄本无独显、追求极高提炼精度（自动剥离 `<think>`） |
| **自定义 OpenAI 兼容 API** | 硅基流动 / 通义千问 / Kimi 等 | 仅发送去噪后的增量摘要 | 自由接入你手头的任意 API 服务商 |

---

## 🏗️ 系统架构

```mermaid
flowchart LR
    WC["PC 微信 4.x 本地数据库<br/>(SQLCipher 4)"] -->|只读本地解码 · 不登账号| DEC["wechat-cli 本地缓存<br/>127.0.0.1:5200"]
    QQ["PC QQNT nt_msg.db<br/>或只读 OneBot 11"] -->|纯 Python SQLCipher 4<br/>零发消息接口| QQSRC["QQ 双源只读读取器<br/>qq_todo/qq_source.py"]

    DEC --> HYBRID["双源混合提炼引擎<br/>hybrid_worker + auto_todo_worker"]
    QQSRC --> HYBRID
    LLM["本地 Ollama / LM Studio<br/>或 DeepSeek API"] <--> HYBRID

    DEC --> MCP["14 个原生 MCP 工具<br/>Claude / Codex / Antigravity"]
    DEC --> WEB["本地统计 Web 面板<br/>http://127.0.0.1:5200"]

    HYBRID -->|去重 · 来源标记 · 提前预警| DB[("统一本地 SQLite 待办库<br/>~/.wechat-agent-bridge/inbox.db")]
    DB <--> UI["PySide6 桌面端 / 置顶浮窗 / 悬浮球<br/>Hybrid · WeChat · QQ 三形态 · 5 套皮肤"]
    UPD["GitHub 自动检测与安全更新<br/>bridge/updater.py"] <--> UI
    DB -.->|隔离端口 5201<br/>仅暴露待办表| MOBILE["可选：手机端 HTTPS PWA 同步"]
```

---

## 🚀 快速开始

### 环境要求

- **系统**：Windows 10 / 11（64 位），本机已使用 PC 微信 4.x 和/或 PC QQNT
- **运行环境**：Python 3.10+（无需额外安装 C 编译器）；如需使用微信 4.x 内置解码器，还需 Node.js 18+
- **AI 后端（任选其一）**：本机 [Ollama](https://ollama.com/)（推荐 `ollama pull qwen2.5:7b`）、LM Studio，或 DeepSeek / OpenAI 兼容 API Key
- **可选**：[`cloudflared`](https://github.com/cloudflare/cloudflared/releases)（`winget install Cloudflare.cloudflared`，用于手机端 HTTPS 同步）

### 3 步跑起来

```powershell
# 1. 克隆仓库并安装 Python 依赖（含 PySide6 与纯 Python cryptography）
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
pip install -r requirements.txt

# 2. 编译内置 wechat-cli 本地解码服务（若仅用 QQ 模式可跳过此步）
cd third_party\wechat-cli
npm install && npm run build
cd ..\..

# 3. 启动 v3.0 微信 + QQ 混合待办工作台 + 置顶小浮窗
python run.py --app hybrid --mode both
```

> 也可以在目录里直接双击 **`启动_微信QQ混合待办.bat`**（无黑框静默启动，单实例防重复）。想单独用 QQ 工作台，直接双击 **`启动_QQ待办软件与浮窗.bat`**。

### 常用命令与一键脚本

| 命令 / 双击脚本 | 功能说明 |
| :--- | :--- |
| `启动_微信QQ混合待办.bat` / `python run.py --app hybrid --mode both` | 启动 **微信 + QQ 混合待办** 工作台 + 常驻置顶小浮窗（默认推荐） |
| `启动_桌面待办软件与浮窗.bat` / `python run.py --mode both` | 同上，默认静默启动混合工作台与浮窗 |
| `启动_QQ待办软件与浮窗.bat` / `python run.py --app qq --mode both` | 启动 **独立 QQ 待办工作台** + 置顶浮窗 |
| `python run.py --app wechat --mode both` | 仅启动 **纯微信模式** 工作台 + 浮窗 |
| `启动_仅桌面待办小浮窗.bat` / `python run.py --mode widget` | 仅启动轻量透明置顶小浮窗 |
| `python run.py --mode desktop` / `--mode pill` | 仅主工作台模式 / 极简边缘悬浮球模式 |
| `检查更新并一键更新.bat` / `python run.py --check-update` / `--update` | 检测 GitHub 最新版本并安全一键更新（保留个人配置与数据库） |
| `python run.py --detect` | 一键自检微信 4.x、QQNT 本地数据库、MCP 与本机 AI Agent 状态 |
| `启动_离线AI自动巡检.bat` | 启动后台定时巡检（自动提炼新群聊待办） |
| `启动_微信统计Web面板.bat` | 打开本地 `http://127.0.0.1:5200` 微信统计与导出面板 |
| `配置_Agent_MCP直连.bat` / `python run.py --setup-mcp all` | 一键为 Claude Code / Codex / Antigravity 注册 14 个微信 MCP 工具 |
| `启动_手机在线同步.bat` | 启动隔离端口 `5201` + Cloudflare HTTPS 手机端待办同步 |
| `启动_宣传动画预览.bat` | 本地 `http://127.0.0.1:8765/` 高清播放 v3.0 40s 宣传视频 |

### 运行单元测试

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## 🛠️ 模块化自由 DIY

这个项目的初衷就是**清爽、解耦、好魔改**，你可以直接挑对应模块动手扩展：

| 模块文件 | 职责 | 你可以怎么 DIY |
| :--- | :--- | :--- |
| `bridge/desktop_todo_app.py` | 混合/微信主工作台、置顶浮窗、悬浮球与 5 套主题 | 调色板新增第 6 套皮肤、扩展侧边栏卡片或快捷操作 |
| `bridge/hybrid_worker.py` | 微信 + QQ 双源调度与去重合并 | 接入飞书/钉钉/邮箱作为第 3 个消息源 |
| `qq_todo/qq_local_db.py` & `qq_protobuf.py` | 纯 Python SQLCipher 4 解密与 QQNT 消息解析 | 扩展图片/文件通知识别或自定义群过滤规则 |
| `qq_todo/qq_onebot_client.py` | 只读 OneBot 11 / NapCat 客户端 | 适配自定义本地只读机器人端点 |
| `qq_todo/desktop_todo_app.py` | 独立 QQ 待办桌面工作台 | 定制独立 QQ 视图布局与快捷筛选项 |
| `bridge/updater.py` | GitHub 版本检测与 Git/ZIP 安全更新器 | 指向你自己的 Fork 仓库实现私人一键更新 |
| `bridge/llm_client.py` | 零依赖多后端 LLM HTTP 客户端 | 接入自定义模型网关、调整超时与重试策略 |
| `bridge/lead_time.py` | 中文/ISO 截止时间解析与提前预警规则 | 自定义考试/竞赛/报销的提前置顶天数 |
| `bridge/storage.py` | 本地 SQLite 统一待办库与来源字段 | 增加标签、子任务或导出到 Notion / Obsidian |

---

## ❓ 常见问题

<details>
<summary><b>Q1：会登录我的微信或 QQ 账号吗？有封号风险吗？</b></summary>

不会登录任何第三方微信或 QQ 协议，也不会向客户端进程注入 DLL。微信端与 QQ 本地模式都只以**只读方式**解析你电脑硬盘上的本地数据库；即使你选择接入 OneBot 11 / NapCat，本项目也仅调用本地只读拉取接口，不包含任何发消息接口。
</details>

<details>
<summary><b>Q2：我之前已经下载了 v2.0，怎么升级到 v3.0？会不会把我的待办和 API Key 清掉？</b></summary>

放心，不会丢失任何个人数据！
- 如果你之前是 `git clone` 下来的，在目录里跑 `git pull` + `pip install -r requirements.txt` 即可；升到 v3.0 后，以后点软件里的「一键更新」或双击 `检查更新并一键更新.bat` 就行。
- 如果你是直接下载的 Release ZIP，以后运行 `检查更新并一键更新.bat` 时，更新器会自动保护 `.env`、`*.db` 本地数据库、`~/.wechat-agent-bridge/` 配置，并在 `.update_backup/` 留好备份。
</details>

<details>
<summary><b>Q3：电脑没有独显，跑不动本地大模型怎么办？</b></summary>

完全没问题！打开软件的「同步与 AI」设置页，把后端切换到 **DeepSeek 官方 API**（或任意 OpenAI 兼容 API），填入 Key 点「测试连接」就能用，日常提炼群待办花费极低，轻薄本也能秒出结果。
</details>

<details>
<summary><b>Q4：我的聊天记录会不会被上传到云端？</b></summary>

- 选择本地 **Ollama / LM Studio** 时，全程 100% 离线跑在你的本机 `127.0.0.1`，不产生任何对外请求。
- 选择 **DeepSeek / 自定义 API** 时，只发送经过本地去噪过滤后的少量增量消息摘要，原始数据库始终留在你自己的硬盘里。
- 开启可选的手机端同步时，`127.0.0.1:5201` 只暴露待办清单表，与聊天数据库完全隔离（聊天路径一律返回 `404`）。
</details>

---

## 📜 致谢与许可

- 本项目内置并加固了 [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli)（MIT License，完整上游许可保留于 `third_party/wechat-cli/LICENSE`）。
- 本项目基于 [MIT License](LICENSE) 开源，欢迎 Star、Fork 与 PR！

---

## 💬 交流与支持

如果这个大一学生折腾出来的小工具帮你少漏了几件重要事情，欢迎加入上方 **QQ 交流群**，也可以扫码加个人微信交流 DIY 想法，或者请我喝杯咖啡支持继续迭代：

<div align="center">

| 微信交流 | 赞赏支持 |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="微信交流二维码" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="微信赞赏二维码" width="220" /> |

</div>
