// manga_ui/__tests__/text-color.test.ts
import { describe, expect, it } from "vitest"

import {
  isLightTextColor,
  normalizeHexColor,
  normalizeTextColor,
  resolveTextColorHex,
  resolveTextFillColor,
  resolveTextStrokeColor,
  rgbToHex,
} from "@/lib/typeset/text-color"

describe("text color helpers", () => {
  it("normalizes hex codes and legacy black/white", () => {
    expect(normalizeHexColor("#F00")).toBe("#ff0000")
    expect(normalizeHexColor("00ff00")).toBe("#00ff00")
    expect(normalizeHexColor("#12345")).toBeNull()
    expect(normalizeHexColor("not-a-color")).toBeNull()

    expect(normalizeTextColor("black")).toBe("black")
    expect(normalizeTextColor("WHITE")).toBe("white")
    expect(normalizeTextColor("#FFFFFF")).toBe("white")
    expect(normalizeTextColor("#000")).toBe("black")
    expect(normalizeTextColor("#ab12cd")).toBe("#ab12cd")
    expect(normalizeTextColor("red")).toBeNull()
  })

  it("resolves fill, stroke and contrast for custom colors", () => {
    expect(resolveTextFillColor(undefined)).toBe("#000000")
    expect(resolveTextFillColor("white")).toBe("#ffffff")
    expect(resolveTextFillColor("#0af")).toBe("#00aaff")
    expect(resolveTextColorHex("#0af")).toBe("#00aaff")

    expect(isLightTextColor("white")).toBe(true)
    expect(isLightTextColor("black")).toBe(false)
    expect(isLightTextColor("#ffff00")).toBe(true)
    expect(isLightTextColor("#101010")).toBe(false)

    expect(resolveTextStrokeColor("black")).toBe("#ffffff")
    expect(resolveTextStrokeColor("white")).toBe("#000000")
    expect(resolveTextStrokeColor("#ffff00")).toBe("#000000")
    expect(resolveTextStrokeColor("#112233")).toBe("#ffffff")
    // Пользовательский цвет обводки важнее авто-контраста.
    expect(resolveTextStrokeColor("black", "#ff0000")).toBe("#ff0000")
    expect(resolveTextStrokeColor("white", "#0f0")).toBe("#00ff00")
    expect(resolveTextStrokeColor("white", undefined)).toBe("#000000")
  })

  it("converts rgb pixels to hex", () => {
    expect(rgbToHex(255, 0, 128)).toBe("#ff0080")
    expect(rgbToHex(-10, 300, 15)).toBe("#00ff0f")
  })
})
