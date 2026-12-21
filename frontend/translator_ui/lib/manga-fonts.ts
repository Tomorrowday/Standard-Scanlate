// manga_ui/lib/manga-fonts.ts
/**
 * Динамический реестр шрифтов манги.
 *
 * При старте редактор запрашивает список файлов из папки fonts/ на бэкенде,
 * регистрирует каждый шрифт через FontFace API и обновляет MANGA_FONTS.
 * Пользователь может просто положить свой .ttf/.otf/.woff/.woff2 в fonts/.
 */

import { useSyncExternalStore } from "react"
import { API_BASE_URL } from "@/lib/api/client"
import { fetchFonts, type ApiFont } from "@/lib/api/fonts"
import { notifyFontsChanged } from "@/lib/typeset/layout/fonts-epoch"
import { SYSTEM_FONT_ID, setAvailableFontIds } from "@/lib/font-registry"

export {
  SYSTEM_FONT_FAMILY,
  SYSTEM_FONT_ID,
  fontFamilyCssStack,
  isFontAvailable,
  resolveEffectiveFontFamily,
  resolveFontFamily,
} from "@/lib/font-registry"

export interface MangaFontOption {
  id: string
  label: string
  index: number
}

// Запасной список на случай, если API шрифтов ещё не ответил или недоступен.
export const DEFAULT_MANGA_FONTS: MangaFontOption[] = [
  { id: "v_CCFaceFront", label: "v_CCFaceFront (Основной)", index: 1 },
  { id: "v_Augie", label: "v_Augie Regular", index: 2 },
  { id: "v_Blambot Casual", label: "v_Blambot Casual Regular", index: 3 },
  { id: "v_CCYadaYadaYadaInt", label: "v_CCYadaYadaYadaInt Regular", index: 4 },
  { id: "v_Mighty Zeo 2.0", label: "v_Mighty Zeo 2.0 Regular", index: 5 },
  { id: "Betina Script", label: "Betina Script", index: 6 },
  { id: "BirchCTT", label: "BirchCTT Normal", index: 7 },
]

export const MANGA_FONTS: MangaFontOption[] = [...DEFAULT_MANGA_FONTS]

// Шрифты не входят в релиз: если пользователь не положил свои файлы в fonts/,
// предлагаем системный шрифт (canvas/CSS использует fallback sans-serif).
export const SYSTEM_FONT_OPTION: MangaFontOption = {
  id: SYSTEM_FONT_ID,
  label: "Системный шрифт (sans-serif)",
  index: 1,
}

export function withCurrentFontOption(
  fonts: MangaFontOption[],
  current: string | undefined
): MangaFontOption[] {
  const value = (current || "").trim()
  if (!value || fonts.some((font) => font.id === value)) return fonts
  return [
    ...fonts,
    {
      id: value,
      label: `${value} (файл не найден — используется системный)`,
      index: fonts.length + 1,
    },
  ]
}

const listeners = new Set<() => void>()
const registeredFaces = new Set<string>()
let snapshotVersion = 0
let loaded = false
let loadingPromise: Promise<void> | null = null

function emit() {
  snapshotVersion += 1
  listeners.forEach((listener) => listener())
}

function toOption(font: ApiFont, idx: number): MangaFontOption {
  return { id: font.id, label: font.label || font.id, index: idx + 1 }
}

async function registerFontFace(font: ApiFont): Promise<boolean> {
  if (typeof document === "undefined" || typeof FontFace === "undefined" || !document.fonts) {
    return true
  }
  const key = `${font.id}\u0000${font.filename}`
  if (registeredFaces.has(key)) return true
  try {
    const url = `${API_BASE_URL}/api/fonts/${encodeURIComponent(font.filename)}`
    const face = new FontFace(font.id, `url("${url}")`, { display: "swap" })
    await face.load()
    document.fonts.add(face)
    registeredFaces.add(key)
    return true
  } catch (err) {
    console.warn(`Не удалось загрузить шрифт ${font.filename}; используется системный:`, err)
    return false
  }
}

export function ensureMangaFontsLoaded(force = false): Promise<void> {
  if (loaded && !force) return Promise.resolve()
  if (loadingPromise && !force) return loadingPromise

  const promise = (async () => {
    try {
      const fonts = await fetchFonts()
      if (fonts.length > 0) {
        const results = await Promise.allSettled(fonts.map(registerFontFace))
        const loadedFonts = fonts.filter((_font, idx) => {
          const result = results[idx]
          return result.status === "fulfilled" && result.value
        })
        setAvailableFontIds(loadedFonts.map((font) => font.id))
        if (loadedFonts.length > 0) {
          MANGA_FONTS.splice(
            0,
            MANGA_FONTS.length,
            ...loadedFonts.map((font, idx) => toOption(font, idx))
          )
        } else {
          MANGA_FONTS.splice(0, MANGA_FONTS.length, {
            ...SYSTEM_FONT_OPTION,
            index: 1,
          })
        }
      } else {
        setAvailableFontIds([])
        MANGA_FONTS.splice(0, MANGA_FONTS.length, {
          ...SYSTEM_FONT_OPTION,
          index: 1,
        })
      }
      notifyFontsChanged()
    } catch (err) {
      console.warn("Не удалось загрузить список шрифтов из папки fonts:", err)
      setAvailableFontIds([])
      MANGA_FONTS.splice(0, MANGA_FONTS.length, {
        ...SYSTEM_FONT_OPTION,
        index: 1,
      })
    } finally {
      // Не повторяем запрос на каждый рендер, даже если бэкенд недоступен.
      loaded = true
      loadingPromise = null
    }
    emit()
  })()

  loadingPromise = promise
  return promise
}

export function subscribeMangaFonts(listener: () => void): () => void {
  listeners.add(listener)
  void ensureMangaFontsLoaded()
  return () => {
    listeners.delete(listener)
  }
}

export function getMangaFontsSnapshot(): number {
  return snapshotVersion
}

export function getMangaFonts(): MangaFontOption[] {
  return MANGA_FONTS
}

export function useMangaFonts(): MangaFontOption[] {
  useSyncExternalStore(subscribeMangaFonts, getMangaFontsSnapshot, () => 0)
  return MANGA_FONTS
}
