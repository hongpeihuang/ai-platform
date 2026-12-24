# 企业 AI 工作台 · 前端

面向企业内部员工的 AI 工作台前端：智能体广场、流式对话、我的智能体、技能组件、模型与 MCP 管理、用量统计、管理中心。
技术栈：**Vue 3.5.48（`<script setup lang="ts">`）+ Vue Router 5.7.6 + TypeScript 6.0.3 + Vite 8.4.5 + @vitejs/plugin-vue 6.1.2 + vue-tsc 3.4.4 + marked + DOMPurify**。
不引入任何外部 CDN、远程字体、远程图片或图表库；图标为内联 SVG，统计图为纯 CSS 堆叠柱状图。

> 接口契约以 `../docs/API.md` 为准。前端所有请求集中在 `src/api.ts`，类型集中在 `src/types.ts`，
> 全局设计系统集中在 `src/styles.css`，页面专属布局写在各 `views/*.vue` 的 `<style scoped>` 中。

---

## 1. 快速开始

```powershell
cd frontend
npm run dev      # 开发：http://127.0.0.1:5173，/api 由 vite 代理到 http://127.0.0.1:8000（可用 VITE_PROXY_TARGET 覆盖）
npm run build    # 类型检查（vue-tsc --noEmit）+ 生产构建 -> frontend/dist
npm run preview  # 本地预览构建产物（http://127.0.0.1:4173）
```

- 生产环境由 FastAPI 同源托管 `frontend/dist`（构建 `base` 为 `/`，路由为 History 模式，后端对非 `/api` 路径做 SPA 回退）。
- 构建产物不依赖 Node；部署时只需交付 `dist/`。
- 开发/构建环境要求：Node.js `^20.19.0 || >=22.12.0`（已在 Node v24.20.0 验证；`package.json` 的 `engines` 已声明）。
- 如 npm 缓存目录无写权限，可先设置 `$env:npm_config_cache='E:\软件开发学习\AI工作区\.npm-cache'` 再运行构建。
- 构建环境提示：Vite 8（基于 Rolldown）在构建时会启动子进程。若在受限沙箱（禁止带管道子进程）中运行，
  可能出现 `Error: spawn EPERM` 一类错误——这属于执行环境限制，请在普通终端 / CI 中运行 `npm run build`；
  `npm run typecheck` 不依赖构建子进程，可在受限环境运行。详见第 7 节构建记录与第 8 节升级记录。

### 演示账号

| 员工编号 | 密码 | 姓名 | 角色 |
|---|---|---|---|
| E0001 | Admin@123 | 平台管理员 | 平台管理员（全部管理权限） |
| E0002 | Admin@123 | 内容管理员 | 内容管理员 |
| E1001 | User@123 | 张三 | 普通用户 |

登录页展示以上账号，点击任意账号可一键填入员工编号与密码，再点击“登录工作台”。

---

## 2. 目录结构

```text
frontend/
├─ index.html
├─ package.json / vite.config.ts / tsconfig.json   # 未修改
├─ README.md
└─ src/
   ├─ main.ts                 # 入口：挂载、路由、全局 401 处理、异常兜底
   ├─ App.vue                 # <router-view> + 全局 Toast 容器
   ├─ router.ts               # 路由、登录/管理员守卫、标题
   ├─ types.ts                # 集中类型定义（与 docs/API.md 对齐）
   ├─ api.ts                  # 统一 API client：Bearer token、401、错误整理、SSE、带鉴权 Blob 下载
   ├─ auth.ts                 # 登录态（localStorage: ai_platform_token）与会话恢复
   ├─ sse.ts                  # SSE 增量解析（event/data、空行分隔、CRLF、多行 data、流末尾）
   ├─ toast.ts                # 轻提示全局状态
   ├─ utils.ts                # 时间/数字格式化、复制、Blob 保存、滚动锁、弹层栈、状态文案与颜色
   ├─ styles.css              # 设计变量 + 通用组件样式（按钮/表单/卡片/表格/弹窗/Toast/Markdown/空状态/骨架）
   ├─ composables/
   │  └─ useArtifactDownload.ts   # 产物下载（带 Authorization fetch -> Blob）与下载中状态
   ├─ components/
   │  ├─ Layout.vue           # 浅蓝渐变侧栏 + 顶栏（标题/日期/移动端抽屉）
   │  ├─ Icon.vue             # 内联 SVG 图标集
   │  ├─ Modal.vue            # 通用弹窗（Teleport、Esc、遮罩、滚动锁、弹层栈、焦点恢复）
   │  ├─ ConfirmDialog.vue    # 二次确认（支持插槽表单，如发布说明）
   │  ├─ ToastHost.vue        # 轻提示渲染
   │  ├─ Markdown.vue         # marked + DOMPurify 安全渲染（禁用图片/媒体/表单/内联样式）
   │  ├─ EmptyState.vue       # 空状态
   │  ├─ VersionHistoryModal.vue  # 智能体/技能共用的版本历史与回滚确认
   │  ├─ AgentFormModal.vue   # 智能体新建/编辑/Markdown 导入 + 技能/MCP 绑定
   │  ├─ SkillFormModal.vue   # 技能新建/编辑/导入预览后保存
   │  ├─ SkillDetailModal.vue # 内置/只读技能详情（输入 Schema、示例、定义）
   │  ├─ RunSkillModal.vue    # 试运行：按类型的表单、提交、轮询、取消、结果、产物、最近任务
   │  ├─ ModelFormModal.vue   # 模型新增/编辑（仅环境变量名，不出现密钥明文）
   │  └─ McpFormModal.vue     # 新增 HTTP MCP 服务（headers 只存服务端）
   └─ views/
      ├─ LoginView.vue        # 登录页（品牌区 + 表单 + 演示账号）
      ├─ StoreView.vue        # 智能体广场
      ├─ ChatView.vue         # 对话工作台（最复杂：会话/SSE/工具卡片/停止/重新生成/导出/保留期限）
      ├─ AgentsView.vue       # 我的智能体
      ├─ SkillsView.vue       # 技能组件
      ├─ ModelsView.vue       # 模型管理 + MCP 服务
      ├─ UsageView.vue        # 用量统计
      ├─ AdminView.vue        # 管理中心
      └─ NotFoundView.vue     # 404
```

---

## 3. 路由与页面

| 路径 | 页面 | 说明 |
|---|---|---|
| `/login` | 登录 | 品牌区 + 表单 + 演示账号一键填入；未登录访问其它页面会被守卫带到此处并记录 `redirect` |
| `/store` | 智能体广场 | Hero 搜索、动态分类、卡片网格、骨架/空状态；卡片或“开启对话”进入 `/chat?agent=<id>` |
| `/chat` | 对话工作台 | 会话列表 + 对话主区；支持 `?agent=<id>`（自动新建或选中）与 `?new=1`；`/` 与 `/store` 登录后默认落点 |
| `/agents` | 我的智能体 | 卡片列表、新建/编辑/导入、复制、启停、公开切换、版本历史与回滚 |
| `/skills` | 技能组件 | 卡片列表、新建/编辑/导入、发布确认、版本历史与回滚、只读详情、试运行、最近任务 |
| `/models` | 模型管理 | 模型卡片（连接测试、默认、启停、编辑、新增、删除）+ MCP 服务（工具发现、启停、新增 HTTP、删除、工具 Schema 预览） |
| `/usage` | 用量统计 | 近 7/30/90 天；管理员可切换我的/全员；统计卡、CSS 柱状图、按模型/按用户/最近请求表 |
| `/admin` | 管理中心 | 仅 `platform_admin`；CSV 导入预览/确认/结果；用户角色与启停 |
| 其它 | 404 | 登录后访问未知路径；提供常用入口 |

- 除 `/login` 外均需登录；`/admin` 额外要求 `platform_admin`（路由守卫 + 页面内兜底）。
- 顶栏显示当前页面标题（`route.meta.title`）与日期；各页面的操作按钮统一放在页面导语区，
  不再通过 `<Teleport to="#topbar-actions">` 注入。原因：实测这种跨组件 Teleport 会在页面数据加载后
  触发 `TypeError: Cannot read properties of null (reading 'emitsOptions')`，导致列表停留在骨架屏；
  弹窗、确认框与 Toast 仍使用 `<Teleport to="body">`（工作正常）。对话页的操作为工作区内部工具栏。
- 窄屏（<1100px）侧栏变为抽屉；对话页在 <980px 下会话列表变为抽屉；表格横向滚动；表单单列。
- 顶部栏、侧栏、弹窗、Toast、404 均不引用远程资源。

---

## 4. 关键交互与契约对齐

### 4.1 登录态与 401

- `POST /api/auth/login` → `{token, user}`；token 写入 `localStorage` 的 **`ai_platform_token`**，后续请求自动带
  `Authorization: Bearer <token>`。
- 刷新时路由守卫先调用 `GET /api/auth/me` 恢复用户；失败则清理登录态并回登录页。
- 任意接口返回 401：`api.ts` 清除 token 并触发全局处理（`main.ts`）→ 提示“登录已过期，请重新登录” → 跳转
  `/login?redirect=<原路径>`；并发 401 只处理一次。登录接口自身的 401（账号或密码错误）不会触发全局登出。
- 退出登录：清空 token/用户态，回到 `/login`。

### 4.2 智能体广场 `/store`

- 数据：`GET /api/agents?scope=store`（公开且启用）。
- 分类：`推荐`（全部公开智能体）+ 根据返回数据动态生成的分类；当当前用户拥有公开智能体时追加 **我的智能体**
  （按 `owner_id` 筛选）。后端用户新建智能体的默认分类为“我的智能体”，若他人/自己把该分类用于卡片，
  在广场中“我的智能体”标签语义为“我创建的公开智能体”，其余分类按 `category` 精确匹配；空分类显示为“未分类”。
- 搜索：客户端按名称、描述、分类、所有者、技能名过滤；无结果/分类为空/广场为空的空状态分别提示并可清空条件。
- 进入对话：`/chat?agent=<id>`。

### 4.3 对话工作台 `/chat`

- 自定义 SSE 解析（`sse.ts`）：按行增量解析 `event:` + `data:`，空行分隔；支持跨分片、CRLF、多行 data、末尾无空行的事件。
- 事件处理：
  - `meta`：回填 `assistant_message_id`、`user_message_id`、`model.display_name`（重新生成时 `assistant_message_id`
    与旧助手消息相同，直接更新同一条消息，不追加）；
  - `token`：追加到助手消息并用 Markdown 渲染；自动跟随滚动（用户向上翻阅时不强制拉回，可点“回到底部”）；
  - `tool`：按 `name` + `job_id` 合并 `running → succeeded/failed`，展示为消息内的小卡片（技能名/状态/摘要/任务号/产物下载）；
  - `usage` / `done`：写入用量与最终状态（`done` 后主动结束读取并释放连接）；
  - `error`：展示在助手气泡内并保留已生成内容；若流内错误后跟 `done`，以 `done.status` 为准。
- 停止生成：`AbortController` 中止 fetch；本地把助手消息标记为 `stopped`，保留已生成内容；后端会保存已生成部分并标记
  `stopped`（不再发 `done`）。停止后未完成的工具卡片显示为失败/已停止。
- 重新生成：任意助手消息（`id > 0`）均可重新生成，请求为
  `{conversation_id, regenerate_message_id, model_id}`（**省略 `message`**，与后端“message 留空”语义一致）；
  生成前记录快照，若建流前失败（如模型刚被停用）则恢复原回复。
- 建流前失败（HTTP 4xx/5xx，或 200 流在 `meta` 前失败）：服务端不会保存消息——发送模式移除乐观消息并把原文放回输入框；
  重新生成模式恢复消息快照；同时显示可关闭的错误提示与 Toast。建流后失败：保留已生成内容并标记 `error`。
- 新建与切换：
  - “新建对话”先 `POST /api/conversations`（带当前智能体 `agent_id` 与可用模型 `model_id`；未选择公开智能体时不带 `agent_id`）；
  - 契约中 `PATCH /api/conversations/{id}` 不支持 `agent_id`，因此**切换智能体会新建会话**（若原会话为空，后台删除旧空会话，
    避免堆积）；“通用助手”对应不带 `agent_id`；
  - 模型切换：`PATCH /api/conversations/{id}` `{model_id}`；保留期限：`PATCH` `{retention_days}`（30/90/180）；
  - 进入 `/chat` 且无任何会话时自动新建一个（通用助手 + 默认可用模型）；`?agent=<id>` 优先选中该智能体最近的会话，
    没有则新建；`?new=1` 新建（可同时带 `agent`）；处理完毕后清理 query，避免刷新重复新建。
- 未配置模型：`/api/models` 中 `configured=false` 的模型仍显示在下拉中但禁用并标注“未配置密钥”；若当前会话模型未配置或不可用，
  输入区上方给出警告并禁用发送；模型列表为空时提示联系管理员。`model_id` 随流式请求传递。
- 生成期间（`sending`）：禁用会话切换、智能体/模型切换、新建、导出、删除、保留期限；允许停止生成，也允许继续在输入区
  输入下一条草稿（Enter 不会重复发送）。离开页面/组件卸载时自动 abort，避免悬挂请求。
- 输入：`Enter` 发送、`Shift+Enter` 换行、`Alt` 等不触发；中文输入法组词中（`isComposing`）不发送；textarea 自适应高度，上限 20000 字。
- 消息气泡：用户白字蓝色渐变气泡、助手白色卡片气泡；均使用 Markdown 渲染（`marked` + `DOMPurify` 白名单）。
  助手消息底部展示模型名、状态（生成中/已停止/生成失败）、用量（输入/输出/共 tokens；估算会标注）、复制、重新生成；
  缺失用量显示“用量待核对”。用户消息底部提供时间与复制。
- 导出：`GET /api/conversations/{id}/export` 通过带 Authorization 的 fetch 取 Blob，按 `Content-Disposition` 文件名保存 `.md`。
- 保留期限：展示 30/90/180 天选择器与到期日（`purge_at`），切换调用 PATCH 并更新会话与列表。
- 会话列表：搜索（`?q=` 防抖 320ms）、按后端返回的最近更新排序、当前高亮、删除二次确认；删除当前会话后自动选中下一个。
- 工具产物：用带 Bearer Token 的 fetch 取 Blob 后触发浏览器下载（`<a href>` 无法携带 token）；失败有提示。
- 空会话欢迎区按智能体绑定的技能类型给出快捷提问，点击填入输入框；无公开智能体时仍可使用通用助手。

### 4.4 我的智能体 `/agents`

- 数据：`GET /api/agents?scope=mine`；展示公开/私有、启用/停用、版本、分类、技能与 MCP 徽标、所有者、更新时间。
- 操作：编辑、版本历史（回滚需二次确认）、复制（私有副本）、启用/停用（PATCH）、公开/私有切换（PATCH）。
- 表单（`AgentFormModal`）：
  - 名称（必填 ≤80）、说明（≤500）、分类（≤30，datalist 建议，留空默认“我的智能体”）、内置符号图标（16 个可选）、
    提示词（必填 ≤20000，实时字数统计）、是否公开（默认私有）、绑定已发布技能（多选）、绑定 MCP 工具（多选）；
  - 绑定范围：技能仅列出“已启用且有已发布版本”的项（草稿技能不出现；有更新草稿的已发布技能标注“有新草稿”，绑定当前已发布版本）；
    MCP 仅“服务启用且状态 connected”的工具可选，其他服务工具置灰并标注原因；
  - 失效绑定：编辑时原绑定若已失效（技能未发布/停用/删除，或 MCP 服务停用/未连接/工具缺失），表单内以警告列出，
    保存时自动移除；若技能/MCP 选项加载失败，保存时**省略对应字段**（后端保持原有绑定不变），避免误清空；
  - 导入 Markdown：上传 `.md/.markdown`（≤1MB）→ `POST /api/agents/import/preview` → 打开同一表单（回填名称/说明/提示词，可改），
    不展示绑定区、不提交 `skill_ids`/`mcp_tools`，默认私有 → 确认后 `POST /api/agents`；明确提示“导入不会授予技能权限”，
    可展开查看解析前原文；
  - 导入模式的“是否公开”默认关闭，可手动开启。
- 版本历史：`GET /api/agents/{id}/versions`（新→旧）+ `POST /api/agents/{id}/rollback` `{version_id}`；回滚后刷新当前版本与列表。
- 错误/空状态/骨架/刷新失败保留旧数据均有处理。

### 4.5 技能组件 `/skills`

- 数据：`GET /api/skills`（内置公开技能 + 我的技能；管理员看到全部）。
- 来源与只读判断：内置三类（`builtin_document/builtin_analysis/builtin_query`）显示“内置”并只读展示；
  文本技能（`markdown`）且 `can_edit=true` 才可编辑/发布/回滚；管理员对内置技能的 `can_edit=true` 仍按只读处理
  （后端会拒绝在线修改内置技能，且需求要求内置技能不显示编辑/保存按钮）。
- 卡片操作：
  - 内置：试运行（`can_run=true`）、查看详情（只读展示输入 Schema、示例、定义）、版本历史（只读，不可回滚）；
  - 文本技能：编辑（名称/用途/定义；保存为草稿，不自动发布）、发布（仅草稿；二次确认 + 可选发布说明 ≤500 字）、
    版本历史（可回滚）；
  - 编辑已发布技能后后端返回 `status="draft"`，卡片立即显示“发布”入口；发布后 `status="published"`，智能体才可使用新版本。
- 新建（`POST /api/skills`，`kind: 'markdown'`）与导入（`preview` → 可编辑 → 保存为草稿）均只创建文本技能草稿：
  不发送 `manifest` / `input_schema` / 入口信息；界面提示“导入只导入说明，不执行代码；不会安装依赖或执行文件中的代码”。
- 版本历史：`GET /api/skills/{id}/versions` + `POST /api/skills/{id}/rollback`；回滚会基于所选版本生成新的已发布版本并立即生效。
- 试运行（`RunSkillModal`，仅 `can_run=true`）：
  - 文档生成：标题（必填 ≤200）、副标题（选填 ≤200）、正文段落 textarea（每行一段，空行忽略，至少一段；以 `## ` 开头可写小标题）；
    输入 `{title, subtitle?, paragraphs}`；
  - 数据分析：先选择 CSV 并立即 `POST /api/files`（multipart `file`，带 Authorization，≤10MB，UTF-8/GBK），显示文件名/大小/文件编号；
    指标列、分组列、分析目标（均选填）；输入 `{file_id, metric?, group_by?, goal?}`；
  - 业务查询：下拉 `monthly_sales` / `employee_lookup` / `inventory`，参数 JSON 对象（选填，校验 JSON 对象，禁止数组/null），
    页码（≥1 整数）、每页条数（1–100 整数，默认 1 / 10）；输入 `{query, params?, page, page_size}`；
  - 提交 `POST /api/jobs`（`{skill_id, input}`）→ 每 **800ms** 轮询 `GET /api/jobs/{id}` 直到 `succeeded/failed/cancelled`；
    取消调用 `POST /api/jobs/{id}/cancel`；轮询失败可“继续查询”；弹窗卸载/关闭时停止轮询（任务仍在后台继续）；
    当前任务运行中时禁用重复提交；
  - 展示进度条、状态、错误、结果摘要（优先 `result.summary`，无摘要时直接展示格式化 JSON，另可展开完整 JSON）与产物卡片下载；
  - 下方“最近任务”：`GET /api/jobs?limit=20`，展示状态、时间、错误/摘要、产物下载，支持刷新；任务结束/取消后自动刷新。
- 发布/回滚/新建/导入/试运行均有成功 Toast 与失败提示。

### 4.6 模型管理 `/models`

- 数据源：管理员 `GET /api/models/admin`（全部，含停用）；普通用户 `GET /api/models`（仅启用）。普通用户可连接测试，
  所有管理操作隐藏；`POST /api/models/{id}/test` 普通用户亦可调用。
- 展示：供应商徽标、显示名、模型名、`base_url`、`api_key_env`、`configured`（已配置/未配置密钥）、默认标记、启用/停用、
  支持工具、范围 `scope`；未配置密钥时给出 `.env` 配置提示，并说明对话页不可选。
- 连接测试：`POST /api/models/{id}/test` → 内联展示成功/失败、延迟（ms）与详情；请求失败也会内联提示。
- 管理员操作：
  - 设为默认：`PATCH {is_default: true}`；默认模型必须启用；不可停用/删除默认模型（按钮禁用并说明原因）；
  - 启停：`PATCH {is_active}`；至少保留一个启用模型（后端校验，错误以中文 Toast 展示）；
  - 新增/编辑：`POST /api/models` / `PUT /api/models/{id}`；编辑时**不提交 `is_default`**（只通过“设为默认”切换），
    `api_key_env` 留空则不提交（保持原值），新增时留空由后端按供应商给默认值；界面只填写环境变量名，不出现密钥输入；
  - 删除：`DELETE /api/models/{id}`，二次确认；默认模型不可删除。
- 表单字段：显示名称、供应商（deepseek / ollama / mock / openai_compatible）、模型名、base_url（mock 禁用并置空；
  openai_compatible 必填 http(s)；deepseek/ollama 留空使用默认地址）、api_key_env（mock/ollama 自动清空并禁用）、
  supports_tools、scope（自由文本，建议 `chat` / `chat,tools`）、is_active；新增时可勾选设为默认。
- MCP 服务（`GET /api/mcp/servers`）：
  - 卡片展示名称、transport（内置/HTTP）、状态（已连接/未连接/连接异常）、版本、工具数、enabled、URL、最近检查时间、
    `last_error`；内置服务带“内置”标记且不可删除；
  - 工具清单通过 `<details>` 展开：工具名、描述、参数 Schema 可再展开 JSON 预览；无参数时提示“未声明参数”；
  - 管理员操作：刷新工具发现（`POST /api/mcp/servers/{id}/refresh`；失败展示 `last_error` 并 Toast 警告）、
    启用/停用（`PATCH {enabled}`）、新增 HTTP 服务（`POST /api/mcp/servers`，名称/说明/URL/可选 headers JSON；
    保存后自动发现，返回 `error` 时提示并保留卡片展示错误）、删除非内置服务（二次确认，提示会移除智能体绑定）；
  - headers 仅提交给服务端，任何接口不回显，表单也不回填；新增/编辑校验 URL 与 headers 为 JSON 对象、键值均为字符串。
- 普通用户隐藏所有管理员操作，仅可查看模型、连接测试与查看 MCP 工具清单。

### 4.7 用量统计 `/usage`

- 筛选：近 7 / 30 / 90 天；管理员可切换“我的 / 全员”（非管理员仅请求 `scope=mine`）。筛选变化请求序号防竞态；
  刷新时保留旧数据并降低透明度，失败保留旧数据并提示重试。
- 四个统计卡：总 Token、输入 Token、输出 Token、请求数；请求数附成功请求数与未知用量（待核对）提示；
  存在未知用量时给出说明条。
- 按日柱状图：纯 CSS 堆叠柱（输入蓝 / 输出青绿），不低于 2% 高度保证极小值可见；无 token 但有请求的日期显示橙色小标记；
  悬停/聚焦更新顶部读数（日期、输入、输出、合计、请求）；>31 天时横向滚动，刻度标签按 7 天每天 / 30 天每 5 天 / 90 天每 15 天抽样；
  全部 token 为 0 但有未知请求时给出说明。
- 按模型表：模型、输入、输出、总 Token、请求数；当某行 `requests > 0` 且 `total_tokens = 0` 时总 Token 显示“待核对”
  （通常表示该模型请求未返回 usage），并附说明。
- 按用户表：仅管理员“全员”视图显示；支持按姓名/员工编号/部门本地筛选；同为 `total_tokens=0 && requests>0` 时显示“待核对”。
- 最近请求表（最多 20 条）：时间、用户、模型、输入、输出、状态、来源；`status=unknown` 时输入/输出显示“待核对”，
  状态显示“待核对”，来源为 `unknown` 时显示“未知”；来源映射：provider→模型返回，estimated→估算，unknown→未知。
- 空状态（所选范围无请求）与首次加载骨架、错误重试；`days` 与日期均按后端返回展示，不自行伪造 0 数据。

### 4.8 管理中心 `/admin`

- 仅 `platform_admin`（路由守卫 + 页面兜底）。
- CSV 导入：
  1. 选择 `.csv`（≤2MB、非空）→ `POST /api/admin/users/import/preview`，展示文件名/大小、行级明细
     （行号、员工编号、姓名、部门、角色、状态 ok/duplicate/error、说明）与摘要（总数/可导入/重复/错误）；预览不写库；
  2. 填写默认密码（默认 `User@123`，校验 6–128 字符）；确认导入时**保留并再次上传同一个 File**，附带 `default_password`
     调用 `POST /api/admin/users/import`；没有可导入行时禁用确认按钮；
  3. 展示导入结果（成功创建/跳过/失败数量、错误行明细、回显的默认密码与安全提示），并刷新用户列表；可继续导入下一批；
  4. 右侧说明 CSV 表头（中文 `员工编号,姓名,部门,角色` 或英文 `employee_no,name,department,role`）、角色中英文别名、
     编码/大小/行数限制、重复与错误行处理、默认密码规则，并提供可复制的示例 CSV。
- 用户列表：`GET /api/admin/users`；列：员工编号（当前账号标记）、姓名、部门、角色下拉、状态、启用/停用按钮；
  支持本地搜索与刷新；角色修改 `PATCH {role}`，启停 `PATCH {is_active}`；成功后更新行并 Toast，失败恢复下拉值并提示；
  当前登录账号的角色与启停被禁用（后端同样保护）；至少保留一名启用状态的平台管理员、不能停用自己等后端保护错误会以中文提示。
- 导入/预览/用户列表的 loading、错误、空状态与重试均已覆盖。

### 4.9 404 与全局

- 登录后访问未知路径显示 404（品牌化插画、回广场/返回上一页、常用入口）；未登录访问未知路径会先被守卫带去登录页。
- Toast（成功/错误/信息/警告）最多同时 5 条、相同内容不重复堆叠、自动消失、可手动关闭。
- 所有异步请求均有 `try/catch` 与用户可见反馈（内联错误/空状态/Toast），不会出现未捕获的 Promise 拒绝或空白页。
- 全局异常兜底：`app.config.errorHandler` 给出 Toast（开发环境同时输出控制台）；启动恢复会话失败会清理登录态。

---

## 5. 视觉与交互设计

- 设计语言：浅蓝渐变背景、白色圆角卡片（18–26px）、蓝色渐变主按钮、柔和阴影、细边框、克制的动效；
  颜色/圆角/阴影/字体全部通过 `styles.css` 顶部的 CSS 变量统一维护。
- 布局：≥1100px 固定 260px 浅蓝渐变侧栏 + 吸顶顶栏；<1100px 侧栏变抽屉，顶栏显示菜单按钮与用户入口；
  对话页使用 `100dvh` 全高工作区，消息区/会话列表各自滚动，移动端会话列表为抽屉。
- 无障碍：语义化按钮/标签/`aria-label`、`:focus-visible` 焦点环、弹窗 `role="dialog"`/`aria-modal`、Esc 关闭、
  焦点恢复、弹层栈避免一次关闭多层、`prefers-reduced-motion` 降级、图表柱体可聚焦并带 `aria-label`。
- 图标为内置 SVG 线性图标；智能体头像使用数据中的内置符号（`✦ ▤ ▧ ▥ ⌕ …`）；技能类型、分类、状态、来源均有统一配色语义。
- 不加载任何远程资源；Markdown 渲染禁用 `img/video/iframe/form/style` 等标签与 `style` 属性，链接新窗口打开并带
  `rel="noopener noreferrer nofollow"`，避免外部资源与脚本注入。

---

## 6. 契约对齐说明、歧义处理与已知偏差

> 所有接口路径/字段均按 `docs/API.md` 与已落盘后端实现；未新增或臆造接口。以下为实现中对契约歧义或后端实际语义的处理：

1. **模型 `scope`**：契约未给枚举；按后端“自由文本、默认 `chat`”实现，表单提供 `chat`、`chat,tools` 等 datalist 建议，可自由输入。
2. **`PUT /api/models/{id}` 的 `api_key_env`**：“可留空”按“留空 = 不提交 = 保持原值”实现；清空场景（mock/ollama）由后端规范化。
3. **模型编辑不提交 `is_default`**：默认切换只走 `PATCH {is_default:true}`；编辑表单只读展示默认状态，避免把默认标记误改。
4. **默认模型保护**：默认模型按钮禁用停用与删除；后端仍会二次校验（至少保留一个启用模型、默认模型必须启用等）。
5. **智能体切换 = 新建会话**：契约 `PATCH /api/conversations/{id}` 不支持 `agent_id`，故顶部切换智能体会以所选智能体
   新建会话（当前为空会话时后台清理旧空会话）；新建对话先 `POST /api/conversations`，未选公开智能体时不带 `agent_id`。
6. **重新生成 `message` 字段**：按“留空”省略 `message`，仅传 `{conversation_id, regenerate_message_id, model_id}`；
   已与后端确认兼容；`meta.assistant_message_id` 与旧消息相同时更新同一条消息。
7. **智能体导入不授予技能权限**：导入表单不展示绑定区，`POST /api/agents` 不提交 `skill_ids` / `mcp_tools`，默认私有；
   可手动开启公开；保存后可在编辑页绑定。分类默认“我的智能体”，与后端默认值一致。
8. **技能内置只读**：后端对平台管理员返回内置技能 `can_edit=true`，但后端会拒绝在线修改内置技能；前端以
   `kind !== 'markdown'` 视为只读，不显示编辑/发布/回滚按钮，仅提供查看详情、试运行、只读版本历史。
9. **编辑已发布技能 → 草稿**：依赖后端返回 `status="draft"` 显示“发布”按钮；发布成功后以返回的 `status="published"` 为准。
10. **广场“我的智能体”标签**：作为“我创建的公开智能体”的所有者筛选；其余分类来自返回数据；如与其他分类逻辑冲突，
    以“推荐”始终展示全部公开智能体。空分类归为“未分类”。
11. **用量“待核对”**：按请求逐条显示待核对/未知；聚合表没有逐条状态，因此采用“`requests > 0` 且 `total_tokens = 0`
    → 待核对”的展示规则；若某模型真实产生 0 token 的成功请求会一并显示为待核对，这属于契约未提供每模型 unknown 计数的折中。
12. **技能发布确认文案**：按后端实际行为说明“发布后当前最新版本（vX）立即生效；后续修改并再次发布时版本号自动递增”
    （首个草稿发布不会跳版本号），不虚构版本递增时机。
13. **`GET /api/files` 未使用**：数据分析试运行按要求每次先上传 CSV 并展示已选文件；未额外实现“最近上传选择器”。
14. **`PATCH /api/auth/me` 未使用**：保留期限选择器按需求调用 `PATCH /api/conversations/{id}`（会话级），不改用户默认保留天数。
15. **404 需要登录**：未登录访问未知路径先跳登录；登录后再展示 404。
16. **合同未提供的功能**：技能/用户没有删除接口，故未实现删除按钮；会话/模型/MCP 删除按契约实现。
17. **构建验证方式**：升级后 `npm run build`（`vue-tsc --noEmit && vite build`）已成功执行，产出 `frontend/dist`；
    Vite 8.4.5 转换 99 个模块，约 0.6 秒，按路由输出带 hash 的 JS/CSS 分包。
18. **favicon**：`index.html` 引用 `/favicon.svg`；`frontend/public/favicon.svg` 已由 lead 补充，Vite 构建会自动复制到
    `dist/favicon.svg`，`/favicon.svg` 可正常访问。
19. **`vue-tsc` 与 Vite 产物**：全部 SFC 由 `@vitejs/plugin-vue` 6.1.2（`@vue/compiler-sfc` 3.5.48）编译通过；
    `vue-tsc` 3.4.4 + TypeScript 6.0.3 零类型错误；`vite build`（Vite 8.4.5 / Rolldown）成功转换 99 个模块。

---

## 7. 验证清单与构建记录

- [x] `npm run typecheck`（`vue-tsc --noEmit`）通过，零类型错误。
- [x] 所有接口路径/字段对照 `docs/API.md` 与后端源码逐项核对（见第 6 节）。
- [x] `npm run build` 成功：Vite 8.4.5 产出 `frontend/dist`（`index.html`、`assets/index-*.js`、`assets/index-*.css`、
      按路由拆分的 `*View-*.js/css`、`favicon.svg`；构建日志：`✓ 99 modules transformed`，约 0.6s）。
- [x] 构建产物由 FastAPI 同源托管可用的路径结构：`/assets/*` 由 StaticFiles 挂载，`/` 及其它非 `/api` 路径回退 `index.html`。
- [x] 无外部 CDN / 远程字体 / 远程图片；未新增业务依赖（仅按第 8 节升级 Vue 生态版本）；前端实现未修改 `backend/`、`docs/`、`vite.config.ts`、`tsconfig.json`；`index.html` 仅由 lead 增加了 `/favicon.svg` 引用（见第 18 条）。
- [x] 端到端联调与截图验证（lead，升级后复验）：Edge 无头浏览器注入管理员令牌后逐页访问 `/login`、`/store`、`/agents`、`/skills`、`/models`、`/usage`、`/admin`、`/chat`，全部页面加载正常、控制台 0 异常；另完成普通用户真实登录 → `/store` → `/chat?agent=5` → 发送消息 → Mock 流式回复（消息气泡 4 → 6 条，SSE 正常，用量累计 3 次请求 / 2034 tokens）、访问 `/admin` 被路由守卫重定向回 `/store`。
- 联调中发现并修复：智能体/技能/模型/管理中心四页原先通过 `<Teleport to="#topbar-actions">` 把按钮注入 Layout 顶栏，实测页面数据加载后会触发
  `TypeError: Cannot read properties of null (reading 'emitsOptions')`，列表停留在骨架屏。已将操作按钮移入各页导语区，并移除 Layout 中的
  `#topbar-actions` 容器与对应样式；修复后上述页面数据正常加载、控制台 0 异常、Toast 不再出现错误提示。
- 构建记录：最终源码已由 lead 在普通环境直接 `npm run build` 成功（`vue-tsc --noEmit` 通过，Vite 8.4.5，99 modules，压缩产物），`frontend/dist` 为最新构建。

> 联调提示：`frontend/dist` 构建完成后由 FastAPI 以同源方式托管；如通过 `vite dev` 联调，确保 `/api` 代理指向运行中的后端（默认 `http://127.0.0.1:8000`，可用 `VITE_PROXY_TARGET` 覆盖）。

---

## 8. Vue 技术栈升级记录（2026-12-22）

按要求将前端 Vue 生态升级到当前稳定新版本，并完成类型检查、生产构建与浏览器端到端复验：

| 包 | 升级前（实际解析） | 升级后 | 说明 |
|---|---|---|---|
| `vue` | 3.5.48（`package.json` 原声明 `^3.5.13`） | **3.5.48**（声明 `^3.5.48`） | 当前 npm `latest`；`3.6.0-rc.20` 仍为预发布，不用于生产开发 |
| `vue-router` | 4.6.5 | **5.7.6** | v5 合并文件路由能力；本项目使用手动路由，官方说明无破坏性变更 |
| `@vitejs/plugin-vue` | 5.2.4 | **6.1.2** | 支持 Vue 3.5 与 Vite 8，要求 Node 20.19+ / 22.12+ |
| `vite` | 6.4.6 | **8.4.5** | 基于 Rolldown 的新一代构建，构建约 0.6s |
| `vue-tsc` | 2.2.12 | **3.4.4** | 新版 Vue 语言工具 |
| `typescript` | 5.7.3 | **6.0.3** | 保持 6.x：截至本次升级，`vue-tsc` 依赖的 TS 编程 API 尚未兼容 TypeScript 7，因此不升级到 7.1.2 |
| `marked` / `dompurify` | 15.0.12 / 3.5.2 | 18.4.4 / 3.5.2 | `marked` 于 2026-12-23 另行升级到最新 18.4.4；`dompurify` 已是最新 3.5.2 |

兼容性结论：

- `vue-tsc --noEmit`：通过，零错误；
- `vite build`：99 个模块、约 0.6s，产物为压缩版并按路由分包；
- 无头浏览器 8 页逐页检查：0 异常；真实登录、发送消息、Mock 流式回复、路由守卫全部通过；
- `vue-router` 5 对现有手动路由、`RouterLink`、`useRoute/useRouter`、`beforeEach` 返回式守卫写法均兼容，无需改业务代码；
- `vite.config.ts` 原配置无需修改；`package-lock.json` 已更新锁定新版本。

---

## 9. 2026-12-23 后续更新

- 后端运行环境升级到 Python 3.15.3（FastAPI 0.168.4 / SQLAlchemy 2.1.10 / Pydantic 2.14.4 等）；前端相应重新类型检查、构建并用 Edge 无头浏览器复验。
- `marked` 从 15.0.12 升级到最新稳定版 **18.4.4**（`package.json` 已更新，`package-lock.json` 锁定）；`npm run build` 通过，Markdown 气泡在真实浏览器会话中正常渲染、0 控制台异常。
- 构建环境仍为本机 Node v24.20.0 / npm 11.19.0；最新 Node 26.15.1 LTS 因本环境下载超时未安装验证。`package.json` 的 `engines` 仍为 `^20.19.0 || >=22.12.0`。
- 2026-12-23 的重新采集截图位于 `../docs/screenshots/`；构建结果以最终 `frontend/dist` 为准。

---

## 10. 多模态图片输入与技能插件 UI（2026-12-24）

- 新增 `src/components/MessageAttachments.vue`：带 Authorization 拉取附件 Blob → 缩略图（object URL 会在卸载/切换时 revoke）→ 点击放大预览；用于乐观消息与会话历史。
- 模型管理：`ModelFormModal.vue` 增加“支持图片理解（多模态）”复选框（`supports_vision`，新建默认 false、编辑回填）；`ModelsView.vue` 增加视觉徽标与说明。
- 对话页 `ChatView.vue`：图片按钮/隐藏 input、最多 4 张、单张 ≤10MB、类型校验、上传中/待发送预览/移除、仅图片消息、历史附件、模型不支持视觉时的禁用与提示；保留 `#chat-model-select`、`.msg-bubble`、`.composer-send` 等旧选择器。
- 技能插件：`SkillsView.vue` 增加管理员“导入插件 / 下载模板 / 卸载插件”与插件徽标；`RunSkillModal.vue` 支持 `kind=plugin` 的通用 JSON 输入（预填 `skill.example`）；`AgentFormModal.vue` 与 `SkillDetailModal.vue` 适配插件技能。
- 稳定入口：`#chat-image-input`、`#chat-attach-image-btn`、`#chat-pending-attachments`、`[data-testid="remove-pending-attachment"]`、`#model-supports-vision`、`#plugin-import-btn`、`#plugin-file-input`、`#plugin-template-btn`、`[data-testid="plugin-uninstall-btn"]`、`#run-plugin-input`。
- `vue-tsc --noEmit` 与 `vite build` 已通过；浏览器交互验收与插件安装的最终联调由 lead 在完整权限环境完成（本子任务环境无法启动 Edge 且沙箱下 Python tempfile 权限受限）。
