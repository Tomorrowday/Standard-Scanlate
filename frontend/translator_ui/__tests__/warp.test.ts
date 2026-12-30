import { describe, expect, it } from "vitest"
import {
  WARP_POINT_COUNT,
  createPresetWarp,
  createQuadSampler,
  identityWarpGrid,
  identityWarpQuad,
  isWarpActive,
  mapWarpBlockPoint,
  normalizeTextWarp,
  normalizeWarpGrid,
  normalizeWarpQuad,
  presetToGrid,
  resolveTightWarpFrame,
  resolveWarpField,
  resolveWarpFrame,
  resolveWarpGrid,
  sampleWarpGrid,
  serializeTextWarp,
  warpDomainPointToBlock,
  warpEqual,
  warpNodeDomainPoints,
} from "@/lib/typeset/warp"
import { computeWarpBounds } from "@/lib/typeset/warp-render"
import { mapDbBlockToTextBlock } from "@/lib/typeset/mapping"

describe("warp geometry", () => {
  it("identity grid is 4x4 row-major over 0..1", () => {
    const grid = identityWarpGrid()
    expect(grid).toHaveLength(WARP_POINT_COUNT)
    expect(grid[0]).toEqual([0, 0])
    expect(grid[3]).toEqual([1, 0])
    expect(grid[12]).toEqual([0, 1])
    expect(grid[15]).toEqual([1, 1])
    expect(grid[5]).toEqual([1 / 3, 1 / 3])
  })

  it("every preset with zero params produces identity grid", () => {
    const identity = identityWarpGrid()
    for (const preset of [
      "arc",
      "arcLower",
      "arcUpper",
      "arch",
      "bulge",
      "shellLower",
      "shellUpper",
      "flag",
      "wave",
      "fish",
      "rise",
      "fishEye",
      "inflate",
      "squeeze",
      "twist",
    ] as const) {
      expect(presetToGrid({ preset, bend: 0, distortH: 0, distortV: 0 })).toEqual(identity)
    }
  })

  it("arc with positive bend rises in the center and is horizontally symmetric", () => {
    const grid = presetToGrid({ preset: "arc", bend: 50, distortH: 0, distortV: 0 })
    const topLeft = grid[0]
    const topCenter = grid[1] // x=1/3 (not exact center column), compare row mean
    const topRight = grid[3]
    expect(topLeft[0]).toBeCloseTo(1 - topRight[0], 5)
    expect(topLeft[1]).toBeCloseTo(topRight[1], 5)
    // Левая/правая точки опускаются, центральные поднимаются.
    expect(topLeft[1]).toBeGreaterThan(0)
    // Столбец 1 и 2 симметричны по x относительно 0.5.
    expect(topCenter[0] + grid[2][0]).toBeCloseTo(1, 5)
    expect(topCenter[1]).toBeCloseTo(grid[2][1], 5)
  })

  it("squeeze compresses horizontally with positive bend", () => {
    const grid = presetToGrid({ preset: "squeeze", bend: 60, distortH: 0, distortV: 0 })
    const leftMiddle = grid[4] // x=0, y=1/3
    const rightMiddle = grid[7]
    expect(leftMiddle[0]).toBeGreaterThan(0)
    expect(rightMiddle[0]).toBeLessThan(1)
    expect(leftMiddle[0] + rightMiddle[0]).toBeCloseTo(1, 5)
  })

  it("sampleWarpGrid reproduces control points of arbitrary grid", () => {
    const grid = identityWarpGrid().map(([x, y], idx) => [
      x + (idx % 4) * 0.03,
      y - (Math.floor(idx / 4) % 2) * 0.02,
    ]) as [number, number][]
    for (let row = 0; row < 4; row++) {
      for (let col = 0; col < 4; col++) {
        const p = sampleWarpGrid(grid, col / 3, row / 3)
        expect(p[0]).toBeCloseTo(grid[row * 4 + col][0], 6)
        expect(p[1]).toBeCloseTo(grid[row * 4 + col][1], 6)
      }
    }
  })

  it("sampleWarpGrid extrapolates outside [0,1] without NaN", () => {
    const grid = presetToGrid({ preset: "arc", bend: 40, distortH: 20, distortV: -30 })
    for (const [u, v] of [
      [-0.25, 0.5],
      [1.25, 0.5],
      [0.5, -0.25],
      [0.5, 1.25],
      [-0.25, -0.25],
    ]) {
      const p = sampleWarpGrid(grid, u, v)
      expect(Number.isFinite(p[0])).toBe(true)
      expect(Number.isFinite(p[1])).toBe(true)
    }
  })
})

describe("warp normalization / serialization", () => {
  it("normalizes JSON string, clamps params and rejects invalid values", () => {
    const warp = normalizeTextWarp(
      JSON.stringify({ preset: "wave", bend: 500, distortH: -500, distortV: "x" })
    )
    expect(warp).toEqual({
      preset: "wave",
      bend: 100,
      distortH: -100,
      distortV: 0,
      flipH: false,
      flipV: false,
    })
    expect(normalizeTextWarp("not-json")).toBeUndefined()
    expect(normalizeTextWarp({ preset: "unknown" })).toBeUndefined()
    expect(normalizeTextWarp({ preset: "none", bend: 10 })).toBeUndefined()
    expect(normalizeTextWarp(null)).toBeUndefined()
  })

  it("supports flip flags even without a preset", () => {
    const warp = normalizeTextWarp({ preset: "none", flipH: true })
    expect(warp).toMatchObject({ preset: "none", flipH: true, flipV: false })
    expect(isWarpActive(warp)).toBe(true)
    expect(serializeTextWarp(warp)).not.toBe("")
    const doubled = normalizeTextWarp({ preset: "arc", bend: 20, flipH: true, flipV: true })
    expect(doubled?.flipH).toBe(true)
    expect(doubled?.flipV).toBe(true)
  })

  it("custom preset requires a valid 16-point grid", () => {
    const grid = identityWarpGrid()
    const warp = normalizeTextWarp({ preset: "custom", grid })
    expect(warp?.preset).toBe("custom")
    expect(warp?.grid).toHaveLength(16)
    expect(normalizeTextWarp({ preset: "custom" })).toBeUndefined()
    expect(normalizeTextWarp({ preset: "custom", grid: grid.slice(0, 15) })).toBeUndefined()
    expect(normalizeWarpGrid([[0, 0], [1, 1]])).toBeUndefined()
  })

  it("serializes empty for no warp and round-trips presets", () => {
    expect(serializeTextWarp(undefined)).toBe("")
    expect(serializeTextWarp({ preset: "none", bend: 0, distortH: 0, distortV: 0 })).toBe("")
    const json = serializeTextWarp({ preset: "arc", bend: 35, distortH: 5, distortV: -10 })
    expect(normalizeTextWarp(json)).toEqual({
      preset: "arc",
      bend: 35,
      distortH: 5,
      distortV: -10,
      flipH: false,
      flipV: false,
    })
  })

  it("perspective requires 4 corners and is active", () => {
    const quad = identityWarpQuad()
    expect(normalizeWarpQuad(quad)).toHaveLength(4)
    const warp = normalizeTextWarp({ preset: "perspective", quad })
    expect(warp?.preset).toBe("perspective")
    expect(warp?.quad).toHaveLength(4)
    expect(normalizeTextWarp({ preset: "perspective" })).toBeUndefined()
    expect(normalizeTextWarp({ preset: "perspective", quad: quad.slice(0, 3) })).toBeUndefined()
    expect(isWarpActive(warp)).toBe(true)
  })

  it("createPresetWarp preserves shape when converting custom <-> perspective", () => {
    const perspective = createPresetWarp("perspective", {
      preset: "custom",
      grid: identityWarpGrid(),
      flipH: true,
    })
    expect(perspective.preset).toBe("perspective")
    expect(perspective.quad).toEqual(identityWarpQuad())
    expect(perspective.flipH).toBe(true)

    const custom = createPresetWarp("custom", {
      preset: "perspective",
      quad: [
        [0.2, 0],
        [0.8, 0],
        [1, 1],
        [0, 1],
      ],
    })
    expect(custom.preset).toBe("custom")
    expect(custom.grid).toHaveLength(16)
    expect(custom.grid?.[0][0]).toBeCloseTo(0.2, 5)
    expect(custom.grid?.[15][0]).toBeCloseTo(1, 5)
  })

  it("createPresetWarp bakes current preset into custom grid", () => {
    const arc = createPresetWarp("arc", { bend: 50, distortH: 0, distortV: 0 })
    const custom = createPresetWarp("custom", arc)
    expect(custom.preset).toBe("custom")
    expect(custom.grid).toEqual(presetToGrid(arc))
    const freshCustom = createPresetWarp("custom", undefined)
    expect(freshCustom.grid).toEqual(identityWarpGrid())
  })

  it("isWarpActive and warpEqual", () => {
    expect(isWarpActive(undefined)).toBe(false)
    expect(isWarpActive({ preset: "arc", bend: 0, distortH: 0, distortV: 0 })).toBe(false)
    expect(isWarpActive({ preset: "arc", bend: 1, distortH: 0, distortV: 0 })).toBe(true)
    expect(isWarpActive({ preset: "custom", bend: 0, distortH: 0, distortV: 0, grid: identityWarpGrid() })).toBe(true)
    expect(
      warpEqual(
        { preset: "arc", bend: 10, distortH: 0, distortV: 0 },
        { preset: "arc", bend: 10, distortH: 0, distortV: 0 }
      )
    ).toBe(true)
    expect(
      warpEqual(
        { preset: "arc", bend: 10, distortH: 0, distortV: 0 },
        { preset: "arc", bend: 11, distortH: 0, distortV: 0 }
      )
    ).toBe(false)
    expect(resolveWarpGrid({ preset: "arc", bend: 20, distortH: 0, distortV: 0 })).toHaveLength(16)
  })

  it("mapDbBlockToTextBlock parses warp from DB JSON and ignores garbage", () => {
    const mapped = mapDbBlockToTextBlock({
      id: "w1",
      warp: JSON.stringify({ preset: "bulge", bend: 40, distortH: 0, distortV: 0 }),
    })
    expect(mapped.warp).toEqual({
      preset: "bulge",
      bend: 40,
      distortH: 0,
      distortV: 0,
      flipH: false,
      flipV: false,
    })
    const invalid = mapDbBlockToTextBlock({ id: "w2", warp: "{oops" })
    expect(invalid.warp).toBeUndefined()
    const legacy = mapDbBlockToTextBlock({ id: "w3" })
    expect(legacy.warp).toBeUndefined()
  })
})

describe("warp field, frame and perspective", () => {
  it("quad sampler maps unit square corners and stays projective", () => {
    const quad: [number, number][] = [
      [0.1, 0.05],
      [0.9, 0.1],
      [1, 0.95],
      [0, 1],
    ]
    const sampler = createQuadSampler(quad)
    expect(sampler(0, 0)[0]).toBeCloseTo(0.1, 6)
    expect(sampler(0, 0)[1]).toBeCloseTo(0.05, 6)
    expect(sampler(1, 0)[0]).toBeCloseTo(0.9, 6)
    expect(sampler(1, 1)[0]).toBeCloseTo(1, 6)
    expect(sampler(0, 1)[1]).toBeCloseTo(1, 6)
    // Середина диагонали остаётся конечной и внутри описанного прямоугольника.
    const mid = sampler(0.5, 0.5)
    expect(mid[0]).toBeGreaterThan(0)
    expect(mid[0]).toBeLessThan(1)
    expect(Number.isFinite(mid[1])).toBe(true)
  })

  it("flip reflects letters around the text frame center", () => {
    const frame = { x0: 0.1, y0: 0.2, w: 0.8, h: 0.6 }
    const fieldH = resolveWarpField({ preset: "none", bend: 0, distortH: 0, distortV: 0, flipH: true })
    const fieldV = resolveWarpField({ preset: "none", bend: 0, distortH: 0, distortV: 0, flipV: true })
    const plain = resolveWarpField(undefined)
    const p = mapWarpBlockPoint(plain, frame, 0.1, 0.2)
    const ph = mapWarpBlockPoint(fieldH, frame, 0.1, 0.2)
    const pv = mapWarpBlockPoint(fieldV, frame, 0.1, 0.2)
    expect(ph[0]).toBeCloseTo(0.1 + 0.8 - (p[0] - 0.1), 6)
    expect(ph[1]).toBeCloseTo(p[1], 6)
    expect(pv[0]).toBeCloseTo(p[0], 6)
    expect(pv[1]).toBeCloseTo(0.2 + 0.6 - (p[1] - 0.2), 6)
  })

  it("mesh nodes now sit on the inner text frame, not the bubble border", () => {
    const frame = resolveWarpFrame(
      { class_id: 0, paddingX: 20, paddingY: 10 },
      { x: 8, y: 8 }
    )
    expect(frame).toEqual({ x0: 0.2, y0: 0.1, w: 0.6, h: 0.8 })
    const field = resolveWarpField(undefined)
    const domains = warpNodeDomainPoints(field)
    expect(domains).toHaveLength(16)
    const first = warpDomainPointToBlock(field, frame, domains[0][0], domains[0][1])
    const last = warpDomainPointToBlock(field, frame, domains[15][0], domains[15][1])
    expect(first[0]).toBeCloseTo(0.2, 6)
    expect(first[1]).toBeCloseTo(0.1, 6)
    expect(last[0]).toBeCloseTo(0.8, 6)
    expect(last[1]).toBeCloseTo(0.9, 6)
  })

  it("tight frame wraps actual text lines instead of empty padding", () => {
    const paddingFrame = { x0: 0.08, y0: 0.08, w: 0.84, h: 0.84 }
    const frame = resolveTightWarpFrame({
      boxPixelW: 1000,
      boxPixelH: 1000,
      lines: ["раз", "два"],
      lineWidthsPx: [200, 300],
      lineHeightPx: 100,
      paddingFrame,
      align: "center",
      shape: "rect",
    })
    // Ширина = 300px + 2*2.5% = 35%, высота = 200px + 2*1.5% = 23%.
    expect(frame.w).toBeCloseTo(0.35, 5)
    expect(frame.h).toBeCloseTo(0.23, 5)
    expect(frame.x0 + frame.w / 2).toBeCloseTo(0.5, 5)
    expect(frame.y0 + frame.h / 2).toBeCloseTo(0.5, 5)
    // Выравнивание влево прижимает рамку к левому краю padding-рамки.
    const left = resolveTightWarpFrame({
      boxPixelW: 1000,
      boxPixelH: 1000,
      lines: ["одна"],
      lineWidthsPx: [200],
      lineHeightPx: 100,
      paddingFrame,
      align: "left",
      shape: "rect",
    })
    expect(left.x0).toBeCloseTo(0.08, 5)
    expect(left.w).toBeCloseTo(0.25, 5)
  })

  it("perspective field exposes 4 corner nodes and applies perspective", () => {
    const warp = createPresetWarp("perspective")
    const field = resolveWarpField(warp)
    expect(field.kind).toBe("perspective")
    expect(warpNodeDomainPoints(field)).toHaveLength(4)
    expect(field.points).toHaveLength(4)
  })

  it("linearExtrapolateSample does not blow up far outside the unit square", () => {
    const field = resolveWarpField({ preset: "wave", bend: 56, distortH: -8, distortV: -6 })
    const p0 = field.sample(0, 0.5)
    const pFar = field.sample(-5, 0.5)
    expect(Number.isFinite(pFar[0])).toBe(true)
    expect(Number.isFinite(pFar[1])).toBe(true)
    // Линейное продолжение: далёкая точка не должна улетать на десятки.
    expect(Math.abs(pFar[0] - p0[0])).toBeLessThan(15)
    expect(Math.abs(pFar[1] - p0[1])).toBeLessThan(15)
  })

  it("warp bounds stay bounded for a small tight frame (shrunk font)", () => {
    const field = resolveWarpField({ preset: "wave", bend: 56, distortH: -8, distortV: -6 })
    const frame = { x0: 0.45, y0: 0.45, w: 0.1, h: 0.08 }
    const bounds = computeWarpBounds(field, frame)
    expect(bounds.maxX - bounds.minX).toBeLessThan(1)
    expect(bounds.maxY - bounds.minY).toBeLessThan(1)
    expect(bounds.minX).toBeGreaterThan(0)
    expect(bounds.maxX).toBeLessThan(1)
  })

  it("warp bounds do not explode for a custom grid with nodes outside 0..1", () => {
    const field = resolveWarpField({
      preset: "custom",
      bend: 0,
      distortH: 0,
      distortV: 0,
      grid: [
        [0.1411, 0.1466], [0.3764, 0.168], [0.6529, 0.0758], [1.0098, 0.0642],
        [0.0823, 0.3317], [0.3333, 0.3531], [0.6941, 0.2674], [0.9628, 0.2773],
        [0.0549, 0.693], [0.2687, 0.6996], [0.6961, 0.7326], [0.953, 0.6387],
        [0.0196, 0.9753], [0.3333, 1], [0.8078, 0.7463], [0.9686, 0.9193],
      ],
    })
    const frame = { x0: 0.1, y0: 0.26, w: 0.8, h: 0.48 }
    const bounds = computeWarpBounds(field, frame, { subdivision: 4 })
    expect(bounds.maxX - bounds.minX).toBeLessThan(1.5)
    expect(bounds.maxY - bounds.minY).toBeLessThan(1.5)
  })
})
