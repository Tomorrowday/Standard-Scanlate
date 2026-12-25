// manga_ui/__tests__/bubble-padding.test.ts
import { describe, expect, it } from "vitest"

import {
  clampBubblePaddingBase,
  DEFAULT_BUBBLE_PADDING_BASE,
  deriveBubblePaddingFromInkBox,
  isBubbleClass,
  MAX_BUBBLE_PADDING_BASE,
  ORIGINAL_INK_PADDING_SAFETY,
  resolveBubblePaddingValues,
  resolveBubbleTextFrame,
  resolvePaddingFromDrag,
} from "@/lib/typeset/layout/bubble-padding"

describe("clampBubblePaddingBase", () => {
  it("держит отступ в допустимых пределах и округляет до 0.5", () => {
    expect(clampBubblePaddingBase(undefined)).toBe(DEFAULT_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase("abc")).toBe(DEFAULT_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase(-5)).toBe(0)
    expect(clampBubblePaddingBase(100)).toBe(MAX_BUBBLE_PADDING_BASE)
    expect(clampBubblePaddingBase(3.26)).toBe(3.5)
    expect(clampBubblePaddingBase(3.24)).toBe(3)
  })
})

describe("deriveBubblePaddingFromInkBox", () => {
  it("нормализует слишком узкую рамку до квадратной с сохранением площади", () => {
    const derived = deriveBubblePaddingFromInkBox({
      x: 0.41,
      y: 0.12,
      width: 0.27,
      height: 0.74,
    })
    expect(derived).not.toBeNull()

    // Внутренняя зона в долях бабла после отступа.
    const innerW = 1 - (2 * derived!.x) / 100
    const innerH = 1 - (2 * derived!.y) / 100
    expect(innerW).toBeCloseTo(innerH, 0.02)

    // Площадь до/после нормализации сохраняется (с точностью округления до 0.5%).
    const safety = ORIGINAL_INK_PADDING_SAFETY / 100
    const rawArea = (0.27 + safety * 2) * (0.74 + safety * 2)
    expect(innerW * innerH).toBeCloseTo(rawArea, 0.02)
    expect(derived!.x).toBeGreaterThan(20)
    expect(derived!.x).toBeLessThan(30)
  })

  it("держит минимальный зазор от внешней рамки бабла", () => {
    const derived = deriveBubblePaddingFromInkBox({ x: 0, y: 0, width: 0.97, height: 0.97 })
    expect(derived!.x).toBeGreaterThanOrEqual(8)
    expect(derived!.y).toBeGreaterThanOrEqual(8)

    const wide = deriveBubblePaddingFromInkBox({ x: 0, y: 0, width: 0.95, height: 0.4 })
    expect(wide!.x).toBeGreaterThanOrEqual(8)
    expect(wide!.y).toBeGreaterThanOrEqual(8)
  })

  it("не сжимает уже широкую рамку по высоте", () => {
    const derived = deriveBubblePaddingFromInkBox({ x: 0.1, y: 0.2, width: 0.8, height: 0.3 })
    const innerW = 1 - (2 * derived!.x) / 100
    const innerH = 1 - (2 * derived!.y) / 100
    expect(innerW / innerH).toBeGreaterThan(1)
  })

  it("упрётся в расширенный максимум и игнорирует битый/слишком мелкий bbox", () => {
    expect(deriveBubblePaddingFromInkBox({ x: 0, y: 0, width: 0.01, height: 0.01 })).toBeNull()
    expect(deriveBubblePaddingFromInkBox({ x: 0, y: 0, width: 0.05, height: 0.05 })).toEqual({
      x: 45,
      y: 45,
    })
    expect(deriveBubblePaddingFromInkBox(undefined)).toBeNull()
  })
})

describe("resolveBubblePaddingValues", () => {
  const ink = { x: 0.1, y: 0.1, width: 0.7, height: 0.8 }

  it("без ручного отступа берёт авто по оригиналу", () => {
    const res = resolveBubblePaddingValues(
      { class_id: 0, originalInkBox: ink },
      4,
      4
    )
    expect(res.originX).toBe("original")
    expect(res.originY).toBe("original")
    expect(res.x).toBe(deriveBubblePaddingFromInkBox(ink)!.x)
  })

  it("ручной отступ перекрывает авто, а без inkBox используется глобальный", () => {
    const custom = resolveBubblePaddingValues(
      { class_id: 0, originalInkBox: ink, paddingX: 6 },
      4,
      4
    )
    expect(custom.x).toBe(6)
    expect(custom.originX).toBe("custom")
    expect(custom.originY).toBe("original")

    const globalOnly = resolveBubblePaddingValues({ class_id: 0 }, 7, 9)
    expect(globalOnly).toEqual({ x: 7, y: 9, originX: "global", originY: "global" })
  })

  it("Free Text/SFX не получают авто-отступ по оригиналу", () => {
    const res = resolveBubblePaddingValues(
      { class_id: 2, originalInkBox: ink },
      4,
      4
    )
    expect(res.originX).toBe("global")
    expect(res.x).toBe(4)
  })
})

describe("resolvePaddingFromDrag", () => {
  it("тянет правую сторону вправо — горизонтальный отступ уменьшается, вертикальный не трогается", () => {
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

  it("тянет левую сторону влево — отступ тоже уменьшается", () => {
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

  it("угол меняет обе оси и упирается в расширенный предел 45%", () => {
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
  it("задаёт отступ в процентах от сторон бабла (отдельно по ширине и высоте)", () => {
    const base = resolveBubbleTextFrame(240, 200, "rect", 0, 4, 4)
    expect(base.insetX).toBeCloseTo(240 * 0.04)
    expect(base.insetY).toBeCloseTo(200 * 0.04)
    expect(base.innerW).toBeCloseTo(240 * 0.92)
    expect(base.innerH).toBeCloseTo(200 * 0.92)
    expect(base.centerX).toBeCloseTo(120)
    expect(base.centerY).toBeCloseTo(100)

    // Разные проценты по осям.
    const mixed = resolveBubbleTextFrame(200, 100, "rect", 0, 10, 5)
    expect(mixed.insetX).toBeCloseTo(20)
    expect(mixed.insetY).toBeCloseTo(5)
    expect(mixed.innerW).toBeCloseTo(160)
    expect(mixed.innerH).toBeCloseTo(90)

    // Тот же физический бабл в 2× разрешении масштабируется пропорционально.
    const hiRes = resolveBubbleTextFrame(480, 400, "rect", 0, 4, 4)
    expect(hiRes.insetX).toBeCloseTo(base.insetX * 2)
    expect(hiRes.innerW).toBeCloseTo(base.innerW * 2)
  })

  it("внутренний эллипс овала — эллипс с уменьшенными на тот же процент полуосями", () => {
    const frame = resolveBubbleTextFrame(240, 360, "ellipse", 0, 5, 5)
    expect(frame.insetX).toBeCloseTo(12)
    expect(frame.insetY).toBeCloseTo(18)
    expect(frame.innerW).toBeCloseTo(216)
    expect(frame.innerH).toBeCloseTo(324)
    expect(frame.ellipseRx).toBeCloseTo(108)
    expect(frame.ellipseRy).toBeCloseTo(162)
  })

  it("крошечный бабл не схлопывается даже при максимальном проценте отступа", () => {
    const frame = resolveBubbleTextFrame(20, 20, "rect", 0, 20, 20)
    expect(frame.insetX).toBeCloseTo(4)
    expect(frame.innerW).toBeCloseTo(12)
    expect(frame.innerH).toBeCloseTo(12)
  })

  it("Free Text/SFX (2/3) не зависят от отступа баблов", () => {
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
