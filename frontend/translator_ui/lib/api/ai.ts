// manga_ui/lib/api/ai.ts
/**
 * API-запросы к модулю распознавания OCR.
 *
 * runOcr(pageId, x, y, width, height, rotation?, blockId?, classId?)
 *   blockId — id блока в БД (чтобы бэкенд точно знал, какой блок распознаётся,
 *             даже если рамку подвинули вручную и ещё не сохранили);
 *   classId — класс блока (0..3), передаётся в OCR напрямую.
 * Возвращает текст и (если бэкенд смог) измеренный кегль оригинала.
 */

import { API_BASE_URL, handleApiResponse } from "./client"
import type { OriginalInkBox } from "../types"
import { parseOriginalInkBox } from "../typeset/mapping"

export interface OcrResult {
  text: string
  originalFontSize?: number
  originalInkBox?: OriginalInkBox
}

export async function runOcr(
  pageId: number,
  x: number,
  y: number,
  width: number,
  height: number,
  rotation: number = 0,
  blockId?: string,
  classId?: number
): Promise<OcrResult> {
  // Ошибка пробрасывается наверх: вызывающий код не должен записывать
  // заглушку «❌ Ошибка» в japText и в БД.
  const response = await fetch(`${API_BASE_URL}/api/ocr`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      page_id: pageId,
      x,
      y,
      width,
      height,
      rotation,
      block_id: blockId,
      class_id: classId,
    }),
  })
  const data = await handleApiResponse<{
    success: boolean
    text?: string
    original_font_size?: number | null
    original_ink_box?: string | number[] | null
    error?: string
  }>(response, "Ошибка сервера OCR")
  if (!data.success || data.text === undefined) {
    throw new Error(data.error || "Неизвестная ошибка OCR")
  }
  const rawOriginal = Number(data.original_font_size)
  return {
    text: data.text,
    originalFontSize:
      Number.isFinite(rawOriginal) && rawOriginal > 0 ? rawOriginal : undefined,
    originalInkBox: parseOriginalInkBox(data.original_ink_box),
  }
}
