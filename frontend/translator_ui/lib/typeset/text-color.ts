// manga_ui/lib/typeset/text-color.ts
// Цвет текста: палитра, HEX-коды, контраст обводки для превью и запекания.

import type { TextColor } from "../types"

export const DEFAULT_TEXT_COLOR: TextColor = "black"

/** Готовая палитра для быстрого выбора в карточке бабла. */
export const TEXT_COLOR_PALETTE: ReadonlyArray<{ value: string; label: string }> = [
  { value: "#000000", label: "Чёрный" },
  { value: "#ffffff", label: "Белый" },
  { value: "#475569", label: "Тёмно-серый" },
  { value: "#94a3b8", label: "Серый" },
  { value: "#dc2626", label: "Красный" },
  { value: "#7f1d1d", label: "Тёмно-красный" },
  { value: "#ea580c", label: "Оранжевый" },
  { value: "#f59e0b", label: "Янтарный" },
  { value: "#fde047", label: "Жёлтый" },
  { value: "#16a34a", label: "Зелёный" },
  { value: "#166534", label: "Тёмно-зелёный" },
  { value: "#0d9488", label: "Бирюзовый" },
  { value: "#06b6d4", label: "Голубой" },
  { value: "#2563eb", label: "Синий" },
  { value: "#1e3a8a", label: "Тёмно-синий" },
  { value: "#7c3aed", label: "Фиолетовый" },
  { value: "#db2777", label: "Розовый" },
  { value: "#f472b6", label: "Светло-розовый" },
  { value: "#a16207", label: "Коричневый" },
  { value: "#e5e7eb", label: "Светло-серый" },
]

/** Приводит #rgb / #rrggbb (с # или без) к нижнему регистру #rrggbb. */
export function normalizeHexColor(value: unknown): string | null {
  if (typeof value !== "string") return null
  let raw = value.trim().toLowerCase()
  if (!raw) return null
  if (!raw.startsWith("#")) raw = `#${raw}`
  if (/^#[0-9a-f]{3}$/.test(raw)) {
    raw = `#${raw[1]}${raw[1]}${raw[2]}${raw[2]}${raw[3]}${raw[3]}`
  }
  if (!/^#[0-9a-f]{6}$/.test(raw)) return null
  return raw
}

/**
 * Нормализует цвет текста из БД/UI.
 * Чистые чёрный и белый остаются в легаси-виде "black"/"white",
 * остальные цвета — #rrggbb в нижнем регистре. Невалидное значение -> null.
 */
export function normalizeTextColor(value: unknown): TextColor | null {
  if (typeof value !== "string") return null
  const raw = value.trim().toLowerCase()
  if (raw === "black") return "black"
  if (raw === "white") return "white"
  const hex = normalizeHexColor(raw)
  if (!hex) return null
  if (hex === "#000000") return "black"
  if (hex === "#ffffff") return "white"
  return hex as TextColor
}

/** Итоговый цвет заливки букв для Canvas/DOM/запекания. */
export function resolveTextFillColor(value: unknown): string {
  const normalized = normalizeTextColor(value) || DEFAULT_TEXT_COLOR
  if (normalized === "black") return "#000000"
  if (normalized === "white") return "#ffffff"
  return normalized
}

/** HEX-представление цвета для input/подсказок. */
export function resolveTextColorHex(value: unknown): string {
  return resolveTextFillColor(value)
}

/** Светлый ли цвет текста (для подбора контрастного фона/обводки). */
export function isLightTextColor(value: unknown): boolean {
  const hex = resolveTextFillColor(value)
  const r = parseInt(hex.slice(1, 3), 16) / 255
  const g = parseInt(hex.slice(3, 5), 16) / 255
  const b = parseInt(hex.slice(5, 7), 16) / 255
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
  return luminance >= 0.55
}

/**
 * Цвет обводки: если пользователь задал свой — используем его, иначе
 * автоматический контраст (для тёмной заливки белая, для светлой чёрная).
 */
export function resolveTextStrokeColor(
  textColor: unknown,
  strokeColor?: unknown
): string {
  const explicit = normalizeTextColor(strokeColor)
  if (explicit) return resolveTextFillColor(explicit)
  return isLightTextColor(textColor) ? "#000000" : "#ffffff"
}

/** RGB/HEX из пикселя (0..255) — для пипетки/сэмплинга со скана. */
export function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(Number(v) || 0)))
  return (
    "#" +
    [clamp(r), clamp(g), clamp(b)]
      .map((v) => v.toString(16).padStart(2, "0"))
      .join("")
  )
}
