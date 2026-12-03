<div align="center">

# 🟩 WeChat Agent Bridge v2.0 — 微信待办助手

**微信群再多，也不怕漏事。**
100% 本地开源的 Windows 微信实时待办工作台与 AI 桥接工具

<p>
  <a href="https://github.com/shisisishi/wechat-agent-bridge/releases/tag/v2.0.0"><img src="https://img.shields.io/badge/release-v2.0.0-10b981?style=flat-square" alt="Release v2.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-38bdf8?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11-0078d4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PySide6%20%C2%B7%204%20Skins-8b5cf6?style=flat-square" alt="PySide6 4 Skins" />
  <img src="https://img.shields.io/badge/AI-Ollama%20%7C%20LM%20Studio%20%7C%20DeepSeek-f59e0b?style=flat-square" alt="Multi-LLM" />
</p>

[🎬 **在线高清播放 40s 宣传视频**](https://shisisishi.github.io/wechat-agent-bridge/) · [✨ 核心功能](#-核心亮点) · [🚀 3 分钟上手](#-快速开始) · [🛠️ 自由 DIY](#-模块化自由-diy) · [💬 交流与赞赏](#-交流与支持) · [English](README.en.md)

</div>

---

> 👋 **你好，我是一名大一学生！**
> 刚上大学就被几十个课程群、通知群、社团群刷屏淹没，作业 DDL 和报名通知天天被「收到」顶没。既不想把私人聊天记录上传云端，更不想给第三方工具登微信账号，于是自己动手写了这个 **100% 本地开源的微信待办工作台**——自动本地只读解码 + 本地模型 / DeepSeek 提炼待办，配了 4 套精致皮肤和桌面置顶小浮窗。
>
> 项目代码全部 MIT 开源，欢迎点个 **Star** 鼓励，也欢迎提 Issue 或直接 Fork 按自己的习惯自由 DIY！

https://github.com/user-attachments/assets/43dee6b7-0cfc-4b80-b699-b4435e4bf807

---

## ✨ 核心亮点

| 维度 | 解决什么痛点 | v2.0 实现方式 |
| :--- | :--- | :--- |
| 🔒 **隐私安全** | 怕封号、怕聊天记录泄露、懒得手动导出 | **本地只读解码**：自动定位本机 PC 微信 4.x 数据库，不登微信账号、不注入进程、免导历史，聊天不出电脑 |
| 🤖 **双引擎 AI** | 群聊太长看不完，既想离线免费又想高精度 | **本地模型 + 云端 API 自由切换**：一键接本机 **Ollama / LM Studio / vLLM**（跑完自动释显存），或直连 **DeepSeek / OpenAI 兼容 API** |
| 🖥️ **桌面三形态** | 切窗口太麻烦，容易忘记今天还剩什么 | **桌面工作台 + 置顶小浮窗 + 边缘悬浮球**三形态无缝切换，SQLite 秒级实时同步，勾选完成自动沉底 |
| 🎨 **4 套同步皮肤** | 工具界面丑、白天刺眼晚上太暗 | 内置 **黑曜翡翠 / 瓷白晨雾 / 极光赛博 / 暖纸自习** 4 套浅深皮肤，一键全局联动换肤并自动记忆 |
| ⏰ **智能预警** | 等到截止当天才看到通知来不及做 | 截止时间解析引擎自动识别日期与时间段，竞赛/报告提前 **7 天**、报名/考试提前 **3 天**置顶提醒 |
| 🧩 **自由 DIY** | 每个人想要的功能不一样 | 精简双标签聚焦待办核心，代码高度解耦；保留 **14 个原生 MCP 工具**与物理隔离 **手机端 HTTPS 同步** |

---

## 🎨 4 套皮肤与桌面三形态

| 主题皮肤 | 视觉风格 | 推荐场景 |
| :--- | :--- | :--- |
| **黑曜翡翠（Obsidian Jade）** | 深邃墨黑 + 翡翠高光 | 夜间自习、深色桌面极客风 |
| **瓷白晨雾（Porcelain Mist）** | 通透晨白 + 清爽薄荷绿 | 白天学习办公、高对比度清晰护眼 |
| **极光赛博（Aurora Cyber）** | 午夜蓝紫 + 极光霓虹青 | 双屏沉浸、赛博氛围桌面 |
| **暖纸自习（Warm Paper）** | 复古米纸 + 温润琥珀棕 | 长时间阅读、温和低蓝光自习 |

- **📋 极简桌面工作台（`--mode desktop`）**：仅保留「日常待办」与「微信同步与 AI」两张核心视图，带动态完成率圆环、KPI 统计卡、关键词检索与回车快速新建。
- **📌 常驻置顶小浮窗（`--mode widget`）**：支持 8 向自由拖拽缩放、3 档尺寸预设、`Ctrl + 滚轮 / ± / 0` 字体缩放与位置记忆，贴在屏幕边缘随时勾选。
- **🟢 边缘悬浮球（`--mode pill`）**：一键折叠为极简状态胶囊（`● 微信待办 · N`），不遮挡屏幕内容。

---

## 🤖 多引擎 AI 配置

在软件内 **「微信同步与 AI」** 页即可可视化配置，支持一键获取模型列表、一键测连延迟、掩码保护 API Key 与隐私流向提示：

| 引擎类型 | 典型模型 | 数据流向 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **本地部署 · Ollama** | `qwen2.5:7b` / `qwen3:8b` | 100% 本机离线（`127.0.0.1`） | 完全免费、绝对隐私，跑完 30s 自动卸载显存 |
| **本地部署 · LM Studio / vLLM** | 任意 GGUF / OpenAI 兼容模型 | 本机或局域网内网 | 已有本地推理服务或 GPU 主机 |
| **DeepSeek 官方 API** | `deepseek-chat` / `deepseek-reasoner` | 仅发送去噪后的增量摘要 | 轻薄本无独显、追求极高提炼精度（自动剥离 `<think>`） |
| **自定义 OpenAI 兼容 API** | 硅基流动 / 通义千问 / Kimi 等 | 仅发送去噪后的增量摘要 | 自由接入你手头的任意 API 服务商 |

---

## 🏗️ 系统架构

```mermaid
flowchart LR
    WC["PC 微信 4.x 本地数据库<br/>(SQLCipher 4)"] -->|只读内存提密 · 不登账号| DEC["本地只读缓存<br/>127.0.0.1:5200"]
    DEC --> WORKER["AI 待办提炼引擎<br/>auto_todo_worker + llm_client"]
    DEC --> MCP["14 个原生 MCP 工具<br/>Claude / Codex / Antigravity"]
    DEC --> WEB["本地统计 Web 面板<br/>http://127.0.0.1:5200"]
    LLM["本地 Ollama / LM Studio<br/>或 DeepSeek API"] <--> WORKER
    WORKER -->|去重 · 提前预警 · 自动画勾| DB[("本地 SQLite 待办库<br/>~/.wechat-agent-bridge/inbox.db")]
    DB <--> UI["PySide6 桌面端 / 置顶浮窗 / 悬浮球<br/>4 套同步皮肤"]
    DB -.->|物理隔离端口 5201<br/>仅暴露待办表| MOBILE["可选：手机端 HTTPS PWA 同步"]
```

---

## 🚀 快速开始

### 环境要求

- **系统**：Windows 10 / 11（64 位），已登录 PC 微信 4.x
- **运行环境**：Python 3.10+、Node.js 18+
- **AI 后端（任选其一）**：本机 [Ollama](https://ollama.com/)（推荐 `ollama pull qwen2.5:7b`）、LM Studio，或 DeepSeek / OpenAI 兼容 API Key
- **可选**：[`cloudflared`](https://github.com/cloudflare/cloudflared/releases)（`winget install Cloudflare.cloudflared`，用于隔离手机端同步）

### 3 步跑起来

```powershell
# 1. 克隆仓库并安装 Python 依赖（含 PySide6 桌面端）
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge
pip install -r requirements.txt

# 2. 编译内置 wechat-cli 本地解码服务
cd third_party\wechat-cli
npm install && npm run build
cd ..\..

# 3. 启动 v2.0 桌面工作台 + 置顶小浮窗
python run.py --mode both
```

> 也可以在目录里直接双击 `启动_桌面待办软件与浮窗.bat`（无黑框静默启动，单实例防重复）。

### 常用命令与一键脚本

| 命令 / 双击脚本 | 功能说明 |
| :--- | :--- |
| `启动_桌面待办软件与浮窗.bat` / `python run.py --mode both` | 启动桌面工作台 + 常驻置顶小浮窗（默认） |
| `启动_仅桌面待办小浮窗.bat` / `python run.py --mode widget` | 仅启动轻量透明小浮窗 |
| `python run.py --mode desktop` / `--mode pill` | 仅主工作台模式 / 极简边缘悬浮球模式 |
| `启动_离线AI自动巡检.bat` | 启动后台定时巡检（自动提炼新群聊待办） |
| `启动_微信统计Web面板.bat` | 打开本地 `http://127.0.0.1:5200` 微信统计与导出面板 |
| `配置_Agent_MCP直连.bat` / `python run.py --setup-mcp all` | 一键为 Claude Code / Codex / Antigravity 注册 14 个微信 MCP 工具 |
| `启动_手机在线同步.bat` | 启动隔离端口 `5201` + Cloudflare HTTPS 手机端待办同步 |
| `启动_宣传动画预览.bat` | 本地 `http://127.0.0.1:8765/` 高清播放 v2.0 40s 宣传视频 |

### 运行单元测试

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

---

## 🛠️ 模块化自由 DIY

这个项目的核心设计初衷就是**清爽、易改、随便魔改**，你可以直接按模块扩展自己需要的功能：

| 模块文件 | 职责 | 你可以怎么 DIY |
| :--- | :--- | :--- |
| `bridge/desktop_todo_app.py` | 桌面主窗、小浮窗、悬浮球与 4 套主题 | 调配色新增第 5 套皮肤、加新侧边栏标签页、改卡片布局 |
| `bridge/llm_client.py` | 零依赖多后端 LLM HTTP 客户端 | 接入自定义模型网关、调整超时与重试策略 |
| `bridge/auto_todo_worker.py` | 微信增量拉取、规则去噪与 AI 提炼提示词 | 改 Prompt 适配科研/实习/团队场景、增减群聊过滤词 |
| `bridge/lead_time.py` | 中文/ISO 截止时间解析与提前预警规则 | 自定义考试/竞赛/报销的提前置顶天数 |
| `bridge/storage.py` | 本地 SQLite 待办存取与同步状态 | 扩展自定义标签、子任务或导出到 Notion / Obsidian |
| `bridge/agents/` | 本机 AI Agent 与 MCP 桥接适配器 | 对接你常用的自定义 Agent 或 Webhook 提醒 |

---

## ❓ 常见问题

<details>
<summary><b>Q1：这个工具会登录我的微信账号吗？有封号风险吗？</b></summary>

不会登录任何第三方微信协议，也不会向微信进程注入 DLL。它仅在本地通过只读方式解析 PC 微信 4.x 已缓存在你电脑硬盘上的加密数据库，所有解码接口严格限定 `127.0.0.1` 仅本机可访问。
</details>

<details>
<summary><b>Q2：我电脑没有独显，跑不动本地大模型怎么办？</b></summary>

完全没问题！打开软件的「微信同步与 AI」页，把后端切换到 **DeepSeek 官方 API**（或任意 OpenAI 兼容 API），填入 Key 点「测试连接」即可使用，日常待办提炼成本极低且不占本机显卡。
</details>

<details>
<summary><b>Q3：隐私与安全边界如何保障？</b></summary>

- 使用本地 Ollama / LM Studio 时，全程 100% 离线零联网，无任何遥测。
- 使用云端 API 时，仅发送经本地规则过滤后的增量消息摘要。
- 开启手机端同步时，`127.0.0.1:5201` 与聊天数据库物理隔离，仅暴露待办清单表（聊天路径一律返回 `404`）。
- 请仅用于个人合法登录账号的本地效率管理与学习研究。
</details>

---

## 📜 致谢与许可

- 本项目内置并加固了 [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli)（MIT License，完整上游许可保留于 `third_party/wechat-cli/LICENSE`）。
- 本项目基于 [MIT License](LICENSE) 开源，欢迎 Star、Fork 与 PR！

---

## 💬 交流与支持

如果这个大一学生折腾出来的小工具帮你少漏了几件重要事情，欢迎扫码加微信交流 DIY 想法，或者请我喝杯咖啡支持继续迭代：

<div align="center">

| 微信交流 | 赞赏支持 |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="微信交流二维码" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="微信赞赏二维码" width="220" /> |

</div>
