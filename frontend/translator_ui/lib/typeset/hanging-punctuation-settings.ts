// manga_ui/lib/typeset/hanging-punctuation-settings.ts
// Глобальные настройки висячей пунктуации из параметров приложения.

import { useSyncExternalStore } from "react"
import {
  clampHangingPunctuationMaxChars,
  DEFAULT_HANGING_PUNCTUATION_ENABLED,
  DEFAULT_HANGING_PUNCTUATION_MAX_CHARS,
} from "./layout/hanging-punctuation"

export interface HangingPunctuationSettings {
  enabled: boolean
  maxChars: number
}

let currentSettings: HangingPunctuationSettings = {
  enabled: DEFAULT_HANGING_PUNCTUATION_ENABLED,
  maxChars: DEFAULT_HANGING_PUNCTUATION_MAX_CHARS,
}
const listeners = new Set<() => void>()

function normalizeEnabled(value: unknown): boolean {
  if (value === undefined || value === null) return DEFAULT_HANGING_PUNCTUATION_ENABLED
  if (typeof value === "string") {
    const normalized = value.trim().toLowerCase()
    return normalized !== "0" && normalized !== "false"
  }
  return Boolean(value)
}

export function setHangingPunctuationSettings(enabled: unknown, maxChars: unknown): void {
  const nextEnabled = normalizeEnabled(enabled)
  const nextMaxChars = clampHangingPunctuationMaxChars(
    maxChars === undefined || maxChars === null
      ? DEFAULT_HANGING_PUNCTUATION_MAX_CHARS
      : maxChars
  )
  if (nextEnabled === currentSettings.enabled && nextMaxChars === currentSettings.maxChars) {
    return
  }
  currentSettings = { enabled: nextEnabled, maxChars: nextMaxChars }
  listeners.forEach((listener) => listener())
}

export function getHangingPunctuationSettings(): HangingPunctuationSettings {
  return currentSettings
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useHangingPunctuationSettings(): HangingPunctuationSettings {
  return useSyncExternalStore(
    subscribe,
    getHangingPunctuationSettings,
    getHangingPunctuationSettings
  )
}
