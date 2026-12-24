"""示例组件的数据模型（Pydantic 2）。"""
from pydantic import BaseModel, Field


class Input(BaseModel):
    values: list[float] = Field(min_length=1, max_length=10000)


class Output(BaseModel):
    total: float
    count: int
