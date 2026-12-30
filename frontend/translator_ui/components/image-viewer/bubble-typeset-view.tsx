// manga_ui/components/image-viewer/bubble-typeset-view.tsx
// Режим тайпсета: текст перевода, наложенный на скан, с овальной обводкой и точками трансформации

"use client"

import type React from "react"
import { useMemo } from "react"
import type { TextBlock, TextWarp } from "@/lib/types"
import type { EditAction } from "@/hooks/use-box-transform"
import { DEFAULT_STROKE_WIDTH } from "@/lib/typeset/stroke"
import { WarpedTextLayer } from "./warped-text-layer"
import { fontFamilyCssStack } from "@/lib/font-registry"
import {
  buildCanvasFont,
  layoutTextGlyphs,
  normalizeTextAlign,
  resolveBoldStrokeWidthPx,
  resolveBubblePaddingValues,
  resolveCssFontWeight,
  resolveStrongStrokeWidthPx,
  resolveTextAntialiasingCss,
  splitHangingPunctuation,
  useBubblePaddingSettings,
  useFontsEpoch,
  useHangingPunctuationSettings,
  usePageImageMetrics,
  useTextAntialiasingSettings,
  type WarpFrame,
} from "@/lib/typeset"
import type { KerningMode } from "@/lib/types"
import { buildTextStrokeShadow } from "@/lib/typeset/stroke"

let sharedMeasureCanvas: HTMLCanvasElement | null = null

function getMeasureContext(): CanvasRenderingContext2D | null {
  if (typeof document === "undefined") return null
  if (!sharedMeasureCanvas) sharedMeasureCanvas = document.createElement("canvas")
  return sharedMeasureCanvas.getContext("2d")
}

function KernedText({
  text,
  fontFamily,
  fontSize,
  isBold,
  isItalic,
  mode,
}: {
  text: string
  fontFamily: string
  fontSize: number
  isBold?: boolean
  isItalic?: boolean
  mode: KerningMode
}) {
  const fontsEpoch = useFontsEpoch()
  const glyphs = useMemo(() => {
    if (!text || mode !== "optical") return null
    const ctx = getMeasureContext()
    if (!ctx) return null
    ctx.font = buildCanvasFont(fontFamily, fontSize, isBold, isItalic)
    const layout = layoutTextGlyphs(ctx, text, "optical")
    if (!layout.optical) return null
    return layout.glyphs
  }, [text, fontFamily, fontSize, isBold, isItalic, mode, fontsEpoch])

  if (!glyphs) {
    return <span style={{ fontKerning: "normal", whiteSpace: "pre" }}>{text}</span>
  }
  return (
    <span style={{ whiteSpace: "pre" }}>
      {glyphs.map((glyph, idx) => (
        <span
          key={idx}
          style={{
            display: "inline-block",
            // Ширина берётся из той же em-раскладки, что и в Canvas:
            // иначе DOM-превью (и особенно пробелы/NBSP) может разойтись
            // с вёрсткой и экспортом.
            width: `${glyph.advance}px`,
            textAlign: "left",
            marginLeft: idx === 0 ? 0 : glyphs[idx - 1].kerningAfter,
          }}
        >
          {glyph.char}
        </span>
      ))}
    </span>
  )
}

export interface BubbleTypesetViewProps {
  box: TextBlock
  screenLines: string[]
  isEllipse: boolean
  isWhiteText: boolean
  textFillColor: string
  textStrokeColor: string
  isSelected: boolean
  showJapOverlay: boolean
  currentX: number
  currentY: number
  currentW: number
  currentH: number
  currentRot: number
  currentFont: string
  kerningMode: KerningMode
  finalScreenFontSize: number
  finalScreenLineHeight: number
  /** Видимая толщина обводки на экране, px. */
  finalScreenStrokeWidth: number
  /** Деформация текста (с учётом черновика перетаскивания). */
  warp?: TextWarp | null
  /** Плотная рамка текста (доли рамки блока) для сетки/деформации. */
  warpFrame?: WarpFrame
  /** Рисовать текст через Canvas-слой с деформацией вместо DOM-строк. */
  showWarpCanvas?: boolean
  defaultFontSize?: number
  autoFontScaleWithBase?: boolean
  strokeWidth?: number
  onMouseDown: (e: React.MouseEvent, action: EditAction) => void
  onDoubleClick: (e: React.MouseEvent) => void
  handles: React.ReactNode
}

export function BubbleTypesetView({
  box,
  screenLines,
  isEllipse,
  isWhiteText,
  textFillColor,
  textStrokeColor,
  isSelected,
  showJapOverlay,
  currentX,
  currentY,
  currentW,
  currentH,
  currentRot,
  currentFont,
  kerningMode,
  finalScreenFontSize,
  finalScreenLineHeight,
  finalScreenStrokeWidth,
  warp,
  warpFrame,
  showWarpCanvas = false,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  strokeWidth = DEFAULT_STROKE_WIDTH,
  onMouseDown,
  onDoubleClick,
  handles,
}: BubbleTypesetViewProps) {
  const hangingSettings = useHangingPunctuationSettings()
  const hangingEnabled = hangingSettings.enabled && box.hangingPunctuation !== false
  const globalPadding = useBubblePaddingSettings()
  const resolvedPadding = resolveBubblePaddingValues(box, globalPadding.x, globalPadding.y)
  const align = normalizeTextAlign(box.textAlign)
  const justifyClass =
    align === "left" ? "justify-start" : align === "right" ? "justify-end" : "justify-center"
  const textAntialiasing = useTextAntialiasingSettings()
  const pageMetrics = usePageImageMetrics()
  const baseTextStyle = resolveTextAntialiasingCss(textAntialiasing.mode, {
    fontSizePx: finalScreenFontSize,
    pageHeightPx: pageMetrics.clientH,
    textColor: textFillColor,
  })
  const strongStrokeWidth =
    textAntialiasing.mode === "strong"
      ? resolveStrongStrokeWidthPx(finalScreenFontSize)
      : 0
  const boldStrokeWidth = box.isBold
    ? resolveBoldStrokeWidthPx(finalScreenFontSize)
    : 0
  const thickenStrokeWidth = strongStrokeWidth + boldStrokeWidth
  // Стабильный объект для Canvas-слоя: перемещение блока (currentX/Y) и
  // черновик деформации не должны менять ссылку и перерисовывать текст.
  const layoutBox = useMemo(
    () => ({ ...box, width: currentW, height: currentH }),
    [box, currentW, currentH]
  )
  const textAntialiasingStyle: React.CSSProperties =
    thickenStrokeWidth > 0
      ? {
          ...baseTextStyle,
          WebkitTextStrokeWidth: `${thickenStrokeWidth.toFixed(2)}px`,
          WebkitTextStrokeColor: textFillColor,
          paintOrder: "stroke fill",
        }
      : baseTextStyle

  return (
    <div
      id={`box-${box.id}`}
      onMouseDown={(e) => onMouseDown(e, "move")}
      onDoubleClick={onDoubleClick}
      className={[
        "group absolute flex flex-col items-center justify-center select-none cursor-move bg-transparent",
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
        color: textFillColor,
        fontSize: `${finalScreenFontSize}px`,
        lineHeight: `${finalScreenLineHeight}px`,
        ...(box.hasStroke
          ? {
              textShadow: buildTextStrokeShadow(
                finalScreenStrokeWidth,
                textStrokeColor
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

      {showWarpCanvas && (
        <WarpedTextLayer
          box={layoutBox}
          warp={warp}
          frame={warpFrame}
          defaultFontSize={defaultFontSize}
          autoFontScaleWithBase={autoFontScaleWithBase}
          strokeWidth={strokeWidth}
        />
      )}

      {!showWarpCanvas && (
      <div
        className="relative z-10 flex flex-col justify-center w-full h-full pointer-events-none"
        style={{
          ...textAntialiasingStyle,
          paddingLeft: `${resolvedPadding.x}%`,
          paddingRight: `${resolvedPadding.x}%`,
        }}
      >
        {screenLines.map((line, lIdx) => {
          const { leading, core, trailing } = hangingEnabled
            ? splitHangingPunctuation(line, { maxChars: hangingSettings.maxChars })
            : { leading: "", core: line, trailing: "" }
          const renderText = (value: string) => (
            <KernedText
              text={value}
              fontFamily={currentFont}
              fontSize={finalScreenFontSize}
              isBold={box.isBold}
              isItalic={box.isItalic}
              mode={kerningMode}
            />
          )
          if (!leading && !trailing) {
            return (
              <span
                key={lIdx}
                className={`flex w-full whitespace-nowrap ${justifyClass}`}
              >
                {renderText(line)}
              </span>
            )
          }
          // Висячая пунктуация: ядро строки выравнивается по баблу,
          // знаки препинания и дефис переноса выступают за его край.
          return (
            <span
              key={lIdx}
              className={`flex w-full whitespace-nowrap ${justifyClass}`}
            >
              <span className="relative inline-block">
                {leading && (
                  <span className="absolute right-full top-0 whitespace-pre">
                    {renderText(leading)}
                  </span>
                )}
                {renderText(core)}
                {trailing && (
                  <span className="absolute left-full top-0 whitespace-pre">
                    {renderText(trailing)}
                  </span>
                )}
              </span>
            </span>
          )
        })}
      </div>
      )}

      {handles}
    </div>
  )
}
