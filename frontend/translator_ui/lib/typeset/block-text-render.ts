// manga_ui/lib/typeset/block-text-render.ts
// Единый рендер текста одного блока (без поворота, в локальных координатах
// рамки блока). Используется и превью деформированного текста, и экспортом
// (baker), чтобы экран и запечённая страница совпадали 1:1.

import type {
  KerningSettingsSnapshot,
} from "./kerning-settings"
import { resolveKerningModeForBlock } from "./kerning-settings"
import type { TextAntialiasingMode, TextBlock } from "../types"
import {
  BASE_PAGE_HEIGHT,
  layoutBubbleTextLines,
  resolveBubbleMasterFontSize,
} from "./layout"
import { resolveEffectiveFontFamily } from "../font-registry"
import { splitHangingPunctuation } from "./layout/hanging-punctuation"
import {
  resolveBubblePaddingValues,
  resolveBubbleTextFrame,
} from "./layout/bubble-padding"
import {
  allowedLineWidthFor,
  normalizeTextAlign,
  resolveLineAnchorBox,
} from "./layout/line-alignment"
import { buildCanvasFont, drawTextWithKerning, measureTextWidth } from "./kerning"
import {
  resolveTightWarpFrame,
  resolveWarpFrame,
  type WarpFrame,
} from "./warp"
import {
  resolveBoldStrokeWidthPx,
  resolveCanvasFontWeight,
} from "./layout/font-weight"
import { resolveCanvasStrokeLineWidth } from "./stroke"
import { resolveStrongStrokeWidthPx } from "./text-antialiasing"
import { resolveTextFillColor, resolveTextStrokeColor } from "./text-color"

export interface BlockTextRenderEnv {
  pageWidth: number
  pageHeight: number
  defaultFontSize: number
  autoFontScaleWithBase: boolean
  strokeWidth: number
  lineHeightRatio: number
  antialiasingMode: TextAntialiasingMode
  kerningSettings: KerningSettingsSnapshot
  bubblePadding: { x: number; y: number }
  hangingPunctuation: { enabled: boolean; maxChars: number }
}

export interface BlockTextDrawResult {
  lines: string[]
  actualFontSize: number
  lineHeight: number
  /** Ширины строк в единицах страницы (пикселях натурального скана). */
  lineWidths: number[]
}

/** Внутренняя зона текста и вёрстка строк для блока (для превью/экспорта). */
export function drawBlockTextLocal(
  ctx: CanvasRenderingContext2D,
  box: TextBlock,
  env: BlockTextRenderEnv
): BlockTextDrawResult | null {
  const rawText = box.rusText || ""
  if (!rawText.trim()) return null

  const displayText = box.isUppercase ? rawText.toUpperCase() : rawText
  const bw = box.width * env.pageWidth
  const bh = box.height * env.pageHeight
  const minHyphens = box.minHyphens !== undefined ? box.minHyphens : true
  const fillColor = resolveTextFillColor(box.textColor)
  const strokeColor = resolveTextStrokeColor(box.textColor, box.strokeColor)

  const currentFontSize = resolveBubbleMasterFontSize(
    box,
    { naturalW: env.pageWidth, naturalH: env.pageHeight },
    env.defaultFontSize,
    box.width,
    box.height,
    env.autoFontScaleWithBase
  )
  const fontName = resolveEffectiveFontFamily(box.fontFamily || "v_CCFaceFront")

  const padding = resolveBubblePaddingValues(
    box,
    env.bubblePadding.x,
    env.bubblePadding.y
  )
  const kerningMode = resolveKerningModeForBlock(
    box,
    env.defaultFontSize,
    env.autoFontScaleWithBase,
    env.kerningSettings
  )
  const { lines, actualFontSize, lineHeight } = layoutBubbleTextLines(
    ctx,
    displayText,
    bw,
    bh,
    currentFontSize,
    fontName,
    box.shape || "rect",
    padding.x,
    padding.y,
    box.isBold,
    box.isItalic,
    minHyphens,
    {
      classId: box.class_id ?? 0,
      pageScale: env.pageHeight / BASE_PAGE_HEIGHT,
      autoSize: box.fontSize === undefined,
      lineHeightRatio: env.lineHeightRatio,
      kerningMode,
    }
  )

  const totalHeight = lines.length * lineHeight
  const startY = (bh - totalHeight) / 2 + lineHeight / 2
  const align = normalizeTextAlign(box.textAlign)
  const shape = box.shape || "rect"
  const isEllipse = shape === "ellipse"
  const frame = resolveBubbleTextFrame(
    bw,
    bh,
    shape,
    box.class_id ?? 0,
    padding.x,
    padding.y
  )

  const fontStyle = box.isItalic ? "italic " : ""
  const fontWeight = resolveCanvasFontWeight(box.isBold)
  ctx.font = `${fontStyle}${fontWeight}${actualFontSize}px '${fontName}', sans-serif`
  ctx.textAlign = "left"
  ctx.textBaseline = "middle"
  const hangingEnabled =
    env.hangingPunctuation.enabled && box.hangingPunctuation !== false
  const strongStrokeWidth =
    env.antialiasingMode === "strong"
      ? resolveStrongStrokeWidthPx(actualFontSize)
      : 0
  const boldStrokeWidth = box.isBold
    ? resolveBoldStrokeWidthPx(actualFontSize)
    : 0
  const thickenStrokeWidth = boldStrokeWidth + strongStrokeWidth

  const drawGlyph = (
    glyphCtx: CanvasRenderingContext2D,
    text: string,
    gx: number,
    gy: number
  ) => {
    if (box.hasStroke) {
      glyphCtx.strokeStyle = strokeColor
      glyphCtx.lineWidth = resolveCanvasStrokeLineWidth(
        env.strokeWidth,
        env.pageHeight
      )
      glyphCtx.lineJoin = "round"
      glyphCtx.strokeText(text, gx, gy)
    }
    if (thickenStrokeWidth > 0) {
      glyphCtx.strokeStyle = fillColor
      glyphCtx.lineWidth = thickenStrokeWidth
      glyphCtx.lineJoin = "round"
      glyphCtx.strokeText(text, gx, gy)
    }
    glyphCtx.fillStyle = fillColor
    glyphCtx.fillText(text, gx, gy)
  }

  const lineWidths: number[] = []
  lines.forEach((line, idx) => {
    const ly = startY + idx * lineHeight
    const allowedW = allowedLineWidthFor(
      frame,
      isEllipse,
      idx,
      lines.length,
      lineHeight
    )
    const anchors = resolveLineAnchorBox(frame, isEllipse, bw, allowedW)
    const lineWidth = measureTextWidth(ctx, line, kerningMode)
    lineWidths.push(lineWidth)
    let drawLeft = anchors.left
    if (hangingEnabled) {
      const { leading, core } = splitHangingPunctuation(line, {
        maxChars: env.hangingPunctuation.maxChars,
      })
      const leadingW = leading
        ? measureTextWidth(ctx, leading, kerningMode)
        : 0
      const coreW = core ? measureTextWidth(ctx, core, kerningMode) : 0
      let coreLeft = anchors.left
      if (align === "right") coreLeft = anchors.right - coreW
      else if (align === "center") coreLeft = anchors.centerX - coreW / 2
      drawLeft = coreLeft - leadingW
    } else if (align === "right") {
      drawLeft = anchors.right - lineWidth
    } else if (align === "center") {
      drawLeft = anchors.centerX - lineWidth / 2
    }
    drawTextWithKerning(ctx, line, drawLeft, ly, drawGlyph, kerningMode)
  })
  return { lines, actualFontSize, lineHeight, lineWidths }
}

let sharedMeasureCanvas: HTMLCanvasElement | null = null

function getMeasureContext(): CanvasRenderingContext2D | null {
  if (typeof document === "undefined") return null
  if (!sharedMeasureCanvas) sharedMeasureCanvas = document.createElement("canvas")
  return sharedMeasureCanvas.getContext("2d")
}

/** Измеряет ширины готовых строк тем же шрифтом/кернингом (для рамки сетки). */
export function measureBlockLineWidths(
  box: Pick<TextBlock, "isBold" | "isItalic">,
  lines: string[],
  fontSizePx: number,
  fontFamily: string,
  kerningMode: Parameters<typeof measureTextWidth>[2]
): number[] {
  const ctx = getMeasureContext()
  if (!ctx) return lines.map(() => 0)
  ctx.font = buildCanvasFont(fontFamily, fontSizePx, box.isBold, box.isItalic)
  return lines.map((line) => measureTextWidth(ctx, line, kerningMode))
}

export interface BlockTextSourceLayer {
  canvas: HTMLCanvasElement
  /** Пикселей на единицу натуральной страницы. */
  scale: number
  /** Поля вокруг рамки блока в долях её ширины/высоты. */
  margin: number
  /** Размер рамки блока в пикселях слоя. */
  blockWpx: number
  blockHpx: number
  /** Плотная рамка деформации по реальным строкам текста (доли рамки блока). */
  frame: WarpFrame
}

/**
 * Рисует недеформированный текст блока на прозрачный offscreen-canvas
 * с полями margin вокруг рамки (чтобы обводка/висячая пунктуация не обрезались
 * при варпе). Начало координат рамки блока — в (margin*blockWpx, margin*blockHpx).
 */
export function renderBlockTextSourceLayer(
  box: TextBlock,
  env: BlockTextRenderEnv,
  options: { scale?: number; margin?: number } = {}
): BlockTextSourceLayer | null {
  if (typeof document === "undefined") return null
  const scale = options.scale && options.scale > 0 ? options.scale : 1
  const margin = options.margin ?? 0.25

  const blockWpx = Math.max(1, box.width * env.pageWidth * scale)
  const blockHpx = Math.max(1, box.height * env.pageHeight * scale)
  const marginX = margin * blockWpx
  const marginY = margin * blockHpx
  const width = Math.max(1, Math.ceil(blockWpx + marginX * 2))
  const height = Math.max(1, Math.ceil(blockHpx + marginY * 2))

  const canvas = document.createElement("canvas")
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext("2d")
  if (!ctx) return null

  ctx.setTransform(scale, 0, 0, scale, marginX, marginY)
  const result = drawBlockTextLocal(ctx, box, env)
  ctx.setTransform(1, 0, 0, 1, 0, 0)

  const paddingFrame = resolveWarpFrame(box, env.bubblePadding)
  const frame = result
    ? resolveTightWarpFrame({
        boxPixelW: box.width * env.pageWidth,
        boxPixelH: box.height * env.pageHeight,
        lines: result.lines,
        lineWidthsPx: result.lineWidths,
        lineHeightPx: result.lineHeight,
        paddingFrame,
        align: normalizeTextAlign(box.textAlign),
        shape: box.shape || "rect",
      })
    : paddingFrame

  return { canvas, scale, margin, blockWpx, blockHpx, frame }
}
