// manga_ui/__tests__/bubble-layout-engine.test.ts
import { describe, expect, it } from "vitest"

import {
  layoutBubbleTextLines,
  MAX_AUTO_TEXT_ASPECT,
} from "@/lib/typeset/layout/bubble-layout-engine"
import { getEllipseWidthAtY } from "@/lib/typeset/layout/ellipse-geometry"
import { FORCED_SINGLE_LINE_MARKER } from "@/lib/typeset/layout/manual-reflow"

/** Лёгкий макет Canvas-контекста: ширина символа пропорциональна кеглю из ctx.font. */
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

describe("getEllipseWidthAtY", () => {
  it("сужается к полюсам и не уходит ниже 58% радиуса", () => {
    expect(getEllipseWidthAtY(0, 100, 50)).toBeCloseTo(200)
    expect(getEllipseWidthAtY(40, 100, 50)).toBeCloseTo(120)
    expect(getEllipseWidthAtY(50, 100, 50)).toBeCloseTo(58)
    expect(getEllipseWidthAtY(90, 100, 50)).toBeCloseTo(58)
    expect(getEllipseWidthAtY(0, 100, 0)).toBeCloseTo(58)
  })
})

describe("layoutBubbleTextLines", () => {
  it("автоматически раскладывает текст и не превышает заданный кегль", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Привет мир как дела",
      240,
      200,
      18,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false
    )

    expect(result.lines.length).toBeGreaterThan(0)
    expect(result.actualFontSize).toBeLessThanOrEqual(18)
    expect(result.actualFontSize).toBeGreaterThanOrEqual(8)
    // Одна строка — интерлиньяж не раздувается, остаётся базовым.
    expect(result.lineHeight).toBe(Math.round(result.actualFontSize * 1.15))
  })

  it("сохраняет ручные переносы строк пользователя", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Первая строка\nВторая строка",
      400,
      300,
      16,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      true
    )

    expect(result.lines).toEqual(["Первая строка", "Вторая строка"])
  })

  it("принудительная одна строка уменьшает кегль вместо автопереноса", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      `Привет${FORCED_SINGLE_LINE_MARKER}`,
      100,
      200,
      30,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      true
    )

    expect(result.lines).toEqual(["Привет"])
    expect(result.actualFontSize).toBeLessThan(30)
    expect(result.actualFontSize).toBeGreaterThanOrEqual(8)
  })

  it("овальный бабл даёт не меньше строк, чем прямоугольный", () => {
    const text = "Очень длинный текст для овального бабла"
    const rect = layoutBubbleTextLines(
      makeCtx(), text, 300, 240, 20, "test", "rect", 4, 4, false, false, false
    )
    const ellipse = layoutBubbleTextLines(
      makeCtx(), text, 300, 240, 20, "test", "ellipse", 4, 4, false, false, false
    )

    expect(ellipse.lines.length).toBeGreaterThanOrEqual(rect.lines.length)
    expect(ellipse.actualFontSize).toBeLessThanOrEqual(20)
  })

  it("никогда не опускает кегль ниже 8", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Очень длинное слово которое точно не поместится в крошечный бабл",
      40,
      30,
      20,
      "test",
      "rect",
      2,
      2,
      true,
      true,
      true
    )

    expect(result.actualFontSize).toBe(8)
    expect(result.lines.length).toBeGreaterThan(0)
  })

  it("больший внутренний отступ уменьшает максимальный кегль", () => {
    const text = "Строка для проверки ширины"
    const smallPad = layoutBubbleTextLines(
      makeCtx(), text, 220, 200, 22, "test", "rect", 2, 2, false, false, false
    )
    const bigPad = layoutBubbleTextLines(
      makeCtx(), text, 220, 200, 22, "test", "rect", 12, 12, false, false, false
    )

    expect(smallPad.actualFontSize).toBeGreaterThanOrEqual(bigPad.actualFontSize)
  })

  it("вертикальный бабл сохраняет обычный межстрочный интервал (1.15)", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Очень длинный текст для проверки высоты",
      120,
      300,
      20,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false,
      { classId: 0, pageScale: 1 }
    )

    expect(result.lines.length).toBeGreaterThan(1)
    expect(result.lineHeight).toBe(Math.round(result.actualFontSize * 1.15))
  })

  it("Auto для короткого текста растёт до максимума, но не выше 1.35× ориентира", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Да!",
      300,
      300,
      16,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false,
      { classId: 0, pageScale: 1, autoSize: true }
    )

    expect(result.actualFontSize).toBeGreaterThan(16)
    expect(result.actualFontSize).toBeLessThanOrEqual(Math.round(16 * 1.35))
    expect(result.lineHeight).toBe(Math.round(result.actualFontSize * 1.15))
  })

  it("Auto не даёт текстовому блоку вытянуться в слишком высокий и узкий", () => {
    const text = "Я же поверил тебе и всё это время хранил девственность?!"
    const result = layoutBubbleTextLines(
      makeCtx(),
      text,
      180,
      360,
      26,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false,
      { classId: 0, pageScale: 1, autoSize: true }
    )

    const maxChars = Math.max(...result.lines.map((l) => Array.from(l).length))
    const blockWidth = maxChars * result.actualFontSize * 0.55
    const blockHeight = result.lines.length * result.lineHeight
    expect(blockHeight / blockWidth).toBeLessThanOrEqual(MAX_AUTO_TEXT_ASPECT + 0.05)
    expect(result.lineHeight).toBe(Math.round(result.actualFontSize * 1.15))
  })

  it("ручной кегль не растёт в Auto-алгоритме", () => {
    const result = layoutBubbleTextLines(
      makeCtx(),
      "Да!",
      300,
      300,
      16,
      "test",
      "rect",
      4,
      4,
      false,
      false,
      false,
      { classId: 0, pageScale: 1, autoSize: false }
    )

    expect(result.actualFontSize).toBeLessThanOrEqual(16)
  })

  it("режим Hyph реально включает слоговые переносы даже для слов, влезающих в ширину", () => {
    const text =
      "Я их поддерживаю с тех пор, как они ещё на крошечных площадках выступали, так что безумно рада!"

    const noHyph = layoutBubbleTextLines(
      makeCtx(), text, 370, 510, 32, "test", "ellipse", 7.7, 17.6, false, false, true,
      { classId: 0, pageScale: 1, autoSize: false }
    )
    const hyph = layoutBubbleTextLines(
      makeCtx(), text, 370, 510, 32, "test", "ellipse", 7.7, 17.6, false, false, false,
      { classId: 0, pageScale: 1, autoSize: false }
    )

    expect(noHyph.lines.some((line) => line.endsWith("-"))).toBe(false)
    expect(hyph.lines.some((line) => line.endsWith("-"))).toBe(true)
    expect(hyph.lines.join(" ")).not.toBe(noHyph.lines.join(" "))
  })

  it("не упирается в кегль из-за варианта раскладки, не влезающего по высоте", () => {
    const text =
      "Я их поддерживаю с тех пор, как они ещё на крошечных площадках выступали, так что безумно рада!"

    const result = layoutBubbleTextLines(
      makeCtx(), text, 370, 510, 30, "test", "ellipse", 7.7, 17.6, false, false, true,
      { classId: 0, pageScale: 1, autoSize: false }
    )

    expect(result.actualFontSize).toBe(30)
    expect(result.fitLimited).toBe(false)
    expect(result.lines.length * result.lineHeight).toBeLessThanOrEqual(510 * (1 - 0.176 * 2))
  })

  it("Auto находит крупный кегль, даже если промежуточный размер не проходит по аспекту", () => {
    const text =
      "Я их поддерживаю с тех пор, как они ещё на крошечных площадках выступали, так что безумно рада!"

    const result = layoutBubbleTextLines(
      makeCtx(), text, 370, 510, 24, "test", "ellipse", 7.7, 17.6, false, false, true,
      { classId: 0, pageScale: 1, autoSize: true }
    )

    expect(result.actualFontSize).toBeGreaterThanOrEqual(30)
    expect(result.fitLimited).toBe(false)
  })

  it("Free Text/SFX не зависят от величины баблового отступа и сохраняют интерлиньяж", () => {
    const text = "Текст для фри-текста и звуков"
    const smallPad = layoutBubbleTextLines(
      makeCtx(), text, 200, 300, 20, "test", "rect", 2, 2, false, false, false,
      { classId: 2, pageScale: 1 }
    )
    const bigPad = layoutBubbleTextLines(
      makeCtx(), text, 200, 300, 20, "test", "rect", 12, 12, false, false, false,
      { classId: 2, pageScale: 1 }
    )

    expect(smallPad).toEqual(bigPad)
    expect(smallPad.lineHeight).toBe(Math.round(smallPad.actualFontSize * 1.15))
  })
})
