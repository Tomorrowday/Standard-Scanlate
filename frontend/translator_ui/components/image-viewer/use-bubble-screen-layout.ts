"use client"

// manga_ui/components/image-viewer/use-bubble-screen-layout.ts
// Экранная вёрстка текста бабла: метрики картинки, ожидание шрифтов,
// расчёт кегля, междустрочного интервала и reflow ручных переносов.
// Сам расчёт строк — в едином helper'е computeBubbleDisplayLines.

import type { KerningMode, TextBlock } from "@/lib/types"
import { useMemo } from "react"
import {
  computeBubbleDisplayLines,
  reflowFromManualLines,
  resolveKerningModeForBlock,
  resolveStrokeWidthPx,
  useBubblePaddingSettings,
  useFontsEpoch,
  useKerningSettings,
  useLineHeightSettings,
  usePageImageMetrics,
} from "@/lib/typeset"
import type { ReflowOptions } from "@/lib/typeset"
import { resolveEffectiveFontFamily } from "@/lib/font-registry"

export interface BubbleReflowedState {
  storageText: string
}

export interface UseBubbleScreenLayoutParams {
  /** Оставлен для совместимости: метрики теперь читаются из общего стора. */
  imgElement?: HTMLImageElement | null
  box: TextBlock
  currentW: number
  currentH: number
  defaultFontSize: number
  /** Умножать Auto-кегль на базовый кегль тайтла. */
  autoFontScaleWithBase?: boolean
  /** Толщина обводки в px базовой страницы 1200px. */
  strokeWidth?: number
}

export interface BubbleScreenLayout {
  screenLines: string[]
  editableLines: string[]
  finalScreenFontSize: number
  finalScreenLineHeight: number
  finalScreenStrokeWidth: number
  currentFont: string
  kerningMode: KerningMode
  masterBoxPixelH: number
  screenScale: number
  computeReflowedState: (
    snapshotLines: string[],
    rawInput: string,
    options?: ReflowOptions
  ) => BubbleReflowedState
}

export function useBubbleScreenLayout({
  box,
  currentW,
  currentH,
  defaultFontSize,
  autoFontScaleWithBase = true,
  strokeWidth,
}: UseBubbleScreenLayoutParams): BubbleScreenLayout {
  // Единый стор метрик скана: один ResizeObserver живёт в ImageViewer,
  // а 25+ баблов лишь подписываются на готовые значения.
  const { naturalW, naturalH, clientH: displayH } = usePageImageMetrics()
  // Эпоха общая для всех кэшей вёрстки: при догрузке шрифта кэши чистятся,
  // а useMemo ниже пересчитывает переносы по реальным метрикам.
  const fontsEpoch = useFontsEpoch()
  const bubblePadding = useBubblePaddingSettings()
  const lineHeight = useLineHeightSettings()
  const kerningSettings = useKerningSettings()
  const kerningMode = resolveKerningModeForBlock(
    box,
    defaultFontSize,
    autoFontScaleWithBase,
    kerningSettings
  )

  const currentFont = resolveEffectiveFontFamily(box.fontFamily || "v_CCFaceFront")

  const display = useMemo(
    () =>
      computeBubbleDisplayLines(
        box,
        { naturalW, naturalH },
        defaultFontSize,
        currentW,
        currentH,
        undefined,
        autoFontScaleWithBase,
        bubblePadding.x,
        bubblePadding.y,
        lineHeight.ratio
      ),
    // fontsEpoch: шрифт мог догрузиться — пересчитываем метрики.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      box,
      defaultFontSize,
      currentW,
      currentH,
      naturalW,
      naturalH,
      fontsEpoch,
      autoFontScaleWithBase,
      bubblePadding.x,
      bubblePadding.y,
      lineHeight.ratio,
      kerningSettings,
      kerningMode,
    ]
  )

  const screenLines = display.screenLines
  const editableLines = display.editableLines
  const masterActualFontSize = display.actualFontSize
  const masterLineHeight = display.lineHeight
  const masterBoxPixelH = currentH * naturalH

  const scale = naturalH > 0 ? displayH / naturalH : 1
  const finalScreenFontSize = Math.max(6, Number((masterActualFontSize * scale).toFixed(2)))
  const finalScreenLineHeight = Math.max(7, Number((masterLineHeight * scale).toFixed(2)))
  const finalScreenStrokeWidth = Number(resolveStrokeWidthPx(strokeWidth, displayH).toFixed(2))

  const computeReflowedState = (
    snapshotLines: string[],
    rawInput: string,
    options?: ReflowOptions
  ): BubbleReflowedState => {
    const trimmed = rawInput.trim()
    if (!trimmed) return { storageText: "" }
    return { storageText: reflowFromManualLines(snapshotLines, trimmed, options) }
  }

  return {
    screenLines,
    editableLines,
    finalScreenFontSize,
    finalScreenLineHeight,
    finalScreenStrokeWidth,
    currentFont,
    kerningMode,
    masterBoxPixelH,
    screenScale: scale,
    computeReflowedState,
  }
}
