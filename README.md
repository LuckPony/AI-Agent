# 懂事助手 · 跨设备智能日程与个人助手

> 把散落在消息、语音和截图里的碎片安排，收口成**清晰可执行的日程、懂节奏的智能洞察、可追溯的承诺账本**，还能随时在手机上安全查看与守护你的主力电脑。

![PWA](https://img.shields.io/badge/PWA-iOS%20%26%20Android-2563EB?style=flat-square)
![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20LangGraph-10B981?style=flat-square)
![MCP](https://img.shields.io/badge/Tools-FastMCP%20%C3%97%204-4F46E5?style=flat-square)
![Database](https://img.shields.io/badge/DB-PostgreSQL%20%2B%20pgvector-336791?style=flat-square)
![Desktop](https://img.shields.io/badge/Desktop-Windows%20Tray%20Agent-0F172A?style=flat-square)

---

## 快速开始：两种访问方式

### 方式一：线上直接访问（推荐，免部署）

打开浏览器即可直接体验完整功能，无需安装任何开发环境：

- **线上入口**：[https://assistance.mianba.vip](https://assistance.mianba.vip)
- **添加到手机桌面（获得类原生 App 体验）**：
  - **iOS（Safari）**：打开上述网址 → 点击底部「分享」图标 → 选择「添加到主屏幕」。
  - **Android（Chrome / Edge）**：打开上述网址 → 点击右上角菜单 → 选择「安装应用 / 添加到主屏幕」。
  - *小贴士*：进入主界面后点击右上角 `?` 图标，可随时查看图文安装指引；每次打开 PWA 会自动检测新版本，底部弹出提示条一键刷新即可升级。
- **管理后台（调试视图）**：[https://assistance.mianba.vip/admin](https://assistance.mianba.vip/admin)（需管理员账号）
- **连接你的电脑（可选）**：登录后进入「我的」→ 绑定我的电脑，可直接下载最新 Windows 托盘端 `chief-agent.exe` 并扫码/配对码一键绑定，后续打开网页会自动检测桌面端新版本并提示更新。

---

### 方式二：下载代码后本地运行（开发者 / 自托管）

#### 1. 环境准备

- [Git](https://git-scm.com/)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)（启动 PostgreSQL + pgvector、Redis、MinIO）
- [uv](https://docs.astral.sh/uv/)（Python 3.12 包管理）
- [Node.js](https://nodejs.org/) 18+ & npm（本地开发前端时使用）

#### 2. 克隆代码并配置环境变量

```bash
git clone https://github.com/LuckPony/AI-Agent.git
cd AI-Agent
cp backend/.env.example backend/.env
```

编辑 `backend/.env`，至少填入以下模型密钥（其余项本地开发均有默认值）：

- `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_FAST_MODEL`：OpenAI 兼容的多模态大模型与轻量小模型
- `ASR_BASE_URL` / `ASR_API_KEY` / `ASR_MODEL`（可选）：用于语音转写
- `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY`（可选）：用于复盘记忆向量检索
- `JWT_SECRET_KEY`、`MASTER_ENCRYPTION_KEY`、`ADMIN_PASSWORD`：生产环境务必替换为强随机值

> 切勿将包含真实密钥的 `.env`、`prod.env` 或证书文件提交到 Git 仓库（已在 `.gitignore` 中全面拦截）。

#### 3. 启动服务（任选其一）

**选项 A：一键全栈容器启动（最省心）**

```bash
make up-all
```

将自动构建并拉起 PostgreSQL(pgvector)、Redis、MinIO、4 个独立 FastMCP 服务、ARQ Worker、FastAPI 后端（自动执行迁移）与 Nginx 前端。

- 前端 PWA 入口：`http://localhost:8080`
- 后端 API 健康检查：`http://localhost:8000/api/health`
- 停止全部容器：`make down-all`

**选项 B：前后端热更新开发模式**

```bash
# 1. 安装前后端依赖
make install

# 2. 启动基础中间件（pgvector + redis + minio）并执行数据库迁移
make up
make migrate

# 3. 分别在新终端启动核心服务
make backend     # FastAPI 主服务 (http://127.0.0.1:8000)
make frontend    # Vite PWA 前端 (http://127.0.0.1:5173)
```

按需在额外终端启动异步 Worker 与 4 个独立 MCP 进程（未启动时默认支持 `MCP_AUTO_FALLBACK_LOCAL=true` 本地回退）：

```bash
make worker         # ARQ 异步语音转写队列
make mcp-calendar   # calendar-ledger-mcp (8001)
make mcp-knowledge  # knowledge-mcp (8002)
make mcp-workspace  # workspace-mcp (8003)
make mcp-device     # device-probe-mcp (8004)
```

**选项 C：本地调试 Windows 桌面守护端（可选）**

```powershell
cd desktop-agent
uv sync --dev
uv run python main.py --server http://127.0.0.1:8000
```

如需本地打包单文件托盘程序，执行 `powershell -ExecutionPolicy Bypass -File desktop-agent/build_exe.ps1`，产物位于 `desktop-agent/dist/chief-agent.exe`。

#### 4. 常用开发与检查命令

| 命令 | 说明 |
| :--- | :--- |
| `make check` | 一键全量检查（`ruff` + `mypy` + `pytest` + 前端 `tsc`） |
| `make fmt` | 自动格式化并修复后端代码风格 |
| `make rev m=xxx` | 生成 Alembic 数据库增量迁移脚本 |
| `make migrate` | 应用最新数据库迁移 |
| `make eval-v4` | 运行 V4 定向强化验收评测 |
| `make down` | 停止基础开发中间件 |

---

## 核心功能亮点

懂事助手面向多线并行的个人用户，提供**移动端四大核心视图 + 调试后台 + 跨设备托盘端**的完整体验：

### 1. 会话助手：多模态收口与有温度的闲聊
- **随手发就行**：支持文字、**按住说话（上滑取消、松手自动转写并发送）**以及图片截图，直接提取日程、时间与优先级。
- **闲聊与业务智能分流**：内置 LangGraph `casual_chat_node`，想吐槽、叙旧或随便聊聊会自然回复；一旦涉及日程、电脑、周报或复盘，则严格进入对应业务工作流并做确定性校验。
- **移动端原生手感**：锁死视口与底栏导航，避免手机滑动时底栏与输入框跟随上移；首屏提供 2×2 推荐任务卡片与流式动效。

### 2. 周计划：日 / 周 / 月三视图与防冲突审批
- **多粒度排期**：支持「按日」（周日—周六横条与负载提示）、「按周」全景表格、「按月」日历任务角标自由切换。
- **冲突与超载审批**：时间重叠或单日负载超过设定上限时，自动挂起并弹出 A/B 审批卡片（改期 / 替换 / 并行 / 一键顺延低优事项并生成沟通草稿）。
- **因果联动与系统日历订阅**：支持 `depends_on` 前置任务追踪，提供专属 `.ics` / `webcal://` 订阅地址，把安排同步到手机系统日历并提前提醒。

### 3. 智能分析：看得懂的状态洞察与一键周报
- **压力与情绪可视化**：记录每日心情状态，搭配压力/精力曲线（支持波形图/柱状图切换）、平衡度仪表盘与五维雷达图。
- **时间分配与节奏建议**：自动统计重点大事 / 日常推进 / 轻松杂事占比、早午晚黄金时段分布，给出亲民易懂的减负与节奏建议。
- **一键周报**：融合本周已完成承诺与关联的 GitHub 代码提交记录，自动生成结构化周报初稿。

### 4. 承诺账本、复盘记忆与会前简报
- **版本可追溯**：每次日程改动记录 `v1 → v2 → v3` 账本快照，支持随时回滚（Undo）；入口基于 `content_hash` 自动去重，重要日程修改必须经人工确认。
- **越用越懂你**：事项完成后记录复盘感悟与实际耗时，存入 `pgvector` 向量库并持续校准估时偏差；重要安排开始前可一键装配多源会前简报。

### 5. 跨设备安全守护（无需公网 IP / SSH）
- **反向 WebSocket 安全中继**：借鉴零信任组网思路，电脑端主动发起加密长连接，配合一次性配对码即可绑定到当前账号，零公网端口暴露。
- **安全可控的远程能力**：手机上可直接查询电脑 CPU / 内存 / GPU 状态、安全拉起白名单软件（如向日葵）；涉及文件写入、修改或删除时**强制触发人工审批**，覆盖前自动留 `.bak` 备份，删除移入可恢复的 `.chief_trash` 回收区。
- **桌面端自动发版与在线更新**：推送至 `master` 分支会自动触发 GitHub Actions，递增语义化版本号（`desktop-vX.Y.Z`）、打包 `chief-agent.exe` 并生成带 SHA-256 校验的 `latest.json` 发布到 GitHub Releases。

### 6. 多租户隔离与企业级安全
- 每个用户拥有独立数据空间，支持图形验证码注册、JWT 鉴权、GitHub OAuth 一键授权绑定；所有第三方密钥（GitHub Token、Webhook 等）均使用 `MASTER_ENCRYPTION_KEY` 加密落库，并在所有服务、MCP 工具与 LangGraph 线程维度严格隔离。

---

## 系统架构

```mermaid
flowchart LR
    PWA["移动端 PWA (React + Vite)<br/>会话 / 周计划 / 智能分析 / 我的"] --> API["FastAPI 主服务<br/>JWT · SSE · WS Relay"]
    Win["Windows 托盘端<br/>chief-agent.exe"] <-->|"反向加密 WebSocket"| API
    API --> LG["LangGraph 状态机<br/>闲聊分流 · 校验自纠 · 人工审批"]
    LG --> MCP1["calendar-ledger-mcp<br/>日程与承诺账本"]
    LG --> MCP2["knowledge-mcp<br/>复盘记忆检索"]
    LG --> MCP3["workspace-mcp<br/>GitHub 与本地工作区"]
    LG --> MCP4["device-probe-mcp<br/>跨设备安全控制"]
    API --> PG[("PostgreSQL 16<br/>+ pgvector")]
    API --> RD[("Redis 7<br/>幂等锁 / PubSub / ARQ")]
    API --> S3[("MinIO<br/>语音与图片存储")]
    RD --> WK["ARQ Worker<br/>异步语音转写"]
```

---

## 技术栈一览

| 层级 | 核心技术 |
| :--- | :--- |
| **前端 / PWA** | React 18、TypeScript、Tailwind CSS、Vite 6、`vite-plugin-pwa`、Zustand、TanStack Query、Lucide Icons |
| **后端与异步调度** | FastAPI、Uvicorn、SQLAlchemy 2.0 Async、Alembic、Redis 7、ARQ、APScheduler、WebSocket、SSE |
| **Agent 编排与协议** | LangGraph、Postgres Checkpointer、Pydantic v2、`tiktoken`、FastMCP（4 个独立工具服务） |
| **存储与检索** | PostgreSQL 16 + `pgvector`、MinIO（S3 兼容对象存储） |
| **模型能力** | OpenAI 兼容多模态大模型 + 轻量摘要小模型 + ASR 语音识别 + Embedding 向量模型 |
| **桌面守护与 CI/CD** | Python、`pystray`、PyInstaller（Windows 单文件托盘 exe）、GitHub Actions 自动递增版本与发布 |
| **安全与质量** | `bcrypt`、JWT、Fernet/对称加密凭据库、`ruff`、`mypy`、`pytest`、`tsc` |

---

## 目录结构

```text
.
├── backend/                  # FastAPI 后端、LangGraph 状态机、4 个 FastMCP 服务与评测集
│   ├── app/
│   │   ├── api/routes/       # REST / SSE / WebSocket / OAuth / 桌面端发布代理路由
│   │   ├── core/             # 配置、加密、安全、Redis 锁、MinIO、通知、定时调度
│   │   ├── graph/            # LangGraph 多分支工作流与状态定义
│   │   ├── mcp_servers/      # calendar / knowledge / workspace / device 四个独立 MCP
│   │   ├── models/           # SQLAlchemy ORM 模型（多租户隔离）
│   │   └── services/         # 业务逻辑、设备中继、智能洞察、ASR、简报与周报生成
│   ├── alembic/              # 数据库增量迁移脚本
│   ├── eval/                 # V1~V4 自动化评测数据集与脚本
│   └── tests/                # 后端单元、隔离性与安全测试
├── frontend/                 # 移动端优先 PWA 与 /admin 调试后台
│   ├── public/               # 应用图标（SVG / PNG / Apple Touch Icon）
│   └── src/
│       ├── components/       # 审批卡、简报卡、可视化图表、PWA 更新条与安装指引弹窗
│       └── pages/            # UserAppShell（四标签页）、配对页、管理调试后台
├── desktop-agent/            # Windows 托盘守护端源码（打包产物由 CI 发布）
├── deploy/                   # Nginx 配置模板、SSH 隧道单元与一键部署脚本
├── .github/workflows/        # master 分支触发的 desktop-agent 自动打包发版工作流
├── docker-compose.yml        # 本地开发中间件 & --profile fullstack 全栈编排
└── Makefile                  # 常用开发、迁移、检查与部署命令入口
```

---

## 安全与开源规范

- **严禁提交真实密钥**：所有 `.env`、`prod.env`、私钥、SSL 证书与本地数据库文件均已加入 `.gitignore`，仅保留 `*.example` / `*.template` 示例文件。
- **构建产物不入库**：`desktop-agent/build/`、`desktop-agent/dist/` 与 `frontend/dist/` 均通过 `.gitignore` 忽略，桌面端可执行文件统一由 GitHub Actions 自动构建并挂载到 Releases。
