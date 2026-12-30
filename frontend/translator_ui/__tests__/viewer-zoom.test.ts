import { describe, expect, it } from "vitest"

import {
  MAX_VIEWER_ZOOM,
  MIN_VIEWER_ZOOM,
  anchorUnderPoint,
  clampViewerZoom,
  scrollDeltaForAnchor,
  stepViewerZoom,
  zoomForWheelDelta,
} from "@/lib/viewer-zoom"

describe("viewer zoom helpers", () => {
  it("ограничивает масштаб допустимым диапазоном", () => {
    expect(clampViewerZoom(0.1)).toBe(MIN_VIEWER_ZOOM)
    expect(clampViewerZoom(10)).toBe(MAX_VIEWER_ZOOM)
    expect(clampViewerZoom(Number.NaN)).toBe(1)
  })

  it("увеличивает при колесе вверх и уменьшает при колесе вниз", () => {
    expect(zoomForWheelDelta(1, -100)).toBeGreaterThan(1)
    expect(zoomForWheelDelta(1, 100)).toBeLessThan(1)
    expect(zoomForWheelDelta(1, 0)).toBe(1)
  })

  it("не выходит за пределы диапазона при шаге кнопками", () => {
    expect(stepViewerZoom(MAX_VIEWER_ZOOM, 1)).toBe(MAX_VIEWER_ZOOM)
    expect(stepViewerZoom(MIN_VIEWER_ZOOM, -1)).toBe(MIN_VIEWER_ZOOM)
    expect(stepViewerZoom(1, 1)).toBeCloseTo(1.1)
  })

  it("вычисляет нормализованную точку под курсором", () => {
    const anchor = anchorUnderPoint(
      { left: 100, top: 50, width: 400, height: 800 },
      300,
      250
    )
    expect(anchor).toEqual({ nx: 0.5, ny: 0.25, clientX: 300, clientY: 250 })
  })

  it("возвращает сдвиг scroll, удерживающий точку под курсором", () => {
    const anchor = anchorUnderPoint(
      { left: 100, top: 50, width: 400, height: 800 },
      300,
      250
    )
    // Страница увеличилась вдвое от того же левого верхнего угла.
    const delta = scrollDeltaForAnchor(
      { left: 100, top: 50, width: 800, height: 1600 },
      anchor
    )
    expect(delta).toEqual({ left: 200, top: 200 })
  })

  it("при нулевом размере изображения использует центр", () => {
    expect(
      anchorUnderPoint({ left: 0, top: 0, width: 0, height: 0 }, 10, 20)
    ).toEqual({ nx: 0.5, ny: 0.5, clientX: 10, clientY: 20 })
  })
})
