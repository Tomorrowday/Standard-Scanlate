from pydantic import BaseModel
from typing import Optional


class OcrRequest(BaseModel):
    page_id: int
    x: float
    y: float
    width: float
    height: float
    rotation: Optional[float] = 0.0
    block_id: Optional[str] = None
    class_id: Optional[int] = None