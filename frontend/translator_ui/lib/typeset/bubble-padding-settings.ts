// manga_ui/lib/typeset/bubble-padding-settings.ts
// Глобальные внутренние отступы баблов (проценты от ширины/высоты) из настроек.

import { useSyncExternalStore } from "react"
import {
  clampBubblePaddingBase,
  DEFAULT_BUBBLE_PADDING_BASE,
  resolveBubblePaddingValues,
  type BubblePaddingBlockInput,
} from "./layout/bubble-padding"

export interface BubblePaddingSettings {
  x: number
  y: number
}

let currentPadding: BubblePaddingSettings = {
  x: DEFAULT_BUBBLE_PADDING_BASE,
  y: DEFAULT_BUBBLE_PADDING_BASE,
}
const listeners = new Set<() => void>()

export function setBubblePaddingSettings(x: unknown, y: unknown): void {
  const nextX = clampBubblePaddingBase(x)
  const nextY = clampBubblePaddingBase(y)
  if (nextX === currentPadding.x && nextY === currentPadding.y) return
  currentPadding = { x: nextX, y: nextY }
  listeners.forEach((listener) => listener())
}

export function getBubblePaddingSettings(): BubblePaddingSettings {
  return currentPadding
}

/** Итоговый отступ блока: персональный, иначе авто по оригиналу, иначе глобальный. */
export function resolveEffectiveBubblePadding(
  block?: BubblePaddingBlockInput
): BubblePaddingSettings {
  const global = getBubblePaddingSettings()
  const resolved = resolveBubblePaddingValues(block, global.x, global.y)
  return { x: resolved.x, y: resolved.y }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useBubblePaddingSettings(): BubblePaddingSettings {
  return useSyncExternalStore(subscribe, getBubblePaddingSettings, getBubblePaddingSettings)
}
