"""示例组件处理函数：计算合计与数量。

注意：本平台 MVP 为安全起见不允许通过接口加载/执行外部 Python 代码。
该目录仅作为开发参考；实际接入时需由后端开发者按 docs/04-开发手册.md 登记到内置技能运行时。
"""
from models import Input, Output


async def run(payload: dict) -> dict:
    data = Input.model_validate(payload)
    result = Output(total=sum(data.values), count=len(data.values))
    return result.model_dump()
