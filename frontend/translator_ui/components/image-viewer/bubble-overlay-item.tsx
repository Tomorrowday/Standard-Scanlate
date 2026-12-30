"use client"

// manga_ui/components/image-viewer/bubble-overlay-item.tsx
/**
 * Контракт наложения интерактивного бабла на скан (трансформация, инлайн-редактирование, тайпсет, плашка японского оригинала).
 * Состав реализации: bubble-constants.ts, use-bubble-screen-layout.ts, bubble-inline-editor.tsx,
 *                    bubble-resize-handles.tsx, bubble-jap-tooltip.tsx,
 *                    bubble-typeset-view.tsx, bubble-color-frame-view.tsx
 */

import type { TextBlock, TextWarp } from "@/lib/types"
import type { DrawRect } from "@/hooks/use-box-transform"
import type { JapPlatePlacement } from "./jap-overlay-placement"
import React, { memo, useMemo, useState } from "react"
import type { EditAction } from "@/hooks/use-box-transform"
import { useBubbleScreenLayout } from "./use-bubble-screen-layout"
import { BubbleInlineEditor } from "./bubble-inline-editor"
import { BubbleJapTooltip } from "./bubble-jap-tooltip"
import { SfxHintPopup } from "@/components/sfx-hint-popup"
import { BubbleResizeHandles } from "./bubble-resize-handles"
import { BubbleTypesetView } from "./bubble-typeset-view"
import { BubbleColorFrameView } from "./bubble-color-frame-view"
import { BubbleTextZoneOverlay } from "./bubble-text-zone-overlay"
import { WarpMeshOverlay } from "./warp-mesh-overlay"
import { useBubblePaddingDrag } from "./use-bubble-padding-drag"
import {
  isWarpActive,
  resolveTightWarpFrame,
  resolveWarpFrame,
} from "@/lib/typeset/warp"
import {
  measureBlockLineWidths,
  usePageImageMetrics,
} from "@/lib/typeset"
import { useBubblePaddingSettings } from "@/lib/typeset/bubble-padding-settings"
import {
  isBubbleClass,
  resolveBubblePaddingValues,
} from "@/lib/typeset/layout/bubble-padding"
import { DEFAULT_STROKE_WIDTH } from "@/lib/typeset/stroke"
import {
  isLightTextColor,
  resolveTextFillColor,
  resolveTextStrokeColor,
} from "@/lib/typeset/text-color"

export interface BubbleOverlayItemProps {
  box: TextBlock
  index: number
  titleId?: number | null
  isSelected: boolean
  showTypeset: boolean
  showJapOverlay?: boolean
  /** Вычисленная централизованно свободная позиция плашки JP (нормализованные координаты страницы). */
  autoJapPlacement?: JapPlatePlacement | null
  imgElement: HTMLImageElement | null
  isEditingCurrent: boolean
  editType: EditAction | null
  activeBox: DrawRect | null
  activeRotation: number
  defaultFontSize?: number
  /** Умножать Auto-кегль на базовый кегль тайтла. */
  autoFontScaleWithBase?: boolean
  /** Автоматически превращать пустой бабл речи в овал после ввода перевода. */
  autoOvalBubble?: boolean
  /** Авто-переориентация Free-Text (класс 2) после первого перевода. */
  autoReshapeFreeText?: boolean
  freeTextAspectRatio?: number
  /** Толщина обводки в px базовой страницы 1200px. */
  strokeWidth?: number
  hasCleanScan?: boolean
  /** Активен режим деформации текста. */
  warpMode?: boolean
  /** Черновик деформации при перетаскивании узлов/ползунков (только для выделенного). */
  warpOverride?: TextWarp | null
  onWarpPreview?: (warp: TextWarp) => void
  onWarpCommit?: (warp: TextWarp | undefined) => void
  onStartTransform: (e: React.MouseEvent, box: TextBlock, action: EditAction) => void
  onSelect: (id: string) => void
  onUpdate?: (id: string, patch: Partial<TextBlock>) => void
  onUpdateTransient?: (id: string, patch: Partial<TextBlock>) => void
  getHistoryDepth?: () => number
  onTruncateHistory?: (depth: number) => void
}

export const BubbleOverlayItem = memo(function BubbleOverlayItem({
  box,
  index,
  titleId,
  isSelected,
  showTypeset,
  showJapOverlay = false,
  autoJapPlacement = null,
  imgElement,
  isEditingCurrent,
  editType,
  activeBox,
  activeRotation,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  autoOvalBubble = true,
  autoReshapeFreeText = false,
  freeTextAspectRatio = 1.5,
  strokeWidth = DEFAULT_STROKE_WIDTH,
  hasCleanScan = false,
  warpMode = false,
  warpOverride = null,
  onWarpPreview,
  onWarpCommit,
  onStartTransform,
  onSelect,
  onUpdate,
  onUpdateTransient,
  getHistoryDepth,
  onTruncateHistory,
}: BubbleOverlayItemProps) {
  const isDraft = box.id === "__draft__"
  const hasTranslation = Boolean(box.rusText && box.rusText.trim())
  const isEllipse = box.shape === "ellipse"
  const isWhiteText = isLightTextColor(box.textColor)
  const textFillColor = resolveTextFillColor(box.textColor)
  const textStrokeColor = resolveTextStrokeColor(box.textColor, box.strokeColor)

  const [isInlineEditing, setIsInlineEditing] = useState(false)

  const currentX = isEditingCurrent && activeBox ? activeBox.x : box.x
  const currentY = isEditingCurrent && activeBox ? activeBox.y : box.y
  const currentW = isEditingCurrent && activeBox ? activeBox.width : box.width
  const currentH = isEditingCurrent && activeBox ? activeBox.height : box.height
  const currentRot = isEditingCurrent && editType === "rotate" ? activeRotation : box.rotation || 0

  const globalPadding = useBubblePaddingSettings()
  const resolvedPadding = resolveBubblePaddingValues(
    box,
    globalPadding.x,
    globalPadding.y
  )
  const effectivePaddingX = resolvedPadding.x
  const effectivePaddingY = resolvedPadding.y
  const { activeAxis: paddingDragAxis, handlePaddingMouseDown } = useBubblePaddingDrag({
    box,
    currentW,
    currentH,
    currentRot,
    imgElement,
    paddingX: effectivePaddingX,
    paddingY: effectivePaddingY,
    onSelect,
    onUpdate,
    onUpdateTransient,
  })

  const {
    screenLines,
    editableLines,
    finalScreenFontSize,
    finalScreenLineHeight,
    finalScreenStrokeWidth,
    currentFont,
    kerningMode,
    masterBoxPixelH,
    screenScale,
    computeReflowedState,
  } = useBubbleScreenLayout({
    imgElement,
    box,
    currentW,
    currentH,
    defaultFontSize,
    autoFontScaleWithBase,
    strokeWidth,
  })

  const effectiveWarp = isSelected && warpOverride ? warpOverride : box.warp
  const warpActive = isWarpActive(effectiveWarp)
  const showWarpCanvas = warpActive || (isSelected && warpMode)
  const typesetVisible = showTypeset || (isSelected && warpMode)
  const pageMetrics = usePageImageMetrics()
  const warpFrame = useMemo(() => {
    const paddingFrame = resolveWarpFrame(box, {
      x: globalPadding.x,
      y: globalPadding.y,
    })
    if (
      screenLines.length === 0 ||
      !(currentW > 0) ||
      !(currentH > 0) ||
      !(screenScale > 0) ||
      !(pageMetrics.clientW > 0) ||
      !(pageMetrics.clientH > 0)
    ) {
      return paddingFrame
    }
    const lineWidthsPx = measureBlockLineWidths(
      box,
      screenLines,
      finalScreenFontSize,
      currentFont,
      kerningMode
    )
    return resolveTightWarpFrame({
      boxPixelW: currentW * pageMetrics.clientW,
      boxPixelH: currentH * pageMetrics.clientH,
      lines: screenLines,
      lineWidthsPx,
      lineHeightPx: finalScreenLineHeight,
      paddingFrame,
      align: box.textAlign,
      shape: box.shape || "rect",
    })
  }, [
    box,
    currentW,
    currentH,
    screenLines,
    finalScreenFontSize,
    finalScreenLineHeight,
    currentFont,
    kerningMode,
    screenScale,
    pageMetrics.clientW,
    pageMetrics.clientH,
    globalPadding.x,
    globalPadding.y,
  ])

  const handleMouseDown = (e: React.MouseEvent, action: EditAction) => {
    if (e.button !== 0) return
    if (isInlineEditing) return
    e.stopPropagation()
    onSelect(box.id)
    // В режиме деформации клик по блоку только выделяет его (без move/resize).
    if (warpMode) return
    onStartTransform(e, box, action)
  }

  const handleDoubleClick = (e: React.MouseEvent) => {
    if (isDraft) return
    e.stopPropagation()
    onSelect(box.id)
    setIsInlineEditing(true)
  }

  const showTextZone =
    isSelected && !isDraft && !isInlineEditing && !warpMode && isBubbleClass(box.class_id)
  const showWarpMesh =
    isSelected && !isDraft && !isInlineEditing && warpMode && Boolean(onWarpPreview && onWarpCommit)

  const handlesNode = (
    <>
      {showTextZone && (
        <BubbleTextZoneOverlay
          isEllipse={isEllipse}
          paddingX={effectivePaddingX}
          paddingY={effectivePaddingY}
          activeAxis={paddingDragAxis}
          onStartDrag={handlePaddingMouseDown}
        />
      )}
      {showWarpMesh ? (
        <WarpMeshOverlay
          warp={effectiveWarp}
          frame={warpFrame}
          currentW={currentW}
          currentH={currentH}
          currentRot={currentRot}
          imgElement={imgElement}
          onPreview={(next) => onWarpPreview?.(next)}
          onCommit={(next) => onWarpCommit?.(next)}
        />
      ) : (
        <BubbleResizeHandles
          isSelected={isSelected && !warpMode}
          isInlineEditing={isInlineEditing}
          currentRot={currentRot}
          isEditingCurrent={isEditingCurrent}
          editType={editType}
          onStartAction={handleMouseDown}
        />
      )}
    </>
  )

  const japTooltipNode = (
    <BubbleJapTooltip
      box={box}
      index={index}
      titleId={titleId}
      isSelected={isSelected}
      showJapOverlay={showJapOverlay}
      autoJapPlacement={autoJapPlacement}
      isDraft={isDraft}
      isInlineEditing={isInlineEditing}
      currentX={currentX}
      currentY={currentY}
      currentW={currentW}
      currentH={currentH}
      onSelect={onSelect}
      onUpdate={onUpdate}
      onUpdateTransient={onUpdateTransient}
    />
  )

  const sfxHintNode =
    isSelected && !isDraft && !isInlineEditing && !warpMode && box.class_id === 3 && box.japText?.trim() ? (
      <SfxHintPopup
        floating
        japText={box.japText}
        currentRusText={box.rusText}
        anchor={{ x: currentX, y: currentY, width: currentW, height: currentH }}
        onPick={(value) => onUpdate?.(box.id, { rusText: value, status: "translated" })}
      />
    ) : null

  const positionProps = {
    currentX,
    currentY,
    currentW,
    currentH,
    currentRot,
    onMouseDown: handleMouseDown,
    onDoubleClick: handleDoubleClick,
    handles: handlesNode,
  }

  if (isInlineEditing) {
    return (
      <BubbleInlineEditor
        box={box}
        editableLines={editableLines}
        currentX={currentX}
        currentY={currentY}
        currentW={currentW}
        currentH={currentH}
        currentRot={currentRot}
        currentFont={currentFont}
        isWhiteText={isWhiteText}
        finalScreenFontSize={finalScreenFontSize}
        finalScreenLineHeight={finalScreenLineHeight}
        masterBoxPixelH={masterBoxPixelH}
        screenScale={screenScale}
        autoOvalBubble={autoOvalBubble}
        autoReshapeFreeText={autoReshapeFreeText}
        freeTextAspectRatio={freeTextAspectRatio}
        hasCleanScan={hasCleanScan}
        computeReflowedState={computeReflowedState}
        onUpdate={onUpdate}
        onUpdateTransient={onUpdateTransient}
        getHistoryDepth={getHistoryDepth}
        onTruncateHistory={onTruncateHistory}
        onClose={() => setIsInlineEditing(false)}
      />
    )
  }

  if (typesetVisible && !isDraft && hasTranslation) {
    return (
      <>
        <BubbleTypesetView
          box={box}
          screenLines={screenLines}
          isEllipse={isEllipse}
          isWhiteText={isWhiteText}
          textFillColor={textFillColor}
          textStrokeColor={textStrokeColor}
          isSelected={isSelected}
          showJapOverlay={showJapOverlay}
          currentFont={currentFont}
          kerningMode={kerningMode}
          finalScreenFontSize={finalScreenFontSize}
          finalScreenLineHeight={finalScreenLineHeight}
          finalScreenStrokeWidth={finalScreenStrokeWidth}
          warp={effectiveWarp}
          warpFrame={warpFrame}
          showWarpCanvas={showWarpCanvas}
          defaultFontSize={defaultFontSize}
          autoFontScaleWithBase={autoFontScaleWithBase}
          strokeWidth={strokeWidth}
          {...positionProps}
        />
        {/* Плашка JP рендерится рядом, а не внутри повёрнутого контейнера бабла:
            так её текст не растеризуется вместе с вращением и остаётся чётким. */}
        {japTooltipNode}
        {sfxHintNode}
      </>
    )
  }

  return (
    <>
      <BubbleColorFrameView
        box={box}
        index={index}
        isDraft={isDraft}
        isEllipse={isEllipse}
        isSelected={isSelected}
        showJapOverlay={showJapOverlay}
        {...positionProps}
      />
      {japTooltipNode}
      {sfxHintNode}
    </>
  )
})
