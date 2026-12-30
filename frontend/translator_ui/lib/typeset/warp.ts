// manga_ui/lib/typeset/warp.ts
// Чистая геометрия деформации текста (аналог Warp Text / Distort в Photoshop):
// пресеты с Bend / Horizontal Distort / Vertical Distort, свободная сетка 4x4,
// перспектива по 4 углам и отражение по горизонтали/вертикали.
// Неразрушающая: хранится в блоке, применяется при рендере.
//
// Координаты сетки/углов заданы в долях текстовой области блока (внутренней
// рамки с учётом отступов бабла), поэтому узлы лежат прямо на тексте, а не на
// пустых полях, и все 16 узлов реально влияют на буквы.

import type { TextAlign, TextWarp, WarpPoint, WarpPreset } from "../types"
import {
  isBubbleClass,
  resolveBubblePaddingValues,
} from "./layout/bubble-padding"

export const WARP_GRID_COLS = 4
export const WARP_GRID_ROWS = 4
export const WARP_POINT_COUNT = WARP_GRID_COLS * WARP_GRID_ROWS
export const WARP_QUAD_POINT_COUNT = 4
export const WARP_PARAM_MIN = -100
export const WARP_PARAM_MAX = 100
/** Пределы координат узлов/углов в долях текстовой области. */
export const WARP_POINT_MIN = -1.5
export const WARP_POINT_MAX = 2.5

export interface WarpPresetInfo {
  id: WarpPreset
  label: string
  description: string
}

export const WARP_PRESETS: WarpPresetInfo[] = [
  { id: "none", label: "Нет", description: "Без деформации" },
  { id: "arc", label: "Дуга", description: "Плавная дуга по всей высоте" },
  { id: "arcLower", label: "Дуга вниз", description: "Дуга сильнее у нижнего края" },
  { id: "arcUpper", label: "Дуга вверх", description: "Дуга сильнее у верхнего края" },
  { id: "arch", label: "Арка", description: "Крутая арка с прямыми боками" },
  { id: "bulge", label: "Выпуклость", description: "Выпуклость из центра" },
  { id: "shellLower", label: "Ракушка вниз", description: "Нижний край выгнут дугой" },
  { id: "shellUpper", label: "Ракушка вверх", description: "Верхний край выгнут дугой" },
  { id: "flag", label: "Флаг", description: "Волна как на флаге" },
  { id: "wave", label: "Волна", description: "Горизонтальная волна" },
  { id: "fish", label: "Рыба", description: "Волна с сужением к краю" },
  { id: "rise", label: "Подъём", description: "Текст поднимается вправо" },
  { id: "fishEye", label: "Рыбий глаз", description: "Сильное увеличение центра" },
  { id: "inflate", label: "Надуть", description: "Вытягивание из центра" },
  { id: "squeeze", label: "Сжатие", description: "Сжатие к центру" },
  { id: "twist", label: "Скручивание", description: "Закручивание вокруг центра" },
  { id: "perspective", label: "Перспектива", description: "4 угла: наклоните плоскость текста, как экран" },
  { id: "custom", label: "Свободная", description: "Свободная сетка 4×4 — тяните узлы" },
]

const VALID_PRESETS = new Set<string>(WARP_PRESETS.map((p) => p.id))

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

function clampParam(value: unknown): number {
  const num = Number(value)
  if (!Number.isFinite(num)) return 0
  return clamp(num, WARP_PARAM_MIN, WARP_PARAM_MAX)
}

function clampPointCoord(value: unknown): number | null {
  const num = Number(value)
  if (!Number.isFinite(num)) return null
  return clamp(num, WARP_POINT_MIN, WARP_POINT_MAX)
}

export function identityWarpGrid(): WarpPoint[] {
  const grid: WarpPoint[] = []
  for (let row = 0; row < WARP_GRID_ROWS; row++) {
    for (let col = 0; col < WARP_GRID_COLS; col++) {
      grid.push([col / (WARP_GRID_COLS - 1), row / (WARP_GRID_ROWS - 1)])
    }
  }
  return grid
}

/** Углы перспективы: TL, TR, BR, BL (по часовой стрелке). */
export function identityWarpQuad(): WarpPoint[] {
  return [
    [0, 0],
    [1, 0],
    [1, 1],
    [0, 1],
  ]
}

export function normalizeWarpGrid(raw: unknown): WarpPoint[] | undefined {
  if (!Array.isArray(raw) || raw.length !== WARP_POINT_COUNT) return undefined
  const points: WarpPoint[] = []
  for (const item of raw) {
    if (!Array.isArray(item) || item.length !== 2) return undefined
    const x = clampPointCoord(item[0])
    const y = clampPointCoord(item[1])
    if (x === null || y === null) return undefined
    points.push([x, y])
  }
  return points
}

export function normalizeWarpQuad(raw: unknown): WarpPoint[] | undefined {
  if (!Array.isArray(raw) || raw.length !== WARP_QUAD_POINT_COUNT) return undefined
  const points: WarpPoint[] = []
  for (const item of raw) {
    if (!Array.isArray(item) || item.length !== 2) return undefined
    const x = clampPointCoord(item[0])
    const y = clampPointCoord(item[1])
    if (x === null || y === null) return undefined
    points.push([x, y])
  }
  return points
}

/**
 * Приводит деформацию из БД/API (JSON-строка или объект) к каноническому виду.
 * Возвращает undefined для «без деформации» и любого невалидного значения.
 */
export function normalizeTextWarp(raw: unknown): TextWarp | undefined {
  if (raw === null || raw === undefined || raw === "") return undefined
  let data: unknown = raw
  if (typeof raw === "string") {
    try {
      data = JSON.parse(raw)
    } catch {
      return undefined
    }
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return undefined
  const obj = data as Record<string, unknown>
  const preset = String(obj.preset ?? "none") as WarpPreset
  if (!VALID_PRESETS.has(preset)) return undefined
  const flipH = Boolean(obj.flipH)
  const flipV = Boolean(obj.flipV)
  const warp: TextWarp = {
    preset,
    bend: preset === "none" ? 0 : clampParam(obj.bend),
    distortH: preset === "none" ? 0 : clampParam(obj.distortH),
    distortV: preset === "none" ? 0 : clampParam(obj.distortV),
    flipH,
    flipV,
  }
  if (preset === "custom") {
    const grid = normalizeWarpGrid(obj.grid)
    if (!grid) return undefined
    warp.grid = grid
  } else if (preset === "perspective") {
    const quad = normalizeWarpQuad(obj.quad)
    if (!quad) return undefined
    warp.quad = quad
  } else if (preset === "none" && !flipH && !flipV) {
    return undefined
  }
  return warp
}

/** Сериализация для API: "" — сбросить, JSON — записать. */
export function serializeTextWarp(warp?: TextWarp | null): string {
  const normalized = normalizeTextWarp(warp)
  if (!normalized) return ""
  return JSON.stringify(normalized)
}

function gridFromBase(base?: Partial<TextWarp>): WarpPoint[] {
  if (base?.preset === "custom") {
    const grid = normalizeWarpGrid(base.grid)
    if (grid) return grid
  }
  if (base?.preset === "perspective") {
    const quad = normalizeWarpQuad(base.quad)
    if (quad) {
      const sampler = createQuadSampler(quad)
      const grid: WarpPoint[] = []
      for (let row = 0; row < WARP_GRID_ROWS; row++) {
        for (let col = 0; col < WARP_GRID_COLS; col++) {
          grid.push(sampler(col / (WARP_GRID_COLS - 1), row / (WARP_GRID_ROWS - 1)))
        }
      }
      return grid
    }
  }
  if (base?.preset && base.preset !== "none" && base.preset !== "custom") {
    return presetToGrid(base as TextWarp)
  }
  return identityWarpGrid()
}

function quadFromBase(base?: Partial<TextWarp>): WarpPoint[] {
  if (base?.preset === "perspective") {
    const quad = normalizeWarpQuad(base.quad)
    if (quad) return quad
  }
  if (base?.preset === "custom") {
    const grid = normalizeWarpGrid(base.grid)
    if (grid) {
      return [
        [grid[0][0], grid[0][1]],
        [grid[3][0], grid[3][1]],
        [grid[15][0], grid[15][1]],
        [grid[12][0], grid[12][1]],
      ]
    }
  }
  if (base?.preset && base.preset !== "none" && base.preset !== "perspective") {
    const grid = presetToGrid(base as TextWarp)
    return [
      [grid[0][0], grid[0][1]],
      [grid[3][0], grid[3][1]],
      [grid[15][0], grid[15][1]],
      [grid[12][0], grid[12][1]],
    ]
  }
  return identityWarpQuad()
}

export function createPresetWarp(preset: WarpPreset, base?: Partial<TextWarp>): TextWarp {
  const flipH = Boolean(base?.flipH)
  const flipV = Boolean(base?.flipV)
  if (preset === "none") {
    return { preset: "none", bend: 0, distortH: 0, distortV: 0, flipH, flipV }
  }
  if (preset === "custom") {
    const source = gridFromBase(base)
    return {
      preset: "custom",
      bend: 0,
      distortH: 0,
      distortV: 0,
      flipH,
      flipV,
      grid: source.map((p) => [p[0], p[1]] as WarpPoint),
    }
  }
  if (preset === "perspective") {
    const quad = quadFromBase(base)
    return {
      preset: "perspective",
      bend: 0,
      distortH: 0,
      distortV: 0,
      flipH,
      flipV,
      quad: quad.map((p) => [p[0], p[1]] as WarpPoint),
    }
  }
  return {
    preset,
    bend: clampParam(base?.bend ?? 0),
    distortH: clampParam(base?.distortH ?? 0),
    distortV: clampParam(base?.distortV ?? 0),
    flipH,
    flipV,
  }
}

/** Пресет + параметры → сетка 4x4 (без деформации при нулевых параметрах). */
export function presetToGrid(warp: Pick<TextWarp, "preset" | "bend" | "distortH" | "distortV">): WarpPoint[] {
  const preset = warp.preset
  if (preset === "none" || preset === "custom" || preset === "perspective") {
    return identityWarpGrid()
  }
  const b = clampParam(warp.bend) / 100
  const h = clampParam(warp.distortH) / 100
  const vd = clampParam(warp.distortV) / 100
  const grid: WarpPoint[] = []
  for (let row = 0; row < WARP_GRID_ROWS; row++) {
    const v = row / (WARP_GRID_ROWS - 1)
    for (let col = 0; col < WARP_GRID_COLS; col++) {
      const u = col / (WARP_GRID_COLS - 1)
      grid.push(applyPresetToPoint(preset, u, v, b, h, vd))
    }
  }
  return grid
}

function applyPresetToPoint(
  preset: WarpPreset,
  u: number,
  v: number,
  b: number,
  h: number,
  vd: number
): WarpPoint {
  const s = u - 0.5
  const t = v - 0.5
  const sx = s * 2
  const ty = t * 2
  const r2 = sx * sx + ty * ty
  const r = Math.sqrt(r2)
  const bow = sx * sx - 1 / 3

  let x = u
  let y = v

  switch (preset) {
    case "arc":
      y += b * 0.35 * bow
      break
    case "arcLower":
      y += b * 0.35 * bow * (0.35 + 0.65 * v)
      break
    case "arcUpper":
      y += b * 0.35 * bow * (1 - 0.65 * v)
      break
    case "arch":
      y += b * 0.3 * (sx * sx * sx * sx - 0.2)
      break
    case "bulge": {
      const f = 1 + b * 0.5 * (1 - r2 / 2)
      x = 0.5 + s * f
      y = 0.5 + t * f
      break
    }
    case "shellLower":
      y += b * 0.32 * bow * (0.25 + 0.75 * v)
      x += b * 0.08 * sx * (v - 0.5)
      break
    case "shellUpper":
      y += b * 0.32 * bow * (1 - 0.75 * v)
      x += b * 0.08 * sx * (0.5 - v)
      break
    case "flag": {
      const wave = Math.sin(Math.PI * sx)
      y += b * 0.28 * wave * (1 - 0.45 * ty)
      break
    }
    case "wave": {
      const wave = Math.sin(Math.PI * 1.5 * sx)
      y += b * 0.26 * wave
      break
    }
    case "fish": {
      const wave = Math.sin(Math.PI * sx)
      const wave2 = Math.sin(Math.PI * 1.5 * sx)
      x = 0.5 + s * (1 + b * 0.18 * wave)
      y = 0.5 + t * (1 - b * 0.1 * wave) + b * 0.2 * wave2 * (0.5 + 0.5 * v)
      break
    }
    case "rise":
      y -= b * 0.4 * sx
      break
    case "fishEye": {
      const f = 1 + b * 0.8 * Math.pow(Math.max(0, 1 - r2 / 2), 1.2)
      x = 0.5 + s * f
      y = 0.5 + t * f
      break
    }
    case "inflate": {
      const k = 1 - r2 / 2
      x = 0.5 + s * (1 + b * 0.2 * k)
      y = 0.5 + t * (1 + b * 0.55 * k)
      break
    }
    case "squeeze": {
      const xk = 1 - b * 0.35 * (1 - (ty * ty) / 2)
      const yk = 1 + b * 0.25 * (1 - (sx * sx) / 2)
      x = 0.5 + s * xk
      y = 0.5 + t * yk
      break
    }
    case "twist": {
      const angle = b * 0.9 * r
      const cos = Math.cos(angle)
      const sin = Math.sin(angle)
      x = 0.5 + s * cos - t * sin
      y = 0.5 + s * sin + t * cos
      break
    }
    default:
      break
  }

  // Горизонтальное/вертикальное искажение работает поверх любого пресета.
  x += h * 0.22 * sx * ty
  y += vd * 0.22 * ty * Math.abs(sx)

  return [x, y]
}

function cubic1d(p0: number, p1: number, p2: number, p3: number, t: number): number {
  const t2 = t * t
  const t3 = t2 * t
  return (
    0.5 *
    (2 * p1 +
      (-p0 + p2) * t +
      (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
      (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
  )
}

function gridAt(grid: WarpPoint[], row: number, col: number): WarpPoint {
  // Экстраполяция за пределы сетки линейным продолжением крайних ячеек.
  if (row < 0) {
    const a = gridAt(grid, 0, col)
    const b = gridAt(grid, 1, col)
    return [2 * a[0] - b[0], 2 * a[1] - b[1]]
  }
  if (row > WARP_GRID_ROWS - 1) {
    const a = gridAt(grid, WARP_GRID_ROWS - 1, col)
    const b = gridAt(grid, WARP_GRID_ROWS - 2, col)
    return [2 * a[0] - b[0], 2 * a[1] - b[1]]
  }
  if (col < 0) {
    const a = gridAt(grid, row, 0)
    const b = gridAt(grid, row, 1)
    return [2 * a[0] - b[0], 2 * a[1] - b[1]]
  }
  if (col > WARP_GRID_COLS - 1) {
    const a = gridAt(grid, row, WARP_GRID_COLS - 1)
    const b = gridAt(grid, row, WARP_GRID_COLS - 2)
    return [2 * a[0] - b[0], 2 * a[1] - b[1]]
  }
  return grid[row * WARP_GRID_COLS + col]
}

function sampleWarpGridCubic(grid: WarpPoint[], u: number, v: number): WarpPoint {
  const su = u * (WARP_GRID_COLS - 1)
  const sv = v * (WARP_GRID_ROWS - 1)
  const col = clamp(Math.floor(su), 0, WARP_GRID_COLS - 2)
  const row = clamp(Math.floor(sv), 0, WARP_GRID_ROWS - 2)
  const tu = su - col
  const tv = sv - row

  const rows: WarpPoint[] = []
  for (let k = row - 1; k <= row + 2; k++) {
    const p0 = gridAt(grid, k, col - 1)
    const p1 = gridAt(grid, k, col)
    const p2 = gridAt(grid, k, col + 1)
    const p3 = gridAt(grid, k, col + 2)
    rows.push([
      cubic1d(p0[0], p1[0], p2[0], p3[0], tu),
      cubic1d(p0[1], p1[1], p2[1], p3[1], tu),
    ])
  }
  return [
    cubic1d(rows[0][0], rows[1][0], rows[2][0], rows[3][0], tv),
    cubic1d(rows[0][1], rows[1][1], rows[2][1], rows[3][1], tv),
  ]
}

/**
 * Ограниченная экстраполяция отображения за пределы [0, 1]^2.
 * Внутри области используется исходная функция (Catmull-Rom / перспектива),
 * снаружи — линейное продолжение по касательной на границе. Полиномиальная
 * экстраполяция Catmull-Rom (t^3) при больших выносах (например, когда
 * текстовая рамка маленькая, а вокруг неё есть поля блока) давала огромные
 * координаты, раздувала canvas и ломала рендер.
 */
export function linearExtrapolateSample(
  sample: (u: number, v: number) => WarpPoint,
  u: number,
  v: number
): WarpPoint {
  const cu = clamp(u, 0, 1)
  const cv = clamp(v, 0, 1)
  if (cu === u && cv === v) return sample(cu, cv)

  const du = u - cu
  const dv = v - cv
  const p00 = sample(cu, cv)
  const eps = 1e-3
  const su = du < 0 ? 1 : -1
  const sv = dv < 0 ? 1 : -1
  const u2 = clamp(cu + su * eps, 0, 1)
  const v2 = clamp(cv + sv * eps, 0, 1)

  if (du !== 0 && dv !== 0) {
    const p10 = sample(u2, cv)
    const p01 = sample(cu, v2)
    const p11 = sample(u2, v2)
    const tu = du / (u2 - cu || eps)
    const tv = dv / (v2 - cv || eps)
    return [
      p00[0] +
        tu * (p10[0] - p00[0]) +
        tv * (p01[0] - p00[0]) +
        tu * tv * (p11[0] - p10[0] - p01[0] + p00[0]),
      p00[1] +
        tu * (p10[1] - p00[1]) +
        tv * (p01[1] - p00[1]) +
        tu * tv * (p11[1] - p10[1] - p01[1] + p00[1]),
    ]
  }
  if (du !== 0) {
    const p10 = sample(u2, cv)
    const tu = du / (u2 - cu || eps)
    return [p00[0] + tu * (p10[0] - p00[0]), p00[1] + tu * (p10[1] - p00[1])]
  }
  const p01 = sample(cu, v2)
  const tv = dv / (v2 - cv || eps)
  return [p00[0] + tv * (p01[0] - p00[0]), p00[1] + tv * (p01[1] - p00[1])]
}

/**
 * Гладкое (Catmull-Rom) отображение точки (u, v) через сетку 4x4.
 * За пределами [0, 1] продолжается линейно (без кубического разлёта).
 */
export function sampleWarpGrid(grid: WarpPoint[], u: number, v: number): WarpPoint {
  return linearExtrapolateSample((su, sv) => sampleWarpGridCubic(grid, su, sv), u, v)
}

/**
 * Проективное отображение единичного квадрата на четырёхугольник
 * (TL, TR, BR, BL). Прямые остаются прямыми — как у текста на экране.
 */
export function createQuadSampler(quad: WarpPoint[]): (u: number, v: number) => WarpPoint {
  const q = normalizeWarpQuad(quad) ?? identityWarpQuad()
  const [tl, tr, br, bl] = q
  const x0 = tl[0]
  const y0 = tl[1]
  const x1 = tr[0]
  const y1 = tr[1]
  const x2 = br[0]
  const y2 = br[1]
  const x3 = bl[0]
  const y3 = bl[1]

  const dx1 = x1 - x2
  const dx2 = x3 - x2
  const dx3 = x0 - x1 + x2 - x3
  const dy1 = y1 - y2
  const dy2 = y3 - y2
  const dy3 = y0 - y1 + y2 - y3
  const det = dx1 * dy2 - dx2 * dy1

  let a: number
  let b: number
  let c: number
  let d: number
  let e: number
  let f: number
  let g = 0
  let h = 0

  if (Math.abs(dx3) < 1e-9 && Math.abs(dy3) < 1e-9 || Math.abs(det) < 1e-9) {
    // Параллелограмм (или вырожденный случай) — аффинное отображение.
    a = x1 - x0
    b = x3 - x0
    c = x0
    d = y1 - y0
    e = y3 - y0
    f = y0
  } else {
    g = (dx3 * dy2 - dx2 * dy3) / det
    h = (dx1 * dy3 - dx3 * dy1) / det
    a = x1 - x0 + g * x1
    b = x3 - x0 + h * x3
    c = x0
    d = y1 - y0 + g * y1
    e = y3 - y0 + h * y3
    f = y0
  }

  return (u: number, v: number): WarpPoint => {
    const w = g * u + h * v + 1
    if (Math.abs(w) < 0.06) {
      // Около горизонта/за пределами области — билинейный запас без разноса.
      const iu = 1 - u
      const iv = 1 - v
      return [
        iu * iv * x0 + u * iv * x1 + u * v * x2 + iu * v * x3,
        iu * iv * y0 + u * iv * y1 + u * v * y2 + iu * v * y3,
      ]
    }
    return [(a * u + b * v + c) / w, (d * u + e * v + f) / w]
  }
}

/** Текстовая область блока в долях его рамки (куда вписана вёрстка). */
export interface WarpFrame {
  x0: number
  y0: number
  w: number
  h: number
}

export function resolveWarpFrame(
  block:
    | {
        class_id?: number | null
        paddingX?: number | null
        paddingY?: number | null
      }
    | null
    | undefined,
  globalPadding?: { x: number; y: number }
): WarpFrame {
  if (!isBubbleClass(block?.class_id)) {
    // Free Text / SFX: LEGACY_WIDTH_RATIO = 0.90, LEGACY_HEIGHT_RATIO = 0.95.
    return { x0: 0.05, y0: 0.025, w: 0.9, h: 0.95 }
  }
  const gx = globalPadding?.x ?? 8
  const gy = globalPadding?.y ?? gx
  const resolved = resolveBubblePaddingValues(block, gx, gy)
  const x0 = clamp(resolved.x, 0, 45) / 100
  const y0 = clamp(resolved.y, 0, 45) / 100
  return {
    x0,
    y0,
    w: Math.max(0.05, 1 - 2 * x0),
    h: Math.max(0.05, 1 - 2 * y0),
  }
}

export interface TightWarpFrameParams {
  /** Размер рамки блока в тех же px, в которых измерены строки. */
  boxPixelW: number
  boxPixelH: number
  lines: string[]
  /** Ширины каждой строки в px (в тех же единицах, что и boxPixelW). */
  lineWidthsPx: number[]
  lineHeightPx: number
  /** Внешняя рамка с отступами — запасной вариант и ориентир выравнивания. */
  paddingFrame: WarpFrame
  align?: TextAlign
  shape?: "rect" | "ellipse"
}

/**
 * Плотная рамка деформации по реальным строкам текста (а не по пустым полям
 * бабла): все 16 узлов сетки ложатся вокруг букв, крайние сразу гнут края
 * строк, а не пустоту. Небольшой запас оставляет место обводке и пунктуации.
 */
export function resolveTightWarpFrame(params: TightWarpFrameParams): WarpFrame {
  const {
    boxPixelW,
    boxPixelH,
    lines,
    lineWidthsPx,
    lineHeightPx,
    paddingFrame,
  } = params
  if (
    !(boxPixelW > 0) ||
    !(boxPixelH > 0) ||
    !(lineHeightPx > 0) ||
    lines.length === 0
  ) {
    return paddingFrame
  }
  const PAD_X = 0.025
  const PAD_Y = 0.015

  const totalHpx = lines.length * lineHeightPx
  const hFrac = clamp(totalHpx / boxPixelH + PAD_Y * 2, 0.06, 1.15)
  const y0 = 0.5 - hFrac / 2
  const y1 = 0.5 + hFrac / 2

  const maxWidthPx = Math.max(0, ...lineWidthsPx)
  const wFrac = clamp(maxWidthPx / boxPixelW + PAD_X * 2, 0.08, 1.15)

  const align: TextAlign =
    params.shape === "ellipse" ? "center" : params.align || "center"
  let x0: number
  if (align === "left") {
    x0 = paddingFrame.x0
  } else if (align === "right") {
    x0 = paddingFrame.x0 + paddingFrame.w - wFrac
  } else {
    const cx = paddingFrame.x0 + paddingFrame.w / 2
    x0 = cx - wFrac / 2
  }
  return { x0, y0, w: wFrac, h: y1 - y0 }
}

export interface WarpField {
  kind: "grid" | "perspective"
  preset: WarpPreset
  flipH: boolean
  flipV: boolean
  /** 16 точек сетки или 4 угла квада (в координатах текстовой области). */
  points: WarpPoint[]
  /** Отображение координат текстовой области → координаты текстовой области (с отражением). */
  sample: (u: number, v: number) => WarpPoint
}

/** Готовое к рендеру поле деформации (с учётом пресета/сетки/углов/отражений). */
export function resolveWarpField(warp?: TextWarp | null): WarpField {
  const normalized = normalizeTextWarp(warp)
  const flipH = Boolean(normalized?.flipH)
  const flipV = Boolean(normalized?.flipV)
  const preset: WarpPreset = normalized?.preset ?? "none"
  const applyFlip = (p: WarpPoint): WarpPoint => [
    flipH ? 1 - p[0] : p[0],
    flipV ? 1 - p[1] : p[1],
  ]

  if (preset === "perspective") {
    const quad =
      normalized?.quad && normalized.quad.length === WARP_QUAD_POINT_COUNT
        ? normalized.quad
        : identityWarpQuad()
    const sampler = createQuadSampler(quad)
    return {
      kind: "perspective",
      preset,
      flipH,
      flipV,
      points: quad,
      sample: (u, v) => applyFlip(linearExtrapolateSample(sampler, u, v)),
    }
  }

  let grid: WarpPoint[]
  if (preset === "custom" && normalized?.grid) {
    grid = normalized.grid
  } else if (preset === "none") {
    grid = identityWarpGrid()
  } else if (normalized) {
    grid = presetToGrid(normalized)
  } else {
    grid = identityWarpGrid()
  }
  return {
    kind: "grid",
    preset,
    flipH,
    flipV,
    points: grid,
    sample: (u, v) => applyFlip(sampleWarpGrid(grid, u, v)),
  }
}

/** Координаты вершины поля (сетка 4x4 или 4 угла) в долях текстовой области. */
export function warpNodeDomainPoints(field: WarpField): WarpPoint[] {
  if (field.kind === "perspective") {
    return [
      [0, 0],
      [1, 0],
      [1, 1],
      [0, 1],
    ]
  }
  const pts: WarpPoint[] = []
  for (let row = 0; row < WARP_GRID_ROWS; row++) {
    for (let col = 0; col < WARP_GRID_COLS; col++) {
      pts.push([col / (WARP_GRID_COLS - 1), row / (WARP_GRID_ROWS - 1)])
    }
  }
  return pts
}

/** Точка текстовой области → точка рамки блока. */
export function warpDomainPointToBlock(
  field: WarpField,
  frame: WarpFrame,
  u: number,
  v: number
): WarpPoint {
  const p = field.sample(u, v)
  return [frame.x0 + p[0] * frame.w, frame.y0 + p[1] * frame.h]
}

/** Точка рамки блока → деформированная точка рамки блока. */
export function mapWarpBlockPoint(
  field: WarpField,
  frame: WarpFrame,
  u: number,
  v: number
): WarpPoint {
  const wu = (u - frame.x0) / frame.w
  const wv = (v - frame.y0) / frame.h
  return warpDomainPointToBlock(field, frame, wu, wv)
}

/** Итоговая сетка блока (для пресетов вычисляется, для perspective — выборка 4x4). */
export function resolveWarpGrid(warp?: TextWarp | null): WarpPoint[] | undefined {
  const normalized = normalizeTextWarp(warp)
  if (!normalized) return undefined
  if (normalized.preset === "custom" && normalized.grid) return normalized.grid
  if (normalized.preset === "perspective" && normalized.quad) {
    const sampler = createQuadSampler(normalized.quad)
    const grid: WarpPoint[] = []
    for (let row = 0; row < WARP_GRID_ROWS; row++) {
      for (let col = 0; col < WARP_GRID_COLS; col++) {
        grid.push(sampler(col / (WARP_GRID_COLS - 1), row / (WARP_GRID_ROWS - 1)))
      }
    }
    return grid
  }
  return presetToGrid(normalized)
}

export function isWarpActive(warp?: TextWarp | null): boolean {
  const normalized = normalizeTextWarp(warp)
  if (!normalized) return false
  if (normalized.flipH || normalized.flipV) return true
  if (normalized.preset === "custom" || normalized.preset === "perspective") return true
  return (
    normalized.bend !== 0 ||
    normalized.distortH !== 0 ||
    normalized.distortV !== 0
  )
}

function samePointList(a?: WarpPoint[], b?: WarpPoint[]): boolean {
  if (!a || !b) return !a && !b
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    if (a[i][0] !== b[i][0] || a[i][1] !== b[i][1]) return false
  }
  return true
}

export function warpEqual(a?: TextWarp | null, b?: TextWarp | null): boolean {
  const na = normalizeTextWarp(a)
  const nb = normalizeTextWarp(b)
  if (!na || !nb) return !na && !nb
  if (
    na.preset !== nb.preset ||
    na.bend !== nb.bend ||
    na.distortH !== nb.distortH ||
    na.distortV !== nb.distortV ||
    Boolean(na.flipH) !== Boolean(nb.flipH) ||
    Boolean(na.flipV) !== Boolean(nb.flipV)
  ) {
    return false
  }
  return samePointList(na.grid, nb.grid) && samePointList(na.quad, nb.quad)
}
