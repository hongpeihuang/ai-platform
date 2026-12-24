"""平台内置的三类可执行技能定义。

输入结构使用 JSON Schema，前端据此生成/提示表单；额外字段 `x-example` 仅用于演示与预填，
在发送给模型前会由 utils.clean_json_schema 清理。
"""
from __future__ import annotations

BUILTIN_SKILL_VERSION = "1.0.0"

DOCUMENT_SCHEMA = {
    "type": "object",
    "title": "文档生成输入",
    "properties": {
        "title": {"type": "string", "title": "标题", "description": "文档标题，例如：月度业务报告"},
        "subtitle": {"type": "string", "title": "副标题", "description": "可选，例如：2026 年 12 月"},
        "paragraphs": {
            "type": "array",
            "title": "正文段落",
            "description": "每个数组元素是一个段落；以 ## 开头的段落会作为小标题写入文档",
            "items": {"type": "string"},
            "minItems": 1,
        },
    },
    "required": ["title", "paragraphs"],
    "x-example": {
        "title": "月度业务报告",
        "subtitle": "2026 年 12 月",
        "paragraphs": [
            "## 本月摘要\n本月整体业务保持增长，重点客户续约率稳定。",
            "## 关键指标\n销售额、回款率与新增客户数均达到预期目标。",
            "## 待确认事项\n请业务负责人补充下月预测与资源需求。",
        ],
    },
}

ANALYSIS_SCHEMA = {
    "type": "object",
    "title": "数据分析输入",
    "properties": {
        "file_id": {"type": "integer", "title": "CSV 文件编号", "description": "先通过 /api/files 上传 CSV 获得"},
        "metric": {"type": "string", "title": "指标列", "description": "要分析的数值列；留空时自动选择第一个数值列"},
        "group_by": {"type": "string", "title": "分组列", "description": "可选，按该列分组统计"},
        "goal": {"type": "string", "title": "分析目标", "description": "可选，说明希望关注的业务问题"},
    },
    "required": ["file_id"],
    "x-example": {
        "file_id": 1,
        "metric": "amount",
        "group_by": "region",
        "goal": "按区域查看销售额分布与异常",
    },
}

QUERY_SCHEMA = {
    "type": "object",
    "title": "业务查询输入",
    "properties": {
        "query": {
            "type": "string",
            "title": "查询名称",
            "enum": ["monthly_sales", "employee_lookup", "inventory"],
            "description": "monthly_sales=月度销售；employee_lookup=员工信息；inventory=库存",
        },
        "params": {
            "type": "object",
            "title": "查询参数",
            "description": "可选，例如 {\"month\":\"2026-12\",\"department\":\"销售一部\"}",
        },
        "page": {"type": "integer", "title": "页码", "minimum": 1, "default": 1},
        "page_size": {"type": "integer", "title": "每页条数", "minimum": 1, "maximum": 100, "default": 10},
    },
    "required": ["query"],
    "x-example": {"query": "monthly_sales", "params": {"month": "2026-12"}, "page": 1, "page_size": 10},
}

BUILTIN_SKILLS = [
    {
        "name": "文档生成",
        "kind": "builtin_document",
        "description": "根据标题、副标题与正文段落生成排版规范的 DOCX 文档",
        "version": BUILTIN_SKILL_VERSION,
        "input_schema": DOCUMENT_SCHEMA,
        "definition": (
            "# 文档生成\n\n"
            "## 用途\n将结构化的标题与段落转换为可下载的 Word（.docx）文档。\n\n"
            "## 输入\n- `title`：文档标题（必填）\n- `subtitle`：副标题（可选）\n"
            "- `paragraphs`：段落数组（必填，至少 1 段；以 `## ` 开头表示小标题）\n\n"
            "## 输出\n生成 DOCX 文件产物，并在任务结果中返回摘要与段落数。\n\n"
            "## 说明\n中文字体设置为微软雅黑，生成结果写入平台 data/artifacts 目录。"
        ),
    },
    {
        "name": "数据分析",
        "kind": "builtin_analysis",
        "description": "分析上传的 CSV 表格，输出统计摘要、分组表与 SVG 图表",
        "version": BUILTIN_SKILL_VERSION,
        "input_schema": ANALYSIS_SCHEMA,
        "definition": (
            "# 数据分析\n\n"
            "## 用途\n对 CSV 表格做描述性统计与分组分析，并输出可视化图表。\n\n"
            "## 输入\n先通过 `POST /api/files` 上传 CSV 得到 `file_id`，再提交：\n"
            "- `file_id`：上传文件编号（必填）\n- `metric`：要分析的数值列（可选，留空自动选择）\n"
            "- `group_by`：分组列（可选）\n- `goal`：分析目标（可选）\n\n"
            "## 输出\n统计摘要、列信息、指标统计、分组统计（Top 10）以及 SVG 柱状图产物。\n\n"
            "## 限制\n仅支持 UTF-8 / GBK 编码的 CSV；空表格、无数字列或列名不存在会返回明确错误。"
        ),
    },
    {
        "name": "业务查询",
        "kind": "builtin_query",
        "description": "通过预定义的业务查询接口查询模拟业务数据（可替换为真实数据接入）",
        "version": BUILTIN_SKILL_VERSION,
        "input_schema": QUERY_SCHEMA,
        "definition": (
            "# 业务查询\n\n"
            "## 用途\n演示通过预定义业务查询接口获取数据，支持分页与统一字段说明。\n\n"
            "## 查询列表\n- `monthly_sales`：月度销售查询（参数 month、department）\n"
            "- `employee_lookup`：员工信息查询（参数 employee_no、keyword、department）\n"
            "- `inventory`：库存查询（参数 keyword、warehouse、category）\n\n"
            "## 输出\n字段说明、记录列表、页码、总数与是否有下一页。\n\n"
            "## 说明\n当前为平台演示数据，不代表真实业务数据；真实接入范围由业务系统负责人确认。"
        ),
    },
]
