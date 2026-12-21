// manga_ui/lib/font-registry.ts
/**
 * Реестр реально загруженных шрифтов из папки fonts/.
 *
 * Если шрифт не найден в папке (или не смог загрузиться), для отрисовки
 * принудительно используется системный sans-serif — без попыток подставить
 * имя отсутствующего файла и без «залипания» старого FontFace.
 */

export const SYSTEM_FONT_ID = "__system__"
export const SYSTEM_FONT_FAMILY = "sans-serif"

const BUILTIN_FONT_IDS = [
  "v_CCFaceFront",
  "v_Augie",
  "v_Blambot Casual",
  "v_CCYadaYadaYadaInt",
  "v_Mighty Zeo 2.0",
  "Betina Script",
  "BirchCTT",
]

let availableFontIds = new Set<string>(BUILTIN_FONT_IDS)

export function setAvailableFontIds(ids: Iterable<string>): void {
  availableFontIds = new Set(
    Array.from(ids)
      .map((id) => String(id || "").trim())
      .filter(Boolean)
  )
}

export function isFontAvailable(fontId?: string | null): boolean {
  const value = (fontId || "").trim()
  if (!value) return false
  if (value === SYSTEM_FONT_ID) return true
  return availableFontIds.has(value)
}

export function resolveEffectiveFontFamily(fontId?: string | null): string {
  const value = (fontId || "").trim()
  if (!value || value === SYSTEM_FONT_ID) return SYSTEM_FONT_FAMILY
  return availableFontIds.has(value) ? value : SYSTEM_FONT_FAMILY
}

export const resolveFontFamily = resolveEffectiveFontFamily

export function fontFamilyCssStack(fontId?: string | null): string {
  const family = resolveEffectiveFontFamily(fontId)
  if (!family || family === SYSTEM_FONT_FAMILY) return SYSTEM_FONT_FAMILY
  const escaped = family.replace(/\\/g, "\\\\").replace(/'/g, "\\'")
  return `'${escaped}', sans-serif`
}
