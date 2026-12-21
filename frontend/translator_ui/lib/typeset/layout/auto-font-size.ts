// manga_ui/lib/typeset/layout/auto-font-size.ts
/**
 * Автоматический подбор базового кегля для режима Auto.
 *
 * Вместо оценки «по площади бабла» используем измеренный на бэкенде кегль
 * оригинального японского текста (`originalFontSize`, em в единицах страницы
 * 1200px). Чтобы русский текст визуально совпадал с оригиналом, кегль
 * подбирается под высоту заглавной буквы конкретного шрифта (canvas
 * measureText): видимая высота «Н» равна видимой высоте иероглифа оригинала.
 * Опционально авто-кегль масштабируется базовым кеглем тайтла.
 *
 * В baker.ts и bubble-display-lines.ts используется одна и та же функция,
 * поэтому превью и экспорт совпадают.
 */

import type { TextBlock } from "@/lib/types"
import { registerLayoutCacheClearer } from "./fonts-epoch"
import { resolveEffectiveFontFamily } from "../../font-registry"

export const BASE_PAGE_HEIGHT = 1200
export const DEFAULT_BASE_FONT_SIZE = 14
export const MIN_BUBBLE_FONT_SIZE = 8

// Доля em, которую занимает видимый контур иероглифа (как в бэкенде).
export const CJK_GLYPH_INK_RATIO = 0.88
// Запасное отношение высоты заглавной буквы к кеглю (если canvas недоступен).
export const DEFAULT_CAP_HEIGHT_RATIO = 0.75

export interface BubblePageMetrics {
  naturalW: number
  naturalH: number
}

const capRatioCache = new Map<string, number>()
let sharedMeasureCanvas: HTMLCanvasElement | null = null

// После догрузки шрифта метрики «Н» меняются — сбрасываем кэш.
registerLayoutCacheClearer(() => capRatioCache.clear())

/**
 * Высота заглавной буквы «Н» в долях кегля для конкретного шрифта/стиля.
 * Учитывает шрифты с разной высотой строчных/заглавных (например, рукописные).
 */
export function getFontCapHeightRatio(
  fontFamily?: string,
  isBold?: boolean,
  isItalic?: boolean
): number {
  const family = resolveEffectiveFontFamily(fontFamily || "v_CCFaceFront")
  const key = `${family}\u0000${isBold ? 1 : 0}\u0000${isItalic ? 1 : 0}`
  const cached = capRatioCache.get(key)
  if (cached !== undefined) return cached

  let ratio = DEFAULT_CAP_HEIGHT_RATIO
  if (typeof document !== "undefined") {
    try {
      if (!sharedMeasureCanvas) sharedMeasureCanvas = document.createElement("canvas")
      const ctx = sharedMeasureCanvas.getContext("2d")
      if (ctx) {
        ctx.save()
        ctx.font = `${isItalic ? "italic " : ""}${isBold ? "bold " : ""}100px '${family}', sans-serif`
        const metrics = ctx.measureText("Н")
        const ascent = Number(metrics.actualBoundingBoxAscent)
        const descent = Number(metrics.actualBoundingBoxDescent)
        ctx.restore()
        const height = ascent + descent
        if (Number.isFinite(height) && height > 20 && height < 160) {
          // Защита от битых/декоративных шрифтов с аномальными метриками.
          ratio = Math.min(1.1, Math.max(0.45, height / 100))
        }
      }
    } catch {
      ratio = DEFAULT_CAP_HEIGHT_RATIO
    }
  }

  capRatioCache.set(key, ratio)
  return ratio
}

function getOriginalFontSize(block: Pick<TextBlock, "originalFontSize">): number | null {
  const value = Number(block.originalFontSize)
  return Number.isFinite(value) && value > 0 ? value : null
}

/**
 * Базовый кегль Auto (в единицах страницы 1200px, до масштабирования на
 * реальную высоту скана).
 *  - есть замер оригинала: кегль под видимую высоту «Н» выбранного шрифта;
 *    при scaleWithBase умножается на defaultFontSize / 14;
 *  - нет замера (старые/ручные блоки): прежний базовый кегль тайтла.
 */
export function resolveAutoBaseFontSize(
  block: Pick<TextBlock, "originalFontSize" | "fontFamily" | "isBold" | "isItalic">,
  defaultFontSize: number,
  scaleWithBase: boolean = true
): number {
  const original = getOriginalFontSize(block)
  if (original !== null) {
    const capRatio = getFontCapHeightRatio(block.fontFamily, block.isBold, block.isItalic)
    const visualMatch = CJK_GLYPH_INK_RATIO / capRatio
    const baseScale = scaleWithBase ? defaultFontSize / DEFAULT_BASE_FONT_SIZE : 1
    return Math.max(MIN_BUBBLE_FONT_SIZE, original * visualMatch * baseScale)
  }
  return Math.max(MIN_BUBBLE_FONT_SIZE, defaultFontSize)
}

/**
 * Итоговый базовый кегль блока (целое число в единицах 1200px): ручной
 * fontSize или вычисленный Auto. Используется и в вёрстке, и в UI (+/-),
 * чтобы кнопки шагали именно от реального авто-размера.
 */
export function resolveBubbleBaseFontSize(
  block: Pick<
    TextBlock,
    "fontSize" | "originalFontSize" | "fontFamily" | "isBold" | "isItalic"
  >,
  defaultFontSize: number,
  scaleWithBase: boolean = true
): number {
  const manual = Number(block.fontSize)
  if (Number.isFinite(manual) && manual > 0) {
    return Math.max(MIN_BUBBLE_FONT_SIZE, manual)
  }
  return Math.max(
    MIN_BUBBLE_FONT_SIZE,
    Math.round(resolveAutoBaseFontSize(block, defaultFontSize, scaleWithBase))
  )
}

/**
 * Стартовый кегль в координатах оригинала (пикселях скана).
 *  - ручной fontSize: прежняя формула от высоты страницы;
 *  - Auto: измеренный оригинал, визуально подогнанный под шрифт (с учётом
 *    переключателя базового кегля), либо базовый кегль как fallback.
 */
export function resolveBubbleMasterFontSize(
  block: Pick<
    TextBlock,
    "fontSize" | "originalFontSize" | "fontFamily" | "isBold" | "isItalic"
  >,
  metrics: BubblePageMetrics,
  defaultFontSize: number,
  _boxWNorm?: number,
  _boxHNorm?: number,
  scaleWithBase: boolean = true
): number {
  const pageH = metrics.naturalH > 0 ? metrics.naturalH : BASE_PAGE_HEIGHT
  const base = resolveBubbleBaseFontSize(block, defaultFontSize, scaleWithBase)
  return Math.max(MIN_BUBBLE_FONT_SIZE, Math.round(base * (pageH / BASE_PAGE_HEIGHT)))
}
