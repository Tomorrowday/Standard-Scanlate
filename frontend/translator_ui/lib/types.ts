// manga_ui/lib/types.ts

export type BlockStatus = "new" | "ocr-done" | "translated"

export type PageStatus = "raw" | "new" | "detected" | "translated" | "cleaned" | "done"

export type BlockShape = "rect" | "ellipse"

export type TextAlign = "left" | "center" | "right"

export type KerningMode = "optical" | "metric"

export type PaddingMode = "tight" | "auto" | "loose"

export type TextColor = "black" | "white" | `#${string}`

export type ExportFormat = "png" | "webp" | "avif"

export type TextAntialiasingMode = "none" | "sharp" | "crisp" | "strong" | "smooth"

export type WarpPreset =
  | "none"
  | "arc"
  | "arcLower"
  | "arcUpper"
  | "arch"
  | "bulge"
  | "shellLower"
  | "shellUpper"
  | "flag"
  | "wave"
  | "fish"
  | "rise"
  | "fishEye"
  | "inflate"
  | "squeeze"
  | "twist"
  | "perspective"
  | "custom"

/** Точка сетки деформации в долях рамки блока (может выходить за 0..1). */
export type WarpPoint = [number, number]

export interface TextWarp {
  preset: WarpPreset
  /** Изгиб, -100..100. */
  bend: number
  /** Искажение по горизонтали, -100..100. */
  distortH: number
  /** Искажение по вертикали, -100..100. */
  distortV: number
  /** Отражение по горизонтали (влево-вправо). */
  flipH?: boolean
  /** Отражение по вертикали (вверх-вниз). */
  flipV?: boolean
  /** 16 точек сетки 4x4 (по строкам) в координатах текстовой области, для "custom". */
  grid?: WarpPoint[]
  /** 4 угла [TL, TR, BR, BL] в координатах текстовой области, для "perspective". */
  quad?: WarpPoint[]
}

export interface OriginalInkBox {
  x: number
  y: number
  width: number
  height: number
}

export interface TextBlock {
  id: string
  class_id?: number // 0: Bubble (Речь), 1: Thought (Мысли), 2: Free Text (Арт), 3: SFX (Звуки)
  x: number
  y: number
  width: number
  height: number
  rotation?: number
  imageCrop?: string
  japText: string
  rusText: string
  speaker?: string
  orderIndex?: number
  status: BlockStatus
  fontSize?: number
  /** Измеренный кегль оригинала (единицы страницы 1200px); база для Auto. */
  originalFontSize?: number
  /** Bbox исходного текста внутри рамки блока (доли 0..1) — цель по отпечатку. */
  originalInkBox?: OriginalInkBox
  isBold?: boolean
  isItalic?: boolean
  isUppercase?: boolean
  hasStroke?: boolean
  textColor?: TextColor
  /** Цвет обводки; undefined — автоматический контраст к textColor. */
  strokeColor?: TextColor
  fontFamily?: string
  shape?: BlockShape
  paddingMode?: PaddingMode
  /** Персональный горизонтальный отступ бабла, % (undefined — глобальный). */
  paddingX?: number
  /** Персональный вертикальный отступ бабла, % (undefined — глобальный). */
  paddingY?: number
  minHyphens?: boolean
  /** Свешивание знаков препинания для этой фразы (false — выключено). */
  hangingPunctuation?: boolean
  /** Выравнивание строк текста внутри бабла. */
  textAlign?: TextAlign
  /** Неразрушающая деформация текстового слоя (пресет + параметры или сетка 4x4). */
  warp?: TextWarp
  japOffset?: { x: number; y: number }
}

export interface PageItem {
  id: number
  chapter_id: number
  title_id?: number
  default_font_size?: number
  auto_font_scale_with_base?: boolean | number
  page_number: number
  file_path: string
  clean_path?: string
  /** Версия файла raw/clean для cache-busting URL (mtime-размер). */
  source_version?: string | null
  clean_version?: string | null
  status: PageStatus
}

export interface ChapterItem {
  id: number
  title_id: number
  volume_number: string
  chapter_number: string
  folder_path: string
  pages: PageItem[]
}

export interface TitleSettings {
  description?: string
  default_font_size?: number
  /** Умножать Auto-кегль на базовый кегль тайтла (1/true — да). */
  auto_font_scale_with_base?: boolean | number
  detector_model?: string
  ocr_model?: string
  clean_model?: string
  detect_conf?: number
  auto_oval_bubble?: boolean
  default_padding?: PaddingMode
  /** Глобальный горизонтальный отступ баблов, % от ширины (с каждой стороны). */
  bubble_padding_x?: number
  /** Глобальный вертикальный отступ баблов, % от высоты (с каждой стороны). */
  bubble_padding_y?: number
  default_hyphenation?: boolean
  /** Свешивание знаков препинания при центрировании строк. */
  hanging_punctuation?: boolean
  /** Максимум знаков подряд с одного края, выступающих за ось. */
  hanging_punctuation_max_chars?: number
  /** Выравнивание новых блоков по умолчанию. */
  default_text_align?: TextAlign
  /** Кёрнинг: оптический (по умолчанию) или метрический (таблицы шрифта). */
  kerning_mode?: KerningMode
  /** Порог кегля (ед. 1200px) по id шрифта: ниже него при оптике включается метрика. */
  kerning_metric_below?: Record<string, number>
  /** Авто-размер шрифта для новых блоков (false — фиксированный). */
  auto_font_size?: boolean
  /** Фиксированный размер новых блоков (единицы 1200px). */
  fixed_font_size?: number
  default_stroke?: boolean
  /** Толщина обводки в px базовой страницы 1200px. */
  stroke_width?: number
  /** Межстрочный интервал (множитель кегля), по умолчанию 1.15. */
  line_height?: number
  /** Режим сглаживания краёв текста (антиалиасинг). */
  text_antialiasing?: TextAntialiasingMode
  font_bubble?: string
  font_thought?: string
  font_free_text?: string
  font_sfx?: string
  lama_downscale?: boolean
  show_sfx?: boolean
  dict_nlp_mode?: "auto" | "sudachi" | "electra" | "bert_large"
  export_format?: ExportFormat
  brush_model?: string
  brush_threshold?: number
  brush_extra_dilate?: number
  brush_max_side?: number
  auto_reshape_free_text?: boolean
  free_text_aspect_ratio?: number
  auto_angle_bubble?: boolean
  auto_angle_thought?: boolean
  auto_angle_free_text?: boolean
  auto_angle_sfx?: boolean
  clean_lama_bubble?: boolean
  clean_lama_thought?: boolean
  clean_lama_free_text?: boolean
  clean_lama_sfx?: boolean
  /** Сколько последних шагов клина можно откатить по Ctrl+Z (0 — отключено). */
  clean_undo_steps?: number
  available_detectors?: Record<string, string>
  available_ocr_models?: Record<string, string>
  available_cleaners?: Record<string, string>
  available_brush_models?: Record<string, string>
}

export interface TitleProject extends TitleSettings {
  id: number
  name: string
  folder_path: string
  created_at: string
}

export interface ProjectTree extends TitleProject {
  chapters: ChapterItem[]
  available_detectors?: Record<string, string>
  available_cleaners?: Record<string, string>
}

export interface ReferenceItem {
  id: number
  title_id: number
  entry_type: "term" | "character" | string
  jap_word: string
  rus_word: string
  context: string
  original_name: string
  description: string
  role: string
}
