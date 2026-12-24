"""平台演示数据与内置 MCP 工具。

业务查询与内置 MCP 均使用固定的模拟数据，便于在未接入真实业务系统前联调。
真实接入时，由数据负责人在此替换查询实现，或登记业务系统提供的 MCP 服务。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

# ---------------------------------------------------------------------------
# 模拟月度销售数据（2026 年 1-12 月，三个销售部门）
# ---------------------------------------------------------------------------
_DEPARTMENTS = ("销售一部", "销售二部", "渠道部")
_MONTHLY_SALES = {
    "销售一部": [820000, 760000, 910000, 980000, 1015000, 1102000, 1078000, 1135000, 1210000, 1285000, 1330000, 1408000],
    "销售二部": [650000, 690000, 705000, 740000, 790000, 820000, 845000, 880000, 910000, 965000, 990000, 1040000],
    "渠道部": [410000, 430000, 455000, 460000, 490000, 520000, 505000, 540000, 560000, 590000, 610000, 640000],
}
_MONTHLY_ORDERS = {
    "销售一部": [182, 170, 201, 216, 224, 241, 236, 248, 264, 280, 289, 305],
    "销售二部": [151, 160, 163, 171, 182, 189, 194, 202, 209, 221, 227, 238],
    "渠道部": [93, 97, 102, 103, 110, 116, 113, 120, 124, 131, 135, 142],
}
_GROSS_MARGIN_RATE = {
    "销售一部": [0.31, 0.30, 0.32, 0.33, 0.32, 0.34, 0.33, 0.34, 0.35, 0.35, 0.36, 0.36],
    "销售二部": [0.28, 0.29, 0.29, 0.30, 0.30, 0.31, 0.31, 0.31, 0.32, 0.32, 0.33, 0.33],
    "渠道部": [0.22, 0.22, 0.23, 0.23, 0.24, 0.24, 0.24, 0.25, 0.25, 0.25, 0.26, 0.26],
}


def sales_records() -> List[Dict[str, Any]]:
    """生成 36 条确定性模拟销售记录。"""
    rows: List[Dict[str, Any]] = []
    for dept in _DEPARTMENTS:
        for index, sales in enumerate(_MONTHLY_SALES[dept]):
            rows.append(
                {
                    "month": f"2026-{index + 1:02d}",
                    "department": dept,
                    "sales": sales,
                    "orders": _MONTHLY_ORDERS[dept][index],
                    "gross_margin": round(sales * _GROSS_MARGIN_RATE[dept][index], 2),
                }
            )
    return rows


_EMPLOYEES = [
    {"employee_no": "D1001", "name": "陈晨", "department": "销售一部", "title": "大客户经理", "email": "chenchen@example.com", "status": "在职"},
    {"employee_no": "D1002", "name": "李想", "department": "销售一部", "title": "销售代表", "email": "lixiang@example.com", "status": "在职"},
    {"employee_no": "D1003", "name": "王蕾", "department": "销售二部", "title": "销售主管", "email": "wanglei@example.com", "status": "在职"},
    {"employee_no": "D1004", "name": "赵一鸣", "department": "渠道部", "title": "渠道经理", "email": "zhaoyiming@example.com", "status": "在职"},
    {"employee_no": "D1005", "name": "周宁", "department": "市场部", "title": "市场专员", "email": "zhouning@example.com", "status": "在职"},
    {"employee_no": "D1006", "name": "孙悦", "department": "信息技术部", "title": "运维工程师", "email": "sunyue@example.com", "status": "在职"},
    {"employee_no": "D1007", "name": "吴桐", "department": "财务部", "title": "财务分析师", "email": "wutong@example.com", "status": "休假"},
    {"employee_no": "D1008", "name": "郑凯", "department": "渠道部", "title": "渠道专员", "email": "zhengkai@example.com", "status": "在职"},
]

_INVENTORY = [
    {"sku": "SKU-1001", "name": "工业传感器 A1", "category": "传感器", "warehouse": "华东仓", "quantity": 128, "safety_stock": 80, "updated_at": "2026-12-18"},
    {"sku": "SKU-1002", "name": "工业传感器 B2", "category": "传感器", "warehouse": "华东仓", "quantity": 36, "safety_stock": 60, "updated_at": "2026-12-18"},
    {"sku": "SKU-1003", "name": "数据采集网关", "category": "网关", "warehouse": "华南仓", "quantity": 54, "safety_stock": 30, "updated_at": "2026-12-17"},
    {"sku": "SKU-1004", "name": "边缘计算盒子", "category": "网关", "warehouse": "华东仓", "quantity": 12, "safety_stock": 20, "updated_at": "2026-12-19"},
    {"sku": "SKU-1005", "name": "流量计 C3", "category": "仪表", "warehouse": "华北仓", "quantity": 210, "safety_stock": 100, "updated_at": "2026-12-16"},
    {"sku": "SKU-1006", "name": "压力变送器", "category": "仪表", "warehouse": "华南仓", "quantity": 0, "safety_stock": 15, "updated_at": "2026-12-19"},
    {"sku": "SKU-1007", "name": "PLC 扩展模块", "category": "控制器", "warehouse": "华北仓", "quantity": 75, "safety_stock": 40, "updated_at": "2026-12-15"},
    {"sku": "SKU-1008", "name": "工业交换机 8 口", "category": "网络", "warehouse": "华东仓", "quantity": 48, "safety_stock": 25, "updated_at": "2026-12-18"},
    {"sku": "SKU-1009", "name": "工业交换机 16 口", "category": "网络", "warehouse": "华南仓", "quantity": 9, "safety_stock": 12, "updated_at": "2026-12-17"},
    {"sku": "SKU-1010", "name": "触摸屏 HMI 7 寸", "category": "人机界面", "warehouse": "华北仓", "quantity": 63, "safety_stock": 30, "updated_at": "2026-12-14"},
]


def _paginate(rows: List[Dict[str, Any]], page: int, page_size: int) -> Dict[str, Any]:
    """统一分页返回结构。"""
    total = len(rows)
    start = (page - 1) * page_size
    return {
        "records": rows[start : start + page_size],
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_next": start + page_size < total,
    }


def query_monthly_sales(params: Dict[str, Any], page: int = 1, page_size: int = 20) -> Dict[str, Any]:
    """按月份、部门筛选模拟销售记录。"""
    rows = sales_records()
    month = str(params.get("month") or "").strip()
    department = str(params.get("department") or "").strip()
    if month:
        rows = [row for row in rows if row["month"] == month]
    if department:
        rows = [row for row in rows if row["department"] == department]
    data = _paginate(rows, page, page_size)
    data["columns"] = [
        {"name": "month", "label": "月份"},
        {"name": "department", "label": "部门"},
        {"name": "sales", "label": "销售额（元）"},
        {"name": "orders", "label": "订单数"},
        {"name": "gross_margin", "label": "毛利（元）"},
    ]
    return data


def lookup_employee(params: Dict[str, Any], page: int = 1, page_size: int = 20) -> Dict[str, Any]:
    """按员工编号、姓名关键字或部门查询模拟员工。"""
    keyword = str(params.get("keyword") or "").strip().lower()
    employee_no = str(params.get("employee_no") or "").strip().lower()
    department = str(params.get("department") or "").strip()
    rows = _EMPLOYEES
    if employee_no:
        rows = [row for row in rows if row["employee_no"].lower() == employee_no]
    if keyword:
        rows = [
            row
            for row in rows
            if keyword in row["name"].lower()
            or keyword in row["employee_no"].lower()
            or keyword in row["title"].lower()
        ]
    if department:
        rows = [row for row in rows if row["department"] == department]
    data = _paginate(list(rows), page, page_size)
    data["columns"] = [
        {"name": "employee_no", "label": "员工编号"},
        {"name": "name", "label": "姓名"},
        {"name": "department", "label": "部门"},
        {"name": "title", "label": "岗位"},
        {"name": "email", "label": "邮箱"},
        {"name": "status", "label": "状态"},
    ]
    return data


def query_inventory(params: Dict[str, Any], page: int = 1, page_size: int = 20) -> Dict[str, Any]:
    """按关键字、仓库、类别筛选模拟库存，并计算库存状态。"""
    keyword = str(params.get("keyword") or "").strip().lower()
    warehouse = str(params.get("warehouse") or "").strip()
    category = str(params.get("category") or "").strip()
    rows = [dict(row) for row in _INVENTORY]
    for row in rows:
        row["stock_status"] = (
            "缺货" if row["quantity"] == 0 else ("低库存" if row["quantity"] < row["safety_stock"] else "正常")
        )
    if keyword:
        rows = [
            row
            for row in rows
            if keyword in row["name"].lower() or keyword in row["sku"].lower() or keyword in row["category"].lower()
        ]
    if warehouse:
        rows = [row for row in rows if row["warehouse"] == warehouse]
    if category:
        rows = [row for row in rows if row["category"] == category]
    data = _paginate(rows, page, page_size)
    data["columns"] = [
        {"name": "sku", "label": "SKU"},
        {"name": "name", "label": "商品名称"},
        {"name": "category", "label": "类别"},
        {"name": "warehouse", "label": "仓库"},
        {"name": "quantity", "label": "库存数量"},
        {"name": "safety_stock", "label": "安全库存"},
        {"name": "stock_status", "label": "库存状态"},
        {"name": "updated_at", "label": "更新时间"},
    ]
    return data


BUSINESS_QUERIES = {
    "monthly_sales": {
        "label": "月度销售查询",
        "description": "按月份、部门查询模拟销售记录；参数：month(YYYY-MM)、department。",
        "handler": query_monthly_sales,
    },
    "employee_lookup": {
        "label": "员工信息查询",
        "description": "按员工编号、姓名关键字或部门查询模拟员工；参数：employee_no、keyword、department。",
        "handler": lookup_employee,
    },
    "inventory": {
        "label": "库存查询",
        "description": "按关键字、仓库、类别查询模拟库存；参数：keyword、warehouse、category。",
        "handler": query_inventory,
    },
}

# ---------------------------------------------------------------------------
# 内置 MCP 服务工具（演示 tools / inputSchema / tools/call 协议效果）
# ---------------------------------------------------------------------------
BUILTIN_MCP_SERVER_NAME = "内置业务数据（MCP）"
BUILTIN_MCP_TOOLS = [
    {
        "name": "query_monthly_sales",
        "description": "按月查询模拟销售数据（演示 MCP 工具，非真实业务数据）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "month": {"type": "string", "description": "月份，格式 YYYY-MM，例如 2026-12"},
                "department": {"type": "string", "description": "部门名称，可选：销售一部、销售二部、渠道部"},
            },
        },
    },
    {
        "name": "lookup_employee",
        "description": "按员工编号或姓名关键字查询模拟员工信息（演示 MCP 工具）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "employee_no": {"type": "string", "description": "员工编号，例如 D1001"},
                "keyword": {"type": "string", "description": "姓名或岗位关键字"},
            },
        },
    },
    {
        "name": "query_inventory",
        "description": "查询模拟库存数据并给出缺货/低库存状态（演示 MCP 工具）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "商品名或 SKU 关键字"},
                "warehouse": {"type": "string", "description": "仓库名称"},
            },
        },
    },
]


def call_builtin_mcp_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """执行内置 MCP 工具，返回 MCP tools/call 的结果结构。"""
    records = sales_records() if tool_name == "query_monthly_sales" else _EMPLOYEES
    if tool_name == "query_monthly_sales":
        month = str(arguments.get("month") or "").strip()
        dept = str(arguments.get("department") or "").strip()
        if month:
            records = [row for row in records if row["month"] == month]
        if dept:
            records = [row for row in records if row["department"] == dept]
        payload: Any = records
    elif tool_name == "lookup_employee":
        keyword = str(arguments.get("keyword") or "").strip().lower()
        employee_no = str(arguments.get("employee_no") or "").strip().lower()
        rows = list(_EMPLOYEES)
        if employee_no:
            rows = [row for row in rows if row["employee_no"].lower() == employee_no]
        if keyword:
            rows = [
                row
                for row in rows
                if keyword in row["name"].lower()
                or keyword in row["employee_no"].lower()
                or keyword in row["title"].lower()
            ]
        payload = rows
    elif tool_name == "query_inventory":
        keyword = str(arguments.get("keyword") or "").strip().lower()
        warehouse = str(arguments.get("warehouse") or "").strip()
        rows = [dict(row) for row in _INVENTORY]
        for row in rows:
            row["stock_status"] = (
                "缺货" if row["quantity"] == 0 else ("低库存" if row["quantity"] < row["safety_stock"] else "正常")
            )
        if keyword:
            rows = [
                row
                for row in rows
                if keyword in row["name"].lower() or keyword in row["sku"].lower() or keyword in row["category"].lower()
            ]
        if warehouse:
            rows = [row for row in rows if row["warehouse"] == warehouse]
        payload = rows
    else:
        raise ValueError(f"未知的内置 MCP 工具：{tool_name}")

    text = json.dumps(payload, ensure_ascii=False)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": {"records": payload},
        "isError": False,
    }
