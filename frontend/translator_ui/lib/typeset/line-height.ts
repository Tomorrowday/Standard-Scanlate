// manga_ui/lib/typeset/line-height.ts
// Глобальный межстрочный интервал (множитель кегля): единый для превью и запекания.

export const DEFAULT_LINE_HEIGHT_RATIO = 1.15
export const MIN_LINE_HEIGHT_RATIO = 0.8
export const MAX_LINE_HEIGHT_RATIO = 2.0

/** Приводит множитель межстрочного интервала к допустимому диапазону. */
export function clampLineHeightRatio(value: unknown): number {
  const n = Number(value)
  if (!Number.isFinite(n) || n <= 0) return DEFAULT_LINE_HEIGHT_RATIO
  const clamped = Math.min(MAX_LINE_HEIGHT_RATIO, Math.max(MIN_LINE_HEIGHT_RATIO, n))
  return Math.round(clamped * 100) / 100
}

/** Высота строки в пикселях для заданного кегля. */
export function resolveLineHeightPx(fontSizePx: number, ratio: unknown): number {
  const size = Number.isFinite(Number(fontSizePx)) ? Math.max(1, Number(fontSizePx)) : 1
  return Math.max(1, Math.round(size * clampLineHeightRatio(ratio)))
}
