# report_summary 示例组件

本目录对应《技能开发与 MCP 接入手册》中的 Python 组件示例。

## 本地运行测试

```powershell
cd samples\skills\report_summary
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pydantic pytest
.\.venv\Scripts\python.exe -m pytest -q
```

Linux/macOS 使用 `python3 -m venv .venv` 与 `.venv/bin/python`。

## 在平台中的处理方式

当前 MVP **不会在线加载该 Python 包**：

- 把 `manifest.json` 导入平台会生成一个“文本技能”草稿，并给出安全提示；
- 平台仅支持内置的三类可执行技能（文档生成、数据分析、业务查询）；
- 若要把 `report_summary` 变成可执行技能，请按 `docs/04-开发手册.md` 的“新增内置技能”步骤，
  在 `backend/app/services/skill_runtime.py` 登记处理函数、在 `backend/app/builtin_skills.py`
  增加输入 schema 与说明，并补充测试后发布。
