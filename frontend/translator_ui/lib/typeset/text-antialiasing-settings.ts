// manga_ui/lib/typeset/text-antialiasing-settings.ts
// Глобальная настройка сглаживания текста для превью и запекания.

import { useSyncExternalStore } from "react"
import type { TextAntialiasingMode } from "../types"
import {
  DEFAULT_TEXT_ANTIALIASING_MODE,
  normalizeTextAntialiasingMode,
} from "./text-antialiasing"

export interface TextAntialiasingSettings {
  mode: TextAntialiasingMode
}

let currentSettings: TextAntialiasingSettings = {
  mode: DEFAULT_TEXT_ANTIALIASING_MODE,
}
const listeners = new Set<() => void>()

export function setTextAntialiasingSettings(mode: unknown): void {
  const nextMode = normalizeTextAntialiasingMode(mode)
  if (nextMode === currentSettings.mode) return
  currentSettings = { mode: nextMode }
  listeners.forEach((listener) => listener())
}

export function getTextAntialiasingSettings(): TextAntialiasingSettings {
  return currentSettings
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useTextAntialiasingSettings(): TextAntialiasingSettings {
  return useSyncExternalStore(
    subscribe,
    getTextAntialiasingSettings,
    getTextAntialiasingSettings
  )
}
