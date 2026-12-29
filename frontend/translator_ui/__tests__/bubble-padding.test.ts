// manga_ui/__tests__/bubble-padding.test.ts
import { describe, expect, it } from "vitest"

import {
  clampBubblePaddingBase,
  DEFAULT_BUBBLE_PADDING_BASE,
  isBubbleClass,
  MAX_BUBBLE_PADDING_BASE,
  resolveBubblePaddingValues,
  resolveBubbleTextFrame,
  resolvePaddingFromDrag,
} from "@/lib/typeset/layout/bubble-padding"

describe("clampBubblePaddingBase", () => {
  it("округляет к ближайшим 0.5 и ограничивает диапазон", () => {
    expect(clampBubblePaddingBase(undefined)).toBe(DEFAULT_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase("abc")).toBe(DEFAULT_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase(-5)).toBe(0)
    expect(clampBubblePaddingBase(100)).toBe(MAX_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase(3.26)).toBe(3.5)
    expect(clampBubblePaddingBase(3.24)).toBe(3)
  })
})

describe("resolveBubblePaddingValues", () => {
  const ink = { x: 0.1, y: 0.1, width: 0.7, height: 0.8 }

  it("без ручного отступа берёт единый глобальный процент для всех баблов", () => {
    const res = resolveBubblePaddingValues(
      { class_id: 0, originalInkBox: ink },
      8,
      8
    )
    expect(res.originX).toBe("global")
    expect(res.originY).toBe("global")
    expect(res.x).toBe(8)
    expect(res.y).toBe(8)
  })

  it("ручной отступ перекрывает глобальный, вторая ось остаётся глобальной", () => {
    const custom = resolveBubblePaddingValues(
      { class_id: 0, originalInkBox: ink, paddingX: 6 },
      8,
      8
    )
    expect(custom.x).toBe(6)
    expect(custom.originX).toBe("custom")
    expect(custom.originY).toBe("global")
    expect(custom.y).toBe(8)

    const globalOnly = resolveBubblePaddingValues({ class_id: 0 }, 7, 9)
    expect(globalOnly).toEqual({ x: 7, y: 9, originX: "global", originY: "global" })
  })

  it("Free Text/SFX не используют бабловый отступ", () => {
    const res = resolveBubblePaddingValues(
      { class_id: 2, originalInkBox: ink },
      8,
      8
    )
    expect(res.originX).toBe("global")
    expect(res.x).toBe(8)
  })
})

describe("resolvePaddingFromDrag", () => {
  it("перетаскивание правой стороны внутрь увеличивает отступ", () => {
    const res = resolvePaddingFromDrag({
      startPaddingX: 10,
      startPaddingY: 6,
      localFractionX: 0.05,
      localFractionY: 0.4,
      signX: 1,
      signY: 0,
    })
    expect(res).toEqual({ x: 5, y: 6 })
  })

  it("перетаскивание левой стороны наружу уменьшает отступ", () => {
    const res = resolvePaddingFromDrag({
      startPaddingX: 10,
      startPaddingY: 6,
      localFractionX: -0.04,
      localFractionY: 0,
      signX: -1,
      signY: 0,
    })
    expect(res).toEqual({ x: 6, y: 6 })
  })

  it("не даёт уйти за пределы 0–45%", () => {
    const res = resolvePaddingFromDrag({
      startPaddingX: 44,
      startPaddingY: 40,
      localFractionX: 0.2,
      localFractionY: 0.2,
      signX: -1,
      signY: -1,
    })
    expect(res).toEqual({ x: 45, y: 45 })
    expect(MAX_BUBBLE_PADDING_BASE).toBe(45)
  })
})

describe("resolveBubbleTextFrame", () => {
  it("строит внутреннюю рамку в процентах от внешней", () => {
    const base = resolveBubbleTextFrame(240, 200, "rect", 0, 4, 4)
    expect(base.insetX).toBeCloseTo(240 * 0.04)
    expect(base.insetY).toBeCloseTo(200 * 0.04)
    expect(base.innerW).toBeCloseTo(240 * 0.92)
    expect(base.innerH).toBeCloseTo(200 * 0.92)
    expect(base.centerX).toBeCloseTo(120)
    expect(base.centerY).toBeCloseTo(100)

    const mixed = resolveBubbleTextFrame(200, 100, "rect", 0, 10, 5)
    expect(mixed.insetX).toBeCloseTo(20)
    expect(mixed.insetY).toBeCloseTo(5)
    expect(mixed.innerW).toBeCloseTo(160)
    expect(mixed.innerH).toBeCloseTo(90)

    const hiRes = resolveBubbleTextFrame(480, 400, "rect", 0, 4, 4)
    expect(hiRes.insetX).toBeCloseTo(base.insetX * 2)
    expect(hiRes.innerW).toBeCloseTo(base.innerW * 2)
  })

  it("эллипс получает эллипс с уменьшенными на тот же процент полуосями", () => {
    const frame = resolveBubbleTextFrame(240, 360, "ellipse", 0, 5, 5)
    expect(frame.insetX).toBeCloseTo(12)
    expect(frame.insetY).toBeCloseTo(18)
    expect(frame.innerW).toBeCloseTo(216)
    expect(frame.innerH).toBeCloseTo(324)
    expect(frame.ellipseRx).toBeCloseTo(108)
    expect(frame.ellipseRy).toBeCloseTo(162)
  })

  it("слишком большой отступ не схлопывает рамку", () => {
    const frame = resolveBubbleTextFrame(20, 20, "rect", 0, 20, 20)
    expect(frame.insetX).toBeCloseTo(4)
    expect(frame.innerW).toBeCloseTo(12)
    expect(frame.innerH).toBeCloseTo(12)
  })

  it("Free Text/SFX (2/3) не зависят от баблового отступа", () => {
    expect(isBubbleClass(0)).toBe(true)
    expect(isBubbleClass(1)).toBe(true)
    expect(isBubbleClass(2)).toBe(false)
    expect(isBubbleClass(3)).toBe(false)

    const smallPad = resolveBubbleTextFrame(240, 200, "rect", 2, 1, 1)
    const bigPad = resolveBubbleTextFrame(240, 200, "rect", 2, 15, 15)
    expect(smallPad.innerW).toBe(bigPad.innerW)
    expect(smallPad.innerH).toBe(bigPad.innerH)
    expect(smallPad.innerW).toBeCloseTo(240 * 0.9)
    expect(smallPad.innerH).toBeCloseTo(200 * 0.95)
  })
})
