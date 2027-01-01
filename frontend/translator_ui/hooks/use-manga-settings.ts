// manga_ui/hooks/use-manga-settings.ts
// Глобальные настройки приложения и базовый кегль шрифта текущего тайтла

import { useState, useEffect, useCallback, useRef } from "react"
import type { TitleSettings } from "@/lib/types"
import { getGlobalSettings, updateTitleSettings } from "@/lib/api"
import { DEFAULT_STROKE_WIDTH } from "@/lib/typeset/stroke"
import { DEFAULT_LINE_HEIGHT_RATIO } from "@/lib/typeset/line-height"
import { DEFAULT_TEXT_ANTIALIASING_MODE } from "@/lib/typeset/text-antialiasing"

const DEFAULT_GLOBAL_SETTINGS: TitleSettings = {
  ocr_model: "hayai-ocr-v2.7-supernova",
  auto_oval_bubble: true,
  default_padding: "auto",
  bubble_padding_x: 8,
  bubble_padding_y: 8,
  default_hyphenation: true,
  hanging_punctuation: true,
  hanging_punctuation_max_chars: 1,
  default_text_align: "center",
  kerning_mode: "optical",
  kerning_metric_below: {},
  auto_font_size: true,
  fixed_font_size: 14,
  default_stroke: false,
  stroke_width: DEFAULT_STROKE_WIDTH,
  line_height: DEFAULT_LINE_HEIGHT_RATIO,
  text_antialiasing: DEFAULT_TEXT_ANTIALIASING_MODE,
  font_bubble: "v_CCFaceFront",
  font_thought: "v_CCFaceFront",
  font_free_text: "v_CCFaceFront",
  font_sfx: "v_Mighty Zeo 2.0",
  show_sfx: false,
  export_format: "png",
  auto_reshape_free_text: false,
  free_text_aspect_ratio: 1.5,
  auto_angle_bubble: false,
  auto_angle_thought: false,
  auto_angle_free_text: false,
  auto_angle_sfx: false,
  clean_lama_bubble: false,
  clean_lama_thought: false,
  clean_lama_free_text: true,
  clean_lama_sfx: true,
}

export interface UseMangaSettingsReturn {
  globalSettings: TitleSettings
  setGlobalSettings: React.Dispatch<React.SetStateAction<TitleSettings>>
  currentTitleId: number | null
  setCurrentTitleId: (titleId: number | null) => void
  titleFontSize: number
  setTitleFontSize: React.Dispatch<React.SetStateAction<number>>
  autoFontScaleWithBase: boolean
  setAutoFontScaleWithBase: React.Dispatch<React.SetStateAction<boolean>>
  handleTitleFontSizeChange: (newSize: number) => void
  handleAutoFontScaleWithBaseChange: (enabled: boolean) => void
  handleTitleSelected: (
    titleId: number,
    defaultFontSize?: number,
    autoFontScaleWithBase?: boolean
  ) => void
}

export function useMangaSettings(): UseMangaSettingsReturn {
  // Базовый размер шрифта для текущего тайтла
  const [currentTitleId, setCurrentTitleId] = useState<number | null>(null)
  const [titleFontSize, setTitleFontSize] = useState<number>(14)
  // Переключатель «умножать Auto-кегль на базовый кегль тайтла».
  const [autoFontScaleWithBase, setAutoFontScaleWithBase] = useState<boolean>(true)

  // Глобальные настройки приложения
  const [globalSettings, setGlobalSettings] = useState<TitleSettings>(DEFAULT_GLOBAL_SETTINGS)

  useEffect(() => {
    async function loadSettings() {
      try {
        const res = await getGlobalSettings()
        if (res.success && res.settings) {
          setGlobalSettings(res.settings)
        }
      } catch (err) {
        console.warn("Не удалось загрузить глобальные настройки:", err)
      }
    }
    loadSettings()
  }, [])

  // Debounce сохранения кегля: быстрые клики +/- не должны слать серию
  // параллельных PUT, ответы которых могут прийти не по порядку.
  const fontSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const fontSaveSeqRef = useRef(0)

  useEffect(() => {
    return () => {
      if (fontSaveTimerRef.current) clearTimeout(fontSaveTimerRef.current)
    }
  }, [])

  const handleTitleFontSizeChange = useCallback((newSize: number) => {
    // Оптимистичное локальное обновление — UI реагирует мгновенно.
    setTitleFontSize(newSize)
    const titleId = currentTitleId
    if (!titleId) return

    if (fontSaveTimerRef.current) clearTimeout(fontSaveTimerRef.current)
    fontSaveTimerRef.current = setTimeout(() => {
      fontSaveTimerRef.current = null
      const seq = ++fontSaveSeqRef.current
      updateTitleSettings(titleId, { default_font_size: newSize } as any)
        .then(() => {
          // Устаревший ответ игнорируем: актуальное значение уже отправлено.
          if (seq !== fontSaveSeqRef.current) return
        })
        .catch((err) => {
          console.warn("Не удалось сохранить размер шрифта тайтла:", err)
        })
    }, 400)
  }, [currentTitleId])

  const handleAutoFontScaleWithBaseChange = useCallback(
    (enabled: boolean) => {
      setAutoFontScaleWithBase(enabled)
      const titleId = currentTitleId
      if (!titleId) return
      updateTitleSettings(titleId, { auto_font_scale_with_base: enabled } as any).catch((err) => {
        console.warn("Не удалось сохранить переключатель базового кегля:", err)
      })
    },
    [currentTitleId]
  )

  const handleTitleSelected = useCallback(
    (titleId: number, defaultFontSize?: number, autoFontScaleWithBase?: boolean) => {
      setCurrentTitleId(titleId)
      if (defaultFontSize) {
        setTitleFontSize(defaultFontSize)
      }
      setAutoFontScaleWithBase(
        autoFontScaleWithBase === undefined ? true : Boolean(autoFontScaleWithBase)
      )
    },
    []
  )

  return {
    globalSettings,
    setGlobalSettings,
    currentTitleId,
    setCurrentTitleId,
    titleFontSize,
    setTitleFontSize,
    autoFontScaleWithBase,
    setAutoFontScaleWithBase,
    handleTitleFontSizeChange,
    handleAutoFontScaleWithBaseChange,
    handleTitleSelected,
  }
}
