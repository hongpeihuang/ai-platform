# 企业 AI 工作台

> GitHub 仓库：<https://github.com/hongpeihuang/ai-platform>（源码、文档与发布包；首次发布/更新步骤见 [GitHub 发布与更新教程](docs/08-GitHub发布与更新教程.md)）

按《AI 平台开发蓝图》《技能开发与 MCP 接入手册》《平台 UI 原型》落地的可运行 MVP。  
**开箱即用**：双击 `start.cmd` 即可启动，首次运行自动创建虚拟环境、安装依赖、生成配置并打开浏览器。  
**可迁移**：一条命令导出包含源码、预构建前端、数据快照、配置与离线依赖轮子的 ZIP，目标机器解压后运行启动脚本即可恢复。

当前版本：`0.1.0`（单机 MVP，SQLite，Python 3.15.3 + FastAPI 0.168.4 + Vue 3.5.48 + Vue Router 5.7.6 + Vite 8.4.5）

> **2026-12-24 更新：新增多模态图片输入与 Python 技能插件（一键 ZIP 安装/试运行/绑定智能体/工具调用）**。开发方法见 [技能插件开发指南](docs/07-技能插件开发指南.md)，验证见 [验证记录第 11 节](docs/06-验证记录.md)。

---

## 快速开始

### Windows（推荐）

1. 安装当前最新稳定版 **Python 3.15.3**（命令行可执行 `py -3.15 --version` 确认；可通过 [python.org](https://www.python.org/downloads/) 或 `winget install Python.Python.3.15` 安装，与旧 Python 并存即可）。
2. 双击项目根目录的 **`start.cmd`**。首次启动约 1–3 分钟（安装依赖），之后秒开。
3. 浏览器自动打开 `http://127.0.0.1:8000`。

```powershell
# 也可以使用 PowerShell，换端口 / 不自动打开浏览器
.\start.ps1
.\start.ps1 -Port 8010 -NoBrowser

# 如果系统禁止运行 .ps1（AuthorizationManager / 执行策略），请改用 start.cmd，或：
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -NoBrowser
```

### Linux / macOS

```bash
cd ai-platform
bash start.sh                      # 或 bash start.sh --no-browser --host 0.0.0.0
```

目标机器**不需要 Node.js**；迁移包和本仓库已包含 `frontend/dist`。本仓库随附 `vendor/wheels/`（Windows x64 + Python 3.15 的 21 个运行时依赖轮子），同环境可离线安装依赖；跨平台/跨 Python 版本或轮子缺失时会自动回退联网安装（可用 `PIP_INDEX_URL` 指定镜像）。

### 演示账号

| 员工编号 | 密码 | 角色 |
|---|---|---|
| `E0001` | `Admin@123` | 平台管理员 |
| `E0002` | `Admin@123` | 内容管理员 |
| `E1001` | `User@123` | 普通用户 |

> 默认模型：项目会自动选择当前可用的最新模型——配置了 `DEEPSEEK_API_KEY` 时优先 **DeepSeek V4.1 Flash**；未配置密钥但本地 Ollama 可用时使用 **Ollama · deepseek-r1:7b**（当前本机默认）；都不可用时回退**演示模型（Mock）**。演示账号仅用于验收，上线前请停用或替换为真实员工。

更完整的部署、服务器访问、Nginx、Docker、故障排查与验收步骤见 [部署与迁移手册](docs/02-部署与迁移手册.md)。

### 界面预览

![登录页](docs/screenshots/01-login.png)

![智能体广场](docs/screenshots/02-store.png)

![多模态图片对话](docs/screenshots/09-multimodal-chat.png)

![技能插件试运行](docs/screenshots/12-plugin-run.png)

更多页面截图与说明见 [docs/screenshots/README.md](docs/screenshots/README.md)。完整验证结果见 [验证记录](docs/06-验证记录.md)。

---

## 已实现功能

- **账号与权限**：员工编号登录、PBKDF2 密码哈希、HMAC 令牌、用户/内容管理员/平台管理员三类角色。
- **智能体广场**：搜索、分类、公开智能体卡片；内置 5 个示例智能体。
- **我的智能体**：新建、Markdown 导入预览、编辑、版本历史、回滚、复制、公开/私有、启用/停用、绑定已发布技能与 MCP 工具。
- **流式对话**：SSE 流式输出、停止生成、重新生成、会话历史搜索、导出 Markdown、逐会话保留期（30/90/180 天）。
- **多模态（图片输入）**：模型 `supports_vision` 能力标记；对话支持 PNG / JPEG / WebP / GIF 图片附件（单条最多 4 张、单张 ≤10MB）、待发送缩略图、历史图片缩略图与大图预览；图片以标准 OpenAI 多模态 content blocks 发给视觉模型，历史自动携带；非视觉模型会拒绝图片请求；旧库自动补能力字段。DeepSeek V4.1 Flash 官方支持图片理解；Mock 支持接收图片用于验证传输链路（不识别内容）。
- **模型适配**：DeepSeek、Ollama、OpenAI 兼容服务、Mock 演示模型；流式协议、函数调用、图片理解（`supports_vision`）、连接测试、默认模型/启停管理。密钥只放服务端环境变量，不入库、不回显。
- **技能组件**：文本技能草稿/发布/版本/回滚/导入；三类内置可执行技能——文档生成（DOCX）、数据分析（CSV → 摘要 + SVG 图表）、业务查询（预定义查询、分页）；**Python 技能插件** —— 管理员在「技能组件」页一键上传 ZIP 安装/升级/卸载，插件自动成为可试运行、可绑定智能体的工具，支持独立子进程执行、超时、结果/产物限制、JSON Schema 输入、Markdown/DOCX 等产物下载，并提供模板下载、示例插件与 `scripts/plugin_dev.py` 打包/校验工具。详见 [技能插件开发指南](docs/07-技能插件开发指南.md)。
- **任务中心**：pending/running/succeeded/failed/cancelled 状态机、后台线程执行、失败原因、取消、产物下载、服务重启中断恢复。
- **工具调用闭环**：智能体绑定技能/MCP 工具，模型自动发起调用、平台执行并回传结果，最终回答继续流式输出；产物在对话中可下载。
- **MCP 服务**：内置演示 MCP（3 个工具）、远程 Streamable HTTP 服务登记/刷新/启停，支持 JSON 与 SSE 响应、分页 tools/list、tools/call；管理员灰度登记。
- **用量统计**：按日、按模型、按用户汇总；区分 provider / estimated / unknown；未知用量显示“待核对”；删除会话后保留统计但不保留正文。
- **管理中心**：CSV 批量导入用户（预览、重复/错误检查、确认导入、默认密码、结果报告）、角色修改、启停账号；防止停用最后一个管理员。
- **保留期清理**：启动时及每 6 小时清理到期会话正文与消息，保留用量统计。
- **运维与迁移**：一键启动/安装/自检脚本、离线依赖轮子、绿色迁移包导出与校验、Dockerfile / docker-compose（未在本机 Docker 实测）、示例数据。

> 尚未实现：音频/视频/图像生成等多模态输出（当前多模态仅支持图片理解输入）、一个插件暴露多个工具、插件强沙箱/依赖自动安装、真实 PostgreSQL/Redis 队列（SQLite 之外尚未验证）、密码自助修改/重置、登录限流与审计日志、蓝图中的合规规则引擎、真正的业务数据库查询（当前为演示数据）、MCP stdio/OAuth、800 并发压测。详见 [迭代路线图与验收清单](docs/05-迭代路线图与验收清单.md)。

---

## 接入自己的模型

平台模型目录已更新为 DeepSeek 官方 2026-12 最新模型：

| 模型 | 官方模型 ID | 版本 | 工具调用 | 图片理解 | 说明 |
|---|---|---|---|---|---|
| DeepSeek V4.1 Flash | `deepseek-flash` | DeepSeek-V4.1-Flash-1214 | 支持 | **支持** | 快速、低价；官方最新视觉理解模型；默认官方模型 |
| DeepSeek V4 Pro | `deepseek-v4-pro` | DeepSeek-V4-Pro-0813 | 支持 | 不支持 | 更高文本/Agent 能力 |
| Ollama · deepseek-r1:7b | `deepseek-r1:7b` | 本地 R1 7B | 不支持 | 不支持 | 本机当前可用本地模型（默认） |
| 演示模型（Mock） | `demo-mock` | 平台内置 | 不支持 | 支持*（仅链路演示） | 不访问外部；可接收图片并说明收到几张，但不真正识别图片内容 |

> 旧官方模型名 `deepseek-chat` / `deepseek-reasoner` 已于 2026-07-24 退役；升级后的启动逻辑会把已有数据库中的旧配置自动迁移为上面两个最新模型（保留会话与历史用量数据）。
>
> **当前本机没有配置 `DEEPSEEK_API_KEY`**，所以两个最新 DeepSeek 模型会显示为“未配置密钥”。要真正调用它们，请完成下面两步；平台已经配置好模型 ID、地址和工具调用能力，不需要改代码。

接入最新 DeepSeek：

1. 编辑项目根目录 `.env`（首次启动已自动生成）：

   ```dotenv
   DEEPSEEK_API_KEY=sk-你的真实密钥
   # 官方 OpenAI 兼容地址（2026-12 文档）
   DEEPSEEK_BASE_URL=https://api.deepseek.com
   ```

2. 重启服务（`start.cmd` 或 `start.ps1`）；
3. 用平台管理员登录 →「模型管理」→ 测试 DeepSeek V4.1 Flash → 设为默认；
4. 回到对话页选择 DeepSeek V4.1 Flash 或 DeepSeek V4 Pro 即可。两者均支持技能/MCP 工具调用与 1M 上下文；**图片理解请选择 V4.1 Flash**（V4 Pro 官方能力表不支持图片输入）。

> 密钥只保存在服务端 `.env`，不会进入浏览器或接口响应；请不要把密钥发到聊天里。若暂时没有 DeepSeek API Key，可以先使用当前已配置的本地 Ollama 模型，或在 [Ollama Cloud](https://ollama.com/search?c=cloud) 登录后调用最新的 `deepseek-v4.1-flash`（需要 Ollama 账号，并且本机需能访问 `registry.ollama.ai`）。

**接入其他多模态模型：** 在「模型管理」新增/编辑 `openai_compatible` 或 `ollama` 模型，勾选“支持图片理解（多模态）”并填写正确的 base_url/模型名（该模型自身必须支持 OpenAI 风格 `image_url` 输入）；对话页选择它即可上传图片。当前本机没有真实的本地视觉模型 / DeepSeek Key，`演示模型（Mock）` 仅用于验证图片上传、存储、展示与多模态输入链路，不会真正识图。

本地 Ollama 已在 `.env` 中预置：

```dotenv
OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
OLLAMA_MODEL=deepseek-r1:7b
```

`deepseek-r1:7b` 已安装（Ollama 0.40.21）。在「模型管理」可测试并设为默认；本机升级后当前默认模型即为它。`deepseek-r1:latest`（8B）是 R1 的最新标签，但本环境无法连通 Ollama registry，未能拉取；最新 DeepSeek V4.1 系列模型权重远超本机 32GB 内存/12GB 显存，官方只提供 API 或 Ollama Cloud。详细说明见 [配置手册](docs/03-配置手册.md)。

> 演示模型与本地 Ollama R1 7B 不支持工具调用；DeepSeek V4.1 Flash / V4 Pro（或管理员配置并勾选“支持工具调用”的兼容模型）支持技能/MCP 工具调用。

---

## 一键迁移

**源机器**（服务停止后更稳妥）：

```powershell
# Windows：双击 export-migration.cmd，或
.\export-migration.ps1
# 可指定输出、不包含 .env、跳过离线轮子
.\export-migration.ps1 -Output D:\backup\ai-platform.zip -ExcludeSecrets
# 若 PowerShell 禁止运行脚本，使用 export-migration.cmd 或：
powershell -NoProfile -ExecutionPolicy Bypass -File .\export-migration.ps1
```

```bash
# Linux / macOS
bash export-migration.sh
```

产物默认在 `migration/ai-platform-migration-YYYYMMDD-HHMMSS.zip`，包含源码、预构建前端、脚本、文档、`.env`、`data/` 快照与当前平台离线依赖轮子。  
**目标机器**：安装 Python 3.15+ → 解压 ZIP → 双击 `start.cmd`（或 `bash start.sh`）。无需重新下载前端，同平台/Python 版本时可离线安装依赖。

- 迁移包默认包含 `.env`（可能含模型 API Key）与业务数据，请安全传输；可用 `--exclude-secrets` / `-ExcludeSecrets` 排除 `.env`。
- 检查迁移包：`py -3.15 scripts\migrate.py inspect migration\xxx.zip`。
- 完整步骤、回滚、跨平台注意与验收清单见 [部署与迁移手册 第 7 节](docs/02-部署与迁移手册.md)。

---

## 文档

| 文档 | 内容 |
|---|---|
| [文件地图与服务挂载说明](docs/00-文件地图与服务挂载说明.md) | **第一次打开先看这里**：每个目录/文件是做什么的、哪些不要动、服务运行/挂载在哪里、常见任务该改哪个文件 |
| [使用手册](docs/01-使用手册.md) | 各页面操作流程、角色权限、智能体/技能/对话/用量/导入、常见问题 |
| [部署与迁移手册](docs/02-部署与迁移手册.md) | Windows/Linux/Docker 部署、一键迁移、离线轮子、Nginx、备份、故障排查、验收 |
| [配置手册](docs/03-配置手册.md) | 全部环境变量、DeepSeek/Ollama、模型管理、技能、MCP、保留期、安全 |
| [开发手册](docs/04-开发手册.md) | 架构、数据模型、SSE/工具循环、扩展模型/技能/MCP、前端开发、测试 |
| [技能插件开发指南](docs/07-技能插件开发指南.md) | **从零做一个技能插件**：plugin.json 规范、handler 契约、本地测试/打包、一键安装、试运行、绑定智能体调用、升级/卸载、安全边界与 FAQ |
| [GitHub 发布与更新教程](docs/08-GitHub发布与更新教程.md) | 首次发布到 GitHub、后续更新、Git 登录/Token 认证、网络排错、误提交敏感文件的处理、发布≠上线 |
| [迭代路线图与验收清单](docs/05-迭代路线图与验收清单.md) | 蓝图里程碑对照、当前边界、下一阶段 P0/P1/P2 工作与验收项 |
| [验证记录](docs/06-验证记录.md) | 本次交付的测试结果、浏览器验证、一键迁移演练、已修问题与未验证边界 |
| [API 契约](docs/API.md) | 前后端接口字段、SSE 事件、错误格式 |
| `/api/docs`（启动后） | FastAPI 自动生成的 Swagger 在线调试页面 |

---

## 项目结构

```text
ai-platform/
├─ backend/          FastAPI 后端、SQLAlchemy 模型、业务服务、pytest
├─ frontend/         Vue 3 + TypeScript + Vite；dist/ 为预构建产物
├─ scripts/          deploy.py（部署/启动/自检）、migrate.py（迁移包）、plugin_dev.py（插件校验/运行/打包）
├─ docs/             使用、部署迁移、配置、开发手册、插件开发指南、路线图、验证记录、API 契约、截图
├─ samples/          用户 CSV、销售数据 CSV、Markdown 智能体/技能、组件示例、skills 插件示例（plugins/weekly_report_plugin）
├─ vendor/wheels/    随附离线依赖轮子（Windows x64 + Python 3.15，21 个）
├─ data/             运行数据（数据库、uploads、artifacts、attachments 图片、plugins 插件代码；首次启动创建）
├─ start.cmd / start.ps1 / start.sh
├─ export-migration.cmd / .ps1 / .sh
├─ Dockerfile / docker-compose.yml
└─ .env              本机配置与密钥（自动生成，不提交）
```

技术栈（2026-12-23 升级后）：

- **运行环境**：Python **3.15.3**（当前最新稳定版），内置 SQLite 3.53.4
- **后端**：FastAPI **0.168.4**、Starlette 1.11.2、SQLAlchemy **2.1.10**、Pydantic **2.14.4**、uvicorn **0.58.0**、httpx **0.29.0**、python-docx **1.2.0**、python-multipart **0.0.37**；测试 pytest **9.2.0** + httpx2 2.18.1
- **前端**：Vue **3.5.48**、Vue Router **5.7.6**、Vite **8.4.5**、@vitejs/plugin-vue **6.1.2**、TypeScript **6.0.3**、vue-tsc **3.4.4**、marked **18.4.4**、DOMPurify 3.5.2
- **本地模型**：Ollama 0.40.21 + deepseek-r1:7b；**DeepSeek 最新官方模型**：`deepseek-flash`（V4.1-Flash-1214）与 `deepseek-v4-pro`（V4-Pro-0813）
- **模型目录**：升级后本机默认模型为可调用的 `Ollama · deepseek-r1:7b`；配置 `DEEPSEEK_API_KEY` 后建议将 `DeepSeek V4.1 Flash` 设为默认
- **多模态**：图片输入（`supports_vision`：DeepSeek V4.1 Flash、演示 Mock 链路、OpenAI 兼容视觉模型）；附件存储 `data/attachments/`
- **技能插件**：`data/plugins/<id>/<version>/`；清单 + Python 入口，管理员 ZIP 一键导入；MCP 远程 Streamable HTTP 同步保留

> 开发/构建前端需要 Node.js `^20.19.0 || >=22.12.0`（本机 Node v24.20.0；Node 26.15.1 LTS 因网络下载超时未在本机验证）；运行时不需要 Node。Vue 升级明细见 [前端 README](frontend/README.md) 第 8 节，本次 Python/后端/模型升级与验证见 [验证记录](docs/06-验证记录.md) 第 10 节。

---

## 本地开发与测试

```powershell
# 后端测试（使用独立临时数据库，不依赖外网/Ollama）
cd backend
..\.venv\Scripts\python.exe -m pytest -q   # Python 3.15.3 环境；27 项测试

# 前端开发
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173 ，API 代理到 8000
npm run build      # 类型检查 + 生成 dist（修改前端后必须重新构建）
```

当前测试覆盖：认证/权限、最新模型目录与旧数据库迁移、默认模型可用性选择、智能体与版本、技能发布/回滚/导入安全、文档/分析/查询任务与产物、Mock 对话 SSE/重新生成/用量、管理员用量、工具调用闭环（假 OpenAI 服务）、MCP HTTP 客户端与登记、CSV 导入、**图片附件/多模态 content blocks/视觉模型拦截、技能插件安装/升级/卸载/子进程执行/产物/对话工具调用**等（27 项）。详见 [开发手册](docs/04-开发手册.md) 与 [技能插件开发指南](docs/07-技能插件开发指南.md)。

---

## 重要说明与当前边界

- 默认监听 `127.0.0.1:8000`；服务器/局域网使用请设置 `PLATFORM_HOST=0.0.0.0`，正式环境请通过 Nginx/Caddy 提供 HTTPS。
- SQLite 适合单机 MVP 与快速验收；多实例/高并发前需迁移 PostgreSQL 与独立 worker，当前版本未验证。
- **最新 DeepSeek 模型需要 API Key**：`deepseek-flash` 与 `deepseek-v4-pro` 已配置并完成旧数据迁移，但本机没有 `DEEPSEEK_API_KEY`，在配置前不可实际调用；当前真正可调用的本地模型是 `Ollama · deepseek-r1:7b`。本环境无法连通 Ollama registry / GitHub Release，未能升级到 Ollama 0.40.25 或拉取 `deepseek-r1:latest`（8B）；最新的 DeepSeek V4.1 权重（数百 GB）也不适合本机 32GB 内存/12GB 显存，只能通过官方 API 或 Ollama Cloud（需账号登录）调用。
- 任务线程池是单机内存队列，服务重启后未完成任务会标记失败并提示重新提交。
- **多模态当前只覆盖图片输入（图片理解）**：不支持音频/视频输入或图像/音频生成；DeepSeek V4.1 Flash 的图片理解需配置 `DEEPSEEK_API_KEY` 才能真实调用；本机默认 Ollama R1 7B 和 DeepSeek V4 Pro 不支持图片；Mock 只验证图片上传/展示/输入链路，不识别图片内容。真实视觉模型调用尚未在本机实网验证（无 Key）。
- **技能插件是可信管理员安装的任意 Python 代码**：有独立子进程、`-I` 隔离模式、环境变量白名单、超时与大小限制，但不是容器/强沙箱；请在安装前审查源码，只装可信插件，生产建议低权限账号运行。当前一个插件只暴露一个工具，不支持自动安装第三方依赖或在线编辑源码/版本回滚；已安装插件的源码在 `data/plugins/`，会随迁移包迁移。
- 未实现蓝图中的合规外发规则引擎、审计、登录限流、密码自助管理；生产上线前需由 IT/安全团队评审并补充。
- Docker 配置已提供，但当前开发机未安装 Docker，未实际构建验证；Linux 脚本需在目标发行版上验证。
- 迁移包不加密，默认包含密钥与数据；请控制传输与存储权限。
- 所有数据均保存在 `data/` 与 `.env` 中；丢失前请按手册导出备份。
