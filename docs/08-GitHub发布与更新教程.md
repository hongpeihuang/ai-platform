# GitHub 发布与更新教程

> 目标仓库：<https://github.com/hongpeihuang/ai-platform>（公开仓库，默认分支 `main`）
> 适用对象：第一次把本地项目发布到 GitHub、以及之后更新这个仓库的人。
> 本文只讲“源码/文档如何发布到 GitHub”。GitHub 仓库本身不运行 FastAPI 服务；运行方法见 [部署与迁移手册](02-部署与迁移手册.md) 和 [README](../README.md)。

---

## 0. 结论：这个仓库现在怎么更新（最常用）

本次已经完成首次发布，并已把本地 `ai-platform` 源目录绑定到该仓库。以后在源目录里改完代码，只需要：

```powershell
cd "E:\软件开发学习\AI工作区\ai-platform"

# 1) 看当前分支与改动（确认没有 .env / data / migration 混入）
git status --short --branch

# 2) 若远端有别人的新提交，先同步（无冲突时会自动快进/变基）
git pull --rebase origin main

# 3) 检查并提交自己的改动
git add -A
git status --short
git commit -m "feat: 描述本次改动"

# 4) 推送到 GitHub
git push origin main
```

推送成功后在浏览器打开 <https://github.com/hongpeihuang/ai-platform> 确认最新提交即可。

> 如果 `git status` 里出现了 `.env`、`data/`、`migration/`、`.venv/`、`.tmp/` 等内容，**先停下来**，不要 `git add -A`；它们应在 `.gitignore` 中被忽略，处理方法见第 5 节。

---

## 1. 首次发布：从零把一个项目推到空仓库

如果你想在另一台机器/另一个空仓库重做一次，按下面步骤。已发布的仓库不用重复执行。

### 1.1 准备工作

1. 安装 Git（Windows 推荐 Git for Windows，自带 Git Credential Manager）；
2. 设置提交身份（只需一次）：

   ```powershell
   git config --global user.name "你的 GitHub 用户名"
   git config --global user.email "你的 GitHub 邮箱"
   ```

3. 在 GitHub 网页上新建一个**空仓库**（不要勾选 Add README / .gitignore / license），或使用已有空仓库：
   - 仓库名：`ai-platform`
   - 默认分支：`main`
   - 可见性：Public 或 Private（本次目标仓库为 Public）

### 1.2 核对 `.gitignore`（最重要的一步）

`ai-platform/.gitignore` 已经排除了运行数据、密钥与生成缓存：

```text
/data/          # SQLite、上传文件、产物、图片、插件运行数据
/.env           # 登录签名密钥、DeepSeek API Key 等
/migration/     # 迁移包（内含 .env 与业务数据）
/.tmp/          # 验收临时文件
/.venv/ / /.venv*/
/frontend/node_modules/
__pycache__/ *.pyc .pytest_cache/ *.log ...
/pytest-of-*/ /ai-platform-test-*/   # 测试临时目录
```

发布前检查：

```powershell
cd "E:\软件开发学习\AI工作区\ai-platform"

# 应看到 .gitignore 的模式（而不是“没有匹配”）
git check-ignore -v .env data/platform.db migration/*.zip .tmp/workbyai .venv frontend/node_modules

# 列出“将被跟踪”的文件；不应包含 .env、data/、migration/、.venv/、node_modules/、__pycache__
git init -b main
git add -A
git status --short | Select-Object -First 30
git ls-files | Select-String -Pattern '(^|/)\.env$|^data/|^migration/|^\.venv|node_modules/|__pycache__|^\.tmp/'
```

确认没有敏感文件被暂存后：

```powershell
git commit -m "feat(ai-platform): 发布完整企业 AI 工作台"
git remote add origin https://github.com/hongpeihuang/ai-platform.git
git push -u origin main
```

> 如果本地还没有初始化 git（例如你拿到的是 ZIP 分发包）：先解压，然后在项目根目录执行上面的 `git init -b main` 到 `git push`。
> 如果远端不是空仓库（报 `remote contains work that you do not have`）：不要直接强推，先 `git clone` 仓库到另一目录，把项目文件复制进去后再提交；见第 3 节。

### 1.3 关于 `.gitattributes`

项目根目录有 `.gitattributes`，用于固定换行符，避免 Windows 脚本在 Linux/macOS 被改坏：

- `*.cmd`、`*.bat`、`*.ps1` → 检出时 CRLF；
- `*.sh` → 检出时 LF；
- 图片、`.docx`、`.zip`、`.whl` → 按二进制处理。

不要删除这个文件；新克隆仓库时 Git 会自动应用。

---

## 2. GitHub 登录 / 推送认证

推送需要 GitHub 凭据。当前 GitHub **不接受账号密码**作为 Git 密码，使用以下任一方式：

### 方式 A（推荐，Windows）：Git Credential Manager 浏览器登录

Git for Windows 自带 `manager`。第一次 `git push` 时通常会弹出浏览器登录窗口；授权后凭据由 Windows 凭据管理器保存，后续不再重复输入。**不要把密码/Token 写进脚本、README 或仓库文件。**

### 方式 B：Personal Access Token（PAT）

1. GitHub 右上角头像 → Settings → Developer settings → Personal access tokens；
2. 新建 Token（Fine-grained 或 Classic）：
   - Classic：勾选 `repo`（私有仓库还需要 `workflow` 等按需）；
   - Fine-grained：Repository access 选 `hongpeihuang/ai-platform`，Permissions → Contents 选 **Read and write**；
3. 执行 `git push` 时，用户名填 GitHub 用户名，密码位置粘贴 Token；由 Credential Manager 保存。

> 安全：Token 等同密码。不要写进 URL（如 `https://<token>@github.com/...` 会留在 `.git/config` 中）、不要提交到仓库、不要发到群里。泄露后立即在 GitHub 撤销并重新生成。

### 方式 C：SSH Key

```powershell
ssh-keygen -t ed25519 -C "你的邮箱"
# 一路回车（可自行设置 passphrase）
Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub" | Set-Clipboard
```

打开 GitHub → Settings → SSH and GPG keys → New SSH key → 粘贴公钥；然后：

```powershell
git remote set-url origin git@github.com:hongpeihuang/ai-platform.git
git push -u origin main
```

---

## 3. 后续更新与“已有仓库”的同步

### 3.1 本次的发布方式（源目录不是 git 仓库 → 克隆后同步）

本次发布的实际过程是：

1. 在临时目录克隆/准备仓库工作区；
2. 只把 `ai-platform` 中 **未被 `.gitignore` 忽略** 的文件（源码、`frontend/dist`、`vendor/wheels`、`docs`、`samples`、`scripts` 等）放进仓库根目录；
3. 先 `git add -A` 并检查暂存区（确认无 `.env`、`data/`、`migration/`、`.venv/`、`.tmp/`、`frontend/node_modules/`、缓存）；
4. 提交并推送；发布完成后，把本地源目录也绑定到该仓库（见 3.3）。

如果你以后也采用“源目录 + 另一个仓库目录”的方式，推荐反过来操作：**直接从 GitHub 克隆仓库作为工作目录**，在克隆目录里改代码、构建、提交、推送；不要同时维护两个不同步的目录。

### 3.2 更新已发布仓库的标准流程

```powershell
cd "E:\软件开发学习\AI工作区\ai-platform"    # 已绑定 git 的本地目录

# 查看远端是否有新提交，先同步
git pull --rebase origin main

# 修改代码/文档；如果改了前端，先重建
cd frontend
npm ci
npm run build
cd ..

# 检查改动（关键：不能有 .env / data / migration 等）
git status --short

# 提交并推送
git add -A
git commit -m "feat: 本次改动说明"
git push origin main
```

如果 `git pull --rebase` 出现冲突：打开冲突文件 → 解决后 `git add <文件>` → `git rebase --continue`；想放弃本次变基用 `git rebase --abort`。不要在有冲突时直接强推。

### 3.3 把本地源目录绑定到远端（本次已做）

对原本没有 `.git` 的项目目录，可以这样绑定（保留本地 `.env`/`data/` 等被忽略的运行文件）：

```powershell
cd "E:\软件开发学习\AI工作区\ai-platform"
git init -b main
git remote add origin https://github.com/hongpeihuang/ai-platform.git
git fetch origin main
git reset origin/main        # 只对齐索引/HEAD，不覆盖工作区文件；未跟踪的 .env/data 等不受影响
git status --short --branch  # 正常应为 “## main...origin/main”
```

今后即可直接 `git pull --rebase` / `git push`。如果 `git status` 出现并非你改动的差异（例如文件换行差异），先确认 `.gitattributes` 存在并在仓库根目录；本仓库已包含。

---

## 4. 发布≠上线：GitHub 仓库里有什么、怎么运行

### 4.1 本仓库包含

- `backend/`：FastAPI 源码、测试、依赖清单；`frontend/src` + 预构建 `frontend/dist`；
- `docs/`：全部手册、技能插件开发指南（07）、验证记录（06）、截图；
- `samples/`：示例数据、示例智能体/技能、示例技能插件 `samples/plugins/weekly_report_plugin/`；
- `scripts/`：`deploy.py`、`migrate.py`、`plugin_dev.py`；
- `vendor/wheels/`：Windows x64 + Python 3.15 的 21 个离线依赖轮子；
- `start.cmd` / `start.ps1` / `start.sh`、`export-migration.*`、`Dockerfile`、`docker-compose.yml`、`.env.example`、`.gitignore`、`.gitattributes`。

### 4.2 本仓库**不包含**（也不会被 Git 跟踪）

| 内容 | 原因 | 如何处理 |
|---|---|---|
| `.env`（`PLATFORM_SECRET`、`DEEPSEEK_API_KEY` 等） | 含登录签名密钥 / 模型 API Key | 首次启动自动生成；在目标机自行编辑 |
| `data/`（SQLite、会话、图片附件、上传 CSV、产物、已装插件代码） | 业务/验收数据 | 首次启动自动建库；插件在页面重新导入，或使用迁移包 |
| `migration/*.zip` | 迁移包里也含 `.env` 与数据 | 单独通过安全渠道传输 |
| `.venv/`、`frontend/node_modules/`、`__pycache__` 等 | 自动生成、平台相关 | 启动脚本/`npm ci` 自行安装 |
| `.tmp/`、`docs/screenshots` 之外的验收日志 | 临时文件 | 不需要 |

> 因此，克隆 GitHub 仓库后得到的是一个**可直接运行的全新安装**（没有历史业务数据、没有任何真实密钥）；演示账号/种子模型/内置技能会在首次启动自动创建。若要把现有数据带过去，用 `export-migration.*` 导出的迁移包（不要上传到公开仓库）。

### 4.3 在本地/服务器运行

```powershell
git clone https://github.com/hongpeihuang/ai-platform.git
cd ai-platform
.\start.cmd                 # Windows：自动建 .venv、优先离线装轮子、启动 http://127.0.0.1:8000
# 或 .\start.ps1 -NoBrowser
```

Linux/macOS：

```bash
git clone https://github.com/hongpeihuang/ai-platform.git
cd ai-platform
bash start.sh --no-browser
```

- 需要 Python 3.15.3+（与仓库 `vendor/wheels` 匹配时 Windows 可离线安装）；前端已构建好，运行不需要 Node；
- 真实 DeepSeek 图片理解/工具调用：在本地 `.env` 中填 `DEEPSEEK_API_KEY` 并重启；不要提交 `.env`；
- **GitHub Pages 无法运行本项目的后端**（FastAPI + SQLite + 子进程执行插件）。要公网访问请用 VPS/服务器 + Nginx/HTTPS，或 Docker（配置已提供但需目标机实测）。GitHub 仓库只保存源码与发布物，不具备在线运行后端的能力。

---

## 5. 推送失败 / 常见问题

### 5.1 网络连接被重置或超时

本次推送期间遇到过：

```text
fatal: unable to access 'https://github.com/...': Recv failure: Connection was reset
fatal: unable to access 'https://github.com/...': Failed to connect to github.com:443 ...
fatal: unable to access 'https://github.com/...': Empty reply from server
```

处理方法（按顺序试）：

0. **优先检查系统代理（本次成功的关键）**：Windows 的“Internet 选项”里已启用代理 `http://127.0.0.1:12450`（系统级代理），浏览器/部分工具会走它，但 Git 的 libcurl 未必自动读取。可直接验证并让 Git 走代理：

   ```powershell
   # 看系统代理（是否 ProxyEnable=1 及 ProxyServer 地址）
   Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' | Select-Object ProxyEnable,ProxyServer

   # 让 git 走该代理（把端口换成你本机的；本次实际为 12450）
   git -c http.proxy=http://127.0.0.1:12450 ls-remote https://github.com/hongpeihuang/ai-platform.git
   git -c http.proxy=http://127.0.0.1:12450 push -u origin main

   # 只给当前仓库长期保存（本次已在本地源目录的 .git/config 设置）
   git config http.proxy http://127.0.0.1:12450
   # 以后代理不开/端口变了：git config --unset http.proxy
   ```

   注意：HTTP 代理只应指向你信任的本机客户端/公司代理；不要把代理地址分享给不需要的人。

1. `curl.exe -4 -sS -I --max-time 20 https://github.com` 看是否网络可达；若 curl 正常而 Git 失败，重试（本次直连时好时坏，走系统代理后成功）；
2. 如果 Git 已配置了 http.proxy 但不通，先取消：`git config --unset http.proxy`，再尝试直连或换代理端口；
3. 强制 HTTP/1.1：

   ```powershell
   git -c http.version=HTTP/1.1 push -u origin main
   ```

4. 换网络/关闭会干扰 443 的代理；如使用代理，按需设置：

   ```powershell
   git config --global http.proxy http://127.0.0.1:7890   # 换成你的代理端口
   # 不需要时取消：git config --global --unset http.proxy
   ```

5. 不要用 `GIT_SSL_NO_VERIFY=true` 绕过证书校验（会降低安全性）；不要反复 `--force`。
6. 仓库内容较大（约 17MB，含 21 个离线轮子、预构建前端与截图）：网络慢时耐心等待；如果大包推送持续失败，可按目录拆成多个提交分批推送（先源码/文档，再 `vendor/wheels`、`frontend/dist`、`docs/screenshots`），每次小包更容易成功：
   ```powershell
   git add backend frontend/src docs/*.md ...; git commit -m "chunk 1"; git push origin main
   # 后续再 add 剩余目录并提交推送
   ```

### 5.2 认证失败

- `Authentication failed` / `could not read Username for 'https://github.com'`：确认已用 Git Credential Manager 登录，或按第 2 节使用 PAT/SSH；
- 账号能登录网页不等于 Git 凭据有效：重新执行一次 `git push` 触发浏览器登录，或重新生成 PAT；
- `remote: Permission to ... denied`：当前 GitHub 账号对仓库没有写权限（确认仓库属于 `hongpeihuang`，或让 owner 添加 collaborator）。

### 5.3 推送被拒绝（远端有新提交）

```text
! [rejected] main -> main (fetch first)
```

说明远端在你之前有新提交。先同步再推：

```powershell
git pull --rebase origin main
git push origin main
```

**不要**直接用 `git push --force`；强推会覆盖远端别人的提交，需要团队确认并备份。

### 5.4 误提交了 `.env` / `data/` / 密钥怎么办

1. 立即在 DeepSeek / 其他平台**撤销并重新生成**泄露的 Key；修改 `PLATFORM_SECRET`（会让当前登录失效）；
2. 从 Git 索引移除（保留本地文件）：
   ```powershell
   git rm --cached .env
   # data/、migration/ 等目录：git rm -r --cached data migration
   git commit -m "chore: 从 Git 移除敏感文件"
   git push
   ```
3. **历史提交中仍然有密钥**：若仓库是公开的，撤销 Key 是必须的；要彻底清除历史需用 `git filter-repo` 或 BFG 后强制推送（高风险，先备份、与协作者沟通）；
4. 检查是否误把 `.env` 写进了 `.gitignore` 之外：`git check-ignore -v .env data migration .venv .tmp`；应分别命中 `.gitignore` 规则。

### 5.5 中文文件名 / 换行 / 可执行脚本

- 仓库有 `.gitattributes`：`.cmd/.ps1` 保持 CRLF、`.sh` 保持 LF；若克隆后 Windows 脚本不可用，确认不是手动改成了 LF 或删掉 `.gitattributes`；
- Git 默认会把中文路径转义显示，可设置 `git config --global core.quotepath false` 以便正常显示中文文件名；
- Linux 上执行 `bash start.sh` 不依赖可执行位；如果 `chmod +x start.sh` 更习惯，可自行设置（Git 在 Windows 端不保留可执行位）。

---

## 6. 发布后自检清单

- [ ] GitHub 网页能看到 `README.md`、`backend/`、`frontend/`、`docs/`、`samples/`、`vendor/wheels/`、`start.cmd/start.sh`；
- [ ] 仓库里**没有** `.env`、`data/`、`migration/`、`.venv/`、`node_modules/`、`__pycache__/`；
- [ ] 仓库首页 README 的截图/文档链接能打开（`docs/07-技能插件开发指南.md`、`docs/08-GitHub发布与更新教程.md`）；
- [ ] 在另一台机器 `git clone` 后能 `start.cmd` / `bash start.sh` 启动并访问 `http://127.0.0.1:8000`；
- [ ] 首次启动后自动有演示账号/模型/内置技能；真实模型需自行填 `.env`；
- [ ] `git ls-remote origin main` 返回最新提交 SHA；`git log -1` 与 GitHub 网页一致。
- [ ] 若本机需要代理，确认已在仓库本地配置 `http.proxy`（或临时 `-c http.proxy=...`）；换网络后按 5.1 更新/取消。

---

## 7. 本次发布记录（2026-12-24）

- 目标仓库：`hongpeihuang/ai-platform`（Public，默认分支 `main`，初始为空仓库）；
- 发布内容：`ai-platform` 未被 `.gitignore` 排除的完整源码、预构建前端、离线轮子、文档、示例与截图，共 **195 个跟踪文件**（不含 `.env`、`data/`、`migration/`、`.venv/`、`.tmp/`、`frontend/node_modules/`、缓存）；
- 新增/补充：`.gitattributes`（跨平台换行）、本教程；本仓库根 `README.md` 即 ai-platform 的项目 README；`.gitignore` 增加 pytest 临时目录规则；
- 发布后：源目录 `ai-platform/` 已初始化 Git 并绑定 `origin` → `https://github.com/hongpeihuang/ai-platform.git`（`main` 跟踪 `origin/main`），后续可直接 `git pull --rebase` / `git push origin main`；该目录本地 `.git/config` 保存了本机可用的 `http.proxy=http://127.0.0.1:12450`（Git 直连 GitHub 在本机不稳定时经系统代理推送成功；换网络/端口后按 5.1 修改或取消）。

> 如后续修改了 `docs/`、`.gitignore`、依赖轮子或前端构建，请按 [README 文档索引](../README.md) 与第 3.2 节流程同步更新；涉及密钥/数据的内容永远不进 Git。
