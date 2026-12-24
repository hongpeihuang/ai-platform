"""技能运行时：执行三类内置技能（文档生成、数据分析、业务查询）。

设计要点：
- 所有耗时任务都记录在 jobs 表，状态严格遵循 pending → running → succeeded/failed/cancelled。
- 产物文件写入 data/artifacts，数据库只保存相对路径，迁移 data 目录即可完整搬走。
- 取消通过“带状态条件的更新”实现，避免已取消任务被覆盖为成功。
- 新技能可通过在此文件中登记处理函数并扩展 BUILTIN_SKILLS 接入；文档说明见 docs/04-开发手册.md。
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..config import ARTIFACTS_DIR, DATA_DIR, UPLOADS_DIR
from ..database import SessionLocal
from ..models import Artifact, Job, Skill, Upload
from ..utils import safe_filename, utcnow
from .demo_data import BUSINESS_QUERIES

logger = logging.getLogger(__name__)

# CSV 中视为缺失值的文本（小写比较）
MISSING_TOKENS = {"", "na", "n/a", "null", "none", "nan", "-", "--", "—", "无"}


# ===========================================================================
# 通用路径与产物工具
# ===========================================================================
def resolve_data_path(relative_path: str) -> Path:
    """把数据库中的相对路径解析到 DATA_DIR 内，并阻止路径穿越。"""
    target = (DATA_DIR / relative_path).resolve()
    root = DATA_DIR.resolve()
    if target != root and root not in target.parents:
        raise ValueError("非法的文件路径")
    return target


def _create_artifact(
    db: Session,
    job: Job,
    filename: str,
    content_type: str,
    data: bytes,
    created_paths: List[Path],
) -> Artifact:
    """写入产物文件并登记 artifacts 表（不提交事务，由 run_job_sync 统一提交）。"""
    clean_name = safe_filename(filename, "产物")
    disk_name = f"{uuid.uuid4().hex}_{clean_name}"
    target = ARTIFACTS_DIR / disk_name
    target.write_bytes(data)
    created_paths.append(target)
    relative = target.relative_to(DATA_DIR).as_posix()
    artifact = Artifact(
        job_id=job.id,
        owner_id=job.owner_id,
        filename=clean_name,
        content_type=content_type,
        path=relative,
        size=len(data),
    )
    db.add(artifact)
    db.flush()
    return artifact


def _cleanup_paths(paths: List[Path]) -> None:
    """删除失败/取消任务已写出的文件，避免产生孤儿产物。"""
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("清理产物文件失败：%s", path)


def _round4(value: float) -> float:
    return round(float(value), 4)


def _fmt_number(value: Optional[float]) -> str:
    """数字格式化：大数保留两位小数并使用千分位。"""
    if value is None:
        return "—"
    if abs(value) >= 1000:
        return f"{value:,.2f}"
    return f"{value:.4f}".rstrip("0").rstrip(".")


# ===========================================================================
# 文档生成（DOCX）
# ===========================================================================
def _set_run_font(run, name: str = "微软雅黑", size: Optional[float] = None,
                  bold: Optional[bool] = None, color: Optional[RGBColor] = None) -> None:
    """同时设置西文与东亚字体，保证中文在 Word 中正确显示。"""
    run.font.name = name
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), name)


def _normalize_document_input(data: Dict[str, Any]) -> Tuple[str, str, List[str]]:
    """校验并规范化文档生成输入，缺失或错误时抛出中文 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError("输入必须是 JSON 对象")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("缺少必填项：title（文档标题）")
    title = title.strip()
    if len(title) > 200:
        raise ValueError("title 过长，最多 200 个字符")
    subtitle = data.get("subtitle") or ""
    if not isinstance(subtitle, str):
        raise ValueError("subtitle 必须是字符串")
    subtitle = subtitle.strip()[:200]
    paragraphs = data.get("paragraphs")
    if not isinstance(paragraphs, list) or not paragraphs:
        raise ValueError("缺少必填项：paragraphs（正文段落数组，至少 1 段）")
    if len(paragraphs) > 200:
        raise ValueError("paragraphs 最多 200 段")
    cleaned: List[str] = []
    for index, paragraph in enumerate(paragraphs, start=1):
        if not isinstance(paragraph, str):
            raise ValueError(f"paragraphs 第 {index} 项必须是字符串")
        if not paragraph.strip():
            raise ValueError(f"paragraphs 第 {index} 项为空白，请删除后重试")
        if len(paragraph) > 20000:
            raise ValueError(f"paragraphs 第 {index} 项过长，最多 20000 个字符")
        cleaned.append(paragraph.strip())
    return title, subtitle, cleaned


def _generate_document(db: Session, job: Job, data: Dict[str, Any], created_paths: List[Path]) -> Dict[str, Any]:
    """把标题与段落写入 DOCX，返回摘要与段落数。"""
    title, subtitle, paragraphs = _normalize_document_input(data)
    document = Document()
    document.core_properties.title = title
    document.core_properties.author = "企业 AI 工作台"

    # 统一正文与标题字体，避免中文显示为宋体/方框
    for style_name in ("Normal", "Title", "Heading 1", "Heading 2", "Heading 3"):
        style = document.styles[style_name]
        style.font.name = "微软雅黑"
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "微软雅黑")
    document.styles["Normal"].font.size = Pt(10.5)

    title_paragraph = document.add_heading("", level=0)
    _set_run_font(title_paragraph.add_run(title), size=22, bold=True, color=RGBColor(0x1F, 0x3A, 0x5F))
    if subtitle:
        subtitle_paragraph = document.add_paragraph()
        subtitle_paragraph.alignment = 1  # 居中
        _set_run_font(subtitle_paragraph.add_run(subtitle), size=11, color=RGBColor(0x64, 0x74, 0x8B))

    # 生成时间说明
    time_paragraph = document.add_paragraph()
    _set_run_font(
        time_paragraph.add_run(f"生成时间：{utcnow().strftime('%Y-%m-%d %H:%M')}（UTC）"),
        size=9,
        color=RGBColor(0x83, 0x91, 0xAA),
    )

    paragraph_count = 0
    for paragraph in paragraphs:
        # 每个段落内部允许换行：每行单独成段，识别 # / ## / ### 小标题
        for raw_line in paragraph.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("### "):
                heading = document.add_heading("", level=3)
                _set_run_font(heading.add_run(line[4:].strip()), size=12, bold=True, color=RGBColor(0x2B, 0x4C, 0x73))
            elif line.startswith("## "):
                heading = document.add_heading("", level=2)
                _set_run_font(heading.add_run(line[3:].strip()), size=14, bold=True, color=RGBColor(0x2B, 0x4C, 0x73))
            elif line.startswith("# "):
                heading = document.add_heading("", level=1)
                _set_run_font(heading.add_run(line[2:].strip()), size=16, bold=True, color=RGBColor(0x2B, 0x4C, 0x73))
            else:
                body_paragraph = document.add_paragraph()
                body_paragraph.paragraph_format.line_spacing = 1.5
                _set_run_font(body_paragraph.add_run(line), size=10.5)
            paragraph_count += 1

    buffer = io.BytesIO()
    document.save(buffer)
    content = buffer.getvalue()
    artifact = _create_artifact(
        db,
        job,
        f"{title}.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content,
        created_paths,
    )
    return {
        "summary": f"已生成文档《{title}》，共写入 {paragraph_count} 个内容段落。",
        "title": title,
        "subtitle": subtitle,
        "paragraph_count": paragraph_count,
        "format": "docx",
        "artifact_id": artifact.id,
        "artifact_filename": artifact.filename,
    }


# ===========================================================================
# 数据分析（CSV → 统计摘要 + SVG 图表）
# ===========================================================================
def _decode_csv(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 文件编码无法识别，请使用 UTF-8 或 GBK 编码")


def _parse_number(value: Any) -> Optional[float]:
    """把单元格转为浮点数；空值、占位符和非数字返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in MISSING_TOKENS:
        return None
    text = text.replace(",", "").replace("，", "").replace(" ", "")
    text = re.sub(r"^[¥￥$€£]", "", text)
    if text.endswith("%"):
        text = text[:-1]
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _read_csv_records(path: Path) -> Tuple[List[str], List[Dict[str, str]], int]:
    """读取 CSV 文件，返回（表头、记录、被截断的行数）。"""
    if not path.is_file():
        raise ValueError("上传的 CSV 文件不存在，请重新上传")
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("CSV 文件超过 20MB，无法分析")
    text = _decode_csv(path.read_bytes())
    reader = csv.reader(io.StringIO(text))
    raw_rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not raw_rows:
        raise ValueError("CSV 文件为空")
    header_row = raw_rows[0]
    if len(header_row) > 200:
        raise ValueError("CSV 列数超过 200 列，请拆分后再分析")
    headers: List[str] = []
    seen: Dict[str, int] = {}
    for index, name in enumerate(header_row):
        base = str(name).strip() or f"列{index + 1}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        headers.append(base if count == 1 else f"{base}_{count}")
    data_rows = raw_rows[1:]
    if not data_rows:
        raise ValueError("CSV 文件只有表头，缺少数据行")
    records: List[Dict[str, str]] = []
    for line_number, row in enumerate(data_rows, start=2):
        if len(row) > len(headers) and any(str(cell).strip() for cell in row[len(headers):]):
            raise ValueError(f"CSV 第 {line_number} 行比表头多出非空列，请检查分隔符或表头")
        padded = list(row) + [""] * max(0, len(headers) - len(row))
        records.append({headers[i]: str(padded[i]).strip() for i in range(len(headers))})
    max_rows = 50_000
    truncated = max(0, len(records) - max_rows)
    records = records[:max_rows]
    return headers, records, truncated


def _build_bar_chart_svg(title: str, subtitle: str, labels: List[str], values: List[float]) -> str:
    """生成轻量、无外部依赖的 SVG 柱状图（支持负值）。"""
    width, height = 860, 430
    margin_left, margin_right, margin_top, margin_bottom = 76, 24, 64, 88
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom
    count = max(1, len(values))
    max_value = max([0.0] + values)
    min_value = min([0.0] + values)
    if max_value == min_value:
        max_value = min_value + 1.0

    def y_position(value: float) -> float:
        return margin_top + (max_value - value) / (max_value - min_value) * plot_height

    zero_y = y_position(0.0)
    slot = plot_width / count
    bar_width = min(62.0, slot * 0.62)

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img">',
        "<style>text{font-family:'Microsoft YaHei','Segoe UI',sans-serif;}</style>",
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{margin_left}" y="30" font-size="17" font-weight="700" fill="#1f3a5f">{escape(title)}</text>',
        f'<text x="{margin_left}" y="49" font-size="12" fill="#64748b">{escape(subtitle)}</text>',
    ]
    # 网格线与纵轴刻度
    for tick in range(5):
        ratio = tick / 4
        value = min_value + (max_value - min_value) * ratio
        y = y_position(value)
        parts.append(
            f'<line x1="{margin_left}" y1="{y:.1f}" x2="{width - margin_right}" y2="{y:.1f}" stroke="#e5eef7" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{margin_left - 8}" y="{y + 4:.1f}" font-size="11" fill="#7a8da5" text-anchor="end">{escape(_fmt_axis(value))}</text>'
        )
    parts.append(
        f'<line x1="{margin_left}" y1="{zero_y:.1f}" x2="{width - margin_right}" y2="{zero_y:.1f}" stroke="#b9cbe0" stroke-width="1.5"/>'
    )
    for index, (label, value) in enumerate(zip(labels, values)):
        center_x = margin_left + slot * index + slot / 2
        top_y = y_position(value)
        rect_y = min(top_y, zero_y)
        rect_height = max(1.0, abs(top_y - zero_y))
        color = "#4388d8" if index % 2 == 0 else "#6aa5e6"
        parts.append(
            f'<rect x="{center_x - bar_width / 2:.1f}" y="{rect_y:.1f}" width="{bar_width:.1f}" height="{rect_height:.1f}" rx="4" fill="{color}"/>'
        )
        value_y = top_y - 6 if value >= 0 else top_y + 14
        parts.append(
            f'<text x="{center_x:.1f}" y="{value_y:.1f}" font-size="11" fill="#2b4c73" text-anchor="middle">{escape(_fmt_axis(value))}</text>'
        )
        short_label = label if len(label) <= 12 else label[:11] + "…"
        label_y = height - margin_bottom + 20
        parts.append(
            f'<text x="{center_x:.1f}" y="{label_y}" font-size="11" fill="#476581" text-anchor="end" transform="rotate(-28 {center_x:.1f} {label_y})">{escape(short_label)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _fmt_axis(value: float) -> str:
    """坐标轴刻度格式化，避免过长的十进制小数。"""
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if abs(value) >= 10_000:
        return f"{value / 10_000:.1f}万"
    if abs(value) >= 1_000:
        return f"{value:,.0f}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _analyze_data(db: Session, job: Job, data: Dict[str, Any], created_paths: List[Path]) -> Dict[str, Any]:
    """执行 CSV 描述性统计与分组分析，并输出图表文件。"""
    if not isinstance(data, dict):
        raise ValueError("输入必须是 JSON 对象")
    file_id = data.get("file_id")
    try:
        file_id = int(file_id)
    except (TypeError, ValueError):
        raise ValueError("缺少必填项：file_id（请先上传 CSV 文件获得编号）")
    upload = db.get(Upload, file_id)
    if upload is None or upload.owner_id != job.owner_id:
        raise ValueError("找不到对应的 CSV 上传文件，请重新上传后再试")
    file_path = resolve_data_path(upload.path)
    headers, records, truncated = _read_csv_records(file_path)
    row_count = len(records)

    goal = str(data.get("goal") or "").strip()[:300]
    metric = str(data.get("metric") or "").strip()
    group_by = str(data.get("group_by") or "").strip()

    # 逐列统计：缺失数、数值个数、唯一值；同时记录每列数值
    column_table: List[Dict[str, Any]] = []
    numeric_by_column: Dict[str, List[float]] = {}
    for column in headers:
        raw_values = [record.get(column, "") for record in records]
        missing = 0
        numbers: List[float] = []
        for raw in raw_values:
            if str(raw).strip().lower() in MISSING_TOKENS:
                missing += 1
                continue
            parsed = _parse_number(raw)
            if parsed is not None:
                numbers.append(parsed)
        entry: Dict[str, Any] = {
            "column": column,
            "type": "数值" if numbers else "文本",
            "missing": missing,
            "numeric_count": len(numbers),
            "unique_values": len(set(raw_values)),
        }
        if numbers:
            entry.update(
                {
                    "sum": _round4(sum(numbers)),
                    "mean": _round4(sum(numbers) / len(numbers)),
                    "min": _round4(min(numbers)),
                    "max": _round4(max(numbers)),
                }
            )
            numeric_by_column[column] = numbers
        column_table.append(entry)

    if metric:
        if metric not in headers:
            raise ValueError(f"指标列「{metric}」不存在；可用列：{', '.join(headers[:20])}")
        if metric not in numeric_by_column:
            raise ValueError(f"指标列「{metric}」没有可用的数值，请选择数值列")
    else:
        if not numeric_by_column:
            raise ValueError("表格中没有可分析的数值列，请检查数据格式或指定 metric")
        metric = next(iter(numeric_by_column.keys()))

    metric_values: List[float] = []
    for record in records:
        parsed = _parse_number(record.get(metric))
        if parsed is not None:
            metric_values.append(parsed)
    if not metric_values:
        raise ValueError(f"指标列「{metric}」没有有效数值")
    metric_stats = {
        "count": len(metric_values),
        "missing": row_count - len(metric_values),
        "sum": _round4(sum(metric_values)),
        "mean": _round4(sum(metric_values) / len(metric_values)),
        "min": _round4(min(metric_values)),
        "max": _round4(max(metric_values)),
    }

    grouped: List[Dict[str, Any]] = []
    chart_labels: List[str] = []
    chart_values: List[float] = []
    if group_by:
        if group_by not in headers:
            raise ValueError(f"分组列「{group_by}」不存在；可用列：{', '.join(headers[:20])}")
        groups: Dict[str, Dict[str, Any]] = {}
        for record in records:
            key = str(record.get(group_by, "")).strip() or "（空）"
            value = _parse_number(record.get(metric))
            bucket = groups.setdefault(key, {"group": key, "sum": 0.0, "count": 0, "_rows": 0})
            bucket["_rows"] += 1
            if value is not None:
                bucket["sum"] += value
                bucket["count"] += 1
        group_list: List[Dict[str, Any]] = []
        for bucket in groups.values():
            if bucket["count"] == 0:
                continue
            group_list.append(
                {
                    "group": bucket["group"],
                    "sum": _round4(bucket["sum"]),
                    "mean": _round4(bucket["sum"] / bucket["count"]),
                    "count": bucket["count"],
                    "rows": bucket["_rows"],
                }
            )
        group_list.sort(key=lambda item: item["sum"], reverse=True)
        grouped = group_list[:10]
        chart_labels = [item["group"] for item in grouped]
        chart_values = [item["sum"] for item in grouped]
        chart_title = f"{metric} 分组汇总（按 {group_by}）"
        chart_subtitle = "按分组汇总值降序展示前 10 组" if len(group_list) > 10 else "按分组汇总值降序展示"
        top_group_note = f"分组「{grouped[0]['group']}」合计最高（{_fmt_number(grouped[0]['sum'])}）。" if grouped else ""
        group_note = f"按「{group_by}」分为 {len(group_list)} 组，{top_group_note}"
    else:
        # 无分组时，用各行指标值绘制 Top 10 图表，便于观察分布
        ranked = sorted(
            [(index + 1, value) for index, value in enumerate(
                [_parse_number(record.get(metric)) for record in records]
            ) if value is not None],
            key=lambda item: item[1],
            reverse=True,
        )[:10]
        chart_labels = [f"第 {row} 行" for row, _ in ranked]
        chart_values = [value for _, value in ranked]
        chart_title = f"{metric} 指标值 Top 10"
        chart_subtitle = "未指定分组列，按行展示指标值最高的 10 行"
        group_note = ""

    summary_parts = [
        f"已分析 CSV 文件「{upload.filename}」：共 {row_count} 行、{len(headers)} 列"
        + (f"（行数过多，仅分析前 50000 行，其余 {truncated} 行已忽略）" if truncated else "")
        + "。",
        f"指标列「{metric}」有效值 {metric_stats['count']} 个，缺失 {metric_stats['missing']} 个；"
        f"合计 {_fmt_number(metric_stats['sum'])}，均值 {_fmt_number(metric_stats['mean'])}，"
        f"最小 {_fmt_number(metric_stats['min'])}，最大 {_fmt_number(metric_stats['max'])}。",
    ]
    if group_note:
        summary_parts.append(group_note)
    if goal:
        summary_parts.append(f"分析目标：{goal}。")
    summary = "".join(summary_parts)

    svg = _build_bar_chart_svg(chart_title, chart_subtitle, chart_labels, chart_values)
    chart_artifact = _create_artifact(
        db,
        job,
        f"数据分析_{metric}.svg",
        "image/svg+xml",
        svg.encode("utf-8"),
        created_paths,
    )

    return {
        "summary": summary,
        "goal": goal,
        "file_id": upload.id,
        "filename": upload.filename,
        "row_count": row_count,
        "column_count": len(headers),
        "truncated_rows": truncated,
        "metric": metric,
        "group_by": group_by or None,
        "metric_stats": metric_stats,
        "stats": metric_stats,
        "columns": column_table,
        "table": column_table,
        "grouped": grouped,
        "group_count": len(grouped) if group_by else 0,
        "chart_artifact_id": chart_artifact.id,
        "chart_filename": chart_artifact.filename,
    }


# ===========================================================================
# 业务查询（演示数据，可替换为真实接口）
# ===========================================================================
def _run_business_query(data: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("输入必须是 JSON 对象")
    query = str(data.get("query") or "").strip()
    if not query:
        raise ValueError("缺少必填项：query（查询名称）")
    definition = BUSINESS_QUERIES.get(query)
    if definition is None:
        raise ValueError(f"未知的业务查询「{query}」；支持：{', '.join(BUSINESS_QUERIES.keys())}")
    params = data.get("params") or {}
    if isinstance(params, str):
        try:
            params = json.loads(params) if params.strip() else {}
        except json.JSONDecodeError:
            raise ValueError("params 必须是 JSON 对象")
    if not isinstance(params, dict):
        raise ValueError("params 必须是 JSON 对象")
    try:
        page = max(1, int(data.get("page") or 1))
        page_size = int(data.get("page_size") or 10)
    except (TypeError, ValueError):
        raise ValueError("page 与 page_size 必须是整数")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size 必须在 1 到 100 之间")
    result = definition["handler"](params, page, page_size)
    total = result.get("total", 0)
    returned = len(result.get("records", []))
    summary = f"查询「{definition['label']}」共 {total} 条，本页返回 {returned} 条（第 {page} 页，每页 {page_size} 条）。"
    result.update(
        {
            "summary": summary,
            "query": query,
            "query_label": definition["label"],
            "description": definition["description"],
            "note": "以上为平台内置演示数据，不代表真实业务数据；真实数据接入由业务系统负责人确认。",
        }
    )
    return result


# ===========================================================================
# 任务调度
# ===========================================================================
def _execute_kind(db: Session, job: Job, data: Dict[str, Any], created_paths: List[Path]) -> Dict[str, Any]:
    if job.kind == "builtin_document":
        return _generate_document(db, job, data, created_paths)
    if job.kind == "builtin_analysis":
        return _analyze_data(db, job, data, created_paths)
    if job.kind == "builtin_query":
        return _run_business_query(data)
    if job.kind == "plugin":
        # 延迟导入，避免 plugin_runtime 与技能运行时在模块加载阶段互相依赖
        from .plugin_runtime import run_plugin_job

        return run_plugin_job(db, job, data, created_paths)
    raise ValueError(f"不支持的技能类型：{job.kind}")


def run_job_sync(job_id: int) -> None:
    """同步执行一个任务；后台线程与聊天内联工具调用共用此入口。"""
    db = SessionLocal()
    created_paths: List[Path] = []
    try:
        # 仅将 pending 任务置为 running，避免重复执行同一任务
        started = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "pending")
            .values(status="running", started_at=utcnow(), progress=10)
        )
        db.commit()
        if started.rowcount == 0:
            return
        job = db.get(Job, job_id)
        if job is None:
            return
        skill = db.get(Skill, job.skill_id) if job.skill_id else None
        if skill is not None and skill.kind != job.kind:
            raise ValueError("任务类型与技能类型不一致")
        logger.info("开始执行任务 job_id=%s kind=%s", job_id, job.kind)
        result = _execute_kind(db, job, job.input_json or {}, created_paths)
        finished = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "running")
            .values(
                status="succeeded",
                result_json=result,
                error=None,
                progress=100,
                finished_at=utcnow(),
            )
        )
        if finished.rowcount == 0:
            # 任务在运行期间被取消：回滚本次产物登记并清理文件
            db.rollback()
            _cleanup_paths(created_paths)
            logger.info("任务已取消，丢弃结果 job_id=%s", job_id)
            return
        db.commit()
        logger.info("任务完成 job_id=%s", job_id)
    except Exception as exc:  # noqa: BLE001 - 任务失败要把原因写回数据库
        logger.exception("任务执行失败 job_id=%s", job_id)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        _cleanup_paths(created_paths)
        try:
            db.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == "running")
                .values(
                    status="failed",
                    error=str(exc)[:1000] or "任务执行失败",
                    progress=100,
                    finished_at=utcnow(),
                )
            )
            db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("写入任务失败状态失败 job_id=%s", job_id)
    finally:
        db.close()
