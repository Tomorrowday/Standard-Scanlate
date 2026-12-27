// manga_ui/lib/typeset/line-height-settings.ts
// Глобальная настройка межстрочного интервала для превью и запекания.

import { useSyncExternalStore } from "react"
import { clampLineHeightRatio, DEFAULT_LINE_HEIGHT_RATIO } from "./line-height"

export interface LineHeightSettings {
  ratio: number
}

let currentSettings: LineHeightSettings = {
  ratio: DEFAULT_LINE_HEIGHT_RATIO,
}
const listeners = new Set<() => void>()

export function setLineHeightSettings(value: unknown): void {
  const nextRatio = clampLineHeightRatio(
    value === undefined || value === null ? DEFAULT_LINE_HEIGHT_RATIO : value
  )
  if (nextRatio === currentSettings.ratio) return
  currentSettings = { ratio: nextRatio }
  listeners.forEach((listener) => listener())
}

export function getLineHeightSettings(): LineHeightSettings {
  return currentSettings
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useLineHeightSettings(): LineHeightSettings {
  return useSyncExternalStore(
    subscribe,
    getLineHeightSettings,
    getLineHeightSettings
  )
}
