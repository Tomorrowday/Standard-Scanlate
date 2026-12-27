// manga_ui/__tests__/mapping.test.ts
import { describe, expect, it } from "vitest"

import {
  compareMangaBlocks,
  insertBlockInMangaOrder,
  mapDbBlockToTextBlock,
} from "@/lib/typeset/mapping"
import type { TextBlock } from "@/lib/types"

function block(id: string, x: number, y: number, w = 0.2, h = 0.1): TextBlock {
  return {
    id,
    class_id: 0,
    x,
    y,
    width: w,
    height: h,
    rotation: 0,
    japText: "",
    rusText: "",
    speaker: "",
    orderIndex: 0,
    status: "new",
    fontFamily: "v_CCFaceFront",
    isBold: false,
    isItalic: false,
    isUppercase: false,
    hasStroke: false,
    textColor: "black",
    shape: "rect",
    paddingMode: "auto",
    minHyphens: true,
  }
}

describe("mapDbBlockToTextBlock", () => {
  it("преобразует строку БД и font_size=null в undefined (режим Auto)", () => {
    const mapped = mapDbBlockToTextBlock({
      id: 42,
      class_id: 1,
      x: 0.1,
      y: 0.2,
      width: 0.3,
      height: 0.4,
      rotation: 0,
      jap_text: "こんにちは",
      rus_text: "Привет",
      speaker: "Макима",
      order_index: 3,
      font_size: null,
      font_family: "v_Augie",
      is_bold: 1,
      is_italic: 0,
      is_uppercase: 1,
      has_stroke: 1,
      text_color: "white",
      stroke_color: "#ff0000",
      shape: "ellipse",
      padding_mode: "fit",
      min_hyphens: 0,
      hanging_punctuation: 0,
      status: "translated",
    })

    expect(mapped.id).toBe("42")
    expect(mapped.fontSize).toBeUndefined()
    expect(mapped.japText).toBe("こんにちは")
    expect(mapped.rusText).toBe("Привет")
    expect(mapped.isBold).toBe(true)
    expect(mapped.textColor).toBe("white")
    expect(mapped.strokeColor).toBe("#ff0000")
    expect(mapped.shape).toBe("ellipse")
    // Старое значение БД fit нормализуется в новый режим tight.
    expect(mapped.paddingMode).toBe("tight")
    expect(mapped.minHyphens).toBe(false)
    expect(mapped.hangingPunctuation).toBe(false)
  })

  it("сохраняет числовой и строковый font_size", () => {
    expect(mapDbBlockToTextBlock({ id: "a", font_size: 18 }).fontSize).toBe(18)
    expect(mapDbBlockToTextBlock({ id: "b", font_size: "16" }).fontSize).toBe(16)
  })

  it("выводит статус из текста, если status не задан", () => {
    expect(mapDbBlockToTextBlock({ id: "a", rus_text: "Перевод" }).status).toBe("translated")
    expect(mapDbBlockToTextBlock({ id: "b", jap_text: "原文" }).status).toBe("ocr-done")
    expect(mapDbBlockToTextBlock({ id: "c" }).status).toBe("new")
  })

  it("подставляет безопасные значения по умолчанию", () => {
    const mapped = mapDbBlockToTextBlock({ id: "x", x: null, y: undefined })
    expect(mapped.x).toBe(0)
    expect(mapped.y).toBe(0)
    expect(mapped.fontFamily).toBe("v_CCFaceFront")
    expect(mapped.minHyphens).toBe(true)
    expect(mapped.hangingPunctuation).toBe(true)
    expect(mapDbBlockToTextBlock({ id: "null-hang", hanging_punctuation: null }).hangingPunctuation)
      .toBe(true)
  })

  it("читает персональные отступы бабла (padding_x/padding_y) и оставляет null как глобальные", () => {
    const mapped = mapDbBlockToTextBlock({ id: "pad", padding_x: 5, padding_y: null })
    expect(mapped.paddingX).toBe(5)
    expect(mapped.paddingY).toBeUndefined()
    expect(mapDbBlockToTextBlock({ id: "bigpad", padding_x: 35 }).paddingX).toBe(35)
    expect(mapDbBlockToTextBlock({ id: "hugepad", padding_x: 100 }).paddingX).toBe(45)
    expect(mapDbBlockToTextBlock({ id: "badpad", padding_x: "oops", padding_y: -3 }).paddingX).toBeUndefined()
    expect(mapDbBlockToTextBlock({ id: "badpad2", padding_x: "oops", padding_y: -3 }).paddingY).toBeUndefined()
  })

  it("разбирает original_ink_box из JSON и нормализует старые значения", () => {
    const mapped = mapDbBlockToTextBlock({
      id: "ink",
      original_ink_box: "[0.2,0.1,0.5,0.3]",
    })
    expect(mapped.originalInkBox).toEqual({ x: 0.2, y: 0.1, width: 0.5, height: 0.3 })

    expect(mapDbBlockToTextBlock({ id: "bad", original_ink_box: "not-json" }).originalInkBox)
      .toBeUndefined()
    expect(mapDbBlockToTextBlock({ id: "empty" }).originalInkBox).toBeUndefined()
  })
})

describe("compareMangaBlocks", () => {
  it("в одном ряду читает справа налево", () => {
    const left = block("left", 0.1, 0.1)
    const right = block("right", 0.6, 0.1)

    // Положительный результат: left идёт после right.
    expect(compareMangaBlocks(left, right)).toBeGreaterThan(0)
    expect(compareMangaBlocks(right, left)).toBeLessThan(0)
  })

  it("разные ряды читает сверху вниз", () => {
    const top = block("top", 0.1, 0.1)
    const bottom = block("bottom", 0.1, 0.6)

    expect(compareMangaBlocks(top, bottom)).toBeLessThan(0)
    expect(compareMangaBlocks(bottom, top)).toBeGreaterThan(0)
  })
})

describe("insertBlockInMangaOrder", () => {
  it("вставляет правый блок перед левым и перенумеровывает orderIndex", () => {
    const left = { ...block("left", 0.1, 0.1), orderIndex: 1 }

    const result = insertBlockInMangaOrder([left], block("right", 0.6, 0.1))

    expect(result.map((b) => b.id)).toEqual(["right", "left"])
    expect(result.map((b) => b.orderIndex)).toEqual([1, 2])
  })

  it("вставляет верхний блок перед нижним", () => {
    const bottom = { ...block("bottom", 0.1, 0.6), orderIndex: 1 }
    const result = insertBlockInMangaOrder([bottom], block("top", 0.1, 0.1))

    expect(result.map((b) => b.id)).toEqual(["top", "bottom"])
  })
})
