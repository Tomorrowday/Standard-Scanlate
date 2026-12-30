"use client"

// manga_ui/components/image-viewer/warp-mesh-overlay.tsx
// Сетка деформации поверх выделенного блока: 16 узлов для сетки 4x4 или
// 4 угла для перспективы. Узлы лежат на текстовой области блока, поэтому
// все они реально влияют на буквы. Перетаскивание узла у пресета переводит
// его в «Свободную» сетку; у перспективы меняет углы квада.

import type React from "react"
import { useEffect, useMemo, useRef, useState } from "react"
import type { TextWarp, WarpPoint, WarpPreset } from "@/lib/types"
import {
  resolveWarpField,
  warpDomainPointToBlock,
  warpNodeDomainPoints,
  WARP_GRID_COLS,
  WARP_GRID_ROWS,
  WARP_POINT_MAX,
  WARP_POINT_MIN,
  type WarpField,
  type WarpFrame,
} from "@/lib/typeset"

export interface WarpMeshOverlayProps {
  warp?: TextWarp | null
  frame: WarpFrame
  currentW: number
  currentH: number
  currentRot: number
  imgElement: HTMLImageElement | null
  onPreview: (warp: TextWarp) => void
  onCommit: (warp: TextWarp) => void
}

interface DragSession {
  index: number
  startNorm: { x: number; y: number }
  basePoints: WarpPoint[]
  kind: WarpField["kind"]
  preset: WarpPreset
  flipH: boolean
  flipV: boolean
  frame: WarpFrame
  width: number
  height: number
  rot: number
  moved: boolean
  latestWarp: TextWarp | null
}

const SAMPLES_PER_CELL = 8

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

function toBlockPercent(
  field: WarpField,
  frame: WarpFrame,
  u: number,
  v: number
): [number, number] {
  const p = warpDomainPointToBlock(field, frame, u, v)
  return [p[0] * 100, p[1] * 100]
}

function buildGridLines(field: WarpField, frame: WarpFrame) {
  const horizontal: { points: string; boundary: boolean }[] = []
  const vertical: { points: string; boundary: boolean }[] = []
  const segments = (WARP_GRID_COLS - 1) * SAMPLES_PER_CELL

  for (let row = 0; row < WARP_GRID_ROWS; row++) {
    const v = row / (WARP_GRID_ROWS - 1)
    const pts: string[] = []
    for (let i = 0; i <= segments; i++) {
      const u = i / segments
      const [x, y] = toBlockPercent(field, frame, u, v)
      pts.push(`${x.toFixed(2)},${y.toFixed(2)}`)
    }
    horizontal.push({
      points: pts.join(" "),
      boundary: row === 0 || row === WARP_GRID_ROWS - 1,
    })
  }

  for (let col = 0; col < WARP_GRID_COLS; col++) {
    const u = col / (WARP_GRID_COLS - 1)
    const pts: string[] = []
    for (let i = 0; i <= segments; i++) {
      const v = i / segments
      const [x, y] = toBlockPercent(field, frame, u, v)
      pts.push(`${x.toFixed(2)},${y.toFixed(2)}`)
    }
    vertical.push({
      points: pts.join(" "),
      boundary: col === 0 || col === WARP_GRID_COLS - 1,
    })
  }

  return { horizontal, vertical }
}

export function WarpMeshOverlay({
  warp,
  frame,
  currentW,
  currentH,
  currentRot,
  imgElement,
  onPreview,
  onCommit,
}: WarpMeshOverlayProps) {
  const field = useMemo(() => resolveWarpField(warp), [warp])
  const lines = useMemo(() => buildGridLines(field, frame), [field, frame])
  const nodeDomain = useMemo(() => warpNodeDomainPoints(field), [field])
  const [activeNode, setActiveNode] = useState<number | null>(null)

  const imgRef = useRef(imgElement)
  imgRef.current = imgElement
  const onPreviewRef = useRef(onPreview)
  onPreviewRef.current = onPreview
  const onCommitRef = useRef(onCommit)
  onCommitRef.current = onCommit
  const dragCleanupRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.()
      dragCleanupRef.current = null
    }
  }, [])

  const handleNodeMouseDown = (e: React.MouseEvent, index: number) => {
    if (e.button !== 0) return
    e.preventDefault()
    e.stopPropagation()
    const img = imgRef.current
    if (!img) return
    const rect = img.getBoundingClientRect()
    if (!(rect.width > 0) || !(rect.height > 0)) return
    const startNorm = {
      x: (e.clientX - rect.left) / rect.width,
      y: (e.clientY - rect.top) / rect.height,
    }
    const session: DragSession = {
      index,
      startNorm,
      basePoints: field.points.map((p) => [p[0], p[1]] as WarpPoint),
      kind: field.kind,
      preset: field.preset,
      flipH: field.flipH,
      flipV: field.flipV,
      frame: { ...frame },
      width: currentW,
      height: currentH,
      rot: currentRot,
      moved: false,
      latestWarp: null,
    }
    setActiveNode(index)

    const processMove = (ev: MouseEvent) => {
      const imgEl = imgRef.current
      if (!imgEl) return
      const imgRect = imgEl.getBoundingClientRect()
      if (!(imgRect.width > 0) || !(imgRect.height > 0)) return
      const curX = (ev.clientX - imgRect.left) / imgRect.width
      const curY = (ev.clientY - imgRect.top) / imgRect.height
      const dxNorm = curX - session.startNorm.x
      const dyNorm = curY - session.startNorm.y
      const pxDx = dxNorm * imgRect.width
      const pxDy = dyNorm * imgRect.height
      const rad = (-session.rot * Math.PI) / 180
      const rotPxX = pxDx * Math.cos(rad) - pxDy * Math.sin(rad)
      const rotPxY = pxDx * Math.sin(rad) + pxDy * Math.cos(rad)
      const duBlock =
        session.width > 0 ? rotPxX / (imgRect.width * session.width) : 0
      const dvBlock =
        session.height > 0 ? rotPxY / (imgRect.height * session.height) : 0
      if (!session.moved && Math.abs(duBlock) + Math.abs(dvBlock) < 0.001) return
      session.moved = true

      // Смещение узла на экране (в долях текстовой области) переводим в
      // смещение исходной точки поля с учётом отражений.
      const duShown = duBlock / session.frame.w
      const dvShown = dvBlock / session.frame.h
      const du = session.flipH ? -duShown : duShown
      const dv = session.flipV ? -dvShown : dvShown

      const base = session.basePoints[session.index]
      const nx = clamp(base[0] + du, WARP_POINT_MIN, WARP_POINT_MAX)
      const ny = clamp(base[1] + dv, WARP_POINT_MIN, WARP_POINT_MAX)
      const nextPoints: WarpPoint[] = session.basePoints.map((p, idx) =>
        idx === session.index
          ? ([nx, ny] as WarpPoint)
          : ([p[0], p[1]] as WarpPoint)
      )

      let nextWarp: TextWarp
      if (session.kind === "perspective") {
        nextWarp = {
          preset: "perspective",
          bend: 0,
          distortH: 0,
          distortV: 0,
          flipH: session.flipH,
          flipV: session.flipV,
          quad: nextPoints,
        }
      } else {
        nextWarp = {
          preset: "custom",
          bend: 0,
          distortH: 0,
          distortV: 0,
          flipH: session.flipH,
          flipV: session.flipV,
          grid: nextPoints,
        }
      }
      session.latestWarp = nextWarp
      onPreviewRef.current(nextWarp)
    }

    // Троттлинг mousemove до кадра: не гоняем React/Canvas на каждый event.
    let rafId: number | null = null
    let pendingEvent: MouseEvent | null = null

    const handleMove = (ev: MouseEvent) => {
      pendingEvent = ev
      if (rafId !== null) return
      rafId = window.requestAnimationFrame(() => {
        rafId = null
        const nextEvent = pendingEvent
        pendingEvent = null
        if (nextEvent) processMove(nextEvent)
      })
    }

    const cleanup = () => {
      window.removeEventListener("mousemove", handleMove)
      window.removeEventListener("mouseup", handleUp)
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId)
        rafId = null
      }
      pendingEvent = null
      dragCleanupRef.current = null
    }

    const handleUp = () => {
      if (pendingEvent) {
        const lastEvent = pendingEvent
        pendingEvent = null
        if (rafId !== null) {
          window.cancelAnimationFrame(rafId)
          rafId = null
        }
        processMove(lastEvent)
      }
      cleanup()
      setActiveNode(null)
      if (session.moved && session.latestWarp) {
        onCommitRef.current(session.latestWarp)
      }
    }

    dragCleanupRef.current?.()
    dragCleanupRef.current = cleanup
    window.addEventListener("mousemove", handleMove)
    window.addEventListener("mouseup", handleUp)
  }

  const nodes = nodeDomain.map((domainPoint, idx) => ({
    idx,
    point: warpDomainPointToBlock(field, frame, domainPoint[0], domainPoint[1]),
  }))

  return (
    <div
      className="pointer-events-none absolute inset-0 z-40"
      data-warp-mesh="true"
      data-warp-kind={field.kind}
    >
      <svg
        className="pointer-events-none absolute left-0 top-0 h-full w-full overflow-visible"
        style={{ overflow: "visible" }}
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        {lines.horizontal.map((line, idx) => (
          <polyline
            key={`h-${idx}`}
            points={line.points}
            fill="none"
            stroke={line.boundary ? "#fbbf24" : "#818cf8"}
            strokeOpacity={line.boundary ? 0.95 : 0.7}
            strokeWidth={line.boundary ? 1.6 : 1}
            strokeDasharray={line.boundary ? undefined : "3 3"}
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {lines.vertical.map((line, idx) => (
          <polyline
            key={`v-${idx}`}
            points={line.points}
            fill="none"
            stroke={line.boundary ? "#fbbf24" : "#818cf8"}
            strokeOpacity={line.boundary ? 0.95 : 0.7}
            strokeWidth={line.boundary ? 1.6 : 1}
            strokeDasharray={line.boundary ? undefined : "3 3"}
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>

      {nodes.map(({ idx, point }) => (
        <div
          key={idx}
          data-warp-node={idx}
          onMouseDown={(e) => handleNodeMouseDown(e, idx)}
          title={
            field.kind === "perspective"
              ? `Угол перспективы ${idx + 1} — тяните, чтобы наклонить плоскость текста`
              : `Узел деформации ${idx + 1} — тяните, чтобы изогнуть текст`
          }
          className={[
            "pointer-events-auto absolute z-50 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-slate-950 shadow-md transition-[transform,background-color]",
            activeNode === idx
              ? "h-3.5 w-3.5 scale-110 cursor-grabbing bg-amber-400"
              : "h-3 w-3 cursor-grab bg-indigo-400 hover:scale-125 hover:bg-indigo-300",
          ].join(" ")}
          style={{
            left: `${point[0] * 100}%`,
            top: `${point[1] * 100}%`,
            touchAction: "none",
          }}
        />
      ))}
    </div>
  )
}
