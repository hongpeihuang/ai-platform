#!/usr/bin/env python3
"""技能插件子进程入口（由 plugin_runtime 启动，不直接面向用户）。

用法（内部协议）：
    python -I -X utf8 plugin_runner.py <plugin_dir> <entry> <result_path>

通过 stdin 传入 {"input": {...}, "context": {...}}，结果写入 result_path JSON：
成功 {"ok": true, "result": {...}}；失败 {"ok": false, "error": "...", "traceback": "..."}。
使用 `-I` 隔离模式：不读取 PYTHONPATH / 用户 site-packages / 当前目录；只允许显式传入的
插件目录和平台虚拟环境的已安装包。插件必须返回 JSON 可序列化的 dict。
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Dict


def _write_result(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _invoke(func, input_data: Dict[str, Any], context: Dict[str, Any]):
    """按入口函数签名决定是否传入第二个 context 参数。"""
    signature = inspect.signature(func)
    positional = [
        param
        for param in signature.parameters.values()
        if param.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(
        param.kind == inspect.Parameter.VAR_POSITIONAL for param in signature.parameters.values()
    )
    if has_varargs or len(positional) >= 2:
        return func(input_data, context)
    return func(input_data)


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        sys.stderr.write("usage: plugin_runner.py <plugin_dir> <entry> <result_path>\n")
        return 2
    plugin_dir = Path(argv[1]).resolve()
    entry = argv[2]
    result_path = Path(argv[3]).resolve()
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        input_data = payload.get("input")
        if not isinstance(input_data, dict):
            raise ValueError("插件输入必须是 JSON 对象")
        context = payload.get("context") if isinstance(payload.get("context"), dict) else {}

        if ":" not in entry:
            raise ValueError("entry 格式应为 文件.py:函数名")
        file_part, func_name = entry.rsplit(":", 1)
        handler_path = (plugin_dir / file_part.replace("\\", "/")).resolve()
        if plugin_dir not in handler_path.parents:
            raise ValueError("entry 指向了插件目录之外")
        if not handler_path.is_file():
            raise FileNotFoundError(f"入口文件不存在：{file_part}")

        # 把入口文件所在目录加入 sys.path，允许 `import helper` 等同目录模块；
        # 不加入插件根目录以外的路径。使用独立模块名避免与平台模块冲突。
        sys.path.insert(0, str(handler_path.parent))
        spec = importlib.util.spec_from_file_location("ai_platform_plugin_entry", handler_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载入口模块：{file_part}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        func = getattr(module, func_name, None)
        if func is None:
            raise AttributeError(f"入口模块中不存在函数：{func_name}")
        if not callable(func):
            raise TypeError(f"entry 指向的 {func_name} 不是可调用对象")

        result = _invoke(func, input_data, context)
        if not isinstance(result, dict):
            raise TypeError("插件入口函数必须返回 dict（例如 {'summary': '...', 'data': {...}}）")
        # 提前验证 JSON 可序列化，失败时给出明确错误，而不是让宿主读到空结果。
        json.dumps(result, ensure_ascii=False, allow_nan=False)
        _write_result(result_path, {"ok": True, "result": result})
        return 0
    except BaseException as exc:  # noqa: BLE001 - 子进程要把所有失败写回宿主
        tb = traceback.format_exc()
        try:
            _write_result(
                result_path,
                {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": tb[-6000:],
                },
            )
        except Exception:  # noqa: BLE001
            sys.stderr.write(tb)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
