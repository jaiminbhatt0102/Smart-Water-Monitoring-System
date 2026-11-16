from pydantic import BaseModel, Field


class Record(BaseModel):
    seq: int = Field(ge=0, le=65535)
    flowsens_1: float = Field(ge=0, le=100)
    flowsens_2: float = Field(ge=0, le=100)
    Temp: float
    Water_Qua: float = Field(ge=0, le=5000)


class Batch(BaseModel):
    device_id: str = Field(min_length=1, max_length=64)
    records: list[Record] = Field(min_length=1, max_length=50)
