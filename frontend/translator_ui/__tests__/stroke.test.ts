// manga_ui/__tests__/stroke.test.ts
import { describe, expect, it } from "vitest"

import {
  DEFAULT_STROKE_WIDTH,
  MAX_STROKE_WIDTH,
  MIN_STROKE_WIDTH,
  buildTextStrokeShadow,
  clampStrokeWidth,
  resolveCanvasStrokeLineWidth,
  resolveStrokeWidthPx,
} from "@/lib/typeset/stroke"

describe("stroke width helpers", () => {
  it("clamps invalid and out-of-range values", () => {
    expect(clampStrokeWidth(undefined)).toBe(DEFAULT_STROKE_WIDTH)
    expect(clampStrokeWidth(Number.NaN)).toBe(DEFAULT_STROKE_WIDTH)
    expect(clampStrokeWidth(-10)).toBe(MIN_STROKE_WIDTH)
    expect(clampStrokeWidth(100)).toBe(MAX_STROKE_WIDTH)
    expect(clampStrokeWidth(3.5)).toBe(3.5)
  })

  it("scales thickness with page height relative to 1200px", () => {
    expect(resolveStrokeWidthPx(2, 1200)).toBeCloseTo(2)
    expect(resolveStrokeWidthPx(2, 2400)).toBeCloseTo(4)
    expect(resolveStrokeWidthPx(2, 600)).toBeCloseTo(1)
    // Нет метрик — считаем от базовой страницы.
    expect(resolveStrokeWidthPx(2, 0)).toBeCloseTo(2)
  })

  it("uses doubled lineWidth so the visible outer stroke equals the setting", () => {
    expect(resolveCanvasStrokeLineWidth(2, 1200)).toBeCloseTo(4)
    expect(resolveCanvasStrokeLineWidth(2, 1600)).toBeCloseTo(2 * 2 * (1600 / 1200))
  })

  it("builds an 8-direction text-shadow with the requested radius", () => {
    const shadow = buildTextStrokeShadow(2, "#fff")
    const parts = shadow.split(", ")
    expect(parts).toHaveLength(8)
    expect(shadow).toContain("2.00px 2.00px 0 #fff")
    expect(shadow).toContain("-2.00px -2.00px 0 #fff")
    expect(buildTextStrokeShadow(0, "#000")).toContain("0.00px 0.00px 0 #000")
  })
})
