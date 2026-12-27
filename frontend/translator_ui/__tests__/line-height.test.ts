// manga_ui/__tests__/line-height.test.ts
import { describe, expect, it } from "vitest"

import {
  clampLineHeightRatio,
  DEFAULT_LINE_HEIGHT_RATIO,
  MAX_LINE_HEIGHT_RATIO,
  MIN_LINE_HEIGHT_RATIO,
  resolveLineHeightPx,
} from "@/lib/typeset/line-height"
import { layoutBubbleTextLines } from "@/lib/typeset/layout/bubble-layout-engine"

function makeCtx(charWidthRatio = 0.55): CanvasRenderingContext2D {
  let font = "16px 'test', sans-serif"
  return {
    get font() {
      return font
    },
    set font(value: string) {
      font = value
    },
    measureText(text: string) {
      const size = Number.parseFloat(font) || 16
      const width = Array.from(text).length * size * charWidthRatio
      return { width } as TextMetrics
    },
  } as unknown as CanvasRenderingContext2D
}

describe("line height settings", () => {
  it("keeps the current 1.15 as default and clamps values", () => {
    expect(DEFAULT_LINE_HEIGHT_RATIO).toBe(1.15)
    expect(clampLineHeightRatio(undefined)).toBe(1.15)
    expect(clampLineHeightRatio(0)).toBe(1.15)
    expect(clampLineHeightRatio(-1)).toBe(1.15)
    expect(clampLineHeightRatio(0.1)).toBe(MIN_LINE_HEIGHT_RATIO)
    expect(clampLineHeightRatio(99)).toBe(MAX_LINE_HEIGHT_RATIO)
    expect(clampLineHeightRatio(1.333)).toBe(1.33)
    expect(resolveLineHeightPx(20, 1.5)).toBe(30)
  })

  it("applies custom line height ratio in bubble layout", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Обычный текст для проверки интервала",
      200,
      300,
      20,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false,
      { classId: 0, pageScale: 1, lineHeightRatio: 1.5 }
    )
    expect(result.lines.length).toBeGreaterThan(1)
    expect(result.lineHeight).toBe(Math.round(result.actualFontSize * 1.5))
  })
})
