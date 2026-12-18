// manga_ui/lib/types.ts

export type BlockStatus = "new" | "ocr-done" | "translated"

export type PageStatus = "raw" | "new" | "detected" | "translated" | "cleaned" | "done"

export type BlockShape = "rect" | "ellipse"

export type PaddingMode = "safe" | "fit"

export type TextColor = "black" | "white"

export type ExportFormat = "png" | "webp" | "avif"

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
  isBold?: boolean
  isItalic?: boolean
  isUppercase?: boolean
  hasStroke?: boolean
  textColor?: TextColor
  fontFamily?: string
  shape?: BlockShape
  paddingMode?: PaddingMode
  minHyphens?: boolean
  japOffset?: { x: number; y: number }
}

export interface PageItem {
  id: number
  chapter_id: number
  title_id?: number
  default_font_size?: number
  page_number: number
  file_path: string
  clean_path?: string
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
  detector_model?: string
  ocr_model?: string
  clean_model?: string
  detect_conf?: number
  auto_oval_bubble?: boolean
  default_padding?: PaddingMode
  default_hyphenation?: boolean
  default_stroke?: boolean
  font_bubble?: string
  font_thought?: string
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

export interface GlossaryItem {
  id: number
  title_id: number
  jap_word: string
  rus_word: string
  context: string
  entry_type?: "term" | "character" | string
  original_name?: string
  description?: string
  role?: string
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

export interface CharacterItem {
  id: number
  title_id: number
  name: string
  original_name: string
  description: string
  role: string
}

export interface ProjectStats {
  total_chapters: number
  total_pages: number
  pages_raw: number
  pages_detected: number
  pages_translated: number
  pages_cleaned: number
  pages_done: number
  total_blocks: number
  translated_blocks: number
  total_glossary: number
}