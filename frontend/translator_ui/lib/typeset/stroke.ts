// manga_ui/lib/typeset/stroke.ts
// Обводка текста: единая толщина (в px базовой страницы 1200px) для превью и запекания.

import { BASE_PAGE_HEIGHT } from "./layout/auto-font-size"

export const DEFAULT_STROKE_WIDTH = 2
export const MIN_STROKE_WIDTH = 0.5
export const MAX_STROKE_WIDTH = 10

/** Приводит толщину обводки из настроек к допустимому диапазону. */
export function clampStrokeWidth(value: unknown): number {
  const n = Number(value)
  if (!Number.isFinite(n)) return DEFAULT_STROKE_WIDTH
  return Math.min(MAX_STROKE_WIDTH, Math.max(MIN_STROKE_WIDTH, n))
}

/**
 * Видимая толщина обводки в пикселях страницы заданной высоты.
 * Масштабируется так же, как кегль (единицы базовой страницы 1200px).
 */
export function resolveStrokeWidthPx(
  strokeWidth: unknown,
  pageHeight: number | undefined
): number {
  const height =
    Number.isFinite(Number(pageHeight)) && Number(pageHeight) > 0
      ? Number(pageHeight)
      : BASE_PAGE_HEIGHT
  return clampStrokeWidth(strokeWidth) * (height / BASE_PAGE_HEIGHT)
}

/**
 * lineWidth для Canvas strokeText: штрих центрируется по контуру глифа,
 * поэтому для видимой наружу толщины T нужна ширина 2T.
 */
export function resolveCanvasStrokeLineWidth(
  strokeWidth: unknown,
  canvasHeight: number | undefined
): number {
  return resolveStrokeWidthPx(strokeWidth, canvasHeight) * 2
}

/** CSS text-shadow, имитирующий обводку заданной видимой толщины. */
export function buildTextStrokeShadow(thicknessPx: number, color: string): string {
  const r = Number.isFinite(thicknessPx) ? Math.max(0, thicknessPx) : 0
  const directions: Array<[number, number]> = [
    [-1, -1],
    [1, -1],
    [-1, 1],
    [1, 1],
    [0, -1],
    [0, 1],
    [-1, 0],
    [1, 0],
  ]
  return directions
    .map(([dx, dy]) => `${(dx * r).toFixed(2)}px ${(dy * r).toFixed(2)}px 0 ${color}`)
    .join(", ")
}
