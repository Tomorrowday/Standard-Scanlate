# schemas/blocks.py
from pydantic import BaseModel
from typing import List, Optional


class BrushMaskRect(BaseModel):
    """Положение кропа маски кисти в пикселях оригинального изображения."""
    x: int
    y: int
    width: int
    height: int


class BrushCleanRequest(BaseModel):
    mask_base64: str  # PNG-маска (кроп) в data:image/png;base64,... или сырой base64
    mode: Optional[str] = "lama"  # "lama" | "white" | "black"
    # Если задано — mask_base64 содержит только кроп мазка, который нужно
    # вставить в полноразмерную маску по этим координатам.
    mask_rect: Optional[BrushMaskRect] = None


class BrushUnetBlock(BaseModel):
    """Геометрия блока для U-Net-маски: нормализованные координаты страницы."""
    x: float
    y: float
    width: float
    height: float
    rotation: Optional[float] = 0.0


class BrushUnetMaskRequest(BaseModel):
    blocks: List[BrushUnetBlock]


class SpotCleanRequest(BaseModel):
    x: float
    y: float
    width: float
    height: float
    rotation: Optional[float] = 0.0
    shape: Optional[str] = "rect"
    method: Optional[str] = "auto"  # "auto" | "lama" | "white"
    class_id: Optional[int] = 0  # 0: Bubble, 1: Thought, 2: Text/SFX


class TextBlockItem(BaseModel):
    id: str
    class_id: Optional[int] = 0  # 0: Bubble, 1: Thought, 2: Text/SFX
    x: float
    y: float
    width: float
    height: float
    rotation: Optional[float] = 0.0
    jap_text: str = ""
    rus_text: str = ""
    speaker: str = ""
    order_index: int = 0
    font_size: Optional[int] = None
    # Измеренный кегль оригинала (единицы страницы 1200px); None — не измерен.
    original_font_size: Optional[float] = None
    # Нормированный bbox исходного текста внутри рамки (JSON [x, y, w, h]).
    original_ink_box: Optional[str] = None
    font_family: Optional[str] = "v_CCFaceFront"
    is_bold: Optional[bool] = False
    is_italic: Optional[bool] = False
    is_uppercase: Optional[bool] = False
    has_stroke: Optional[bool] = False
    text_color: Optional[str] = "black"  # "black" | "white" | "#rrggbb"
    # Цвет обводки: None — не менять (для старых клиентов), "" — авто-контраст.
    stroke_color: Optional[str] = None  # "black" | "white" | "#rrggbb" | ""
    shape: Optional[str] = "rect"
    padding_mode: Optional[str] = "auto"
    padding_x: Optional[float] = None
    padding_y: Optional[float] = None
    min_hyphens: Optional[bool] = True
    hanging_punctuation: Optional[bool] = True
    text_align: Optional[str] = "center"
    # Деформация текста: JSON-строка TextWarp; None — не менять (старый клиент),
    # "" — сбросить, JSON — записать.
    warp: Optional[str] = None
    status: str = "new"


class SavePageBlocksRequest(BaseModel):
    blocks: List[TextBlockItem]