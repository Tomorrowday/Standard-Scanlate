// manga_ui/lib/typeset/layout/hanging-punctuation.ts
/**
 * Висячая пунктуация (hanging punctuation) для центрирования строк.
 *
 * Знаки препинания в начале/конце строки и дефис переноса не должны
 * смещать визуальный центр текста: строка центрируется по «ядру» букв,
 * а пунктуация выступает за пределы центральной оси.
 */

import type { KerningMode } from "@/lib/types"
import { measureTextWidth } from "../kerning"
import { getKerningMode } from "../kerning-settings"

export const DEFAULT_HANGING_PUNCTUATION_ENABLED = true
export const DEFAULT_HANGING_PUNCTUATION_MAX_CHARS = 1
export const MIN_HANGING_PUNCTUATION_MAX_CHARS = 1
export const MAX_HANGING_PUNCTUATION_MAX_CHARS = 10

/** Максимум знаков подряд с одного края строки, которые выступают за ось. */
export function clampHangingPunctuationMaxChars(value: unknown): number {
  const num = typeof value === "number" ? value : Number(value)
  if (!Number.isFinite(num)) return DEFAULT_HANGING_PUNCTUATION_MAX_CHARS
  return Math.min(
    MAX_HANGING_PUNCTUATION_MAX_CHARS,
    Math.max(MIN_HANGING_PUNCTUATION_MAX_CHARS, Math.round(num))
  )
}

export interface HangingPunctuationOptions {
  /** Максимум знаков подряд с одного края (по умолчанию 1). */
  maxChars?: number
}

export interface HangingLineParts {
  leading: string
  core: string
  trailing: string
}

// Открывающие/ведущие знаки, которые висят слева от текста. Сюда входят также
// многоточие, прямые кавычки и прочие знаки, с которых может начинаться
// предложение или реплика: они тоже не должны смещать визуальный центр строки.
const LEADING_HANGING = new Set(
  Array.from("«„“‘\"'([{‹⟨〈《【［｛『「（［.,!?;:…‥。、！？，．：；·»”’)]}›⟩〉》】］｝』」）］-–—‐‑")
)
// Закрывающие/конечные знаки и дефис переноса — висят справа.
const TRAILING_HANGING = new Set(
  Array.from(".,!?;:…‥。、！？，．：；·»”’\"')]}›⟩〉》】］｝』」）］-–—‐‑")
)

/**
 * Разбивает строку на ведущую пунктуацию, смысловое ядро и хвостовую пунктуацию.
 * С одного края учитывается не больше `maxChars` знаков подряд.
 * Возвращает исходную строку целиком в core, если висячих знаков нет
 * (или если строка состоит только из знаков препинания).
 */
export function splitHangingPunctuation(
  line: string,
  options: HangingPunctuationOptions = {}
): HangingLineParts {
  if (!line) return { leading: "", core: "", trailing: "" }

  const maxChars = clampHangingPunctuationMaxChars(
    options.maxChars ?? DEFAULT_HANGING_PUNCTUATION_MAX_CHARS
  )

  let leadingRun = 0
  while (leadingRun < line.length && LEADING_HANGING.has(line[leadingRun])) {
    leadingRun += 1
  }

  let trailingRun = 0
  while (
    trailingRun < line.length - leadingRun &&
    TRAILING_HANGING.has(line[line.length - 1 - trailingRun])
  ) {
    trailingRun += 1
  }

  // Строка целиком из знаков препинания — не выносим всё «ядро» за ось.
  if (leadingRun + trailingRun >= line.length) {
    return { leading: "", core: line, trailing: "" }
  }

  let start = Math.min(leadingRun, maxChars)
  // Пробел после ведущего тире/кавычки тоже относится к висячей части.
  if (start > 0) {
    while (start < line.length && /\s/.test(line[start])) start += 1
  }

  let end = line.length - Math.min(trailingRun, maxChars)
  // Если в конце строки стоит тире после пробела («слово —»), пробел перед
  // ним относится к висячей части: иначе в DOM он схлопывается и тире
  // визуально прилипает к слову.
  const trailingPart = line.slice(end)
  if (
    trailingPart &&
    /^[\s]*[-–—‐‑]+$/.test(trailingPart) &&
    end > start
  ) {
    while (end > start && /\s/.test(line[end - 1])) end -= 1
  }

  if (start >= end) {
    return { leading: "", core: line, trailing: "" }
  }
  if (start === 0 && end === line.length) {
    return { leading: "", core: line, trailing: "" }
  }

  return {
    leading: line.slice(0, start),
    core: line.slice(start, end),
    trailing: line.slice(end),
  }
}

export interface HangingCenterShiftOptions extends HangingPunctuationOptions {
  /** Глобальное/локальное отключение висячей пунктуации для строки. */
  enabled?: boolean
  /** Режим кёрнинга для замеров ведущей/хвостовой пунктуации. */
  kerningMode?: KerningMode
}

/**
 * Смещение для центрирования строки с висячей пунктуацией.
 *
 * Рассчитано для canvas `textAlign = "center"`: рисуем строку в
 * `centerX + shift`, чтобы геометрический центр ядра совпал с centerX.
 */
export function resolveHangingCenterShift(
  ctx: Pick<CanvasRenderingContext2D, "measureText">,
  line: string,
  options: HangingCenterShiftOptions = {}
): number {
  if (options.enabled === false) return 0
  const { leading, trailing } = splitHangingPunctuation(line, {
    maxChars: options.maxChars,
  })
  if (!leading && !trailing) return 0
  const mode = options.kerningMode ?? getKerningMode()
  const leadingWidth = leading
    ? measureTextWidth(ctx as CanvasRenderingContext2D, leading, mode)
    : 0
  const trailingWidth = trailing
    ? measureTextWidth(ctx as CanvasRenderingContext2D, trailing, mode)
    : 0
  return (trailingWidth - leadingWidth) / 2
}
