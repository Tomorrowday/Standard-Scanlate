// manga_ui/__tests__/text-antialiasing.test.ts
import { describe, expect, it } from "vitest"

import {
  DEFAULT_TEXT_ANTIALIASING_MODE,
  NONE_ALPHA_THRESHOLD,
  applyTextAntialiasingToImageData,
  normalizeTextAntialiasingMode,
  resolveStrongStrokeWidthPx,
  resolveTextAntialiasingBlurPx,
  resolveTextAntialiasingCss,
  transformTextAntialiasingAlpha,
} from "@/lib/typeset/text-antialiasing"

describe("text antialiasing helpers", () => {
  it("normalizes modes and falls back to crisp", () => {
    expect(normalizeTextAntialiasingMode("none")).toBe("none")
    expect(normalizeTextAntialiasingMode(" SHARP ")).toBe("sharp")
    expect(normalizeTextAntialiasingMode("smooth")).toBe("smooth")
    expect(normalizeTextAntialiasingMode("strong")).toBe("strong")
    expect(normalizeTextAntialiasingMode("bogus")).toBe(DEFAULT_TEXT_ANTIALIASING_MODE)
    expect(normalizeTextAntialiasingMode(undefined)).toBe("crisp")
  })

  it("transforms alpha channel per mode", () => {
    expect(transformTextAntialiasingAlpha("none", NONE_ALPHA_THRESHOLD - 1)).toBe(0)
    expect(transformTextAntialiasingAlpha("none", NONE_ALPHA_THRESHOLD)).toBe(255)
    // Crisp слегка утоньшает полупрозрачные края, полная заливка остаётся 255.
    expect(transformTextAntialiasingAlpha("crisp", 127)).toBeLessThan(127)
    expect(transformTextAntialiasingAlpha("crisp", 127)).toBeGreaterThan(0)
    expect(transformTextAntialiasingAlpha("crisp", 255)).toBe(255)
    // Sharp усиливает контраст: полупрозрачные пиксели становятся прозрачнее.
    expect(transformTextAntialiasingAlpha("sharp", 128)).toBeLessThan(128)
    expect(transformTextAntialiasingAlpha("sharp", 255)).toBe(255)
    expect(transformTextAntialiasingAlpha("smooth", 128)).toBe(128)
  })

  it("applies alpha post-processing to none/crisp/sharp image data", () => {
    const crisp = new Uint8ClampedArray([0, 0, 0, 90, 0, 0, 0, 200])
    applyTextAntialiasingToImageData(crisp, "crisp")
    // Crisp слегка утоньшает полупрозрачные края, не трогая полную заливку.
    expect(crisp[3]).toBeGreaterThan(0)
    expect(crisp[3]).toBeLessThan(90)
    expect(crisp[7]).toBeLessThan(200)

    const strong = new Uint8ClampedArray([0, 0, 0, 90, 0, 0, 0, 200])
    applyTextAntialiasingToImageData(strong, "strong")
    expect(Array.from(strong)).toEqual([0, 0, 0, 90, 0, 0, 0, 200])

    const none = new Uint8ClampedArray([0, 0, 0, 90, 0, 0, 0, 200])
    applyTextAntialiasingToImageData(none, "none")
    expect(none[3]).toBe(0)
    expect(none[7]).toBe(255)
  })

  it("scales smooth blur with page height and thickens strong strokes with font size", () => {
    expect(resolveTextAntialiasingBlurPx("crisp", 1200)).toBe(0)
    expect(resolveTextAntialiasingBlurPx("smooth", 1200)).toBeCloseTo(0.8)
    expect(resolveTextAntialiasingBlurPx("smooth", 2400)).toBeCloseTo(1.6)
    expect(resolveTextAntialiasingBlurPx("smooth", 0)).toBeCloseTo(0.8)

    expect(resolveStrongStrokeWidthPx(0)).toBe(0)
    expect(resolveStrongStrokeWidthPx(40)).toBeCloseTo(1.2)
  })

  it("builds DOM styles for each mode", () => {
    const none = resolveTextAntialiasingCss("none", { fontSizePx: 20 })
    expect(none.filter).toContain("scanlate-text-aa-none")

    const sharp = resolveTextAntialiasingCss("sharp", { fontSizePx: 20 })
    expect(sharp.filter).toContain("scanlate-text-aa-sharp")

    const crisp = resolveTextAntialiasingCss("crisp", { fontSizePx: 20 })
    expect(crisp.filter).toContain("scanlate-text-aa-crisp")

    const strong = resolveTextAntialiasingCss("strong", {
      fontSizePx: 20,
      textColor: "#000000",
    })
    expect(strong.WebkitTextStrokeWidth).toBe("0.60px")
    expect(strong.WebkitTextStrokeColor).toBe("#000000")

    const smooth = resolveTextAntialiasingCss("smooth", {
      fontSizePx: 20,
      pageHeightPx: 1200,
    })
    expect(smooth.filter).toBe("blur(0.80px)")
  })
})
