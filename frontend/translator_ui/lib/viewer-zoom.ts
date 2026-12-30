// manga_ui/lib/viewer-zoom.ts
/**
 * Чистые помощники масштабирования вьювера скана.
 *
 * Масштаб 1 соответствует режиму «по ширине окна». Зум меняется вокруг
 * выбранной точки (обычно курсора), поэтому после пересчёта ширины страницы
 * нужно скорректировать scroll контейнера так, чтобы эта точка осталась
 * под тем же экранным пикселем.
 */

export const MIN_VIEWER_ZOOM = 0.5
export const MAX_VIEWER_ZOOM = 4
export const VIEWER_ZOOM_STEP = 1.1

export interface ViewportAnchor {
  /** Доля ширины изображения под курсором (может быть вне 0..1 у края). */
  nx: number
  /** Доля высоты изображения под курсором. */
  ny: number
  /** Экранные координаты точки, которую нужно удержать на месте. */
  clientX: number
  clientY: number
}

export interface ScrollDelta {
  left: number
  top: number
}

export function clampViewerZoom(zoom: number): number {
  if (!Number.isFinite(zoom)) return 1
  return Math.min(MAX_VIEWER_ZOOM, Math.max(MIN_VIEWER_ZOOM, zoom))
}

/** Масштаб после одного события колеса мыши (deltaY < 0 — приближение). */
export function zoomForWheelDelta(currentZoom: number, deltaY: number): number {
  const current = clampViewerZoom(currentZoom)
  if (!Number.isFinite(deltaY) || deltaY === 0) return current
  // Экспонента даёт плавный зум и для дискретного колеса, и для тачпада.
  // Ограничение на один шаг защищает от «прыжка» при огромном deltaY.
  const factor = Math.min(1.33, Math.max(0.75, Math.exp(-deltaY * 0.001)))
  return clampViewerZoom(current * factor)
}

export function stepViewerZoom(currentZoom: number, direction: 1 | -1): number {
  const current = clampViewerZoom(currentZoom)
  return clampViewerZoom(current * (direction > 0 ? VIEWER_ZOOM_STEP : 1 / VIEWER_ZOOM_STEP))
}

export function anchorUnderPoint(
  imageRect: { left: number; top: number; width: number; height: number },
  clientX: number,
  clientY: number
): ViewportAnchor {
  if (imageRect.width <= 0 || imageRect.height <= 0) {
    return { nx: 0.5, ny: 0.5, clientX, clientY }
  }
  return {
    nx: (clientX - imageRect.left) / imageRect.width,
    ny: (clientY - imageRect.top) / imageRect.height,
    clientX,
    clientY,
  }
}

/**
 * На сколько сдвинуть scroll контейнера после того, как ширина страницы
 * изменилась, чтобы точка anchor осталась под тем же экранным пикселем.
 */
export function scrollDeltaForAnchor(
  imageRect: { left: number; top: number; width: number; height: number },
  anchor: ViewportAnchor
): ScrollDelta {
  const targetX = imageRect.left + anchor.nx * imageRect.width
  const targetY = imageRect.top + anchor.ny * imageRect.height
  return {
    left: targetX - anchor.clientX,
    top: targetY - anchor.clientY,
  }
}
