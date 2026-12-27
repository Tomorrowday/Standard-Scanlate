// manga_ui/lib/typeset/text-antialiasing.ts
// Режимы сглаживания краёв текста (по аналогии с Adobe Photoshop):
// единые параметры для DOM-превью и запекания на Canvas.

import type { CSSProperties } from "react"
import type { TextAntialiasingMode } from "../types"
import { BASE_PAGE_HEIGHT } from "./layout/auto-font-size"

export const TEXT_ANTIALIASING_MODES: readonly TextAntialiasingMode[] = [
  "none",
  "sharp",
  "crisp",
  "strong",
  "smooth",
] as const

export const DEFAULT_TEXT_ANTIALIASING_MODE: TextAntialiasingMode = "crisp"

/** Порог альфа-канала для режима «Не показывать» (None). */
export const NONE_ALPHA_THRESHOLD = 128
/**
 * Показатель гаммы альфа-канала для режима «Чёткое» (Crisp).
 * Лёгкое утоньшение краёв компенсирует более плотный синтез браузера
 * относительно Photoshop при том же размере и сглаживании.
 */
export const CRISP_ALPHA_EXPONENT = 1.35
/** Показатель гаммы альфа-канала для режима «Резкое» (Sharp). */
export const SHARP_ALPHA_EXPONENT = 1.8
/** Базовый радиус размытия «Плавное» (Smooth) в px для страницы высотой 1200 px. */
export const SMOOTH_BLUR_BASE_PX = 0.8
/** Доля кегля, добавляемая к штриху в режиме «Насыщенное» (Strong). */
export const STRONG_THICKEN_RATIO = 0.03
/** Минимальная ширина дополнительного штриха для Strong, px. */
export const STRONG_MIN_STROKE_PX = 0.2

export const TEXT_ANTIALIASING_FILTER_IDS = {
  none: "scanlate-text-aa-none",
  crisp: "scanlate-text-aa-crisp",
  sharp: "scanlate-text-aa-sharp",
} as const

/** Приводит значение из настроек к одному из поддерживаемых режимов. */
export function normalizeTextAntialiasingMode(value: unknown): TextAntialiasingMode {
  const raw = typeof value === "string" ? value.trim().toLowerCase() : ""
  if ((TEXT_ANTIALIASING_MODES as readonly string[]).includes(raw)) {
    return raw as TextAntialiasingMode
  }
  return DEFAULT_TEXT_ANTIALIASING_MODE
}

/** Алиас для UI-настроек: некорректное значение откатывается к «Чёткое» (Crisp). */
export function clampTextAntialiasingMode(value: unknown): TextAntialiasingMode {
  return normalizeTextAntialiasingMode(value)
}

/** Радиус размытия для режима Smooth, масштабированный вместе со страницей. */
export function resolveTextAntialiasingBlurPx(
  mode: TextAntialiasingMode,
  pageHeight?: number
): number {
  if (normalizeTextAntialiasingMode(mode) !== "smooth") return 0
  const height =
    Number.isFinite(Number(pageHeight)) && Number(pageHeight) > 0
      ? Number(pageHeight)
      : BASE_PAGE_HEIGHT
  return SMOOTH_BLUR_BASE_PX * (height / BASE_PAGE_HEIGHT)
}

/** Ширина дополнительного штриха (lineWidth для canvas / -webkit-text-stroke) в Strong. */
export function resolveStrongStrokeWidthPx(fontSizePx: number): number {
  const fontSize = Number(fontSizePx)
  if (!Number.isFinite(fontSize) || fontSize <= 0) return 0
  return Math.max(STRONG_MIN_STROKE_PX, fontSize * STRONG_THICKEN_RATIO)
}

/** CSS-свойства для DOM-превью выбранного режима сглаживания. */
export function resolveTextAntialiasingCss(
  mode: TextAntialiasingMode,
  options: {
    fontSizePx: number
    pageHeightPx?: number
    textColor?: string
  }
): CSSProperties {
  const normalized = normalizeTextAntialiasingMode(mode)
  if (normalized === "none") {
    return {
      filter: `url(#${TEXT_ANTIALIASING_FILTER_IDS.none})`,
      WebkitFontSmoothing: "none",
    }
  }
  if (normalized === "crisp") {
    return {
      filter: `url(#${TEXT_ANTIALIASING_FILTER_IDS.crisp})`,
    }
  }
  if (normalized === "sharp") {
    return {
      filter: `url(#${TEXT_ANTIALIASING_FILTER_IDS.sharp})`,
    }
  }
  if (normalized === "strong") {
    return {
      WebkitTextStrokeWidth: `${resolveStrongStrokeWidthPx(options.fontSizePx).toFixed(2)}px`,
      WebkitTextStrokeColor: options.textColor || "currentColor",
    }
  }
  if (normalized === "smooth") {
    const blurPx = resolveTextAntialiasingBlurPx(normalized, options.pageHeightPx)
    return {
      filter: `blur(${blurPx.toFixed(2)}px)`,
      WebkitFontSmoothing: "antialiased",
    }
  }
  return {}
}

/** Преобразует одно значение альфа-канала (0..255) согласно режиму. */
export function transformTextAntialiasingAlpha(
  mode: TextAntialiasingMode,
  alpha: number
): number {
  const normalized = normalizeTextAntialiasingMode(mode)
  const a = Math.max(0, Math.min(255, Math.round(Number(alpha) || 0)))
  if (normalized === "none") {
    return a >= NONE_ALPHA_THRESHOLD ? 255 : 0
  }
  if (normalized === "crisp") {
    return Math.round(255 * Math.pow(a / 255, CRISP_ALPHA_EXPONENT))
  }
  if (normalized === "sharp") {
    return Math.round(255 * Math.pow(a / 255, SHARP_ALPHA_EXPONENT))
  }
  return a
}

/**
 * Постобработка альфа-канала текстового слоя Canvas для режимов None, Crisp и Sharp.
 * Strong и Smooth обрабатываются на этапе рисования/композитинга.
 */
export function applyTextAntialiasingToImageData(
  data: Uint8ClampedArray,
  mode: TextAntialiasingMode
): void {
  const normalized = normalizeTextAntialiasingMode(mode)
  if (normalized !== "none" && normalized !== "crisp" && normalized !== "sharp") return
  const lut = new Uint8ClampedArray(256)
  for (let i = 0; i < 256; i += 1) {
    lut[i] = transformTextAntialiasingAlpha(normalized, i)
  }
  for (let i = 3; i < data.length; i += 4) {
    data[i] = lut[data[i]]
  }
}
