// manga_ui/lib/brush-mask.ts
/**
 * Накопленная маска кисти: мазки в координатах страницы, отрисовка
 * предпросмотра и экспорт бинарной маски для LaMa / заливки.
 */

import type { BrushMaskRect } from "@/lib/api/pages"

export type BrushWorkflow = "instant" | "deferred"
export type BrushPaintTool = "brush" | "eraser"

export interface MaskPoint {
  /** Доля ширины страницы, 0..1. */
  x: number
  /** Доля высоты страницы, 0..1. */
  y: number
}

export interface MaskStroke {
  points: MaskPoint[]
  /** Диаметр кисти как доля ширины страницы. */
  size: number
  erase: boolean
}

/** Слой накопленной маски: мазок кисти/ластика или растровая (U-Net) область. */
export type MaskLayer =
  | { kind: "stroke"; stroke: MaskStroke }
  | { kind: "raster"; canvas: HTMLCanvasElement; rect: BrushMaskRect }

export interface ExportedMask {
  maskBase64: string
  maskRect: BrushMaskRect
}

export const MASK_OVERLAY_COLOR = "#ec4899"

function parseHexRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "")
  const full = clean.length === 3
    ? clean.split("").map((c) => c + c).join("")
    : clean.padEnd(6, "0").slice(0, 6)
  const value = Number.parseInt(full, 16)
  if (!Number.isFinite(value)) return [236, 72, 153]
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255]
}

/**
 * Превращает белую-на-чёрном PNG-маску с координатами кропа в растровый слой
 * предпросмотра: непрозрачные пиксели цвета маски, фон прозрачный.
 */
export async function createMaskRasterLayer(
  maskBase64: string,
  maskRect: BrushMaskRect,
  color = MASK_OVERLAY_COLOR
): Promise<MaskLayer | null> {
  if (typeof document === "undefined" || typeof Image === "undefined") return null
  if (maskRect.width <= 0 || maskRect.height <= 0) return null

  const img = new Image()
  img.src = maskBase64
  try {
    if (typeof img.decode === "function") {
      await img.decode()
    } else {
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve()
        img.onerror = () => reject(new Error("Не удалось загрузить маску"))
      })
    }
  } catch {
    return null
  }

  const canvas = document.createElement("canvas")
  canvas.width = maskRect.width
  canvas.height = maskRect.height
  const ctx = canvas.getContext("2d", { willReadFrequently: true })
  if (!ctx) return null
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height)

  const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height)
  const data = imageData.data
  const [r, g, b] = parseHexRgb(color)
  for (let i = 0; i < data.length; i += 4) {
    const on = data[i + 3] > 127 && data[i] + data[i + 1] + data[i + 2] > 382
    data[i] = r
    data[i + 1] = g
    data[i + 2] = b
    data[i + 3] = on ? 255 : 0
  }
  ctx.putImageData(imageData, 0, 0)

  return { kind: "raster", canvas, rect: { ...maskRect } }
}

export function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(1, Math.max(0, value))
}

export function clientToImagePoint(
  clientX: number,
  clientY: number,
  rect: { left: number; top: number; width: number; height: number }
): MaskPoint {
  if (rect.width <= 0 || rect.height <= 0) return { x: 0, y: 0 }
  return {
    x: clamp01((clientX - rect.left) / rect.width),
    y: clamp01((clientY - rect.top) / rect.height),
  }
}

/** Диаметр кисти в пикселях холста/страницы по доле ширины. */
export function strokeSizePx(stroke: Pick<MaskStroke, "size">, pageWidth: number): number {
  return Math.max(1, stroke.size * pageWidth)
}

function traceStroke(
  ctx: CanvasRenderingContext2D,
  stroke: MaskStroke,
  width: number,
  height: number
): void {
  if (stroke.points.length === 0 || width <= 0 || height <= 0) return
  const lineWidth = strokeSizePx(stroke, width)
  const first = stroke.points[0]
  const firstX = first.x * width
  const firstY = first.y * height

  ctx.save()
  ctx.lineCap = "round"
  ctx.lineJoin = "round"
  ctx.lineWidth = lineWidth
  ctx.globalCompositeOperation = stroke.erase ? "destination-out" : "source-over"
  ctx.strokeStyle = MASK_OVERLAY_COLOR
  ctx.fillStyle = MASK_OVERLAY_COLOR

  // Точка в начале гарантирует видимый след даже при одиночном клике
  // или нулевой длине сегмента.
  ctx.beginPath()
  ctx.arc(firstX, firstY, lineWidth / 2, 0, Math.PI * 2)
  ctx.fill()

  if (stroke.points.length > 1) {
    ctx.beginPath()
    ctx.moveTo(firstX, firstY)
    for (let i = 1; i < stroke.points.length; i++) {
      ctx.lineTo(stroke.points[i].x * width, stroke.points[i].y * height)
    }
    ctx.stroke()
  }
  ctx.restore()
}

function drawMaskLayer(
  ctx: CanvasRenderingContext2D,
  layer: MaskLayer,
  outWidth: number,
  outHeight: number,
  pageWidth: number,
  pageHeight: number
): void {
  if (layer.kind === "stroke") {
    traceStroke(ctx, layer.stroke, outWidth, outHeight)
    return
  }
  if (pageWidth <= 0 || pageHeight <= 0) return
  const scaleX = outWidth / pageWidth
  const scaleY = outHeight / pageHeight
  ctx.save()
  ctx.globalCompositeOperation = "source-over"
  ctx.drawImage(
    layer.canvas,
    layer.rect.x * scaleX,
    layer.rect.y * scaleY,
    layer.rect.width * scaleX,
    layer.rect.height * scaleY
  )
  ctx.restore()
}

/** Полностью перерисовывает предпросмотр маски из слоёв (мазки + растровые области). */
export function redrawMaskCanvas(
  canvas: HTMLCanvasElement,
  layers: MaskLayer[],
  pageWidth = canvas.width,
  pageHeight = canvas.height
): void {
  const ctx = canvas.getContext("2d")
  if (!ctx) return
  ctx.save()
  ctx.globalCompositeOperation = "source-over"
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.restore()

  for (const layer of layers) {
    drawMaskLayer(ctx, layer, canvas.width, canvas.height, pageWidth, pageHeight)
  }
}

/** Круглая точка в начале мазка (клик без движения). */
export function drawMaskDot(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  lineWidth: number,
  erase: boolean,
  color = MASK_OVERLAY_COLOR
): void {
  ctx.save()
  ctx.globalCompositeOperation = erase ? "destination-out" : "source-over"
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.arc(x, y, Math.max(1, lineWidth) / 2, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}

/**
 * Рисует один сегмент активного мазка в экранных пикселях. Используется
 * для живой отрисовки без полной перерисовки всех накопленных мазков.
 */
export function drawMaskSegment(
  ctx: CanvasRenderingContext2D,
  from: { x: number; y: number },
  to: { x: number; y: number },
  lineWidth: number,
  erase: boolean,
  color = MASK_OVERLAY_COLOR
): void {
  ctx.save()
  ctx.lineCap = "round"
  ctx.lineJoin = "round"
  ctx.lineWidth = Math.max(1, lineWidth)
  ctx.globalCompositeOperation = erase ? "destination-out" : "source-over"
  ctx.strokeStyle = color
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.moveTo(from.x, from.y)
  ctx.lineTo(to.x, to.y)
  ctx.stroke()
  ctx.restore()
}

export interface MaskBounds {
  x: number
  y: number
  width: number
  height: number
}

/** Границы непрозрачных пикселей (alpha > threshold) в RGBA-буфере. */
export function findMaskBoundsFromRgba(
  data: Uint8ClampedArray,
  width: number,
  height: number,
  threshold = 127
): MaskBounds | null {
  let minX = width
  let minY = height
  let maxX = -1
  let maxY = -1

  for (let y = 0; y < height; y++) {
    const rowOffset = y * width * 4
    for (let x = 0; x < width; x++) {
      if (data[rowOffset + x * 4 + 3] > threshold) {
        if (x < minX) minX = x
        if (x > maxX) maxX = x
        if (y < minY) minY = y
        if (y > maxY) maxY = y
      }
    }
  }

  if (maxX < minX || maxY < minY) return null
  return {
    x: minX,
    y: minY,
    width: maxX - minX + 1,
    height: maxY - minY + 1,
  }
}

/**
 * Рендерит накопленную маску в натуральном разрешении страницы,
 * обрезает по границам закрашенного и возвращает белый-на-чёрном PNG
 * вместе с координатами кропа. null — если после ластика маска пуста.
 */
export function renderMaskExport(
  layers: MaskLayer[],
  naturalWidth: number,
  naturalHeight: number
): ExportedMask | null {
  if (typeof document === "undefined") return null
  if (layers.length === 0 || naturalWidth <= 0 || naturalHeight <= 0) return null

  const fullCanvas = document.createElement("canvas")
  fullCanvas.width = naturalWidth
  fullCanvas.height = naturalHeight
  const fullCtx = fullCanvas.getContext("2d", { willReadFrequently: true })
  if (!fullCtx) return null

  for (const layer of layers) {
    drawMaskLayer(fullCtx, layer, naturalWidth, naturalHeight, naturalWidth, naturalHeight)
  }

  const fullData = fullCtx.getImageData(0, 0, naturalWidth, naturalHeight).data
  const bounds = findMaskBoundsFromRgba(fullData, naturalWidth, naturalHeight, 127)
  if (!bounds) return null

  const cropCanvas = document.createElement("canvas")
  cropCanvas.width = bounds.width
  cropCanvas.height = bounds.height
  const cropCtx = cropCanvas.getContext("2d")
  if (!cropCtx) return null

  const cropImage = cropCtx.createImageData(bounds.width, bounds.height)
  const cropData = cropImage.data
  for (let y = 0; y < bounds.height; y++) {
    const srcRow = (bounds.y + y) * naturalWidth * 4
    const dstRow = y * bounds.width * 4
    for (let x = 0; x < bounds.width; x++) {
      const src = srcRow + (bounds.x + x) * 4
      const dst = dstRow + x * 4
      const on = fullData[src + 3] > 127
      cropData[dst] = on ? 255 : 0
      cropData[dst + 1] = on ? 255 : 0
      cropData[dst + 2] = on ? 255 : 0
      cropData[dst + 3] = 255
    }
  }
  cropCtx.putImageData(cropImage, 0, 0)

  return {
    maskBase64: cropCanvas.toDataURL("image/png"),
    maskRect: {
      x: bounds.x,
      y: bounds.y,
      width: bounds.width,
      height: bounds.height,
    },
  }
}
