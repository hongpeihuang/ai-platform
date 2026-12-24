# 周报生成器（示例技能插件）

这是 `docs/07-技能插件开发指南.md` 的完整配套示例，也是平台「下载模板」提供的模板内容。

- `plugin.json`：清单（id、版本、入口、JSON Schema 输入、示例输入等）
- `handler.py`：入口函数 `run(input, context=None)`，生成 Markdown 周报并返回产物声明
- `test_handler.py`：本地 pytest 测试（可选）
- `README.md`：本说明

## 本地测试

在 `ai-platform` 项目根目录：

```powershell
# 用平台虚拟环境跑示例测试
.\.venv\Scripts\python.exe -m pytest samples\plugins\weekly_report_plugin -q

# 只校验清单 / 本地运行一次
.\.venv\Scripts\python.exe scripts\plugin_dev.py validate samples\plugins\weekly_report_plugin
.\.venv\Scripts\python.exe scripts\plugin_dev.py run samples\plugins\weekly_report_plugin

# 打包为可上传 ZIP（输出可自定义）
.\.venv\Scripts\python.exe scripts\plugin_dev.py pack samples\plugins\weekly_report_plugin --output samples\plugins\weekly_report_plugin-1.0.0.zip
```

## 一键添加并调用

1. 平台管理员登录 →「技能组件」→「导入插件」→ 选择上面的 ZIP（或先点「下载模板」获取）；
2. 安装成功后，卡片出现「周报生成器」→ 点击「试运行」，使用预填示例或自行填写 → 查看摘要并下载 `周报.md`；
3. 或进入「我的智能体」→ 编辑任意智能体 → 绑定「周报生成器」→ 回到对话页，让支持工具调用的模型（例如配置 Key 后的 DeepSeek V4.1 Flash）为你生成周报；
4. 升级时把 `plugin.json` 的 `version` 从 `1.0.0` 提升为 `1.0.1`（并修改代码），重新打包上传即可；卸载在技能卡片上操作。

> 安全提示：技能插件是 Python 代码，会在服务端以运行平台的操作系统账号执行。仅安装你信任的插件；详见开发指南的“安全边界”章节。
