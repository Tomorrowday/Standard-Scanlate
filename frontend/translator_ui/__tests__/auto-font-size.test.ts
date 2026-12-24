// manga_ui/__tests__/auto-font-size.test.ts
import { describe, expect, it } from "vitest"

import {
  MIN_BUBBLE_FONT_SIZE,
  resolveAutoBaseFontSize,
  resolveBubbleBaseFontSize,
  resolveBubbleMasterFontSize,
} from "@/lib/typeset/layout/auto-font-size"

describe("auto font size by original text", () => {
  it("без замера оригинала падает на прежний базовый кегль", () => {
    const metrics = { naturalW: 1000, naturalH: 1200 }
    const block = { fontSize: undefined, originalFontSize: undefined }
    const size = resolveBubbleMasterFontSize(block, metrics, 16, 0.2, 0.2)
    expect(size).toBe(16)
  })

  it("с замером оригинала отталкивается от него, а не от площади бабла", () => {
    const block = { fontSize: undefined, originalFontSize: 24, fontFamily: "v_CCFaceFront" }
    const autoBase = resolveAutoBaseFontSize(block, 14, false)
    expect(autoBase).toBeGreaterThan(14)
    expect(resolveBubbleBaseFontSize(block, 14, false)).toBe(Math.round(autoBase))
    expect(resolveBubbleBaseFontSize(block, 14, false)).not.toBe(MIN_BUBBLE_FONT_SIZE)
  })

  it("базовый кегль тайтла больше не масштабирует Auto при замере оригинала", () => {
    const block = { fontSize: undefined, originalFontSize: 24, fontFamily: "v_CCFaceFront" }
    const strict14 = resolveBubbleBaseFontSize(block, 14, false)
    const strict28 = resolveBubbleBaseFontSize(block, 28, false)
    const scaled14 = resolveBubbleBaseFontSize(block, 14, true)
    const scaled28 = resolveBubbleBaseFontSize(block, 28, true)
    expect(strict28).toBe(strict14)
    expect(scaled14).toBe(strict14)
    expect(scaled28).toBe(strict14)
  })

  it("сохраняет ручной кегль и прежнюю формулу от высоты страницы", () => {
    const metrics = { naturalW: 1000, naturalH: 1600 }
    const manual = resolveBubbleMasterFontSize(
      { fontSize: 14, originalFontSize: 24 },
      metrics,
      14,
      0.2,
      0.2
    )
    expect(manual).toBe(Math.round(14 * (1600 / 1200)))
  })

  it("масштабирует Auto на реальную высоту страницы", () => {
    const block = { fontSize: undefined, originalFontSize: 24, fontFamily: "v_CCFaceFront" }
    const base = resolveBubbleBaseFontSize(block, 14, false)
    const master = resolveBubbleMasterFontSize(
      block,
      { naturalW: 1000, naturalH: 2400 },
      14,
      0.2,
      0.2,
      false
    )
    expect(master).toBe(Math.round(base * (2400 / 1200)))
  })
})
