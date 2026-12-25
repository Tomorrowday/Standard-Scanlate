// manga_ui/lib/typeset/layout/bubble-padding.ts
/**
 * Внутренняя зона текста для баблов и мыслей (классы 0/1).
 *
 * Отступ задаётся в процентах от размеров бабла (отдельно по ширине и высоте,
 * с каждой стороны) и не зависит от разрешения скана. Для овала внутренняя
 * зона — эллипс, уменьшенный на тот же процент: допустимая ширина строк
 * плавно сужается к верхнему и нижнему полюсам.
 *
 * Для Free Text и SFX (классы 2/3) бабловый отступ не применяется —
 * это отдельные случаи с прежней фиксированной рамкой.
 */

import type { OriginalInkBox, PaddingMode } from "@/lib/types"

/** Старые значения из БД/настроек (совместимость API). */
export type PaddingModeInput = PaddingMode | "safe" | "fit" | string | null | undefined

// Значение в процентах от соответствующей стороны бабла (с каждой стороны).
export const DEFAULT_BUBBLE_PADDING_BASE = 4
export const MIN_BUBBLE_PADDING_BASE = 0
// До 45% с каждой стороны: внутренняя зона остаётся не меньше 10% стороны
// бабла и не схлопывается в точку/линию.
export const MAX_BUBBLE_PADDING_BASE = 45

// Прежние фиксированные коэффициенты для Free Text / SFX.
const LEGACY_WIDTH_RATIO = 0.90
const LEGACY_HEIGHT_RATIO = 0.95

export function normalizePaddingMode(value: PaddingModeInput): PaddingMode {
  if (value === "tight" || value === "fit") return "tight"
  if (value === "loose") return "loose"
  return "auto"
}

export function clampBubblePaddingBase(value: unknown): number {
  const num = Number(value)
  if (!Number.isFinite(num)) return DEFAULT_BUBBLE_PADDING_BASE
  return Math.round(
    Math.max(MIN_BUBBLE_PADDING_BASE, Math.min(MAX_BUBBLE_PADDING_BASE, num)) * 2
  ) / 2
}

export function isBubbleClass(classId?: number | null): boolean {
  return classId === undefined || classId === null || classId === 0 || classId === 1
}

/**
 * Небольшой запас вокруг измеренного bbox штрихов оригинала (в процентных
 * пунктах с каждой стороны): внутренняя зона чуть просторнее исходного текста,
 * чтобы новые буквы не упирались в её границу.
 */
export const ORIGINAL_INK_PADDING_SAFETY = 1.5
/** Слишком маленький bbox считаем шумом замера и откатываемся к глобальному. */
export const MIN_ORIGINAL_INK_FRACTION = 0.04

/**
 * Минимальный авто-отступ от внешней рамки бабла (в % с каждой стороны):
 * внутренняя зона не должна упираться в контур бабла даже если оригинальный
 * текст занимал его почти целиком.
 */
export const MIN_AUTO_BUBBLE_PADDING_BASE = 8

/**
 * Целевая минимальная пропорция внутренней рамки (ширина / высота в долях
 * рамки бабла). Слишком узкую вертикальную зону (типичный вертикальный
 * японский текст) расширяем до квадратной с сохранением площади — иначе
 * русский перевод зажимается в узкую колонку.
 */
export const TARGET_INNER_FRAME_ASPECT = 1.0

/**
 * Отступы по bbox оригинального текста внутри бабла (original_ink_box — доли
 * рамки 0..1). Модель симметричная: сначала получаем внутреннюю зону по
 * площади оригинала, затем нормализуем слишком узкую пропорцию с сохранением
 * площади и оставляем гарантированный зазор от внешней рамки.
 */
export function deriveBubblePaddingFromInkBox(
  inkBox?: OriginalInkBox | null
): { x: number; y: number } | null {
  if (!inkBox) return null
  const w = Number(inkBox.width)
  const h = Number(inkBox.height)
  if (!Number.isFinite(w) || !Number.isFinite(h)) return null
  if (w < MIN_ORIGINAL_INK_FRACTION || h < MIN_ORIGINAL_INK_FRACTION) return null
  if (w > 1 || h > 1) return null

  const safety = ORIGINAL_INK_PADDING_SAFETY / 100
  let innerW = Math.min(1, w + safety * 2)
  let innerH = Math.min(1, h + safety * 2)

  // Узкую вертикальную зону делаем более квадратной, сохраняя площадь.
  if (innerW / innerH < TARGET_INNER_FRAME_ASPECT) {
    const area = innerW * innerH
    innerW = Math.sqrt(area * TARGET_INNER_FRAME_ASPECT)
    innerH = Math.sqrt(area / TARGET_INNER_FRAME_ASPECT)
  }

  // Гарантированный зазор от внешней рамки бабла.
  const maxInner = Math.max(0.05, 1 - (2 * MIN_AUTO_BUBBLE_PADDING_BASE) / 100)
  innerW = Math.min(maxInner, innerW)
  innerH = Math.min(maxInner, innerH)

  return {
    x: clampBubblePaddingBase((1 - innerW) * 50),
    y: clampBubblePaddingBase((1 - innerH) * 50),
  }
}

export type BubblePaddingOrigin = "custom" | "original" | "global"

export interface BubblePaddingBlockInput {
  paddingX?: number | null
  paddingY?: number | null
  originalInkBox?: OriginalInkBox | null
  class_id?: number | null
}

export interface ResolvedBubblePadding {
  x: number
  y: number
  originX: BubblePaddingOrigin
  originY: BubblePaddingOrigin
}

/**
 * Итоговый отступ по каждой оси: ручной отступ блока → авто по bbox оригинала
 * (только для баблов/мыслей) → глобальный из настроек.
 */
export function resolveBubblePaddingValues(
  block: BubblePaddingBlockInput | null | undefined,
  globalX: number = DEFAULT_BUBBLE_PADDING_BASE,
  globalY: number = globalX
): ResolvedBubblePadding {
  const gx = clampBubblePaddingBase(globalX)
  const gy = clampBubblePaddingBase(globalY)
  const hasCustomX = block?.paddingX !== undefined && block?.paddingX !== null
  const hasCustomY = block?.paddingY !== undefined && block?.paddingY !== null
  const original = isBubbleClass(block?.class_id)
    ? deriveBubblePaddingFromInkBox(block?.originalInkBox)
    : null

  return {
    x: hasCustomX
      ? clampBubblePaddingBase(block?.paddingX)
      : original
        ? original.x
        : gx,
    y: hasCustomY
      ? clampBubblePaddingBase(block?.paddingY)
      : original
        ? original.y
        : gy,
    originX: hasCustomX ? "custom" : original ? "original" : "global",
    originY: hasCustomY ? "custom" : original ? "original" : "global",
  }
}

/** Направление перетаскиваемой стороны/угла внутренней зоны: -1 — лево/верх, +1 — право/низ, 0 — ось не меняется. */
export type BubblePaddingDragSign = -1 | 0 | 1

export interface BubblePaddingDragParams {
  startPaddingX: number
  startPaddingY: number
  /** Смещение курсора вдоль локальных осей бабла в долях его ширины/высоты. */
  localFractionX: number
  localFractionY: number
  signX: BubblePaddingDragSign
  signY: BubblePaddingDragSign
}

/**
 * Пересчитывает отступы при перетаскивании стороны/угла синей внутренней зоны.
 * Отступ симметричный (с каждой стороны), поэтому перетаскивание правой стороны
 * на dx меняет paddingX на -dx/ширина_бабла (в процентных пунктах).
 */
export function resolvePaddingFromDrag({
  startPaddingX,
  startPaddingY,
  localFractionX,
  localFractionY,
  signX,
  signY,
}: BubblePaddingDragParams): BubblePaddingSettingsLike {
  const nextX =
    signX === 0
      ? clampBubblePaddingBase(startPaddingX)
      : clampBubblePaddingBase(startPaddingX - signX * localFractionX * 100)
  const nextY =
    signY === 0
      ? clampBubblePaddingBase(startPaddingY)
      : clampBubblePaddingBase(startPaddingY - signY * localFractionY * 100)
  return { x: nextX, y: nextY }
}

export interface BubblePaddingSettingsLike {
  x: number
  y: number
}

export interface BubbleTextFrame {
  innerW: number
  innerH: number
  /** Полуоси внутреннего эллипса для плавного расчёта ширины строк. */
  ellipseRx: number
  ellipseRy: number
  insetX: number
  insetY: number
  centerX: number
  centerY: number
  isBubble: boolean
  paddingPx: number
}

export function resolveBubbleTextFrame(
  boxW: number,
  boxH: number,
  shape: "rect" | "ellipse",
  classId: number | null | undefined,
  paddingXBase: number = DEFAULT_BUBBLE_PADDING_BASE,
  paddingYBase: number = paddingXBase
): BubbleTextFrame {
  const safeW = Math.max(1, boxW)
  const safeH = Math.max(1, boxH)
  const isBubble = isBubbleClass(classId)

  if (!isBubble) {
    const innerW = Math.max(1, safeW * LEGACY_WIDTH_RATIO)
    const innerH = Math.max(1, safeH * LEGACY_HEIGHT_RATIO)
    return {
      innerW,
      innerH,
      ellipseRx: Math.max(0.5, (safeW / 2) * LEGACY_WIDTH_RATIO),
      ellipseRy: Math.max(0.5, (safeH / 2) * LEGACY_WIDTH_RATIO),
      insetX: (safeW - innerW) / 2,
      insetY: (safeH - innerH) / 2,
      centerX: safeW / 2,
      centerY: safeH / 2,
      isBubble: false,
      paddingPx: 0,
    }
  }

  // Отступ — доля стороны бабла с каждой стороны (макс. 45% → 90% на ось).
  const insetX = safeW * (clampBubblePaddingBase(paddingXBase) / 100)
  const insetY = safeH * (clampBubblePaddingBase(paddingYBase) / 100)
  const innerW = Math.max(1, safeW - 2 * insetX)
  const innerH = Math.max(1, safeH - 2 * insetY)

  return {
    innerW,
    innerH,
    ellipseRx: innerW / 2,
    ellipseRy: innerH / 2,
    insetX,
    insetY,
    centerX: safeW / 2,
    centerY: safeH / 2,
    isBubble: true,
    paddingPx: insetX,
  }
}
