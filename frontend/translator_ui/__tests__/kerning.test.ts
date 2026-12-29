// manga_ui/__tests__/kerning.test.ts
import { describe, expect, it } from "vitest"

import {
  buildCanvasFont,
  layoutTextGlyphs,
  measureTextWidth,
} from "@/lib/typeset/kerning"

function makeOpticalCtx(): CanvasRenderingContext2D {
  let font = "16px 'test', sans-serif"
  return {
    get font() {
      return font
    },
    set font(value: string) {
      font = value
    },
    measureText(text: string) {
      const size = Number(/(\d+(?:\.\d+)?)px/.exec(font)?.[1] ?? 16)
      if (/^\s$/.test(text)) {
        return { width: size * 0.3 } as TextMetrics
      }
      return {
        width: Array.from(text).length * size * 0.6,
        actualBoundingBoxLeft: size * 0.05,
        actualBoundingBoxRight: size * 0.55,
      } as TextMetrics
    },
  } as unknown as CanvasRenderingContext2D
}

describe("buildCanvasFont", () => {
  it("отделяет начертание от кегля пробелом", () => {
    expect(buildCanvasFont("Test", 23, false, false)).toBe("23px 'Test', sans-serif")
    expect(buildCanvasFont("Test", 23, true, false)).toBe("500 23px 'Test', sans-serif")
    expect(buildCanvasFont("Test", 23, true, true)).toBe("italic 500 23px 'Test', sans-serif")
  })

  it("не позволяет кеглю слипнуться с начертанием", () => {
    const font = buildCanvasFont("Test", 14, true)
    expect(font).not.toMatch(/\d{3,}px/)
    expect(/(\d+(?:\.\d+)?)px/.exec(font)?.[1]).toBe("14")
  })
})

describe("layoutTextGlyphs (optical)", () => {
  it("держит межглифовые сдвиги в пределах доли кегля", () => {
    const ctx = makeOpticalCtx()
    ctx.font = buildCanvasFont("Test", 23, true)
    const layout = layoutTextGlyphs(ctx, "выравнивание", "optical")
    expect(layout.optical).toBe(true)
    expect(layout.glyphs).toHaveLength(Array.from("выравнивание").length)
    for (const glyph of layout.glyphs) {
      expect(Math.abs(glyph.kerningAfter)).toBeLessThanOrEqual(23 * 0.13 + 0.001)
    }
    expect(layout.width).toBeGreaterThan(0)
    expect(layout.width).toBeLessThan(23 * 20)
    expect(measureTextWidth(ctx, "выравнивание", "optical")).toBeCloseTo(layout.width)
  })
})
