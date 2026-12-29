// manga_ui/lib/typeset/kerning-settings.ts
// Глобальный режим кёрнинга: оптический (по умолчанию) или метрический (таблицы шрифта).

import { useSyncExternalStore } from "react"
import type { KerningMode } from "@/lib/types"

let currentMode: KerningMode = "optical"
const listeners = new Set<() => void>()

export function normalizeKerningMode(value: unknown): KerningMode {
  return String(value || "").trim().toLowerCase() === "metric" ? "metric" : "optical"
}

export function setKerningMode(value: unknown): void {
  const next = normalizeKerningMode(value)
  if (next === currentMode) return
  currentMode = next
  listeners.forEach((listener) => listener())
}

export function getKerningMode(): KerningMode {
  return currentMode
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useKerningMode(): KerningMode {
  return useSyncExternalStore(subscribe, getKerningMode, getKerningMode)
}
