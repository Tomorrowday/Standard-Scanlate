// manga_ui/lib/typeset/baker.ts
/**
 * Рендеринг и запекание тайпсета на Canvas (кроп, шрифты, обводка, Blob)
 * с гарантией 100% совпадения с экранным превью.
 */

import type { TextBlock } from "../types"
import {
  BASE_PAGE_HEIGHT,
  layoutBubbleTextLines,
  resolveBubbleMasterFontSize,
} from "./layout"
import { resolveEffectiveFontFamily } from "../font-registry"
import { splitHangingPunctuation } from "./layout/hanging-punctuation"
import { resolveBubbleTextFrame } from "./layout/bubble-padding"
import {
  allowedLineWidthFor,
  normalizeTextAlign,
  resolveLineAnchorBox,
} from "./layout/line-alignment"
import { drawTextWithKerning, measureTextWidth } from "./kerning"
import { resolveKerningModeForBlock } from "./kerning-settings"
import {
  resolveBoldStrokeWidthPx,
  resolveCanvasFontWeight,
} from "./layout/font-weight"
import { DEFAULT_STROKE_WIDTH, resolveCanvasStrokeLineWidth } from "./stroke"
import { resolveEffectiveBubblePadding } from "./bubble-padding-settings"
import { getHangingPunctuationSettings } from "./hanging-punctuation-settings"
import {
  applyTextAntialiasingToImageData,
  normalizeTextAntialiasingMode,
  resolveStrongStrokeWidthPx,
  resolveTextAntialiasingBlurPx,
} from "./text-antialiasing"
import { getTextAntialiasingSettings } from "./text-antialiasing-settings"
import {
  resolveTextFillColor,
  resolveTextStrokeColor,
} from "./text-color"
import { clampLineHeightRatio, DEFAULT_LINE_HEIGHT_RATIO } from "./line-height"
import { getLineHeightSettings } from "./line-height-settings"

export interface CropRect {
  x: number
  y: number
  width: number
  height: number
  rotation?: number
}

// Переиспользуемый offscreen canvas для устранения утечек памяти DOM-узлов
let sharedCropCanvas: HTMLCanvasElement | null = null

function getSharedCropCanvas(): HTMLCanvasElement | null {
  if (typeof document === "undefined") return null
  if (!sharedCropCanvas) {
    sharedCropCanvas = document.createElement("canvas")
  }
  return sharedCropCanvas
}

export function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.crossOrigin = "anonymous"
    img.src = src
    if (img.complete && img.naturalWidth > 0) {
      resolve(img)
      return
    }
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error(`Не удалось загрузить картинку: ${src}`))
  })
}

export function cropRegion(img: HTMLImageElement, rect: CropRect): Promise<{ dataUrl: string }> {
  if (!img || !img.complete || img.naturalWidth === 0 || img.naturalHeight === 0) {
    return Promise.resolve({ dataUrl: "" })
  }

  const canvas = getSharedCropCanvas()
  if (!canvas) return Promise.resolve({ dataUrl: "" })

  const nw = img.naturalWidth
  const nh = img.naturalHeight
  const targetW = Math.max(1, Math.round(rect.width * nw))
  const targetH = Math.max(1, Math.round(rect.height * nh))

  canvas.width = targetW
  canvas.height = targetH
  const ctx = canvas.getContext("2d")

  if (ctx) {
    try {
      ctx.clearRect(0, 0, targetW, targetH)
      const rot = rect.rotation || 0
      if (Math.abs(rot) >= 0.5) {
        ctx.save()
        ctx.translate(canvas.width / 2, canvas.height / 2)
        ctx.rotate((-rot * Math.PI) / 180)
        ctx.drawImage(
          img,
          rect.x * nw,
          rect.y * nh,
          rect.width * nw,
          rect.height * nh,
          -canvas.width / 2,
          -canvas.height / 2,
          canvas.width,
          canvas.height
        )
        ctx.restore()
      } else {
        ctx.drawImage(
          img,
          rect.x * nw,
          rect.y * nh,
          rect.width * nw,
          rect.height * nh,
          0,
          0,
          canvas.width,
          canvas.height
        )
      }
    } catch {
      return Promise.resolve({ dataUrl: "" })
    }
  }

  try {
    return Promise.resolve({ dataUrl: canvas.toDataURL("image/png") })
  } catch {
    return Promise.resolve({ dataUrl: "" })
  }
}

export async function bakePageBlob(
  img: HTMLImageElement,
  blocks: TextBlock[],
  defaultFontSize: number = 14,
  autoFontScaleWithBase: boolean = true,
  strokeWidth: number = DEFAULT_STROKE_WIDTH,
  textAntialiasing?: unknown,
  lineHeight?: unknown
): Promise<Blob | null> {
  if (typeof document !== "undefined" && document.fonts) {
    await document.fonts.ready
  }

  const canvas = document.createElement("canvas")
  canvas.width = img.naturalWidth
  canvas.height = img.naturalHeight
  const ctx = canvas.getContext("2d")
  if (!ctx) return null

  const hangingSettings = getHangingPunctuationSettings()
  const antialiasingMode = normalizeTextAntialiasingMode(
    textAntialiasing !== undefined
      ? textAntialiasing
      : getTextAntialiasingSettings().mode
  )
  const lineHeightRatio = clampLineHeightRatio(
    lineHeight !== undefined && lineHeight !== null
      ? lineHeight
      : getLineHeightSettings().ratio ?? DEFAULT_LINE_HEIGHT_RATIO
  )

  // Текст сначала рисуем на отдельном прозрачном слое: так можно применить
  // к краям букв порог/гамму/размытие, не затрагивая фон скана.
  const textCanvas = document.createElement("canvas")
  textCanvas.width = canvas.width
  textCanvas.height = canvas.height
  const textCtx = textCanvas.getContext("2d")
  if (!textCtx) return null

  for (const box of blocks) {
    // Не обрезаем хвостовой \n: движок вёрстки должен видеть тот же текст,
    // что и Preview (bubble-display-lines.ts), иначе переносы разойдутся.
    const rawText = box.rusText || ""
    if (!rawText.trim()) continue

    const displayText = box.isUppercase ? rawText.toUpperCase() : rawText
    const bx = box.x * canvas.width
    const by = box.y * canvas.height
    const bw = box.width * canvas.width
    const bh = box.height * canvas.height
    const rot = box.rotation || 0
    const minHyphens = box.minHyphens !== undefined ? box.minHyphens : true
    const fillColor = resolveTextFillColor(box.textColor)
    const strokeColor = resolveTextStrokeColor(box.textColor, box.strokeColor)

    const currentFontSize = resolveBubbleMasterFontSize(
      box,
      { naturalW: canvas.width, naturalH: canvas.height },
      defaultFontSize,
      box.width,
      box.height,
      autoFontScaleWithBase
    )
    const fontName = resolveEffectiveFontFamily(box.fontFamily || "v_CCFaceFront")

    const padding = resolveEffectiveBubblePadding(box)
    const kerningMode = resolveKerningModeForBlock(
      box,
      defaultFontSize,
      autoFontScaleWithBase
    )
    const { lines, actualFontSize, lineHeight } = layoutBubbleTextLines(
      textCtx,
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
        pageScale: canvas.height / BASE_PAGE_HEIGHT,
        autoSize: box.fontSize === undefined,
        lineHeightRatio,
        kerningMode,
      }
    )

    const totalHeight = lines.length * lineHeight
    const startY = by + (bh - totalHeight) / 2 + lineHeight / 2
    const centerX = bx + bw / 2
    const centerY = by + bh / 2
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

    textCtx.save()
    if (Math.abs(rot) >= 0.5) {
      textCtx.translate(centerX, centerY)
      textCtx.rotate((rot * Math.PI) / 180)
      textCtx.translate(-centerX, -centerY)
    }

    const fontStyle = box.isItalic ? "italic " : ""
    const fontWeight = resolveCanvasFontWeight(box.isBold)
    textCtx.font = `${fontStyle}${fontWeight}${actualFontSize}px '${fontName}', sans-serif`
    textCtx.textAlign = "left"
    textCtx.textBaseline = "middle"
    const hangingEnabled = hangingSettings.enabled && box.hangingPunctuation !== false
    const strongStrokeWidth =
      antialiasingMode === "strong"
        ? resolveStrongStrokeWidthPx(actualFontSize)
        : 0
    const boldStrokeWidth = box.isBold
      ? resolveBoldStrokeWidthPx(actualFontSize)
      : 0
    const thickenStrokeWidth = boldStrokeWidth + strongStrokeWidth

    const drawGlyph = (ctx: CanvasRenderingContext2D, text: string, gx: number, gy: number) => {
      if (box.hasStroke) {
        ctx.strokeStyle = strokeColor
        ctx.lineWidth = resolveCanvasStrokeLineWidth(strokeWidth, canvas.height)
        ctx.lineJoin = "round"
        ctx.strokeText(text, gx, gy)
      }
      if (thickenStrokeWidth > 0) {
        ctx.strokeStyle = fillColor
        ctx.lineWidth = thickenStrokeWidth
        ctx.lineJoin = "round"
        ctx.strokeText(text, gx, gy)
      }
      ctx.fillStyle = fillColor
      ctx.fillText(text, gx, gy)
    }

    lines.forEach((line, idx) => {
      const ly = startY + idx * lineHeight
      const allowedW = allowedLineWidthFor(frame, isEllipse, idx, lines.length, lineHeight)
      const anchors = resolveLineAnchorBox(frame, isEllipse, bw, allowedW)
      const lineWidth = measureTextWidth(textCtx, line, kerningMode)
      let drawLeft = anchors.left
      if (hangingEnabled) {
        const { leading, core } = splitHangingPunctuation(line, {
          maxChars: hangingSettings.maxChars,
        })
        const leadingW = leading ? measureTextWidth(textCtx, leading, kerningMode) : 0
        const coreW = core ? measureTextWidth(textCtx, core, kerningMode) : 0
        let coreLeft = anchors.left
        if (align === "right") coreLeft = anchors.right - coreW
        else if (align === "center") coreLeft = anchors.centerX - coreW / 2
        drawLeft = coreLeft - leadingW
      } else if (align === "right") {
        drawLeft = anchors.right - lineWidth
      } else if (align === "center") {
        drawLeft = anchors.centerX - lineWidth / 2
      }
      const drawX = bx + drawLeft
      drawTextWithKerning(textCtx, line, drawX, ly, drawGlyph, kerningMode)
    })

    textCtx.restore()
  }

  if (
    antialiasingMode === "none" ||
    antialiasingMode === "crisp" ||
    antialiasingMode === "sharp"
  ) {
    const imageData = textCtx.getImageData(0, 0, textCanvas.width, textCanvas.height)
    applyTextAntialiasingToImageData(imageData.data, antialiasingMode)
    textCtx.putImageData(imageData, 0, 0)
  }

  ctx.drawImage(img, 0, 0)
  if (antialiasingMode === "smooth") {
    const blurPx = resolveTextAntialiasingBlurPx(antialiasingMode, canvas.height)
    ctx.save()
    ctx.filter = `blur(${blurPx.toFixed(2)}px)`
    ctx.drawImage(textCanvas, 0, 0)
    ctx.restore()
  } else {
    ctx.drawImage(textCanvas, 0, 0)
  }

  return new Promise((resolve) => {
    canvas.toBlob((blob) => resolve(blob), "image/png")
  })
}
