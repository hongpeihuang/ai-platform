"""示例组件测试：在 report_summary 目录执行 pytest。"""
import asyncio

from handler import run


def test_total():
    result = asyncio.run(run({"values": [2, 3]}))
    assert result == {"total": 5.0, "count": 2}
