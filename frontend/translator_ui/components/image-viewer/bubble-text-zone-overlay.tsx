"use client"

// manga_ui/components/image-viewer/bubble-text-zone-overlay.tsx
// Синяя внутренняя зона бабла (прямоугольник или эллипс) с рычажками:
// показывает, куда реально влезает текст, и позволяет тянуть отступы мышкой
// прямо на скане, не меняя размеры самого бабла.

import type React from "react"
import { MoveHorizontal, MoveVertical } from "lucide-react"
import {
  MAX_BUBBLE_PADDING_BASE,
  MIN_BUBBLE_PADDING_BASE,
} from "@/lib/typeset/layout/bubble-padding"
import type { BubblePaddingDragSign } from "@/lib/typeset/layout/bubble-padding"
import type { BubblePaddingDragAxis } from "./use-bubble-padding-drag"

export interface BubbleTextZoneOverlayProps {
  isEllipse: boolean
  paddingX: number
  paddingY: number
  activeAxis: BubblePaddingDragAxis | null
  onStartDrag: (
    e: React.MouseEvent,
    signX: BubblePaddingDragSign,
    signY: BubblePaddingDragSign
  ) => void
}

interface ZoneHandle {
  key: string
  axis: BubblePaddingDragAxis
  signX: BubblePaddingDragSign
  signY: BubblePaddingDragSign
  leftPct: number
  topPct: number
  cursor: string
  icon?: "h" | "v"
  corner?: boolean
  title: string
}

const DIAGONAL = Math.SQRT1_2

export function BubbleTextZoneOverlay({
  isEllipse,
  paddingX,
  paddingY,
  activeAxis,
  onStartDrag,
}: BubbleTextZoneOverlayProps) {
  const qx = Math.max(0, Math.min(100, paddingX))
  const qy = Math.max(0, Math.min(100, paddingY))
  const leftPct = qx
  const topPct = qy
  const rightPct = 100 - qx
  const bottomPct = 100 - qy
  const widthPct = Math.max(0, 100 - qx * 2)
  const heightPct = Math.max(0, 100 - qy * 2)

  // Полуоси внутреннего эллипса в процентах контейнера.
  const rxPct = 50 - qx
  const ryPct = 50 - qy

  const handleX = (signX: -1 | 1): number =>
    isEllipse ? 50 + signX * rxPct : signX < 0 ? leftPct : rightPct
  const handleY = (signY: -1 | 1): number =>
    isEllipse ? 50 + signY * ryPct : signY < 0 ? topPct : bottomPct
  const diagonalX = (signX: -1 | 1): number => 50 + signX * rxPct * DIAGONAL
  const diagonalY = (signY: -1 | 1): number => 50 + signY * ryPct * DIAGONAL

  const handles: ZoneHandle[] = [
    {
      key: "left",
      axis: "x",
      signX: -1,
      signY: 0,
      leftPct: handleX(-1),
      topPct: 50,
      cursor: "cursor-ew-resize",
      icon: "h",
      title: `Горизонтальный отступ ${qx.toFixed(1)}% — потяните влево/вправо`,
    },
    {
      key: "right",
      axis: "x",
      signX: 1,
      signY: 0,
      leftPct: handleX(1),
      topPct: 50,
      cursor: "cursor-ew-resize",
      icon: "h",
      title: `Горизонтальный отступ ${qx.toFixed(1)}% — потяните влево/вправо`,
    },
    {
      key: "top",
      axis: "y",
      signX: 0,
      signY: -1,
      leftPct: 50,
      topPct: handleY(-1),
      cursor: "cursor-ns-resize",
      icon: "v",
      title: `Вертикальный отступ ${qy.toFixed(1)}% — потяните вверх/вниз`,
    },
    {
      key: "bottom",
      axis: "y",
      signX: 0,
      signY: 1,
      leftPct: 50,
      topPct: handleY(1),
      cursor: "cursor-ns-resize",
      icon: "v",
      title: `Вертикальный отступ ${qy.toFixed(1)}% — потяните вверх/вниз`,
    },
    {
      key: "nw",
      axis: "xy",
      signX: -1,
      signY: -1,
      leftPct: isEllipse ? diagonalX(-1) : leftPct,
      topPct: isEllipse ? diagonalY(-1) : topPct,
      cursor: "cursor-nwse-resize",
      corner: true,
      title: "Потяните, чтобы изменить оба отступа сразу",
    },
    {
      key: "ne",
      axis: "xy",
      signX: 1,
      signY: -1,
      leftPct: isEllipse ? diagonalX(1) : rightPct,
      topPct: isEllipse ? diagonalY(-1) : topPct,
      cursor: "cursor-nesw-resize",
      corner: true,
      title: "Потяните, чтобы изменить оба отступа сразу",
    },
    {
      key: "se",
      axis: "xy",
      signX: 1,
      signY: 1,
      leftPct: isEllipse ? diagonalX(1) : rightPct,
      topPct: isEllipse ? diagonalY(1) : bottomPct,
      cursor: "cursor-nwse-resize",
      corner: true,
      title: "Потяните, чтобы изменить оба отступа сразу",
    },
    {
      key: "sw",
      axis: "xy",
      signX: -1,
      signY: 1,
      leftPct: isEllipse ? diagonalX(-1) : leftPct,
      topPct: isEllipse ? diagonalY(1) : bottomPct,
      cursor: "cursor-nesw-resize",
      corner: true,
      title: "Потяните, чтобы изменить оба отступа сразу",
    },
  ]

  const stop = (e: React.MouseEvent) => {
    e.stopPropagation()
  }

  const edgeStrips: Array<{
    key: string
    signX: BubblePaddingDragSign
    signY: BubblePaddingDragSign
    style: React.CSSProperties
    cursor: string
  }> = isEllipse
    ? []
    : [
        {
          key: "strip-left",
          signX: -1,
          signY: 0,
          cursor: "cursor-ew-resize",
          style: {
            left: `${leftPct}%`,
            top: `${topPct}%`,
            width: "10px",
            height: `${heightPct}%`,
            transform: "translate(-50%, 0)",
          },
        },
        {
          key: "strip-right",
          signX: 1,
          signY: 0,
          cursor: "cursor-ew-resize",
          style: {
            left: `${rightPct}%`,
            top: `${topPct}%`,
            width: "10px",
            height: `${heightPct}%`,
            transform: "translate(-50%, 0)",
          },
        },
        {
          key: "strip-top",
          signX: 0,
          signY: -1,
          cursor: "cursor-ns-resize",
          style: {
            left: `${leftPct}%`,
            top: `${topPct}%`,
            width: `${widthPct}%`,
            height: "10px",
            transform: "translate(0, -50%)",
          },
        },
        {
          key: "strip-bottom",
          signX: 0,
          signY: 1,
          cursor: "cursor-ns-resize",
          style: {
            left: `${leftPct}%`,
            top: `${bottomPct}%`,
            width: `${widthPct}%`,
            height: "10px",
            transform: "translate(0, -50%)",
          },
        },
      ]

  return (
    <div className="pointer-events-none absolute inset-0 z-20 overflow-visible">
      {isEllipse ? (
        <svg
          className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
        >
          <ellipse
            cx="50"
            cy="50"
            rx={Math.max(0.5, rxPct)}
            ry={Math.max(0.5, ryPct)}
            fill="rgba(56, 189, 248, 0.08)"
            stroke="#38bdf8"
            strokeWidth="2"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
      ) : (
        <div
          className="pointer-events-none absolute rounded-[3px] border-2 border-sky-400 bg-sky-400/[0.07] shadow-[0_0_0_1px_rgba(2,6,23,0.35)]"
          style={{
            left: `${leftPct}%`,
            top: `${topPct}%`,
            width: `${widthPct}%`,
            height: `${heightPct}%`,
          }}
        />
      )}

      {/* Невидимые полосы вдоль сторон прямоугольника: тянуть можно за саму синюю линию. */}
      {edgeStrips.map((strip) => (
        <div
          key={strip.key}
          onMouseDown={(e) => onStartDrag(e, strip.signX, strip.signY)}
          onDoubleClick={stop}
          className={`pointer-events-auto absolute ${strip.cursor}`}
          style={strip.style}
        />
      ))}

      {handles.map((h) => {
        const isActive =
          activeAxis !== null &&
          (h.axis === activeAxis || (activeAxis === "xy" && h.axis === "xy"))
        return (
          <div
            key={h.key}
            onMouseDown={(e) => onStartDrag(e, h.signX, h.signY)}
            onDoubleClick={stop}
            title={h.title}
            className={[
              "pointer-events-auto absolute flex -translate-x-1/2 -translate-y-1/2 items-center justify-center select-none",
              h.corner ? "h-5 w-5" : "h-6 w-6",
              h.cursor,
            ].join(" ")}
            style={{ left: `${h.leftPct}%`, top: `${h.topPct}%` }}
          >
            <span
              className={[
                "flex items-center justify-center shadow-md transition-transform",
                h.corner
                  ? "h-2.5 w-2.5 rounded-[2px] border border-slate-950 bg-sky-400"
                  : "h-3.5 w-3.5 rounded-full border-2 border-slate-950 bg-sky-400 text-slate-950",
                isActive ? "scale-125 bg-sky-200 ring-2 ring-sky-400/70" : "hover:scale-125",
              ].join(" ")}
            >
              {!h.corner && h.icon === "h" && (
                <MoveHorizontal className="pointer-events-none h-2 w-2" strokeWidth={3} />
              )}
              {!h.corner && h.icon === "v" && (
                <MoveVertical className="pointer-events-none h-2 w-2" strokeWidth={3} />
              )}
            </span>
          </div>
        )
      })}

      {/* Подпись с текущими процентами отступа (как размерные стрелки на скетче). */}
      <div className="pointer-events-none absolute left-1/2 top-full z-50 mt-2 -translate-x-1/2 whitespace-nowrap rounded border border-sky-500/60 bg-slate-950/90 px-1.5 py-0.5 text-[9px] font-medium leading-none text-sky-200 shadow-md">
        <span className={activeAxis === "x" || activeAxis === "xy" ? "font-bold text-sky-100" : ""}>
          Гор {qx.toFixed(1)}%
        </span>
        <span className="mx-1 text-slate-600">·</span>
        <span className={activeAxis === "y" || activeAxis === "xy" ? "font-bold text-sky-100" : ""}>
          Верт {qy.toFixed(1)}%
        </span>
        <span className="ml-1 text-[8px] text-slate-500">
          ({MIN_BUBBLE_PADDING_BASE}–{MAX_BUBBLE_PADDING_BASE}%)
        </span>
      </div>
    </div>
  )
}
