// manga_ui/__tests__/font-weight.test.ts
import { describe, expect, it } from "vitest"

import {
  BOLD_FONT_WEIGHT,
  BOLD_MIN_STROKE_PX,
  NORMAL_FONT_WEIGHT,
  resolveBoldStrokeWidthPx,
  resolveCanvasFontWeight,
  resolveCssFontWeight,
} from "@/lib/typeset/layout/font-weight"

describe("font weight helpers", () => {
  it("avoids browser synthetic bold for single-weight manga fonts", () => {
    expect(BOLD_FONT_WEIGHT).toBeLessThan(600)
    expect(resolveCssFontWeight(false)).toBe(NORMAL_FONT_WEIGHT)
    expect(resolveCssFontWeight(true)).toBe(BOLD_FONT_WEIGHT)
    expect(resolveCanvasFontWeight(false)).toBe("")
    expect(resolveCanvasFontWeight(true)).toBe(`${BOLD_FONT_WEIGHT} `)
  })

  it("thickens bold text with a subtle controlled stroke", () => {
    expect(resolveBoldStrokeWidthPx(0)).toBe(0)
    expect(resolveBoldStrokeWidthPx(10)).toBeGreaterThanOrEqual(BOLD_MIN_STROKE_PX)
    expect(resolveBoldStrokeWidthPx(40)).toBeCloseTo(0.8)
  })
})
