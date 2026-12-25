// manga_ui/__tests__/api-helpers.test.ts
import { describe, expect, it } from "vitest"

import { toPageBlocksPayload } from "@/lib/api/pages"
import type { TextBlock } from "@/lib/types"

function textBlock(overrides: Partial<TextBlock> = {}): TextBlock {
  return {
    id: "b1",
    class_id: 0,
    x: 0.1,
    y: 0.2,
    width: 0.3,
    height: 0.4,
    rotation: 0,
    japText: "こんにちは",
    rusText: "Привет",
    speaker: "Макима",
    orderIndex: 1,
    status: "translated",
    fontFamily: "v_CCFaceFront",
    isBold: false,
    isItalic: false,
    isUppercase: false,
    hasStroke: false,
    textColor: "black",
    shape: "rect",
    paddingMode: "auto",
    minHyphens: true,
    ...overrides,
  }
}

describe("toPageBlocksPayload", () => {
  it("преобразует TextBlock в snake_case payload", () => {
    const [payload] = toPageBlocksPayload([textBlock()])

    expect(payload).toMatchObject({
      id: "b1",
      class_id: 0,
      x: 0.1,
      y: 0.2,
      width: 0.3,
      height: 0.4,
      jap_text: "こんにちは",
      rus_text: "Привет",
      speaker: "Макима",
      order_index: 1,
      font_family: "v_CCFaceFront",
      status: "translated",
    })
  })

  it("не отправляет font_size для Auto (undefined)", () => {
    const [payload] = toPageBlocksPayload([textBlock({ fontSize: undefined })])
    expect(payload.font_size).toBeUndefined()

    const [explicit] = toPageBlocksPayload([textBlock({ fontSize: 18 })])
    expect(explicit.font_size).toBe(18)
  })

  it("нормализует булевы поля и дефолты", () => {
    const [payload] = toPageBlocksPayload([
      textBlock({
        class_id: undefined as unknown as number,
        speaker: undefined as unknown as string,
        orderIndex: 0,
        fontFamily: undefined as unknown as string,
        isBold: undefined as unknown as boolean,
        textColor: undefined as unknown as "black",
        shape: undefined as unknown as "rect",
        paddingMode: undefined as unknown as "auto",
        minHyphens: undefined as unknown as boolean,
        hangingPunctuation: undefined as unknown as boolean,
      }),
    ])

    expect(payload.class_id).toBe(0)
    expect(payload.speaker).toBe("")
    expect(payload.order_index).toBe(0)
    expect(payload.font_family).toBe("v_CCFaceFront")
    expect(payload.is_bold).toBe(false)
    expect(payload.text_color).toBe("black")
    expect(payload.shape).toBe("rect")
    expect(payload.padding_mode).toBe("auto")
    expect(payload.padding_x).toBeNull()
    expect(payload.padding_y).toBeNull()
    expect(payload.min_hyphens).toBe(true)
    expect(payload.hanging_punctuation).toBe(true)
  })

  it("передаёт выключенное свешивание знаков для фразы", () => {
    const [payload] = toPageBlocksPayload([textBlock({ hangingPunctuation: false })])
    expect(payload.hanging_punctuation).toBe(false)
  })

  it("передаёт персональные отступы бабла", () => {
    const [payload] = toPageBlocksPayload([
      textBlock({ paddingX: 6, paddingY: undefined }),
    ])
    expect(payload.padding_x).toBe(6)
    expect(payload.padding_y).toBeNull()
  })
})
