# WeChat Agent Bridge v2.0 — 微信待办助手

> **微信群再多，也不怕漏事** — 100% 本地开源的 Windows 微信实时待办工作台与 AI 桥接工具。集 **PC 微信 4.x 本地只读解码（不登微信账号 · 免导历史 · 聊天不出电脑）**、**原生 PySide6 极简桌面端 + 置顶悬浮窗 + 边缘悬浮球**、**4 套精致皮肤**、**本地模型（Ollama / LM Studio）与 DeepSeek / OpenAI 兼容 API 自由切换**、**14 个原生 MCP 工具** 以及 **物理隔离手机端 HTTPS 双向同步** 于一体。

[🎬 **在线观看 60fps WebGL 宣传动画**](https://shisisishi.github.io/wechat-agent-bridge/) · [English README](README.en.md) · [MIT License](LICENSE)

<p align="center">
  <img src="docs/assets/v2_desktop_preview.png" alt="WeChat Agent Bridge v2.0 极简待办桌面端与置顶悬浮窗" width="100%" />
</p>

---

## v2.0 核心亮点

1. **本地只读解码 · 不登微信账号 · 免导历史 · 聊天不出电脑**
   - 自动探测 Windows PC 微信 4.x 数据目录（`xwechat_files\*\db_storage`），通过只读内存读取（`ReadProcessMemory`）提取本地 SQLCipher 4 密钥并离线解密。
   - 无需扫码登录第三方协议、无需手动导出聊天记录、不注入微信进程；内置加固版 [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli) 强制仅监听 `127.0.0.1:5200`。
2. **原生桌面工作台 + 置顶小浮窗 + 边缘悬浮球（三形态无缝切换）**
   - **极简 2-Tab 桌面端**：聚焦「📋 日常待办」与「🤖 微信同步与 AI」两张核心视图，零冗余干扰；内置完成率动画圆环、KPI 统计卡片、关键词搜索与快速新建。
   - **常驻置顶小浮窗**：支持四边四角 8 向自由拖拽缩放、3 档尺寸预设、`Ctrl + 滚轮 / ± / 0` 字体缩放与位置持久化，贴在屏幕一侧随时勾选。
   - **边缘悬浮球**：一键折叠为极简圆角胶囊（`● 微信待办 · N`），随时点开，所有视图通过本地 SQLite 实现秒级双向实时同步。
3. **4 套精心调校的主题皮肤，全局同步换肤**
   - 内置 **黑曜翡翠（Obsidian Jade）**、**瓷白晨雾（Porcelain Mist）**、**极光赛博（Aurora Cyber）** 与 **暖纸自习（Warm Paper）** 4 套浅/深色主题。
   - 侧边栏一键切换，主窗口、置顶浮窗、进度圆环与边缘悬浮球实时联动并自动记忆偏好。
4. **本地模型 + DeepSeek API 自由切换（多引擎智能提炼与自动画勾）**
   - 内置零依赖多后端客户端（`bridge/llm_client.py`），在图形界面中即可一键切换：
     - **本地部署 · Ollama**（完全离线免费，默认 `qwen2.5:7b`，跑完 30 秒自动卸载显存）
     - **本地部署 · LM Studio / vLLM**（局域网 / 本机 OpenAI 兼容服务，数据不出内网）
     - **DeepSeek 官方 API**（`deepseek-chat` / `deepseek-reasoner`，自动剥离 `<think>` 思考标签）
     - **自定义 OpenAI 兼容 API**（硅基流动、通义千问、Kimi 等）
   - 内置「获取模型列表」「一键测试连接」「掩码显示 API Key」与隐私流向提示；支持根据后续聊天证据自动为已办结事项画勾，且永不重复打开已勾选任务。
5. **截止时间提前预警 + 已完成自动沉底**
   - 统一截止时间解析引擎（`bridge/lead_time.py`）自动识别日期与精确到分钟的时间段，对竞赛/报告/提交类事项提前 7 天置顶预警、报名/考试/面试类提前 3 天置顶预警。
   - 勾选完成的事项自动沉底并保留删除线视觉反馈，让最紧迫的待办始终位于视野最上方。
6. **模块化自由 DIY + 14 个原生 MCP 工具 + 隔离手机同步**
   - 清晰解耦的模块化目录结构（`wechat_db_client` / `storage` / `lead_time` / `llm_client` / `auto_todo_worker` / `desktop_todo_app` / `mobile_todo_server`），方便按个人习惯二次开发、定制皮肤或扩展业务插件。
   - 保留 14 个原生微信 MCP 工具（一键接入 **Claude Code**、**Codex**、**Antigravity** 等本机 Agent）以及物理隔离的 `127.0.0.1:5201` 手机端 HTTPS 双向同步服务。

---

## 模块化架构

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

## 环境要求

- **操作系统**：Windows 10 / 11（64 位），已登录 PC 微信 4.x
- **Python**：3.10+（核心客户端零额外依赖，桌面端基于 `PySide6`）
- **Node.js**：18+（用于编译和运行内置 `third_party/wechat-cli`）
- **AI 引擎（任选其一）**：
  - **本地免费离线**：安装 [Ollama](https://ollama.com/) 并拉取模型（如 `ollama pull qwen2.5:7b`），或运行 LM Studio / vLLM
  - **云端高精度**：准备 DeepSeek API Key（或任意 OpenAI 兼容服务商 Key）
- **可选组件**：[`cloudflared`](https://github.com/cloudflare/cloudflared/releases)（`winget install Cloudflare.cloudflared`，用于手机端 HTTPS 隔离同步）

---

## 快速开始

### 1. 安装依赖并编译内置 `wechat-cli`

```powershell
git clone https://github.com/shisisishi/wechat-agent-bridge.git
cd wechat-agent-bridge

# 安装 Python 依赖（含 PySide6 桌面端）
pip install -r requirements.txt

# 编译内置 wechat-cli（TypeScript -> dist）
cd third_party\wechat-cli
npm install
npm run build
cd ..\..
```

### 2. 启动 v2.0 桌面工作台与置顶浮窗

```powershell
# 同时打开极简桌面工作台 + 置顶悬浮窗（默认）
python run.py --mode both

# 仅打开置顶小浮窗 / 仅打开桌面工作台 / 边缘悬浮球模式
python run.py --mode widget
python run.py --mode desktop
python run.py --mode pill

# 检测微信数据目录与本机 AI Agent 环境
python run.py --detect

# 一键为 Claude Code / Codex / Antigravity 注册 14 个微信 MCP 工具
python run.py --setup-mcp all
```

### 3. 一键 Windows 启动脚本（双击即用）

| 入口脚本 | 功能说明 |
| :--- | :--- |
| `启动_桌面待办软件与浮窗.bat` | 无黑框静默启动 v2.0 桌面工作台 + 置顶悬浮窗（单实例防重复） |
| `启动_仅桌面待办小浮窗.bat` | 仅启动置顶透明小浮窗，轻量化常驻桌面一角 |
| `启动_离线AI自动巡检.bat` | 启动后台定时巡检进程（支持 Ollama / LM Studio / DeepSeek，默认跑完释放显存） |
| `启动_微信统计Web面板.bat` | 启动 `http://127.0.0.1:5200` 本地微信聊天统计与导出面板 |
| `配置_Agent_MCP直连.bat` | 一键配置 Claude Code / Codex / Antigravity MCP 工具直连 |
| `启动_手机在线同步.bat` | 启动隔离端口 `5201` + Cloudflare HTTPS 自动自愈隧道，手机端双向同步待办 |
| `启动_宣传动画预览.bat` | 本地 `http://127.0.0.1:8765/` 播放 6 幕 60fps WebGL 交互式宣传动画 |

### 4. 运行单元测试

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m unittest discover -s tests -v
```

---

## 隐私与安全设计

- **本地优先闭环**：微信数据库解密、关键词检索、统计分析与 Ollama / LM Studio 本地推理均在 `127.0.0.1` 完成，项目无任何遥测上报；若主动选择 DeepSeek 等云端 API，也仅发送经规则去噪后的增量消息摘要。
- **物理隔离手机同步**：`127.0.0.1:5201` 手机端服务仅访问待办清单表，不挂载微信聊天数据库或消息接口（聊天路径严格返回 `404`），并支持令牌访问校验。
- **合理使用声明**：本项目面向个人效率管理、本地备份与数据研究，请仅对本人合法登录的账号数据在本地使用，并遵守相关法律法规。

---

## 致谢与许可

- 本项目内置并增强了 [`zwl467135974/wechat-cli`](https://github.com/zwl467135974/wechat-cli)（MIT License，完整上游许可保留于 `third_party/wechat-cli/LICENSE`）。
- 本项目基于 [MIT License](LICENSE) 开源，欢迎 Star、Fork 与自由 DIY 扩展。

---

## 交流与支持

如果这个项目帮你少漏了几件重要事项，欢迎扫码加微信交流 DIY 玩法，或请作者喝杯咖啡：

<div align="center">

| 微信交流 | 赞赏支持 |
| :---: | :---: |
| <img src="docs/assets/wechat_qr.png" alt="微信交流二维码" width="220" /> | <img src="docs/assets/sponsor_qr.jpg" alt="微信赞赏二维码" width="220" /> |

</div>
