import { describe, expect, it } from "vitest"

import {
  clamp01,
  clientToImagePoint,
  findMaskBoundsFromRgba,
  strokeSizePx,
} from "@/lib/brush-mask"

function rgbaFromAlpha(alpha: number[]): Uint8ClampedArray {
  const data = new Uint8ClampedArray(alpha.length * 4)
  alpha.forEach((value, index) => {
    data[index * 4] = 0
    data[index * 4 + 1] = 0
    data[index * 4 + 2] = 0
    data[index * 4 + 3] = value
  })
  return data
}

describe("brush mask helpers", () => {
  it("нормализует координаты курсора в координаты страницы", () => {
    const rect = { left: 100, top: 50, width: 400, height: 800 }
    expect(clientToImagePoint(300, 250, rect)).toEqual({ x: 0.5, y: 0.25 })
  })

  it("ограничивает координаты и размер кисти", () => {
    expect(clamp01(-1)).toBe(0)
    expect(clamp01(2)).toBe(1)
    expect(clamp01(Number.NaN)).toBe(0)
    expect(strokeSizePx({ size: 0.05 }, 1000)).toBe(50)
    expect(strokeSizePx({ size: 0 }, 1000)).toBe(1)
  })

  it("находит границы непрозрачной области", () => {
    const width = 4
    const height = 3
    const alpha = [
      0, 0, 0, 0,
      0, 255, 200, 0,
      0, 0, 0, 0,
    ]
    expect(findMaskBoundsFromRgba(rgbaFromAlpha(alpha), width, height)).toEqual({
      x: 1,
      y: 1,
      width: 2,
      height: 1,
    })
  })

  it("возвращает null, если маска полностью стёрта", () => {
    const data = rgbaFromAlpha([0, 10, 0, 127])
    expect(findMaskBoundsFromRgba(data, 2, 2, 127)).toBeNull()
  })
})
