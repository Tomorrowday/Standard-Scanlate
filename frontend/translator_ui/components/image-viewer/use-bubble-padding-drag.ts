"use client"

// manga_ui/components/image-viewer/use-bubble-padding-drag.ts
// Перетаскивание сторон/углов внутренней зоны текста прямо на бабле во вьювере.
// Первое изменение фиксируется через onUpdate (один шаг Undo), дальнейшие
// движения — транзиентно через onUpdateTransient, чтобы не плодить историю.

import type React from "react"
import { useCallback, useEffect, useRef, useState } from "react"
import type { TextBlock } from "@/lib/types"
import {
  clampBubblePaddingBase,
  resolvePaddingFromDrag,
  type BubblePaddingDragSign,
} from "@/lib/typeset/layout/bubble-padding"

export type BubblePaddingDragAxis = "x" | "y" | "xy"

interface PaddingDragSession {
  boxId: string
  startClientX: number
  startClientY: number
  rotation: number
  boxWidthPx: number
  boxHeightPx: number
  startPaddingX: number
  startPaddingY: number
  signX: BubblePaddingDragSign
  signY: BubblePaddingDragSign
  lastX: number
  lastY: number
  committed: boolean
  cleanup?: () => void
}

export interface UseBubblePaddingDragParams {
  box: TextBlock
  currentW: number
  currentH: number
  currentRot: number
  imgElement: HTMLImageElement | null
  paddingX: number
  paddingY: number
  onSelect: (id: string) => void
  onUpdate?: (id: string, patch: Partial<TextBlock>) => void
  onUpdateTransient?: (id: string, patch: Partial<TextBlock>) => void
}

export interface UseBubblePaddingDragReturn {
  activeAxis: BubblePaddingDragAxis | null
  handlePaddingMouseDown: (
    e: React.MouseEvent,
    signX: BubblePaddingDragSign,
    signY: BubblePaddingDragSign
  ) => void
}

export function useBubblePaddingDrag({
  box,
  currentW,
  currentH,
  currentRot,
  imgElement,
  paddingX,
  paddingY,
  onSelect,
  onUpdate,
  onUpdateTransient,
}: UseBubblePaddingDragParams): UseBubblePaddingDragReturn {
  const [activeAxis, setActiveAxis] = useState<BubblePaddingDragAxis | null>(null)
  const sessionRef = useRef<PaddingDragSession | null>(null)

  // Колбэки и геометрия читаются из refs, чтобы слушатели window не зависели
  // от перерисовок во время перетаскивания.
  const onUpdateRef = useRef(onUpdate)
  onUpdateRef.current = onUpdate
  const onUpdateTransientRef = useRef(onUpdateTransient)
  onUpdateTransientRef.current = onUpdateTransient
  const onSelectRef = useRef(onSelect)
  onSelectRef.current = onSelect

  useEffect(() => {
    return () => {
      sessionRef.current?.cleanup?.()
      sessionRef.current = null
    }
  }, [])

  const handlePaddingMouseDown = useCallback(
    (
      e: React.MouseEvent,
      signX: BubblePaddingDragSign,
      signY: BubblePaddingDragSign
    ) => {
      if (e.button !== 0 || (signX === 0 && signY === 0)) return
      e.stopPropagation()
      e.preventDefault()

      onSelectRef.current(box.id)

      const target = e.currentTarget as HTMLElement
      const img =
        imgElement ??
        (target.closest("section")?.querySelector("img") as HTMLImageElement | null)
      if (!img) return
      const rect = img.getBoundingClientRect()
      if (rect.width <= 0 || rect.height <= 0) return

      sessionRef.current?.cleanup?.()

      const axis: BubblePaddingDragAxis =
        signX !== 0 && signY !== 0 ? "xy" : signX !== 0 ? "x" : "y"
      const startPaddingX = clampBubblePaddingBase(paddingX)
      const startPaddingY = clampBubblePaddingBase(paddingY)

      const session: PaddingDragSession = {
        boxId: box.id,
        startClientX: e.clientX,
        startClientY: e.clientY,
        rotation: currentRot || 0,
        boxWidthPx: Math.max(1, currentW * rect.width),
        boxHeightPx: Math.max(1, currentH * rect.height),
        startPaddingX,
        startPaddingY,
        signX,
        signY,
        lastX: startPaddingX,
        lastY: startPaddingY,
        committed: false,
      }

      const applyFromEvent = (ev: MouseEvent) => {
        const s = sessionRef.current
        if (!s) return
        const dxPx = ev.clientX - s.startClientX
        const dyPx = ev.clientY - s.startClientY
        const rad = (-s.rotation * Math.PI) / 180
        const cos = Math.cos(rad)
        const sin = Math.sin(rad)
        const localDxPx = dxPx * cos - dyPx * sin
        const localDyPx = dxPx * sin + dyPx * cos
        const next = resolvePaddingFromDrag({
          startPaddingX: s.startPaddingX,
          startPaddingY: s.startPaddingY,
          localFractionX: localDxPx / s.boxWidthPx,
          localFractionY: localDyPx / s.boxHeightPx,
          signX: s.signX,
          signY: s.signY,
        })

        if (next.x === s.lastX && next.y === s.lastY) return
        s.lastX = next.x
        s.lastY = next.y

        const patch: Partial<TextBlock> = {}
        if (s.signX !== 0) patch.paddingX = next.x
        if (s.signY !== 0) patch.paddingY = next.y

        if (!s.committed) {
          // Ещё не сдвинулись от исходного значения (округление до 0.5%) —
          // не создаём холостой шаг Undo.
          if (next.x === s.startPaddingX && next.y === s.startPaddingY) return
          s.committed = true
          const commit = onUpdateRef.current ?? onUpdateTransientRef.current
          commit?.(s.boxId, patch)
          return
        }
        const live = onUpdateTransientRef.current ?? onUpdateRef.current
        live?.(s.boxId, patch)
      }

      const cleanup = () => {
        window.removeEventListener("mousemove", applyFromEvent)
        window.removeEventListener("mouseup", finishDrag)
        session.cleanup = undefined
      }

      const finishDrag = (ev: MouseEvent) => {
        applyFromEvent(ev)
        cleanup()
        sessionRef.current = null
        setActiveAxis(null)
      }

      session.cleanup = cleanup
      sessionRef.current = session
      setActiveAxis(axis)
      window.addEventListener("mousemove", applyFromEvent)
      window.addEventListener("mouseup", finishDrag)
    },
    [box.id, currentW, currentH, currentRot, imgElement, paddingX, paddingY]
  )

  return { activeAxis, handlePaddingMouseDown }
}
