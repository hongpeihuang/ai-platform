# 界面截图

以下截图由 Microsoft Edge 无头浏览器在本地验收环境中生成（2026-12-24；在 Python 3.15.3 + 多模态图片输入 + 技能插件上线后重新采集），均为真实运行界面，不是设计稿。完整验证过程、结果与已知边界见 [验证记录](../06-验证记录.md) 第 11 节。

> 模型管理截图中：`DeepSeek V4.1 Flash`（支持图片理解）与 `DeepSeek V4 Pro`（不支持图片）均因本机未配置 `DEEPSEEK_API_KEY` 而显示“未配置密钥”；默认模型为当前本地可调用的 `Ollama · deepseek-r1:7b`；`演示模型（Mock）` 也显示支持图片，但仅用于验证链路，**不会真正识别图片内容**。

| 截图 | 页面 | 说明 |
|---|---|---|
| [01-login.png](01-login.png) | 登录页 | 品牌介绍、登录表单、三个演示账号一键填入 |
| [02-store.png](02-store.png) | 智能体广场 | 搜索、分类、示例智能体卡片 |
| [03-agents.png](03-agents.png) | 我的智能体 | 版本、状态、技能/MCP 绑定与操作按钮 |
| [04-skills.png](04-skills.png) | 技能组件 | 内置技能 + 已一键导入的示例技能插件「周报生成器」，管理员操作（导入插件/下载模板/卸载） |
| [05-models.png](05-models.png) | 模型管理 | 模型配置、密钥状态（不显示明文）、支持工具/支持图片徽标、MCP 服务 |
| [06-usage.png](06-usage.png) | 用量统计 | 管理员“我的”范围无调用时的空状态；普通用户有对话记录时会显示统计图表 |
| [07-admin.png](07-admin.png) | 管理中心 | CSV 用户导入与用户列表 |
| [08-chat.png](08-chat.png) | 对话工作台 | 会话列表、智能体/模型选择、输入区 |
| [09-multimodal-chat.png](09-multimodal-chat.png) | 多模态图片对话 | E1001 上传图表图片并使用 Mock 发送；用户消息缩略图 + “已收到 1 张图片”回复 + 估算用量 |
| [10-multimodal-preview.png](10-multimodal-preview.png) | 图片大图预览 | 点击消息缩略图后的 Modal 预览（带鉴权 fetch Blob 展示） |
| [11-plugin-installed.png](11-plugin-installed.png) | 技能插件已安装 | 管理员上传示例插件 ZIP 后的技能卡片：插件标识/作者/版本、可试运行、卸载插件 |
| [12-plugin-run.png](12-plugin-run.png) | 插件试运行成功 | JSON 输入预填、任务 100% 完成、结果摘要与 `第 52 周工作周报-周报.md` 产物下载 |

验收使用账号：`E0001 / Admin@123`（平台管理员，插件导入/试运行）；`E1001 / User@123` 完成真实登录与多模态图片对话。所有截图采集时浏览器控制台 0 异常。
