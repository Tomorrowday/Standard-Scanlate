// manga_ui/__tests__/kerning-settings.test.ts
import { describe, expect, it } from "vitest"

import {
  DEFAULT_KERNING_METRIC_BELOW,
  MAX_KERNING_METRIC_BELOW,
  normalizeKerningMetricBelow,
  normalizeKerningMetricBelowMap,
  resolveKerningModeForBlock,
  resolveKerningModeForFont,
} from "@/lib/typeset/kerning-settings"
import type { KerningSettingsSnapshot } from "@/lib/typeset/kerning-settings"

function snapshot(
  mode: "optical" | "metric",
  metricBelowByFont: Record<string, number> = {}
): KerningSettingsSnapshot {
  return { mode, metricBelowByFont }
}

describe("kerning threshold settings", () => {
  it("нормализует порог в диапазон 0..60", () => {
    expect(normalizeKerningMetricBelow(7.6)).toBe(8)
    expect(normalizeKerningMetricBelow(-5)).toBe(0)
    expect(normalizeKerningMetricBelow(999)).toBe(MAX_KERNING_METRIC_BELOW)
    expect(normalizeKerningMetricBelow("bad")).toBe(DEFAULT_KERNING_METRIC_BELOW)
  })

  it("нормализует карту порогов и отбрасывает мусор", () => {
    expect(
      normalizeKerningMetricBelowMap({
        "v_CCFaceFront": 12.4,
        "Betina Script": 0,
        "": 15,
        "Bad Font": "nope",
      })
    ).toEqual({
      v_CCFaceFront: 12,
      "Betina Script": 0,
    })
    expect(normalizeKerningMetricBelowMap(null)).toEqual({})
    expect(normalizeKerningMetricBelowMap([1, 2])).toEqual({})
  })

  it("по умолчанию использует 10: кегль 8 -> метрика, 10 -> оптика", () => {
    const settings = snapshot("optical")
    expect(resolveKerningModeForFont("v_CCFaceFront", 8, settings)).toBe("metric")
    expect(resolveKerningModeForFont("v_CCFaceFront", 9.9, settings)).toBe("metric")
    expect(resolveKerningModeForFont("v_CCFaceFront", 10, settings)).toBe("optical")
    expect(resolveKerningModeForFont("v_CCFaceFront", 14, settings)).toBe("optical")
  })

  it("учитывает индивидуальный порог шрифта и 0 как отключение", () => {
    const settings = snapshot("optical", {
      "v_CCFaceFront": 16,
      "Betina Script": 0,
    })
    expect(resolveKerningModeForFont("v_CCFaceFront", 15, settings)).toBe("metric")
    expect(resolveKerningModeForFont("v_CCFaceFront", 16, settings)).toBe("optical")
    expect(resolveKerningModeForFont("Betina Script", 6, settings)).toBe("optical")
    // Другой шрифт без настройки получает порог по умолчанию 10.
    expect(resolveKerningModeForFont("v_Augie", 8, settings)).toBe("metric")
    expect(resolveKerningModeForFont("v_Augie", 10, settings)).toBe("optical")
  })

  it("при глобальном метрическом режиме всегда возвращает метрику", () => {
    const settings = snapshot("metric", { "v_CCFaceFront": 0 })
    expect(resolveKerningModeForFont("v_CCFaceFront", 100, settings)).toBe("metric")
    expect(resolveKerningModeForFont("v_Augie", 6, settings)).toBe("metric")
  })

  it("для блока сравнивает базовый кегль (8 < 10 -> метрика), а не экранный/натуральный", () => {
    const settings = snapshot("optical")
    const smallBlock = { fontFamily: "v_CCFaceFront", fontSize: 8 }
    const normalBlock = { fontFamily: "v_CCFaceFront", fontSize: 12 }
    expect(resolveKerningModeForBlock(smallBlock, 14, true, settings)).toBe("metric")
    expect(resolveKerningModeForBlock(normalBlock, 14, true, settings)).toBe("optical")
    expect(
      resolveKerningModeForBlock(
        normalBlock,
        14,
        true,
        snapshot("optical", { "v_CCFaceFront": 13 })
      )
    ).toBe("metric")
  })
})
