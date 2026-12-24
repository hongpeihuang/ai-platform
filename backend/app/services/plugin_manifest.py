"""技能插件清单（plugin.json）校验与通用工具。

只依赖 Python 标准库，供后端安装接口与 scripts/plugin_dev.py 共用，避免两套规则漂移。
清单格式见 docs/07-技能插件开发指南.md。
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Any, Dict, List, Tuple

PLUGIN_SCHEMA_VERSION = 1
PLUGIN_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{2,39}$")
SEMVER_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
ENTRY_FUNC_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# 安装包限制（同时用于 ZIP 解压安全检查）
MAX_PLUGIN_ZIP_BYTES = 10 * 1024 * 1024
MAX_PLUGIN_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_PLUGIN_FILES = 100
MAX_SINGLE_PLUGIN_FILE_BYTES = 5 * 1024 * 1024
MAX_INPUT_SCHEMA_BYTES = 20_000
MANIFEST_FILE_NAME = "plugin.json"


class PluginValidationError(ValueError):
    """插件包或清单不符合规范；消息为可直接展示给管理员的中文说明。"""


def _json_size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError) as exc:
        raise PluginValidationError(f"包含无法序列化为 JSON 的字段：{exc}") from exc


def parse_entry(entry: Any) -> Tuple[str, str]:
    """校验 `相对文件.py:函数名` 形式的入口，返回 (文件路径, 函数名)。"""
    value = str(entry or "").strip()
    if ":" not in value:
        raise PluginValidationError("entry 格式应为「文件.py:函数名」，例如 handler.py:run")
    file_part, func_name = value.rsplit(":", 1)
    file_part = file_part.strip().replace("\\", "/")
    func_name = func_name.strip()
    if not file_part or not file_part.endswith(".py"):
        raise PluginValidationError("entry 的入口文件必须是 .py 文件")
    path = PurePosixPath(file_part)
    if path.is_absolute() or any(part in ("..", "") for part in path.parts):
        raise PluginValidationError("entry 的入口文件必须位于插件包内，不能使用绝对路径或 ..")
    if not all(re.match(r"^[A-Za-z0-9_.-]+$", part) for part in path.parts):
        raise PluginValidationError("entry 的入口文件路径只能包含字母、数字、下划线、短横线和点")
    if not ENTRY_FUNC_PATTERN.match(func_name):
        raise PluginValidationError("entry 的函数名必须是合法的 Python 标识符（字母/数字/下划线）")
    return file_part, func_name


def validate_manifest(raw: Any) -> Dict[str, Any]:
    """校验并规范化 plugin.json 内容；不检查 ZIP 文件是否存在。"""
    if not isinstance(raw, dict):
        raise PluginValidationError("plugin.json 的顶层必须是 JSON 对象")
    schema_version = raw.get("schema_version", PLUGIN_SCHEMA_VERSION)
    if isinstance(schema_version, bool) or schema_version != PLUGIN_SCHEMA_VERSION:
        raise PluginValidationError(
            f"不支持的 schema_version：{schema_version!r}（当前仅支持 {PLUGIN_SCHEMA_VERSION}）"
        )
    plugin_id = str(raw.get("id") or "").strip()
    if not PLUGIN_ID_PATTERN.match(plugin_id):
        raise PluginValidationError(
            "id 必须以小写字母开头，由 3–40 位小写字母、数字、下划线或短横线组成（例如 weekly_report_plugin）"
        )
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > 80:
        raise PluginValidationError("name 必填，且不超过 80 个字符")
    version = str(raw.get("version") or "").strip()
    if not SEMVER_PATTERN.match(version):
        raise PluginValidationError("version 必须是「主版本.次版本.修订号」格式，例如 1.0.0")
    description = str(raw.get("description") or "").strip()
    if len(description) > 500:
        raise PluginValidationError("description 最多 500 个字符")
    author = str(raw.get("author") or "").strip()
    if len(author) > 80:
        raise PluginValidationError("author 最多 80 个字符")
    homepage = str(raw.get("homepage") or "").strip()
    if len(homepage) > 300:
        raise PluginValidationError("homepage 最多 300 个字符")
    if homepage and not homepage.startswith(("http://", "https://")):
        raise PluginValidationError("homepage 必须为空或以 http:// / https:// 开头")

    file_part, func_name = parse_entry(raw.get("entry"))
    entry = f"{file_part}:{func_name}"

    timeout_raw = raw.get("timeout_seconds", 30)
    if isinstance(timeout_raw, bool) or not isinstance(timeout_raw, int):
        raise PluginValidationError("timeout_seconds 必须是 1–300 的整数")
    timeout_seconds = int(timeout_raw)
    if not 1 <= timeout_seconds <= 300:
        raise PluginValidationError("timeout_seconds 必须在 1–300 秒之间")

    env_raw = raw.get("env", [])
    if env_raw is None:
        env_raw = []
    if not isinstance(env_raw, list):
        raise PluginValidationError("env 必须是环境变量名数组，例如 [\"WEATHER_API_KEY\"]")
    env: List[str] = []
    for item in env_raw:
        env_name = str(item or "").strip()
        if not ENV_NAME_PATTERN.match(env_name):
            raise PluginValidationError(f"env 中的环境变量名不合法：{item!r}")
        if env_name not in env:
            env.append(env_name)
    if len(env) > 10:
        raise PluginValidationError("env 最多声明 10 个环境变量")

    input_schema = raw.get("input_schema")
    if input_schema is None:
        input_schema = {"type": "object", "properties": {}}
    if not isinstance(input_schema, dict):
        raise PluginValidationError("input_schema 必须是 JSON Schema 对象（type: object）")
    if input_schema.get("type") != "object":
        raise PluginValidationError("input_schema.type 必须是 \"object\"（函数入参是 JSON 对象）")
    if "properties" in input_schema and not isinstance(input_schema["properties"], dict):
        raise PluginValidationError("input_schema.properties 必须是对象")
    if "required" in input_schema and (
        not isinstance(input_schema["required"], list)
        or not all(isinstance(item, str) for item in input_schema["required"])
    ):
        raise PluginValidationError("input_schema.required 必须是字符串数组")
    if "x-example" in input_schema and not isinstance(input_schema["x-example"], dict):
        raise PluginValidationError("input_schema.x-example 必须是 JSON 对象（用于试运行与开发调试预填）")
    if _json_size(input_schema) > MAX_INPUT_SCHEMA_BYTES:
        raise PluginValidationError("input_schema 过大（最多约 20KB）")

    normalized = {
        "schema_version": PLUGIN_SCHEMA_VERSION,
        "id": plugin_id,
        "name": name,
        "version": version,
        "description": description,
        "author": author,
        "homepage": homepage,
        "entry": entry,
        "input_schema": input_schema,
        "timeout_seconds": timeout_seconds,
        "env": env,
    }
    # 保留清单里的其它元数据（如 tags），便于前端/文档扩展；不影响执行。
    for key, value in raw.items():
        if key not in normalized:
            normalized[key] = value
    if _json_size(normalized) > 40_000:
        raise PluginValidationError("plugin.json 过大（请精简 description / 扩展字段）")
    return normalized


def version_tuple(version: str) -> Tuple[int, int, int]:
    match = SEMVER_PATTERN.match(version or "")
    if not match:
        raise PluginValidationError(f"非法版本号：{version!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def build_definition(manifest: Dict[str, Any]) -> str:
    """把插件清单转换成技能详情页展示的 Markdown 说明（不是执行数据源）。"""
    schema_text = json.dumps(manifest.get("input_schema") or {}, ensure_ascii=False, indent=2)
    env_text = "、".join(f"`{name}`" for name in manifest.get("env") or []) or "无（默认不向插件暴露平台环境变量）"
    return "\n".join(
        [
            f"# {manifest['name']}（技能插件）",
            "",
            manifest.get("description") or "（无描述）",
            "",
            "## 插件信息",
            f"- 插件 ID：`{manifest['id']}`",
            f"- 版本：`{manifest['version']}`",
            f"- 作者：{manifest.get('author') or '未填写'}",
            f"- 入口：`{manifest['entry']}`",
            f"- 超时：{manifest['timeout_seconds']} 秒",
            f"- 声明可读取的环境变量：{env_text}",
            "",
            "## 输入 Schema（JSON）",
            "",
            "```json",
            schema_text,
            "```",
            "",
            "## 说明",
            "本技能由管理员通过技能插件 ZIP 安装，入口代码在服务端独立子进程中执行；",
            "无法在页面直接编辑源码。升级请重新打包并上传更高版本；卸载请在技能组件页操作。",
            "完整开发方法见 `docs/07-技能插件开发指南.md`。",
        ]
    )
