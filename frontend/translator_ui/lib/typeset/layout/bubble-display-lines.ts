// manga_ui/lib/typeset/layout/bubble-display-lines.ts
/**
 * Единый pure-helper расчёта видимых строк бабла для экрана и карточки.
 *
 * Раньше `use-bubble-screen-layout.ts` и `use-card-rus-editor.ts` дублировали
 * один и тот же расчёт кегля/вёрстки/проекции регистра. Теперь движок один,
 * а результаты кэшируются по ключу параметров (LRU).
 */

import type { KerningMode, TextBlock } from "@/lib/types"
import { layoutBubbleTextLines } from "./bubble-layout-engine"
import {
  DEFAULT_BUBBLE_PADDING_BASE,
  resolveBubblePaddingValues,
} from "./bubble-padding"
import {
  BASE_PAGE_HEIGHT,
  MIN_BUBBLE_FONT_SIZE,
  resolveBubbleMasterFontSize,
} from "./auto-font-size"
import { FORCED_SINGLE_LINE_MARKER, projectLinesToOriginalCase } from "./manual-reflow"
import { registerLayoutCacheClearer } from "./fonts-epoch"
import { resolveEffectiveFontFamily } from "../../font-registry"
import {
  clampLineHeightRatio,
  DEFAULT_LINE_HEIGHT_RATIO,
  resolveLineHeightPx,
} from "../line-height"
import { getLineHeightSettings } from "../line-height-settings"
import { resolveKerningModeForBlock } from "../kerning-settings"

export interface BubbleDisplayMetrics {
  naturalW: number
  naturalH: number
}

export interface BubbleDisplayLines {
  /** Строки, которые рисуются на скане (UPPERCASE, если включён). */
  screenLines: string[]
  /** Строки для редактора (проекция на исходный регистр). */
  editableLines: string[]
  /** Итоговый кегль в координатах оригинала. */
  actualFontSize: number
  /** Итоговая высота строки в координатах оригинала. */
  lineHeight: number
  /** true, если стартовый кегль пришлось уменьшить, чтобы текст влез в бабл. */
  fitLimited: boolean
}

const CACHE_LIMIT = 512
const cache = new Map<string, BubbleDisplayLines>()

// После загрузки шрифта ключ кэша не меняется, поэтому кэш нужно сбросить
// явно: иначе останутся переносы/кегль, посчитанные для fallback-шрифта.
registerLayoutCacheClearer(() => cache.clear())

let sharedCanvas: HTMLCanvasElement | null = null

function getSharedContext(): CanvasRenderingContext2D | null {
  if (typeof document === "undefined") return null
  if (!sharedCanvas) sharedCanvas = document.createElement("canvas")
  return sharedCanvas.getContext("2d")
}

function buildCacheKey(
  block: TextBlock,
  metrics: BubbleDisplayMetrics,
  defaultFontSize: number,
  boxW: number,
  boxH: number,
  scaleWithBase: boolean,
  bubblePaddingXBase: number,
  bubblePaddingYBase: number,
  lineHeightRatio: number,
  kerningMode: KerningMode
): string {
  return [
    block.rusText || "",
    block.japText || "",
    block.class_id ?? 0,
    block.fontSize ?? "",
    block.originalFontSize ?? "",
    scaleWithBase ? 1 : 0,
    resolveEffectiveFontFamily(block.fontFamily),
    block.shape ?? "",
    bubblePaddingXBase,
    bubblePaddingYBase,
    block.isBold ? 1 : 0,
    block.isItalic ? 1 : 0,
    block.isUppercase ? 1 : 0,
    block.minHyphens === false ? 0 : 1,
    defaultFontSize,
    metrics.naturalW,
    metrics.naturalH,
    boxW,
    boxH,
    lineHeightRatio,
    block.textAlign || "center",
    kerningMode,
  ].join("\u0000")
}

/**
 * Считает вёрстку текста бабла в координатах оригинала.
 *
 * @param boxW нормированная ширина бабла (0..1) — для drag-состояния можно
 *             передавать актуальную ширину, а не из блока.
 * @param boxH нормированная высота бабла (0..1).
 */
export function computeBubbleDisplayLines(
  block: TextBlock,
  metrics: BubbleDisplayMetrics,
  defaultFontSize: number,
  boxW: number,
  boxH: number,
  ctx?: CanvasRenderingContext2D | null,
  scaleWithBase: boolean = true,
  bubblePaddingXBase: number = DEFAULT_BUBBLE_PADDING_BASE,
  bubblePaddingYBase: number = bubblePaddingXBase,
  lineHeightRatio?: number
): BubbleDisplayLines {
  const resolvedPadding = resolveBubblePaddingValues(
    block,
    bubblePaddingXBase,
    bubblePaddingYBase
  )
  const effectivePaddingX = resolvedPadding.x
  const effectivePaddingY = resolvedPadding.y
  const effectiveLineHeightRatio =
    lineHeightRatio !== undefined && lineHeightRatio !== null
      ? clampLineHeightRatio(lineHeightRatio)
      : clampLineHeightRatio(
          getLineHeightSettings().ratio ?? DEFAULT_LINE_HEIGHT_RATIO
        )
  const kerningMode = resolveKerningModeForBlock(block, defaultFontSize, scaleWithBase)
  const key = buildCacheKey(
    block,
    metrics,
    defaultFontSize,
    boxW,
    boxH,
    scaleWithBase,
    effectivePaddingX,
    effectivePaddingY,
    effectiveLineHeightRatio,
    kerningMode
  )
  const cached = cache.get(key)
  if (cached) return cached

  const masterFontSize = resolveBubbleMasterFontSize(
    block,
    metrics,
    defaultFontSize,
    boxW,
    boxH,
    scaleWithBase
  )
  const masterBoxPixelW = boxW * metrics.naturalW
  const masterBoxPixelH = boxH * metrics.naturalH
  const currentFont = resolveEffectiveFontFamily(block.fontFamily || "v_CCFaceFront")
  const isMinHyphens = block.minHyphens !== false
  const pageScale =
    (metrics.naturalH > 0 ? metrics.naturalH : BASE_PAGE_HEIGHT) / BASE_PAGE_HEIGHT
  const layoutOptions = {
    classId: block.class_id ?? 0,
    pageScale,
    autoSize: block.fontSize === undefined,
    lineHeightRatio: effectiveLineHeightRatio,
    kerningMode,
  }

  const raw = block.rusText || ""
  const displayText = block.isUppercase ? raw.toUpperCase() : raw

  const context = ctx ?? getSharedContext()
  if (!context || !displayText.trim() || masterBoxPixelW <= 0 || masterBoxPixelH <= 0) {
    const fallback: BubbleDisplayLines = {
      screenLines: [],
      editableLines: [],
      actualFontSize: masterFontSize,
      lineHeight: resolveLineHeightPx(masterFontSize, effectiveLineHeightRatio),
      fitLimited: false,
    }
    return fallback
  }

  const res = layoutBubbleTextLines(
    context,
    displayText,
    masterBoxPixelW,
    masterBoxPixelH,
    masterFontSize,
    currentFont,
    block.shape || "rect",
    effectivePaddingX,
    effectivePaddingY,
    block.isBold,
    block.isItalic,
    isMinHyphens,
    layoutOptions
  )

  let editableLines = res.lines
  const rawForEdit = raw.split(FORCED_SINGLE_LINE_MARKER).join("")

  if (block.isUppercase && rawForEdit.trim()) {
    // Строки посчитаны по ширине UPPERCASE — проецируем на исходный регистр,
    // чтобы переносы в редакторе совпадали со сканом.
    const projected = projectLinesToOriginalCase(rawForEdit, res.lines)
    if (projected && projected.length > 0) {
      editableLines = projected
    } else {
      const rawRes = layoutBubbleTextLines(
        context,
        raw,
        masterBoxPixelW,
        masterBoxPixelH,
        masterFontSize,
        currentFont,
        block.shape || "rect",
        effectivePaddingX,
        effectivePaddingY,
        block.isBold,
        block.isItalic,
        isMinHyphens,
        layoutOptions
      )
      editableLines = rawRes.lines
    }
  }

  const result: BubbleDisplayLines = {
    screenLines: res.lines,
    editableLines,
    actualFontSize: res.actualFontSize,
    lineHeight: res.lineHeight,
    fitLimited: res.fitLimited,
  }

  if (cache.size >= CACHE_LIMIT) cache.clear()
  cache.set(key, result)
  return result
}

export interface BubbleRenderSizeInfo {
  /** Реально отрисованный кегль в единицах базовой страницы 1200px. */
  actualBaseFontSize: number
  /** true, если текст упёрся в границы бабла и был уменьшен до предела. */
  fitLimited: boolean
}

/**
 * Реальный отрисованный кегль блока (в единицах 1200px) + признак упора в бабл.
 * Нужен UI и горячим клавишам, чтобы шагать «−/+» от фактического размера,
 * а не от стартового потолка Auto.
 */
export function resolveBubbleRenderSize(
  block: TextBlock,
  metrics: BubbleDisplayMetrics,
  defaultFontSize: number,
  scaleWithBase: boolean = true,
  boxW?: number,
  boxH?: number,
  ctx?: CanvasRenderingContext2D | null,
  bubblePaddingXBase: number = DEFAULT_BUBBLE_PADDING_BASE,
  bubblePaddingYBase: number = bubblePaddingXBase,
  lineHeightRatio?: number
): BubbleRenderSizeInfo {
  const display = computeBubbleDisplayLines(
    block,
    metrics,
    defaultFontSize,
    boxW ?? block.width,
    boxH ?? block.height,
    ctx,
    scaleWithBase,
    bubblePaddingXBase,
    bubblePaddingYBase,
    lineHeightRatio
  )
  const pageH = metrics.naturalH > 0 ? metrics.naturalH : BASE_PAGE_HEIGHT
  return {
    actualBaseFontSize: Math.max(
      MIN_BUBBLE_FONT_SIZE,
      Math.round((display.actualFontSize * BASE_PAGE_HEIGHT) / pageH)
    ),
    fitLimited: display.fitLimited,
  }
}
