import { describe, expect, it } from "vitest"

import { isLamaCleanClass, selectLamaCleanBlocks } from "@/lib/auto-mask"
import type { TextBlock } from "@/lib/types"

function block(id: string, classId: number): TextBlock {
  return {
    id,
    classId,
    class_id: classId,
    x: 0,
    y: 0,
    width: 0.1,
    height: 0.1,
    japText: "",
    rusText: "",
    status: "empty",
  } as unknown as TextBlock
}

describe("отбор блоков для U-Net-маски", () => {
  it("учитывает настройки Smart Clean по классам (LaMa)", () => {
    const settings = {
      clean_lama_bubble: false,
      clean_lama_thought: true,
      clean_lama_free_text: true,
      clean_lama_sfx: false,
    }
    expect(isLamaCleanClass(settings, 0)).toBe(false)
    expect(isLamaCleanClass(settings, 1)).toBe(true)
    expect(isLamaCleanClass(settings, 2)).toBe(true)
    expect(isLamaCleanClass(settings, 3)).toBe(false)
    expect(isLamaCleanClass(settings, 99)).toBe(false)
  })

  it("подставляет дефолты, если настройки ещё не пришли", () => {
    expect(isLamaCleanClass({}, 0)).toBe(false)
    expect(isLamaCleanClass({}, 1)).toBe(false)
    expect(isLamaCleanClass({}, 2)).toBe(true)
    expect(isLamaCleanClass({}, 3)).toBe(true)
  })

  it("оставляет только блоки с методом клина LaMa", () => {
    const blocks = [block("b0", 0), block("b1", 1), block("b2", 2), block("b3", 3)]
    const selected = selectLamaCleanBlocks(blocks, {
      clean_lama_bubble: true,
      clean_lama_thought: false,
      clean_lama_free_text: false,
      clean_lama_sfx: true,
    })
    expect(selected.map((b) => b.id)).toEqual(["b0", "b3"])
  })
})
