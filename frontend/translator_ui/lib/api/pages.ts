// manga_ui/lib/api/pages.ts
/**
 * API-запросы операций со страницами манги, баблами, клином и экспортом.
 * Реализация запросов для страниц, баблов, пошагового отката клина и взаимодействия с бэкендом.
 */

import type { PageItem, TextBlock } from "../types"
import { API_BASE_URL, handleApiResponse } from "./client"
import { normalizeTextColor } from "../typeset/text-color"
import { serializeTextWarp } from "../typeset/warp"

/** Payload одного бабла для POST /api/pages/{id}/blocks. */
export interface PageBlockPayload {
  id: string
  class_id?: number
  x: number
  y: number
  width: number
  height: number
  rotation?: number
  jap_text: string
  rus_text: string
  speaker?: string
  order_index?: number
  font_size?: number
  original_font_size?: number
  original_ink_box?: string
  font_family?: string
  is_bold?: boolean
  is_italic?: boolean
  is_uppercase?: boolean
  has_stroke?: boolean
  text_color?: string
  stroke_color?: string
  shape?: string
  padding_mode?: string
  padding_x?: number | null
  padding_y?: number | null
  min_hyphens?: boolean
  hanging_punctuation?: boolean
  text_align?: "left" | "center" | "right"
  warp?: string
  status: string
}

/** Единое преобразование TextBlock → payload (используется обычным и keepalive-сохранением). */
export function toPageBlocksPayload(blocks: TextBlock[]): PageBlockPayload[] {
  return blocks.map((b) => ({
    id: b.id,
    class_id: b.class_id ?? 0,
    x: b.x,
    y: b.y,
    width: b.width,
    height: b.height,
    rotation: b.rotation || 0,
    jap_text: b.japText,
    rus_text: b.rusText,
    speaker: b.speaker || "",
    order_index: b.orderIndex || 0,
    font_size: b.fontSize !== undefined && b.fontSize !== null ? Number(b.fontSize) : undefined,
    original_font_size:
      b.originalFontSize !== undefined && b.originalFontSize !== null && Number.isFinite(Number(b.originalFontSize))
        ? Number(b.originalFontSize)
        : undefined,
    original_ink_box: b.originalInkBox
      ? JSON.stringify([
          b.originalInkBox.x,
          b.originalInkBox.y,
          b.originalInkBox.width,
          b.originalInkBox.height,
        ])
      : undefined,
    font_family: b.fontFamily || "v_CCFaceFront",
    is_bold: Boolean(b.isBold),
    is_italic: Boolean(b.isItalic),
    is_uppercase: Boolean(b.isUppercase),
    has_stroke: Boolean(b.hasStroke),
    text_color: normalizeTextColor(b.textColor) || "black",
    stroke_color: normalizeTextColor(b.strokeColor) || "",
    shape: b.shape || "rect",
    padding_mode: b.paddingMode || "auto",
    padding_x:
      b.paddingX !== undefined && b.paddingX !== null && Number.isFinite(Number(b.paddingX))
        ? Number(b.paddingX)
        : null,
    padding_y:
      b.paddingY !== undefined && b.paddingY !== null && Number.isFinite(Number(b.paddingY))
        ? Number(b.paddingY)
        : null,
    min_hyphens: b.minHyphens !== undefined ? Boolean(b.minHyphens) : true,
    hanging_punctuation: b.hangingPunctuation !== undefined ? Boolean(b.hangingPunctuation) : true,
    text_align: b.textAlign === "left" || b.textAlign === "right" ? b.textAlign : "center",
    // "" — явный сброс деформации; JSON — записать.
    warp: serializeTextWarp(b.warp ?? null),
    status: b.status,
  }))
}

function pageImageUrl(
  pageId: number,
  suffix: "image" | "clean-image",
  version?: string | number | null,
  cacheBuster?: string | number | null
): string {
  const params = new URLSearchParams()
  if (version !== undefined && version !== null && String(version) !== "") {
    params.set("v", String(version))
  }
  if (cacheBuster !== undefined && cacheBuster !== null && String(cacheBuster) !== "") {
    params.set("t", String(cacheBuster))
  }
  const query = params.toString()
  return `${API_BASE_URL}/api/pages/${pageId}/${suffix}${query ? `?${query}` : ""}`
}

export function getPageImageUrl(
  pageId: number,
  version?: string | number | null,
  cacheBuster?: string | number | null
): string {
  return pageImageUrl(pageId, "image", version, cacheBuster)
}

export function getPageCleanImageUrl(
  pageId: number,
  version?: string | number | null,
  cacheBuster?: string | number | null
): string {
  return pageImageUrl(pageId, "clean-image", version, cacheBuster)
}

export async function releaseVram() {
  try {
    const res = await fetch(`${API_BASE_URL}/api/pages/release-vram`, {
      method: "POST",
    })
    return await handleApiResponse<any>(res, "Ошибка очистки VRAM")
  } catch (error) {
    console.warn("Не удалось очистить VRAM:", error)
  }
}

export async function preloadAllModels(): Promise<{
  success: boolean
  loaded?: string[]
  errors?: Record<string, string>
  vram_before_mb?: number
  vram_after_mb?: number
  error?: string
}> {
  const res = await fetch(`${API_BASE_URL}/api/pages/preload-models`, {
    method: "POST",
  })
  return await handleApiResponse(res, "Ошибка загрузки моделей")
}

export async function unloadAllModels(): Promise<{
  success: boolean
  vram_before_mb?: number
  vram_after_mb?: number
  freed_mb?: number
  error?: string
}> {
  const res = await fetch(`${API_BASE_URL}/api/pages/unload-models`, {
    method: "POST",
  })
  return await handleApiResponse(res, "Ошибка выгрузки моделей")
}

export async function getPageDetails(pageId: number, cleanupBackups = true): Promise<PageItem | null> {
  try {
    const query = cleanupBackups ? "" : "?cleanup_backups=false"
    const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}${query}`)
    const data = await res.json()
    return data.success ? data.page : null
  } catch {
    return null
  }
}

export async function getPageSpeakers(pageId: number): Promise<string[]> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/speakers`)
    const data = await res.json()
    return data.speakers || []
  } catch {
    return []
  }
}

export async function runPageAutoDetect(pageId: number, conf?: number, autoOval?: boolean) {
  const params = new URLSearchParams()
  if (conf !== undefined) params.append("conf", String(conf))
  if (autoOval !== undefined) params.append("auto_oval", String(autoOval))
  const query = params.toString() ? `?${params.toString()}` : ""

  const response = await fetch(`${API_BASE_URL}/api/pages/${pageId}/detect${query}`, {
    method: "POST",
  })
  // Реальный сбой — исключение (architecture-decisions.md §16), а не
  // success: false с HTTP 200: иначе UI помечает упавшую страницу как detected.
  return await handleApiResponse<any>(response, "Ошибка сервера детекции")
}

export async function getPageBlocks(pageId: number) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/blocks`)
  const data = await handleApiResponse<any>(res, "Ошибка получения баблов")
  if (!data.success) throw new Error(data.error)
  return data.blocks
}

export async function savePageBlocks(pageId: number, blocks: PageBlockPayload[]) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/blocks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ blocks }),
  })
  return await handleApiResponse<any>(res, "Ошибка сохранения баблов")
}

/**
 * Best-effort сохранение при закрытии вкладки через `keepalive`.
 * Браузер ограничивает тело ~64 КБ, поэтому крупные страницы не отправляем
 * (остаётся только предупреждение beforeunload).
 */
export function savePageBlocksKeepalive(pageId: number, blocks: PageBlockPayload[]): void {
  try {
    const body = JSON.stringify({ blocks })
    if (new Blob([body]).size > 64 * 1024) {
      console.warn("Keepalive-сохранение пропущено: payload больше 64 КБ")
      return
    }
    void fetch(`${API_BASE_URL}/api/pages/${pageId}/blocks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    }).catch((e) => console.warn("Keepalive-сохранение не удалось:", e))
  } catch (e) {
    console.warn("Keepalive-сохранение не удалось:", e)
  }
}

export async function runCleanPage(pageId: number, mode: "auto" | "lama" | "white" = "auto") {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/clean?mode=${mode}`, {
    method: "POST",
  })
  return await handleApiResponse<any>(res, "Ошибка клина страницы")
}

export async function revertCleanPage(pageId: number) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/clean`, {
    method: "DELETE",
  })
  return await handleApiResponse<any>(res, "Ошибка отката клина")
}

export async function undoLastCleanStep(pageId: number) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/undo-clean`, {
    method: "POST",
  })
  return await handleApiResponse<any>(res, "Ошибка отката последнего шага клина")
}

export async function runSpotClean(
  pageId: number,
  rect: { x: number; y: number; width: number; height: number; rotation?: number; shape?: string; class_id?: number },
  method: "auto" | "lama" | "white" | "lama_box" = "auto"
) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/clean-spot`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      x: rect.x,
      y: rect.y,
      width: rect.width,
      height: rect.height,
      rotation: rect.rotation || 0.0,
      shape: rect.shape || "rect",
      class_id: rect.class_id ?? 0,
      method,
    }),
  })
  return await handleApiResponse<any>(res, "Ошибка точечного клина")
}

export async function saveTranslatedPage(pageId: number, imageBlob: Blob) {
  const formData = new FormData()
  formData.append("file", imageBlob, "translated.png")

  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/save-translated`, {
    method: "POST",
    body: formData,
  })
  return await handleApiResponse<any>(res, "Ошибка запекания страницы")
}

/** Bounding box мазка кисти в пикселях оригинального изображения. */
export interface BrushMaskRect {
  x: number
  y: number
  width: number
  height: number
}

export async function runBrushClean(
  pageId: number,
  maskBase64: string,
  mode: "lama" | "white" | "black" = "lama",
  maskRect?: BrushMaskRect
) {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/clean-brush`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mask_base64: maskBase64,
      mode,
      mask_rect: maskRect,
    }),
  })
  return await handleApiResponse<any>(res, "Ошибка кисти восстановления")
}

export interface BrushUnetBlockRect {
  x: number
  y: number
  width: number
  height: number
  rotation?: number
}

export interface BrushUnetMaskResult {
  success: boolean
  empty?: boolean
  blocks_total?: number
  mask_base64: string | null
  mask_rect: BrushMaskRect | null
}

/** Строит U-Net-маску текста по блокам страницы (страница не изменяется). */
export async function runBrushUnetMask(
  pageId: number,
  blocks: BrushUnetBlockRect[]
): Promise<BrushUnetMaskResult> {
  const res = await fetch(`${API_BASE_URL}/api/pages/${pageId}/brush-unet-mask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ blocks }),
  })
  return await handleApiResponse<BrushUnetMaskResult>(res, "Ошибка U-Net-маски")
}
