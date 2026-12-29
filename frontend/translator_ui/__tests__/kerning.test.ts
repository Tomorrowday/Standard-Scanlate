// manga_ui/__tests__/kerning.test.ts
import { describe, expect, it } from "vitest"

import {
  buildCanvasFont,
  layoutTextGlyphs,
  measureTextWidth,
} from "@/lib/typeset/kerning"

interface TestGlyph {
  advance: number
  left: number
  right: number
  ink: boolean
}

const TEST_TEXT = "съешь ещё этих мягких французских булок, да выпей чаю"

function testGlyph(ch: string): TestGlyph {
  if (/^\s$/.test(ch)) return { advance: 0.3, left: 0, right: 0, ink: false }
  if (ch === ",") return { advance: 0.24, left: 0.03, right: 0.2, ink: true }
  if (ch === "?" || ch === "!") return { advance: 0.44, left: 0.04, right: 0.4, ink: true }
  const cp = ch.codePointAt(0) ?? 0
  const left = 0.02 + (cp % 3) * 0.01
  const ink = 0.44 + (cp % 4) * 0.01
  return {
    advance: 0.5 + (cp % 5) * 0.01,
    left,
    right: left + ink,
    ink: true,
  }
}

/**
 * Мок, повторяющий поведение Chromium: ширина advance точная, а
 * actualBoundingBoxLeft/Right округляются до целых пикселей текущего кегля.
 * Именно из-за этого старый оптический кёрнинг раздувал мелкий текст.
 */
function makeOpticalCtx(): CanvasRenderingContext2D {
  let font = "16px 'test', sans-serif"
  let fontKerning = "auto"
  return {
    get font() {
      return font
    },
    set font(value: string) {
      font = value
    },
    get fontKerning() {
      return fontKerning
    },
    set fontKerning(value: string) {
      fontKerning = value
    },
    measureText(text: string) {
      const size = Number(/(\d+(?:\.\d+)?)px/.exec(font)?.[1] ?? 16)
      const chars = Array.from(text)
      if (chars.length === 1) {
        const glyph = testGlyph(chars[0])
        return {
          width: glyph.advance * size,
          actualBoundingBoxLeft: glyph.ink ? -Math.round(glyph.left * size) : 0,
          actualBoundingBoxRight: glyph.ink ? Math.round(glyph.right * size) : 0,
        } as TextMetrics
      }
      const width = chars.reduce((sum, ch) => sum + testGlyph(ch).advance, 0) * size
      return { width } as TextMetrics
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

  it("не зависит от кегля: ширина в em одинакова на 10, 14, 20, 50 и 100 px", () => {
    const ctx = makeOpticalCtx()
    const widthsEm = [10, 14, 20, 50, 100].map((size) => {
      ctx.font = buildCanvasFont("Test", size)
      return measureTextWidth(ctx, TEST_TEXT, "optical") / size
    })
    for (const widthEm of widthsEm) {
      expect(widthEm).toBeCloseTo(widthsEm[0], 8)
    }
  })

  it("на малом кегле не превращается в равномерный трекинг и не раздувает строку", () => {
    const ctx = makeOpticalCtx()
    for (const size of [10, 14, 20]) {
      ctx.font = buildCanvasFont("Test", size)
      const metricWidth = measureTextWidth(ctx, TEST_TEXT, "metric")
      const opticalWidth = measureTextWidth(ctx, TEST_TEXT, "optical")
      const deltaRatio = Math.abs(opticalWidth - metricWidth) / metricWidth
      expect(deltaRatio).toBeLessThan(0.04)
    }
  })
})
