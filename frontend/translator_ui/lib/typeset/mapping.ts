// manga_ui/lib/typeset/mapping.ts
/**
 * Преобразование моделей данных БД в UI с защитой от nullpx,
 * компаратор манги и алгоритм вклинивания баблов.
 */

import type {
  TextBlock,
  BlockShape,
  TextAlign,
  TextColor,
  OriginalInkBox,
} from "@/lib/types"
import {
  MAX_BUBBLE_PADDING_BASE,
  normalizePaddingMode,
} from "./layout/bubble-padding"
import { normalizeTextColor } from "./text-color"
import { normalizeTextWarp } from "./warp"

/** Разбор `original_ink_box` из БД/API: JSON-массив [x,y,w,h] в долях рамки. */
export function parseOriginalInkBox(raw: unknown): OriginalInkBox | undefined {
  if (raw === null || raw === undefined || raw === "") return undefined
  let data: unknown = raw
  if (typeof raw === "string") {
    try {
      data = JSON.parse(raw)
    } catch {
      return undefined
    }
  }
  let x: number, y: number, w: number, h: number
  if (Array.isArray(data) && data.length === 4) {
    ;[x, y, w, h] = data.map((v) => Number(v))
  } else if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>
    x = Number(obj.x)
    y = Number(obj.y)
    w = Number(obj.width ?? obj.w)
    h = Number(obj.height ?? obj.h)
  } else {
    return undefined
  }
  if (![x, y, w, h].every((v) => Number.isFinite(v))) return undefined
  if (w <= 0 || h <= 0) return undefined
  const cx = Math.max(0, Math.min(1, x))
  const cy = Math.max(0, Math.min(1, y))
  const cw = Math.max(0.01, Math.min(1 - cx, w))
  const ch = Math.max(0.01, Math.min(1 - cy, h))
  return { x: cx, y: cy, width: cw, height: ch }
}

export interface BoxGeometry {
  x: number
  y: number
  width?: number
  height?: number
}

export function compareMangaBlocks(a: BoxGeometry, b: BoxGeometry): number {
  const aCenterY = a.y + (a.height ? a.height / 2 : 0)
  const bCenterY = b.y + (b.height ? b.height / 2 : 0)

  const yDiff = aCenterY - bCenterY

  // Координаты нормализованы в диапазоне 0.0 .. 1.0 (0.045 = 4.5% высоты страницы)
  if (Math.abs(yDiff) < 0.045) {
    const aCenterX = a.x + (a.width ? a.width / 2 : 0)
    const bCenterX = b.x + (b.width ? b.width / 2 : 0)
    // В манге читаем справа налево
    return bCenterX - aCenterX
  }

  // Иначе читаем сверху вниз
  return yDiff
}

export function findMangaInsertionIndex(blocks: TextBlock[], newBlock: TextBlock): number {
  if (blocks.length === 0) return 0

  let low = 0
  let high = blocks.length

  while (low < high) {
    const mid = (low + high) >>> 1
    if (compareMangaBlocks(blocks[mid], newBlock) < 0) {
      low = mid + 1
    } else {
      high = mid
    }
  }

  return low
}

export function insertBlockInMangaOrder(blocks: TextBlock[], newBlock: TextBlock): TextBlock[] {
  const index = findMangaInsertionIndex(blocks, newBlock)
  const next = [...blocks]
  next.splice(index, 0, newBlock)
  return next.map((b, i) => ({ ...b, orderIndex: i + 1 }))
}

export function sortBlocksMangaOrder(blocks: TextBlock[]): TextBlock[] {
  const sorted = [...blocks].sort(compareMangaBlocks)
  return sorted.map((b, i) => ({ ...b, orderIndex: i + 1 }))
}

export function mapDbBlockToTextBlock(dbBlock: any): TextBlock {
  // Фикс nullpx: если в базе значение NULL или не число, строго ставим undefined (режим Auto)
  const parsedFontSize =
    dbBlock.font_size !== null && dbBlock.font_size !== undefined && !Number.isNaN(Number(dbBlock.font_size))
      ? Number(dbBlock.font_size)
      : undefined
  const parsedOriginalFontSize =
    dbBlock.original_font_size !== null &&
    dbBlock.original_font_size !== undefined &&
    Number.isFinite(Number(dbBlock.original_font_size)) &&
    Number(dbBlock.original_font_size) > 0
      ? Number(dbBlock.original_font_size)
      : undefined
  const parsePadding = (raw: unknown): number | undefined => {
    if (raw === null || raw === undefined || raw === "") return undefined
    const num = Number(raw)
    return Number.isFinite(num) && num >= 0
      ? Math.min(MAX_BUBBLE_PADDING_BASE, num)
      : undefined
  }

  return {
    id: String(dbBlock.id),
    class_id: dbBlock.class_id ?? 0,
    x: Number(dbBlock.x) || 0,
    y: Number(dbBlock.y) || 0,
    width: Number(dbBlock.width) || 0,
    height: Number(dbBlock.height) || 0,
    rotation: Number(dbBlock.rotation) || 0,
    japText: dbBlock.jap_text || "",
    rusText: dbBlock.rus_text || "",
    speaker: dbBlock.speaker || "",
    orderIndex: Number(dbBlock.order_index) || 0,
    status: dbBlock.status || (dbBlock.rus_text ? "translated" : dbBlock.jap_text ? "ocr-done" : "new"),
    fontSize: parsedFontSize,
    originalFontSize: parsedOriginalFontSize,
    originalInkBox: parseOriginalInkBox(dbBlock.original_ink_box),
    fontFamily: dbBlock.font_family || "v_CCFaceFront",
    isBold: Boolean(dbBlock.is_bold),
    isItalic: Boolean(dbBlock.is_italic),
    isUppercase: Boolean(dbBlock.is_uppercase),
    hasStroke: Boolean(dbBlock.has_stroke),
    textColor:
      (normalizeTextColor(dbBlock.text_color) || "black") as TextColor,
    strokeColor:
      (normalizeTextColor(dbBlock.stroke_color) || undefined) as TextColor | undefined,
    shape: (dbBlock.shape || "rect") as BlockShape,
    paddingMode: normalizePaddingMode(dbBlock.padding_mode),
    paddingX: parsePadding(dbBlock.padding_x),
    paddingY: parsePadding(dbBlock.padding_y),
    minHyphens: dbBlock.min_hyphens !== undefined ? Boolean(dbBlock.min_hyphens) : true,
    hangingPunctuation:
      dbBlock.hanging_punctuation === undefined || dbBlock.hanging_punctuation === null
        ? true
        : Boolean(dbBlock.hanging_punctuation),
    textAlign: (
      dbBlock.text_align === "left" || dbBlock.text_align === "right"
        ? dbBlock.text_align
        : "center"
    ) as TextAlign,
    warp: normalizeTextWarp(dbBlock.warp),
  }
}
