// manga_ui/lib/typeset/warp-render.ts
// Растеризация деформированного текстового слоя: исходный canvas блока
// отображается через поле деформации (сетка/перспектива/отражение) треугольным
// mesh-варпом на Canvas 2D. Один и тот же код используется для превью и экспорта.
//
// Важно: сетка меша строится в координатах поля деформации (рамки текста), а не
// по всему блоку с полями. Иначе при маленькой текстовой рамке (уменьшенный
// шрифт) и/или сильных пресетах большая часть вершин попадала в область
// экстраполяции за пределами рамки: границы варпа раздувались до десятков
// размеров блока, canvas упирался в лимит и текст растягивался/рассыпался.
// Снаружи рамки поле продолжается линейно (см. linearExtrapolateSample).

import {
  WARP_GRID_COLS,
  WARP_GRID_ROWS,
  type WarpField,
  type WarpFrame,
} from "./warp"

/** Поля вокруг рамки текста (доли рамки блока), попадающие в меш. */
export const WARP_DOMAIN_PAD = 0.05

export interface WarpMeshOptions {
  /** Поля исходного слоя вокруг рамки блока в долях её размера (0..0.5). */
  sourceMargin?: number
  /** Подшагов на ячейку сетки деформации (качество меша). */
  subdivision?: number
  /** Запас вокруг текстовой рамки в долях рамки блока. */
  domainPad?: number
}

export interface WarpBounds {
  minX: number
  minY: number
  maxX: number
  maxY: number
}

interface FieldVertex {
  /** Координаты в рамке блока (для выборки из исходного слоя). */
  bx: number
  by: number
  /** Координаты после деформации в рамке блока. */
  wx: number
  wy: number
}

interface MeshVertex {
  sx: number
  sy: number
  dx: number
  dy: number
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

interface DomainRect {
  du0: number
  du1: number
  dv0: number
  dv1: number
}

function resolveDomain(
  frame: WarpFrame,
  sourceMargin: number,
  domainPad: number
): DomainRect {
  const m = clamp(sourceMargin, 0, 0.5)
  const pad = Math.max(0, domainPad)
  const fw = Math.abs(frame.w) > 1e-6 ? frame.w : 1
  const fh = Math.abs(frame.h) > 1e-6 ? frame.h : 1
  const srcMin = -m
  const srcMax = 1 + m
  // Рамка текста + запас, но не выходим за пределы исходного слоя.
  const bx0 = Math.max(srcMin, Math.min(srcMax, frame.x0 - pad))
  const bx1 = Math.min(srcMax, Math.max(srcMin, frame.x0 + frame.w + pad))
  const by0 = Math.max(srcMin, Math.min(srcMax, frame.y0 - pad))
  const by1 = Math.min(srcMax, Math.max(srcMin, frame.y0 + frame.h + pad))
  return {
    du0: (bx0 - frame.x0) / fw,
    du1: (bx1 - frame.x0) / fw,
    dv0: (by0 - frame.y0) / fh,
    dv1: (by1 - frame.y0) / fh,
  }
}

function buildFieldVertices(
  field: WarpField,
  frame: WarpFrame,
  options: { sourceMargin: number; subdivision: number; domainPad: number }
): { vertices: FieldVertex[][]; cols: number; rows: number } {
  const subdiv = Math.max(1, Math.round(options.subdivision))
  const cols = (WARP_GRID_COLS - 1) * subdiv
  const rows = (WARP_GRID_ROWS - 1) * subdiv
  const domain = resolveDomain(frame, options.sourceMargin, options.domainPad)
  const spanU = domain.du1 - domain.du0
  const spanV = domain.dv1 - domain.dv0
  const vertices: FieldVertex[][] = []
  for (let iy = 0; iy <= rows; iy++) {
    const dv = domain.dv0 + (iy / rows) * spanV
    const by = frame.y0 + dv * frame.h
    const row: FieldVertex[] = []
    for (let ix = 0; ix <= cols; ix++) {
      const du = domain.du0 + (ix / cols) * spanU
      const bx = frame.x0 + du * frame.w
      const p = field.sample(du, dv)
      row.push({
        bx,
        by,
        wx: frame.x0 + p[0] * frame.w,
        wy: frame.y0 + p[1] * frame.h,
      })
    }
    vertices.push(row)
  }
  return { vertices, cols, rows }
}

/** Границы деформированного слоя в долях рамки блока (по вершинам меша). */
export function computeWarpBounds(
  field: WarpField,
  frame: WarpFrame,
  options: WarpMeshOptions = {}
): WarpBounds {
  const sourceMargin = clamp(options.sourceMargin ?? 0.25, 0, 0.5)
  const subdivision = Math.max(1, Math.round(options.subdivision ?? 5))
  const domainPad = options.domainPad ?? WARP_DOMAIN_PAD
  const { vertices, cols, rows } = buildFieldVertices(field, frame, {
    sourceMargin,
    subdivision,
    domainPad,
  })
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (let iy = 0; iy <= rows; iy++) {
    for (let ix = 0; ix <= cols; ix++) {
      const v = vertices[iy][ix]
      if (!Number.isFinite(v.wx) || !Number.isFinite(v.wy)) continue
      if (v.wx < minX) minX = v.wx
      if (v.wx > maxX) maxX = v.wx
      if (v.wy < minY) minY = v.wy
      if (v.wy > maxY) maxY = v.wy
    }
  }
  if (!Number.isFinite(minX)) return { minX: 0, minY: 0, maxX: 1, maxY: 1 }
  return { minX, minY, maxX, maxY }
}

interface Pt {
  x: number
  y: number
}

function expandTriangle(a: Pt, b: Pt, c: Pt, amount: number): [Pt, Pt, Pt] {
  if (amount <= 0) return [a, b, c]
  const cx = (a.x + b.x + c.x) / 3
  const cy = (a.y + b.y + c.y) / 3
  const push = (p: Pt): Pt => {
    const vx = p.x - cx
    const vy = p.y - cy
    const len = Math.hypot(vx, vy) || 1
    return { x: p.x + (vx / len) * amount, y: p.y + (vy / len) * amount }
  }
  return [push(a), push(b), push(c)]
}

/**
 * Рисует sourceCanvas через поле деформации в destCtx.
 * blockDestW/H — размер рамки блока в пикселях destCtx (с учётом масштаба),
 * offsetX/Y — куда в destCtx попадает её левый верхний угол.
 */
export function drawWarpedLayer(
  destCtx: CanvasRenderingContext2D,
  sourceCanvas: HTMLCanvasElement,
  field: WarpField,
  frame: WarpFrame,
  options: {
    sourceMargin?: number
    subdivision?: number
    domainPad?: number
    blockDestW: number
    blockDestH: number
    offsetX?: number
    offsetY?: number
  }
): void {
  if (!sourceCanvas.width || !sourceCanvas.height) return
  const sourceMargin = clamp(options.sourceMargin ?? 0.25, 0, 0.5)
  const subdivision = Math.max(1, Math.round(options.subdivision ?? 5))
  const domainPad = options.domainPad ?? WARP_DOMAIN_PAD
  const offsetX = options.offsetX ?? 0
  const offsetY = options.offsetY ?? 0
  const srcW = sourceCanvas.width
  const srcH = sourceCanvas.height
  const { vertices: fieldVertices, cols, rows } = buildFieldVertices(
    field,
    frame,
    { sourceMargin, subdivision, domainPad }
  )

  const vertices: MeshVertex[][] = fieldVertices.map((row) =>
    row.map((v) => ({
      sx: ((v.bx + sourceMargin) / (1 + 2 * sourceMargin)) * srcW,
      sy: ((v.by + sourceMargin) / (1 + 2 * sourceMargin)) * srcH,
      dx: offsetX + v.wx * options.blockDestW,
      dy: offsetY + v.wy * options.blockDestH,
    }))
  )

  const prevSmoothing = destCtx.imageSmoothingEnabled
  const prevQuality = destCtx.imageSmoothingQuality
  destCtx.imageSmoothingEnabled = true
  destCtx.imageSmoothingQuality = "high"

  const drawTriangle = (p0: MeshVertex, p1: MeshVertex, p2: MeshVertex) => {
    const s0 = { x: p0.sx, y: p0.sy }
    const s1 = { x: p1.sx, y: p1.sy }
    const s2 = { x: p2.sx, y: p2.sy }
    const d0 = { x: p0.dx, y: p0.dy }
    const d1 = { x: p1.dx, y: p1.dy }
    const d2 = { x: p2.dx, y: p2.dy }

    const ux = s1.x - s0.x
    const uy = s1.y - s0.y
    const vx = s2.x - s0.x
    const vy = s2.y - s0.y
    const det = ux * vy - vx * uy
    if (Math.abs(det) < 1e-6) return

    const Ux = d1.x - d0.x
    const Uy = d1.y - d0.y
    const Vx = d2.x - d0.x
    const Vy = d2.y - d0.y

    // A = M_dest * inverse(M_src)
    const a = (Ux * vy - Vx * uy) / det
    const c = (-Ux * vx + Vx * ux) / det
    const b = (Uy * vy - Vy * uy) / det
    const d = (-Uy * vx + Vy * ux) / det
    const e = d0.x - (a * s0.x + c * s0.y)
    const f = d0.y - (b * s0.x + d * s0.y)

    // Источник рисуем только в пределах bbox треугольника: это резко снижает
    // overdraw (раньше на каждый треугольник рисовался весь исходный canvas).
    const srcMinX = Math.max(0, Math.floor(Math.min(s0.x, s1.x, s2.x)) - 1)
    const srcMinY = Math.max(0, Math.floor(Math.min(s0.y, s1.y, s2.y)) - 1)
    const srcMaxX = Math.min(srcW, Math.ceil(Math.max(s0.x, s1.x, s2.x)) + 1)
    const srcMaxY = Math.min(srcH, Math.ceil(Math.max(s0.y, s1.y, s2.y)) + 1)
    const srcCropW = srcMaxX - srcMinX
    const srcCropH = srcMaxY - srcMinY
    if (srcCropW <= 0 || srcCropH <= 0) return

    const [t0, t1, t2] = expandTriangle(d0, d1, d2, 0.45)
    destCtx.save()
    destCtx.beginPath()
    destCtx.moveTo(t0.x, t0.y)
    destCtx.lineTo(t1.x, t1.y)
    destCtx.lineTo(t2.x, t2.y)
    destCtx.closePath()
    destCtx.clip()
    destCtx.transform(a, b, c, d, e, f)
    destCtx.drawImage(
      sourceCanvas,
      srcMinX,
      srcMinY,
      srcCropW,
      srcCropH,
      srcMinX,
      srcMinY,
      srcCropW,
      srcCropH
    )
    destCtx.restore()
  }

  for (let iy = 0; iy < rows; iy++) {
    for (let ix = 0; ix < cols; ix++) {
      const v00 = vertices[iy][ix]
      const v10 = vertices[iy][ix + 1]
      const v01 = vertices[iy + 1][ix]
      const v11 = vertices[iy + 1][ix + 1]
      drawTriangle(v00, v10, v11)
      drawTriangle(v00, v11, v01)
    }
  }

  destCtx.imageSmoothingEnabled = prevSmoothing
  destCtx.imageSmoothingQuality = prevQuality
}
