// manga_ui/lib/typeset/free-text-reshape.ts
// Чистая геометрия авто-переориентации Free-Text (класс 2) после перевода.
// Формула 1:1 повторяет Python-версию services/page_service_ops/free_text_reshape.py.

import type { PageImageMetrics } from "./page-image-metrics"

export const DEFAULT_FREE_TEXT_ASPECT_RATIO = 1.5
export const MIN_FREE_TEXT_ASPECT_RATIO = 1.0
export const MAX_FREE_TEXT_ASPECT_RATIO = 3.0

export interface ReshapeBoxGeometry {
  x: number
  y: number
  width: number
  height: number
}

export function clampFreeTextAspectRatio(value?: number | null): number {
  const ratio =
    typeof value === "number" && Number.isFinite(value) ? value : DEFAULT_FREE_TEXT_ASPECT_RATIO
  return Math.min(MAX_FREE_TEXT_ASPECT_RATIO, Math.max(MIN_FREE_TEXT_ASPECT_RATIO, ratio))
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

/**
 * Пересчитывает вытянутую вертикальную рамку в горизонтальную с сохранением
 * площади и центра. Возвращает новую геометрию или null, если рамку трогать
 * не нужно (уже горизонтальная/квадратная).
 */
export function reshapeFreeTextBox(
  box: ReshapeBoxGeometry,
  metrics: PageImageMetrics,
  targetRatio: number = DEFAULT_FREE_TEXT_ASPECT_RATIO
): ReshapeBoxGeometry | null {
  const imgW = metrics.naturalW
  const imgH = metrics.naturalH
  if (!(imgW > 0) || !(imgH > 0)) return null

  const bw = box.width * imgW
  const bh = box.height * imgH
  if (!(bw > 0) || !(bh > 0)) return null
  if (bw / bh >= 1.0) return null

  const ratio = clampFreeTextAspectRatio(targetRatio)

  const cx = (box.x + box.width / 2) * imgW
  const cy = (box.y + box.height / 2) * imgH
  const area = bw * bh

  let newBw = Math.sqrt(area * ratio)
  let newBh = Math.sqrt(area / ratio)

  // Предохранители от слишком мелких или гигантских рамок.
  const maxBw = imgW * 0.48
  const maxBh = imgH * 0.45
  if (newBw > maxBw) {
    newBw = maxBw
    newBh = Math.min(maxBh, area / newBw)
  }
  newBw = Math.max(Math.min(64.0, imgW), Math.min(maxBw, newBw))
  newBh = Math.max(Math.min(36.0, imgH), Math.min(maxBh, newBh))

  const newW = Math.min(1.0, newBw / imgW)
  const newH = Math.min(1.0, newBh / imgH)
  const newX = clamp(cx / imgW - newW / 2, 0.0, Math.max(0.0, 1.0 - newW))
  const newY = clamp(cy / imgH - newH / 2, 0.0, Math.max(0.0, 1.0 - newH))

  return { x: newX, y: newY, width: newW, height: newH }
}
