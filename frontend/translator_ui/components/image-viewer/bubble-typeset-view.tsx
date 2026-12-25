// manga_ui/components/image-viewer/bubble-typeset-view.tsx
// Режим тайпсета: текст перевода, наложенный на скан, с овальной обводкой и точками трансформации

"use client"

import type React from "react"
import type { TextBlock } from "@/lib/types"
import type { EditAction } from "@/hooks/use-box-transform"
import { fontFamilyCssStack } from "@/lib/font-registry"
import {
  resolveCssFontWeight,
  resolveTextAntialiasingCss,
  splitHangingPunctuation,
  useHangingPunctuationSettings,
  usePageImageMetrics,
  useTextAntialiasingSettings,
} from "@/lib/typeset"
import { buildTextStrokeShadow } from "@/lib/typeset/stroke"

export interface BubbleTypesetViewProps {
  box: TextBlock
  screenLines: string[]
  isEllipse: boolean
  isWhiteText: boolean
  isSelected: boolean
  showJapOverlay: boolean
  currentX: number
  currentY: number
  currentW: number
  currentH: number
  currentRot: number
  currentFont: string
  finalScreenFontSize: number
  finalScreenLineHeight: number
  /** Видимая толщина обводки на экране, px. */
  finalScreenStrokeWidth: number
  onMouseDown: (e: React.MouseEvent, action: EditAction) => void
  onDoubleClick: (e: React.MouseEvent) => void
  handles: React.ReactNode
}

export function BubbleTypesetView({
  box,
  screenLines,
  isEllipse,
  isWhiteText,
  isSelected,
  showJapOverlay,
  currentX,
  currentY,
  currentW,
  currentH,
  currentRot,
  currentFont,
  finalScreenFontSize,
  finalScreenLineHeight,
  finalScreenStrokeWidth,
  onMouseDown,
  onDoubleClick,
  handles,
}: BubbleTypesetViewProps) {
  const hangingSettings = useHangingPunctuationSettings()
  const hangingEnabled = hangingSettings.enabled && box.hangingPunctuation !== false
  const textAntialiasing = useTextAntialiasingSettings()
  const pageMetrics = usePageImageMetrics()
  const textAntialiasingStyle = resolveTextAntialiasingCss(textAntialiasing.mode, {
    fontSizePx: finalScreenFontSize,
    pageHeightPx: pageMetrics.clientH,
    textColor: isWhiteText ? "#ffffff" : "#000000",
  })

  return (
    <div
      id={`box-${box.id}`}
      onMouseDown={(e) => onMouseDown(e, "move")}
      onDoubleClick={onDoubleClick}
      className={[
        "group absolute flex flex-col items-center justify-center select-none cursor-move bg-transparent",
        isWhiteText ? "text-white" : "text-black",
        box.isItalic ? "italic" : "not-italic",
        isSelected ? "z-30" : showJapOverlay ? "hover:z-30 z-10" : "z-10",
        !isEllipse &&
          (isSelected
            ? "outline outline-2 outline-amber-400"
            : "hover:outline hover:outline-1 hover:outline-dashed hover:outline-slate-400/70"),
      ]
        .filter(Boolean)
        .join(" ")}
      style={{
        left: `${currentX * 100}%`,
        top: `${currentY * 100}%`,
        width: `${currentW * 100}%`,
        height: `${currentH * 100}%`,
        transform: `rotate(${currentRot}deg)`,
        transformOrigin: "center center",
        fontFamily: fontFamilyCssStack(currentFont),
        fontWeight: resolveCssFontWeight(box.isBold),
        fontSize: `${finalScreenFontSize}px`,
        lineHeight: `${finalScreenLineHeight}px`,
        ...(box.hasStroke
          ? {
              textShadow: buildTextStrokeShadow(
                finalScreenStrokeWidth,
                isWhiteText ? "#000" : "#fff"
              ),
            }
          : {}),
      }}
      title="Двойной клик — редактировать текст прямо на скане"
    >
      {isEllipse && (
        <svg
          className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
        >
          <ellipse
            cx="50"
            cy="50"
            rx="49"
            ry="49"
            fill="none"
            stroke={isSelected ? "#f59e0b" : "currentColor"}
            strokeWidth={isSelected ? "2" : "1.2"}
            strokeDasharray={isSelected ? "none" : "3 3"}
            vectorEffect="non-scaling-stroke"
            className={isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-70 text-slate-400"}
          />
        </svg>
      )}

      <div
        className="relative z-10 flex flex-col items-center justify-center w-full pointer-events-none text-center"
        style={textAntialiasingStyle}
      >
        {screenLines.map((line, lIdx) => {
          const { leading, core, trailing } = hangingEnabled
            ? splitHangingPunctuation(line, { maxChars: hangingSettings.maxChars })
            : { leading: "", core: line, trailing: "" }
          if (!leading && !trailing) {
            return (
              <span key={lIdx} className="block w-full text-center whitespace-nowrap">
                {line}
              </span>
            )
          }
          // Висячая пунктуация: ядро строки центрируется по баблу,
          // знаки препинания и дефис переноса выступают за ось.
          return (
            <span key={lIdx} className="block whitespace-nowrap">
              <span className="relative inline-block">
                {leading && (
                  <span className="absolute right-full top-0 whitespace-pre">{leading}</span>
                )}
                {core}
                {trailing && (
                  <span className="absolute left-full top-0 whitespace-pre">{trailing}</span>
                )}
              </span>
            </span>
          )
        })}
      </div>

      {handles}
    </div>
  )
}
