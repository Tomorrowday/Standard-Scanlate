// manga_ui/lib/typeset/kerning-settings.ts
// Глобальный режим кёрнинга: оптический (по умолчанию) или метрический (таблицы шрифта),
// плюс порог кегля по каждому шрифту: ниже него при выбранной оптике используется метрика.

import { useSyncExternalStore } from "react"
import type { KerningMode, TextBlock } from "@/lib/types"
import { resolveBubbleBaseFontSize } from "./layout/auto-font-size"

export const DEFAULT_KERNING_METRIC_BELOW = 10
export const MIN_KERNING_METRIC_BELOW = 0
export const MAX_KERNING_METRIC_BELOW = 60

export interface KerningSettingsSnapshot {
  readonly mode: KerningMode
  readonly metricBelowByFont: Readonly<Record<string, number>>
}

const EMPTY_THRESHOLDS: Readonly<Record<string, number>> = Object.freeze({})
const INITIAL_SNAPSHOT: KerningSettingsSnapshot = Object.freeze({
  mode: "optical",
  metricBelowByFont: EMPTY_THRESHOLDS,
})

let currentMode: KerningMode = "optical"
let metricBelowByFont: Readonly<Record<string, number>> = EMPTY_THRESHOLDS
let currentSnapshot: KerningSettingsSnapshot = INITIAL_SNAPSHOT
const listeners = new Set<() => void>()

function notify() {
  listeners.forEach((listener) => listener())
}

export function normalizeKerningMode(value: unknown): KerningMode {
  return String(value || "").trim().toLowerCase() === "metric" ? "metric" : "optical"
}

/** Приводит один порог к целому числу в диапазоне 0..60. */
export function normalizeKerningMetricBelow(value: unknown): number {
  const num = Number(value)
  if (!Number.isFinite(num)) return DEFAULT_KERNING_METRIC_BELOW
  return Math.max(
    MIN_KERNING_METRIC_BELOW,
    Math.min(MAX_KERNING_METRIC_BELOW, Math.round(num))
  )
}

/** Нормализует карту порогов по id шрифтов. */
export function normalizeKerningMetricBelowMap(value: unknown): Record<string, number> {
  const result: Record<string, number> = {}
  if (!value || typeof value !== "object" || Array.isArray(value)) return result
  for (const [rawId, rawValue] of Object.entries(value as Record<string, unknown>)) {
    const id = String(rawId || "").trim()
    if (!id) continue
    const num = Number(rawValue)
    if (!Number.isFinite(num)) continue
    result[id] = normalizeKerningMetricBelow(num)
  }
  return result
}

function sameThresholds(
  a: Readonly<Record<string, number>>,
  b: Readonly<Record<string, number>>
): boolean {
  const keysA = Object.keys(a)
  const keysB = Object.keys(b)
  if (keysA.length !== keysB.length) return false
  return keysA.every((key) => a[key] === b[key])
}

function publish(mode: KerningMode, thresholds: Record<string, number>) {
  if (mode === currentMode && sameThresholds(metricBelowByFont, thresholds)) return
  currentMode = mode
  metricBelowByFont = Object.freeze({ ...thresholds })
  currentSnapshot = Object.freeze({
    mode: currentMode,
    metricBelowByFont,
  })
  notify()
}

export function setKerningMode(value: unknown): void {
  const next = normalizeKerningMode(value)
  publish(next, { ...metricBelowByFont })
}

export function setKerningSettings(modeValue: unknown, thresholdsValue: unknown): void {
  publish(
    normalizeKerningMode(modeValue),
    normalizeKerningMetricBelowMap(thresholdsValue)
  )
}

export function getKerningMode(): KerningMode {
  return currentMode
}

export function getKerningSettingsSnapshot(): KerningSettingsSnapshot {
  return currentSnapshot
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useKerningSettings(): KerningSettingsSnapshot {
  return useSyncExternalStore(subscribe, getKerningSettingsSnapshot, () => INITIAL_SNAPSHOT)
}

export function useKerningMode(): KerningMode {
  return useKerningSettings().mode
}

/**
 * Эффективный режим для конкретного шрифта и базового кегля (единицы 1200px):
 * при глобальной оптике и кегле ниже порога шрифта переключаемся на метрику.
 * Отсутствующий в карте шрифт использует порог по умолчанию (10).
 */
export function resolveKerningModeForFont(
  fontFamily: string | undefined,
  baseFontSize: number | undefined,
  settings: KerningSettingsSnapshot = getKerningSettingsSnapshot()
): KerningMode {
  if (settings.mode !== "optical") return settings.mode
  const fontId = String(fontFamily || "").trim()
  if (!fontId) return "optical"
  const rawThreshold = settings.metricBelowByFont[fontId]
  const threshold =
    rawThreshold === undefined
      ? DEFAULT_KERNING_METRIC_BELOW
      : normalizeKerningMetricBelow(rawThreshold)
  if (threshold <= 0) return "optical"
  const size = Number(baseFontSize)
  if (!Number.isFinite(size) || size <= 0) return "optical"
  return size < threshold ? "metric" : "optical"
}

/** Эффективный режим для текстового блока (по его шрифту и базовому кеглю). */
export function resolveKerningModeForBlock(
  block: Pick<
    TextBlock,
    "fontFamily" | "fontSize" | "originalFontSize" | "isBold" | "isItalic"
  >,
  defaultFontSize: number,
  scaleWithBase: boolean = true,
  settings: KerningSettingsSnapshot = getKerningSettingsSnapshot()
): KerningMode {
  const baseFontSize = resolveBubbleBaseFontSize(block, defaultFontSize, scaleWithBase)
  const fontId = String(block.fontFamily || "v_CCFaceFront").trim() || "v_CCFaceFront"
  return resolveKerningModeForFont(fontId, baseFontSize, settings)
}
