// manga_ui/lib/typeset/layout/bubble-layout-engine.ts
// Главный движок верстки текста бабла: подбор кегля, учет формы (прямоугольник/овал) и ручных переносов

import type { KerningMode } from "@/lib/types"
import { joinLinesRemovingSoftHyphens } from "./compound-words"
import { measureTextWidth } from "../kerning"
import { getKerningMode } from "../kerning-settings"
import { layoutSegmentOptimal } from "./segment-breaker"
import { FORCED_SINGLE_LINE_MARKER } from "./manual-reflow"
import { resolveCanvasFontWeight } from "./font-weight"
import {
  clampLineHeightRatio,
  DEFAULT_LINE_HEIGHT_RATIO,
  resolveLineHeightPx,
} from "../line-height"
import { resolveEffectiveFontFamily } from "../../font-registry"
import {
  DEFAULT_BUBBLE_PADDING_BASE,
  resolveBubbleTextFrame,
} from "./bubble-padding"
import { allowedLineWidthFor } from "./line-alignment"

/** Насколько Auto может вырасти относительно визуального кегля оригинала. */
export const MAX_AUTO_FONT_GROWTH = 1.35
/** Максимальное соотношение высоты текстового блока к его ширине (защита от «узко и высоко»). */
export const MAX_AUTO_TEXT_ASPECT = 1.5

export interface BubbleLayoutOptions {
  /** 0/1 — баблы и мысли (бабловый отступ); 2/3 — free text/SFX (отдельный случай). */
  classId?: number
  /** Масштаб страницы относительно базовой высоты 1200px. */
  pageScale?: number
  /** Авто-режим (fontSize не зафиксирован пользователем). */
  autoSize?: boolean
  /** Множитель межстрочного интервала (по умолчанию 1.15). */
  lineHeightRatio?: number
  /** Эффективный режим кёрнинга для этого блока (по умолчанию — глобальный). */
  kerningMode?: KerningMode
}

export function layoutBubbleTextLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  boxW: number,
  boxH: number,
  fontSize: number,
  fontFamily: string,
  shape: "rect" | "ellipse" = "rect",
  paddingXBase: number = DEFAULT_BUBBLE_PADDING_BASE,
  paddingYBase: number = paddingXBase,
  isBold?: boolean,
  isItalic?: boolean,
  minHyphens: boolean = true,
  options?: BubbleLayoutOptions
): { lines: string[]; actualFontSize: number; lineHeight: number; fitLimited: boolean } {
  let curSize = Math.max(8, fontSize)
  const isEllipse = shape === "ellipse"
  const kerningMode = options?.kerningMode ?? getKerningMode()
  const effectiveFontFamily = resolveEffectiveFontFamily(fontFamily)
  const lineHeightRatio = clampLineHeightRatio(
    options?.lineHeightRatio ?? DEFAULT_LINE_HEIGHT_RATIO
  )

  const frame = resolveBubbleTextFrame(
    boxW,
    boxH,
    shape,
    options?.classId,
    paddingXBase,
    paddingYBase
  )
  const targetMaxW = frame.innerW
  const maxBlockHeight = frame.innerH

  const hasForcedSingleLineMarker = text.includes(FORCED_SINGLE_LINE_MARKER)
  const displayText = text.split(FORCED_SINGLE_LINE_MARKER).join("")

  // Перенос строки (даже пустой хвост вида "текст\n") или маркер \u2060
  // означают, что пользователь зафиксировал строки вручную.
  const hasAnyNewline = /\r?\n/.test(displayText)

  const rawSegments = displayText
    .split(/\r?\n/)
    .map((p) => p.trim())
    .filter(Boolean)

  const isManualLayout = hasAnyNewline || hasForcedSingleLineMarker

  const fullMergedText = joinLinesRemovingSoftHyphens(rawSegments)

  // Ширина строки на заданной вертикальной позиции с учётом формы и интерлиньяжа.
  const allowedWidthFor = (lineIdx: number, totalLines: number, lineHeightPx: number) =>
    allowedLineWidthFor(frame, isEllipse, lineIdx, totalLines, lineHeightPx)

  const buildAutoLayoutAtSize = (size: number) => {
    ctx.font = `${isItalic ? "italic " : ""}${resolveCanvasFontWeight(isBold)}${size}px '${effectiveFontFamily}', sans-serif`
    const lineHeight = resolveLineHeightPx(size, lineHeightRatio)
    const getAllowedW = (lineIdx: number, totalLines: number) =>
      allowedWidthFor(lineIdx, totalLines, lineHeight)
    const maxAllowedLines = Math.max(1, Math.floor(maxBlockHeight / lineHeight))
    const opt = layoutSegmentOptimal(
      ctx,
      fullMergedText,
      targetMaxW,
      minHyphens,
      getAllowedW,
      {
        maxLines: maxAllowedLines,
        kerningMode,
        validate: ({ lines: candidateLines, hadHyphenation }) => {
          const total = candidateLines.length
          if (total === 0 || total * lineHeight > maxBlockHeight) return false
          const widths = candidateLines.map((line) => measureTextWidth(ctx, line, kerningMode))
          if (
            !widths.every(
              (width, idx) => width <= allowedWidthFor(idx, total, lineHeight) * 1.03
            )
          ) {
            return false
          }
          if (total > 1) {
            const maxLineWidth = Math.max(1, ...widths)
            const aspect = (total * lineHeight) / maxLineWidth
            if (aspect > MAX_AUTO_TEXT_ASPECT + 1e-6) return false
          }
          if (minHyphens && hadHyphenation && size > 12) return false
          return true
        },
      }
    )
    const lines = opt.lines
    const totalL = lines.length
    const lineWidths = lines.map((line) => measureTextWidth(ctx, line, kerningMode))
    const allLinesFitWidth = lineWidths.every(
      (lineWidth, idx) =>
        lineWidth <= allowedWidthFor(idx, totalL, lineHeight) * 1.03
    )
    const fitsHeight = totalL * lineHeight <= maxBlockHeight
    const maxLineWidth = Math.max(1, ...lineWidths)
    const blockAspect = (totalL * lineHeight) / maxLineWidth
    const fitsVerticalShape =
      totalL <= 1 || blockAspect <= MAX_AUTO_TEXT_ASPECT + 1e-6
    const valid =
      lines.length > 0 &&
      allLinesFitWidth &&
      fitsHeight &&
      fitsVerticalShape &&
      !(opt.hadForcedCharSplit && size > 9) &&
      !(minHyphens && opt.hadHyphenation && size > 12)

    return {
      lines,
      actualFontSize: size,
      lineHeight,
      valid,
      hadHyphenation: opt.hadHyphenation,
      hadForcedCharSplit: opt.hadForcedCharSplit,
    }
  }

  // Auto для баблов/мыслей: максимальный кегль, при котором текст целиком
  // влезает во внутреннюю зону (с отступом и формой бабла).
  // Сверху ограничен визуальным кеглем оригинала × MAX_AUTO_FONT_GROWTH,
  // чтобы короткая реплика не раздувалась на весь бабл.
  if (frame.isBubble && !isManualLayout && options?.autoSize) {
    const refSize = Math.max(8, Math.round(fontSize))
    const maxByHeight = Math.max(8, Math.floor(maxBlockHeight / lineHeightRatio))
    const growthCap = Math.max(8, Math.round(refSize * MAX_AUTO_FONT_GROWTH))
    const upper = Math.max(8, Math.min(maxByHeight, growthCap))

    let lo = 8
    let hi = upper
    let best: ReturnType<typeof buildAutoLayoutAtSize> | null = null

    while (lo <= hi) {
      const mid = Math.floor((lo + hi) / 2)
      const res = buildAutoLayoutAtSize(mid)
      if (res.valid) {
        best = res
        lo = mid + 1
      } else {
        hi = mid - 1
      }
    }

    if (best) {
      if (best.hadForcedCharSplit && best.actualFontSize > 9) {
        // На всякий случай: если бинарный поиск остановился на неидеальном
        // варианте, чуть уменьшаем до допустимого порога.
        const safeSize = Math.min(best.actualFontSize - 1, 9)
        const safe = buildAutoLayoutAtSize(Math.max(8, safeSize))
        if (safe.valid) best = safe
      }
      return {
        lines: best.lines,
        actualFontSize: best.actualFontSize,
        lineHeight: best.lineHeight,
        // Если кегль ниже предела роста — он упёрся в границы бабла/правила переносов.
        fitLimited:
          best.actualFontSize < growthCap || best.actualFontSize >= maxByHeight,
      }
    }

    // Текст не влезает даже минимальным кеглем — возвращаем лучший возможный
    // вариант на 8px, чтобы не оставить блок пустым.
    const fallback = buildAutoLayoutAtSize(8)
    return {
      lines: fallback.lines.length > 0 ? fallback.lines : rawSegments,
      actualFontSize: 8,
      lineHeight: fallback.lineHeight,
      fitLimited: true,
    }
  }

  let lastLines: string[] = []
  let lastLineHeight = resolveLineHeightPx(curSize, lineHeightRatio)

  while (curSize >= 8) {
    ctx.font = `${isItalic ? "italic " : ""}${resolveCanvasFontWeight(isBold)}${curSize}px '${effectiveFontFamily}', sans-serif`
    const lineHeight = resolveLineHeightPx(curSize, lineHeightRatio)
    const getAllowedW = (lineIdx: number, totalLines: number) =>
      allowedWidthFor(lineIdx, totalLines, lineHeight)

    let lines: string[] = []
    let hadHyphenation = false
    let hadForcedCharSplit = false

    if (!isManualLayout) {
      // 1. Полный автоперенос с нуля
      const maxAllowedLines = Math.max(1, Math.floor(maxBlockHeight / lineHeight))
      const opt = layoutSegmentOptimal(
        ctx,
        fullMergedText,
        targetMaxW,
        minHyphens,
        getAllowedW,
        {
          maxLines: maxAllowedLines,
          kerningMode,
          validate: ({ lines: candidateLines, hadHyphenation }) => {
            const total = candidateLines.length
            if (total === 0 || total * lineHeight > maxBlockHeight) return false
            const fitsWidth = candidateLines.every(
              (line, idx) =>
                measureTextWidth(ctx, line, kerningMode) <=
                allowedWidthFor(idx, total, lineHeight) * 1.03
            )
            if (!fitsWidth) return false
            if (minHyphens && hadHyphenation && curSize > 12) return false
            return true
          },
        }
      )
      lines = opt.lines
      hadHyphenation = opt.hadHyphenation
      hadForcedCharSplit = opt.hadForcedCharSplit
    } else {
      // 2. Ручные переносы строк пользователя.
      // КАТЕГОРИЧЕСКИ нельзя откатываться к fullMergedText и стирать ручные \n.
      const totalUserLines = rawSegments.length
      const widthLimitFor = (lineIdx: number) =>
        allowedWidthFor(lineIdx, totalUserLines, lineHeight) * 1.03

      const userLinesFitWidth = rawSegments.every(
        (seg, idx) => measureTextWidth(ctx, seg, kerningMode) <= widthLimitFor(idx)
      )
      const userLinesFitHeight = totalUserLines * lineHeight <= maxBlockHeight

      if (userLinesFitWidth && userLinesFitHeight) {
        lines = rawSegments
      } else if (curSize === 8) {
        // Минимальный кегль: разбиваем ТОЛЬКО те строки, которые физически
        // не помещаются в рамку, остальные строки пользователя не трогаем.
        lines = []
        for (let sIdx = 0; sIdx < rawSegments.length; sIdx++) {
          const seg = rawSegments[sIdx]
          const limit = widthLimitFor(sIdx)

          if (measureTextWidth(ctx, seg, kerningMode) <= limit) {
            lines.push(seg)
          } else {
            const maxAllowedLines = Math.max(1, Math.floor(maxBlockHeight / lineHeight))
            const segOpt = layoutSegmentOptimal(ctx, seg, targetMaxW, minHyphens, () => limit, {
              maxLines: maxAllowedLines,
              kerningMode,
            })
            lines.push(...segOpt.lines)
            hadHyphenation = hadHyphenation || segOpt.hadHyphenation
            hadForcedCharSplit = hadForcedCharSplit || segOpt.hadForcedCharSplit
          }
        }
      } else {
        // Строки пользователя не помещаются — сохраняем их и уменьшаем кегль.
        lastLines = rawSegments
        lastLineHeight = lineHeight
        curSize = Math.max(8, curSize - 1)
        continue
      }
    }

    lastLines = lines
    lastLineHeight = lineHeight

    const totalL = lines.length
    const allLinesFitWidth = lines.every((line, idx) => {
      const lineLimit = allowedWidthFor(idx, totalL, lineHeight) * 1.03
      return measureTextWidth(ctx, line, kerningMode) <= lineLimit
    })
    const fitsHeight = totalL * lineHeight <= maxBlockHeight

    if (allLinesFitWidth && fitsHeight) {
      if (hadForcedCharSplit && curSize > 9) {
        curSize -= 1
        continue
      }
      if (minHyphens && hadHyphenation && curSize > 12) {
        curSize -= 1
        continue
      }
      return {
        lines,
        actualFontSize: curSize,
        lineHeight,
        fitLimited: curSize < Math.max(8, Math.round(fontSize)),
      }
    }

    if (curSize <= 8) break

    curSize = Math.max(8, curSize - 1)
  }

  return {
    lines: lastLines.length > 0 ? lastLines : rawSegments,
    actualFontSize: 8,
    lineHeight: lastLineHeight,
    fitLimited: Math.max(8, Math.round(fontSize)) > 8,
  }
}
