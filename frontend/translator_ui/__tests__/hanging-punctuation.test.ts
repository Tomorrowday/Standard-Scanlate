// manga_ui/__tests__/hanging-punctuation.test.ts
import { describe, expect, it } from "vitest"

import {
  clampHangingPunctuationMaxChars,
  resolveHangingCenterShift,
  splitHangingPunctuation,
} from "@/lib/typeset/layout/hanging-punctuation"

function makeCtx(charWidth = 10): Pick<CanvasRenderingContext2D, "measureText"> {
  return {
    measureText(text: string) {
      return { width: Array.from(text).length * charWidth } as TextMetrics
    },
  }
}

describe("splitHangingPunctuation", () => {
  it("выносит хвостовую пунктуацию за ядро строки", () => {
    expect(splitHangingPunctuation("Привет,")).toEqual({
      leading: "",
      core: "Привет",
      trailing: ",",
    })
    expect(splitHangingPunctuation("Правда?!", { maxChars: 2 })).toEqual({
      leading: "",
      core: "Правда",
      trailing: "?!",
    })
  })

  it("ограничивает количество знаков подряд с одного края", () => {
    expect(splitHangingPunctuation("Правда?!")).toEqual({
      leading: "",
      core: "Правда?",
      trailing: "!",
    })
    expect(splitHangingPunctuation("Нет...")).toEqual({
      leading: "",
      core: "Нет..",
      trailing: ".",
    })
    expect(splitHangingPunctuation("Нет...", { maxChars: 2 })).toEqual({
      leading: "",
      core: "Нет.",
      trailing: "..",
    })
    expect(splitHangingPunctuation("Нет...", { maxChars: 3 })).toEqual({
      leading: "",
      core: "Нет",
      trailing: "...",
    })
    expect(splitHangingPunctuation("(Привет).", { maxChars: 1 })).toEqual({
      leading: "(",
      core: "Привет)",
      trailing: ".",
    })
    expect(splitHangingPunctuation("(Привет).", { maxChars: 2 })).toEqual({
      leading: "(",
      core: "Привет",
      trailing: ").",
    })
  })

  it("выносит знаки в начале предложения: многоточие и прямые кавычки", () => {
    expect(splitHangingPunctuation("…Привет", { maxChars: 3 })).toEqual({
      leading: "…",
      core: "Привет",
      trailing: "",
    })
    expect(splitHangingPunctuation("...Привет", { maxChars: 3 })).toEqual({
      leading: "...",
      core: "Привет",
      trailing: "",
    })
    expect(splitHangingPunctuation("\"Привет\"")).toEqual({
      leading: "\"",
      core: "Привет",
      trailing: "\"",
    })
    expect(splitHangingPunctuation("?!Привет", { maxChars: 2 })).toEqual({
      leading: "?!",
      core: "Привет",
      trailing: "",
    })
  })

  it("выносит открывающие кавычки/скобки и закрывающие вместе с точкой", () => {
    expect(splitHangingPunctuation("«Привет»")).toEqual({
      leading: "«",
      core: "Привет",
      trailing: "»",
    })
    expect(splitHangingPunctuation("(Привет).", { maxChars: 2 })).toEqual({
      leading: "(",
      core: "Привет",
      trailing: ").",
    })
  })

  it("игнорирует дефис переноса в конце строки", () => {
    expect(splitHangingPunctuation("моло-")).toEqual({
      leading: "",
      core: "моло",
      trailing: "-",
    })
  })

  it("выносит ведущее тире вместе с пробелом", () => {
    expect(splitHangingPunctuation("— Привет")).toEqual({
      leading: "— ",
      core: "Привет",
      trailing: "",
    })
  })

  it("оставляет пробел перед хвостовым тире в висячей части", () => {
    expect(splitHangingPunctuation("Привет —")).toEqual({
      leading: "",
      core: "Привет",
      trailing: " —",
    })
  })

  it("не выносит пунктуацию, если вся строка состоит из знаков", () => {
    expect(splitHangingPunctuation("...", { maxChars: 1 })).toEqual({
      leading: "",
      core: "...",
      trailing: "",
    })
    expect(splitHangingPunctuation("?!", { maxChars: 1 })).toEqual({
      leading: "",
      core: "?!",
      trailing: "",
    })
  })

  it("не искажает строки без висячих знаков и строки из одних знаков", () => {
    expect(splitHangingPunctuation("Привет")).toEqual({
      leading: "",
      core: "Привет",
      trailing: "",
    })
    expect(splitHangingPunctuation("...")).toEqual({
      leading: "",
      core: "...",
      trailing: "",
    })
  })
})

describe("resolveHangingCenterShift", () => {
  it("сдвигает строку так, чтобы центр букв совпадал с осью", () => {
    const ctx = makeCtx(10)
    expect(resolveHangingCenterShift(ctx, "Привет,")).toBeCloseTo(5)
    expect(resolveHangingCenterShift(ctx, "«Привет")).toBeCloseTo(-5)
    expect(resolveHangingCenterShift(ctx, "«Привет»")).toBeCloseTo(0)
    expect(resolveHangingCenterShift(ctx, "моло-")).toBeCloseTo(5)
    expect(resolveHangingCenterShift(ctx, "…Привет", { maxChars: 3 })).toBeCloseTo(-5)
    expect(resolveHangingCenterShift(ctx, "\"Привет\"")).toBeCloseTo(0)
    expect(resolveHangingCenterShift(ctx, "?!Привет", { maxChars: 2 })).toBeCloseTo(-10)
  })

  it("учитывает лимит знаков подряд и отключение", () => {
    const ctx = makeCtx(10)
    expect(resolveHangingCenterShift(ctx, "Нет...", { maxChars: 1 })).toBeCloseTo(5)
    expect(resolveHangingCenterShift(ctx, "Нет...", { maxChars: 2 })).toBeCloseTo(10)
    expect(resolveHangingCenterShift(ctx, "Нет...", { enabled: false, maxChars: 1 })).toBe(0)
  })

  it("не двигает строку без пунктуации", () => {
    expect(resolveHangingCenterShift(makeCtx(), "Привет")).toBe(0)
  })
})

describe("clampHangingPunctuationMaxChars", () => {
  it("ограничивает диапазон и подставляет дефолт", () => {
    expect(clampHangingPunctuationMaxChars(0)).toBe(1)
    expect(clampHangingPunctuationMaxChars(99)).toBe(10)
    expect(clampHangingPunctuationMaxChars(3)).toBe(3)
    expect(clampHangingPunctuationMaxChars("oops")).toBe(1)
  })
})
