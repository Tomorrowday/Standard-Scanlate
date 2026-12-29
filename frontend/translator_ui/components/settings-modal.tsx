"use client"

// manga_ui/components/settings-modal.tsx
/**
 * Контракт окна глобальных настроек приложения (тогглы, параметры моделей, шрифты).
 */

import { useState, useEffect } from "react"
import { createPortal } from "react-dom"
import { Sliders, ToggleLeft, X, Loader2, Check, Save } from "lucide-react"
import type { TitleSettings, ExportFormat } from "@/lib/types"
import {
  clampBubblePaddingBase,
  DEFAULT_BUBBLE_PADDING_BASE,
} from "@/lib/typeset/layout/bubble-padding"
import {
  clampHangingPunctuationMaxChars,
  DEFAULT_HANGING_PUNCTUATION_ENABLED,
  DEFAULT_HANGING_PUNCTUATION_MAX_CHARS,
} from "@/lib/typeset/layout/hanging-punctuation"
import { getGlobalSettings, updateGlobalSettings } from "@/lib/api/projects"
import { clearDictionaryAnalyzeCache } from "@/lib/api/dictionary"
import { SettingsTogglesTab } from "@/components/settings-modal/settings-toggles-tab"
import { SettingsParametersTab } from "@/components/settings-modal/settings-parameters-tab"
import { openUiLayer } from "@/lib/ui-layer-store"
import { notifyError } from "@/lib/ui-feedback"
import { DEFAULT_STROKE_WIDTH, clampStrokeWidth } from "@/lib/typeset/stroke"
import {
  DEFAULT_LINE_HEIGHT_RATIO,
  clampLineHeightRatio,
} from "@/lib/typeset/line-height"
import {
  DEFAULT_TEXT_ANTIALIASING_MODE,
  normalizeTextAntialiasingMode,
} from "@/lib/typeset/text-antialiasing"
import { normalizeKerningMetricBelowMap } from "@/lib/typeset/kerning-settings"
import type { KerningMode, TextAlign, TextAntialiasingMode } from "@/lib/types"

export interface SettingsModalProps {
  onClose: () => void
  onSettingsUpdated?: (newSettings: Partial<TitleSettings>) => void | Promise<void>
}

export function SettingsModal({
  onClose,
  onSettingsUpdated,
}: SettingsModalProps) {
  const [mounted, setMounted] = useState(false)

  // Пока модалка открыта, глобальные хоткеи страницы не должны срабатывать.
  useEffect(() => openUiLayer(), [])

  const [activeTab, setActiveTab] = useState<"toggles" | "parameters">("toggles")
  const [loading, setLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [savedSuccess, setSavedSuccess] = useState(false)

  const [availableDetectors, setAvailableDetectors] = useState<Record<string, string>>({})
  const [availableCleaners, setAvailableCleaners] = useState<Record<string, string>>({})
  const [availableBrushModels, setAvailableBrushModels] = useState<Record<string, string>>({
    opencv: "OpenCV (эвристика, без нейросети)",
  })
  const [availableOcrModels, setAvailableOcrModels] = useState<Record<string, string>>({
    "hayai-ocr-v2.7-supernova": "hayai-ocr-v2.7-supernova (базовая)",
    "manga-ocr-base": "manga-ocr-base (запасная)",
  })

  // Тогглы тайпсета
  const [autoOvalBubble, setAutoOvalBubble] = useState<boolean>(true)
  const [bubblePaddingX, setBubblePaddingX] = useState<number>(DEFAULT_BUBBLE_PADDING_BASE)
  const [bubblePaddingY, setBubblePaddingY] = useState<number>(DEFAULT_BUBBLE_PADDING_BASE)
  const [defaultHyphenation, setDefaultHyphenation] = useState<boolean>(true)
  const [hangingPunctuation, setHangingPunctuation] = useState<boolean>(
    DEFAULT_HANGING_PUNCTUATION_ENABLED
  )
  const [hangingPunctuationMaxChars, setHangingPunctuationMaxChars] = useState<number>(
    DEFAULT_HANGING_PUNCTUATION_MAX_CHARS
  )
  const [defaultTextAlign, setDefaultTextAlign] = useState<TextAlign>("center")
  const [kerningMode, setKerningMode] = useState<KerningMode>("optical")
  const [kerningMetricBelow, setKerningMetricBelow] = useState<Record<string, number>>({})
  const [autoFontSize, setAutoFontSize] = useState<boolean>(true)
  const [fixedFontSize, setFixedFontSize] = useState<number>(14)
  const [defaultStroke, setDefaultStroke] = useState<boolean>(false)
  const [strokeWidth, setStrokeWidth] = useState<number>(DEFAULT_STROKE_WIDTH)
  const [lineHeight, setLineHeight] = useState<number>(DEFAULT_LINE_HEIGHT_RATIO)
  const [textAntialiasing, setTextAntialiasing] = useState<TextAntialiasingMode>(
    DEFAULT_TEXT_ANTIALIASING_MODE
  )

  // Тогглы клинера (LaMa)
  const [lamaDownscale, setLamaDownscale] = useState<boolean>(false)

  // Тоггл: детектировать звуки SFX (класс 3)
  const [showSfx, setShowSfx] = useState<boolean>(false)

  // Режим морфологического анализатора словаря
  const [dictNlpMode, setDictNlpMode] = useState<"auto" | "sudachi" | "electra" | "bert_large">("auto")

  // Формат сохранения готовых страниц в папку translated
  const [exportFormat, setExportFormat] = useState<ExportFormat>("png")

  // Авто-переориентация Free-Text (класс 2) после перевода
  const [autoReshapeFreeText, setAutoReshapeFreeText] = useState<boolean>(false)
  const [freeTextAspectRatio, setFreeTextAspectRatio] = useState<number>(1.5)

  // Авто-определение угла наклона текста при детекции (отдельный флаг по классам)
  const [autoAngleBubble, setAutoAngleBubble] = useState<boolean>(false)
  const [autoAngleThought, setAutoAngleThought] = useState<boolean>(false)
  const [autoAngleFreeText, setAutoAngleFreeText] = useState<boolean>(false)
  const [autoAngleSfx, setAutoAngleSfx] = useState<boolean>(false)

  // Метод клина в умном режиме по классам: true — LaMa, false — White
  const [cleanLamaBubble, setCleanLamaBubble] = useState<boolean>(false)
  const [cleanLamaThought, setCleanLamaThought] = useState<boolean>(false)
  const [cleanLamaFreeText, setCleanLamaFreeText] = useState<boolean>(true)
  const [cleanLamaSfx, setCleanLamaSfx] = useState<boolean>(true)

  // Сколько шагов клина хранить в RAM для отката по Ctrl+Z
  const [cleanUndoSteps, setCleanUndoSteps] = useState<number>(5)

  // Параметры моделей и шрифтов
  const [detectorModel, setDetectorModel] = useState<string>("v3.3.pt")
  const [ocrModel, setOcrModel] = useState<string>("hayai-ocr-v2.7-supernova")
  const [cleanModel, setCleanModel] = useState<string>("anime-manga-big-lama.pt")
  const [brushModel, setBrushModel] = useState<string>("opencv")
  const [brushThreshold, setBrushThreshold] = useState<number>(0.5)
  const [brushExtraDilate, setBrushExtraDilate] = useState<number>(0)
  const [brushMaxSide, setBrushMaxSide] = useState<number>(512)
  const [detectConf, setDetectConf] = useState<number>(0.25)
  const [fontBubble, setFontBubble] = useState<string>("v_CCFaceFront")
  const [fontThought, setFontThought] = useState<string>("v_CCFaceFront")
  const [fontSfx, setFontSfx] = useState<string>("v_Mighty Zeo 2.0")

  useEffect(() => {
    setMounted(true)
  }, [])

  useEffect(() => {
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose()
    }
    window.addEventListener("keydown", handleEsc)
    return () => window.removeEventListener("keydown", handleEsc)
  }, [onClose])

  useEffect(() => {
    async function loadData() {
      setLoading(true)
      try {
        const res = await getGlobalSettings()
        if (res.success && res.settings) {
          const s = res.settings
          if (s.available_detectors) setAvailableDetectors(s.available_detectors)
          if (s.available_cleaners) setAvailableCleaners(s.available_cleaners)
          if (s.available_brush_models && Object.keys(s.available_brush_models).length > 0) {
            setAvailableBrushModels(s.available_brush_models)
          }
          if (s.available_ocr_models && Object.keys(s.available_ocr_models).length > 0) {
            setAvailableOcrModels(s.available_ocr_models)
          }

          if (s.detector_model) setDetectorModel(s.detector_model)
          if (s.ocr_model) setOcrModel(s.ocr_model)
          if (s.clean_model) setCleanModel(s.clean_model)
          if (s.brush_model) setBrushModel(s.brush_model)
          if (s.brush_threshold !== undefined) setBrushThreshold(s.brush_threshold)
          if (s.brush_extra_dilate !== undefined) setBrushExtraDilate(s.brush_extra_dilate)
          if (s.brush_max_side !== undefined) setBrushMaxSide(s.brush_max_side)
          if (s.detect_conf !== undefined) setDetectConf(s.detect_conf)

          if (s.auto_oval_bubble !== undefined) setAutoOvalBubble(Boolean(s.auto_oval_bubble))
          if (s.bubble_padding_x !== undefined) {
            setBubblePaddingX(clampBubblePaddingBase(s.bubble_padding_x))
          }
          if (s.bubble_padding_y !== undefined) {
            setBubblePaddingY(clampBubblePaddingBase(s.bubble_padding_y))
          }
          if (s.default_hyphenation !== undefined) setDefaultHyphenation(Boolean(s.default_hyphenation))
          if (s.hanging_punctuation !== undefined) setHangingPunctuation(Boolean(s.hanging_punctuation))
          if (s.hanging_punctuation_max_chars !== undefined) {
            setHangingPunctuationMaxChars(clampHangingPunctuationMaxChars(s.hanging_punctuation_max_chars))
          }
          if (s.default_text_align === "left" || s.default_text_align === "right" || s.default_text_align === "center") {
            setDefaultTextAlign(s.default_text_align)
          }
          if (s.kerning_mode === "metric" || s.kerning_mode === "optical") {
            setKerningMode(s.kerning_mode)
          }
          setKerningMetricBelow(normalizeKerningMetricBelowMap(s.kerning_metric_below))
          if (s.auto_font_size !== undefined) setAutoFontSize(Boolean(s.auto_font_size))
          if (s.fixed_font_size !== undefined) {
            const size = Number(s.fixed_font_size)
            setFixedFontSize(Number.isFinite(size) ? Math.max(8, Math.min(60, Math.round(size))) : 14)
          }
          if (s.default_stroke !== undefined) setDefaultStroke(Boolean(s.default_stroke))
          if (s.stroke_width !== undefined) setStrokeWidth(clampStrokeWidth(s.stroke_width))
          if (s.line_height !== undefined) {
            setLineHeight(clampLineHeightRatio(s.line_height))
          }
          if (s.text_antialiasing !== undefined) {
            setTextAntialiasing(normalizeTextAntialiasingMode(s.text_antialiasing))
          }

          if (s.lama_downscale !== undefined) setLamaDownscale(Boolean(s.lama_downscale))
          if (s.show_sfx !== undefined) setShowSfx(Boolean(s.show_sfx))
          if (s.dict_nlp_mode) setDictNlpMode(s.dict_nlp_mode)
          if (s.export_format === "png" || s.export_format === "webp" || s.export_format === "avif") {
            setExportFormat(s.export_format)
          }
          if (s.auto_reshape_free_text !== undefined) {
            setAutoReshapeFreeText(Boolean(s.auto_reshape_free_text))
          }
          if (s.free_text_aspect_ratio !== undefined) {
            setFreeTextAspectRatio(s.free_text_aspect_ratio)
          }
          if (s.auto_angle_bubble !== undefined) setAutoAngleBubble(Boolean(s.auto_angle_bubble))
          if (s.auto_angle_thought !== undefined) setAutoAngleThought(Boolean(s.auto_angle_thought))
          if (s.auto_angle_free_text !== undefined) setAutoAngleFreeText(Boolean(s.auto_angle_free_text))
          if (s.auto_angle_sfx !== undefined) setAutoAngleSfx(Boolean(s.auto_angle_sfx))
          if (s.clean_lama_bubble !== undefined) setCleanLamaBubble(Boolean(s.clean_lama_bubble))
          if (s.clean_lama_thought !== undefined) setCleanLamaThought(Boolean(s.clean_lama_thought))
          if (s.clean_lama_free_text !== undefined) setCleanLamaFreeText(Boolean(s.clean_lama_free_text))
          if (s.clean_lama_sfx !== undefined) setCleanLamaSfx(Boolean(s.clean_lama_sfx))
          if (s.clean_undo_steps !== undefined) {
            const steps = Number(s.clean_undo_steps)
            setCleanUndoSteps(
              Number.isFinite(steps) ? Math.max(0, Math.min(20, Math.round(steps))) : 5
            )
          }

          if (s.font_bubble) setFontBubble(s.font_bubble)
          if (s.font_thought) setFontThought(s.font_thought)
          if (s.font_sfx) setFontSfx(s.font_sfx)
        }
      } catch (err) {
        console.error("Ошибка загрузки глобальных настроек:", err)
      } finally {
        setLoading(false)
      }
    }
    loadData()
  }, [])

  const handleSave = async () => {
    setIsSaving(true)
    try {
      const payload: Partial<TitleSettings> = {
        detector_model: detectorModel,
        ocr_model: ocrModel,
        clean_model: cleanModel,
        brush_model: brushModel,
        brush_threshold: brushThreshold,
        brush_extra_dilate: brushExtraDilate,
        brush_max_side: brushMaxSide,
        detect_conf: detectConf,
        auto_oval_bubble: autoOvalBubble,
        bubble_padding_x: clampBubblePaddingBase(bubblePaddingX),
        bubble_padding_y: clampBubblePaddingBase(bubblePaddingY),
        default_hyphenation: defaultHyphenation,
        hanging_punctuation: hangingPunctuation,
        hanging_punctuation_max_chars: clampHangingPunctuationMaxChars(hangingPunctuationMaxChars),
        default_text_align: defaultTextAlign,
        kerning_mode: kerningMode,
        kerning_metric_below: normalizeKerningMetricBelowMap(kerningMetricBelow),
        auto_font_size: autoFontSize,
        fixed_font_size: Math.max(8, Math.min(60, Math.round(fixedFontSize))),
        default_stroke: defaultStroke,
        stroke_width: clampStrokeWidth(strokeWidth),
        line_height: clampLineHeightRatio(lineHeight),
        text_antialiasing: textAntialiasing,
        lama_downscale: lamaDownscale,
        show_sfx: showSfx,
        dict_nlp_mode: dictNlpMode,
        export_format: exportFormat,
        auto_reshape_free_text: autoReshapeFreeText,
        free_text_aspect_ratio: freeTextAspectRatio,
        auto_angle_bubble: autoAngleBubble,
        auto_angle_thought: autoAngleThought,
        auto_angle_free_text: autoAngleFreeText,
        auto_angle_sfx: autoAngleSfx,
        clean_lama_bubble: cleanLamaBubble,
        clean_lama_thought: cleanLamaThought,
        clean_lama_free_text: cleanLamaFreeText,
        clean_lama_sfx: cleanLamaSfx,
        clean_undo_steps: Math.max(0, Math.min(20, Math.round(cleanUndoSteps))),
        font_bubble: fontBubble,
        font_thought: fontThought,
        font_sfx: fontSfx,
      }

      const res = await updateGlobalSettings(payload)
      if (res.success) {
        clearDictionaryAnalyzeCache()
        await onSettingsUpdated?.(payload)
        setSavedSuccess(true)
        setTimeout(() => setSavedSuccess(false), 2000)
      }
    } catch (err) {
      notifyError("Ошибка сохранения: " + String(err))
    } finally {
      setIsSaving(false)
    }
  }

  if (!mounted) return null

  return createPortal(
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
    >
      <div className="flex h-[660px] w-full max-w-2xl flex-col rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">

        {/* Шапка */}
        <header className="flex items-center justify-between border-b border-slate-800 bg-slate-950 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-500/20 text-amber-400 border border-amber-500/30">
              <Sliders className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white">Глобальные настройки приложения</h3>
              <p className="text-xs text-slate-400">Действуют для всех тайтлов и страниц</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 p-1">
              <button
                type="button"
                onClick={() => setActiveTab("toggles")}
                className={[
                  "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all",
                  activeTab === "toggles"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                <ToggleLeft className="h-3.5 w-3.5" />
                Тогглы
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("parameters")}
                className={[
                  "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all",
                  activeTab === "parameters"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                <Sliders className="h-3.5 w-3.5" />
                Параметры и Модели
              </button>
            </div>

            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white transition-colors"
              title="Закрыть (Esc)"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </header>

        {/* Тело модалки */}
        <div className="min-h-0 flex-1 overflow-y-auto p-6">
          {loading ? (
            <div className="flex h-64 items-center justify-center gap-2 text-xs text-slate-400">
              <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
              Загрузка глобальных настроек...
            </div>
          ) : activeTab === "toggles" ? (
            <SettingsTogglesTab
              showSfx={showSfx}
              onShowSfxChange={setShowSfx}
              lamaDownscale={lamaDownscale}
              onLamaDownscaleChange={setLamaDownscale}
              autoOvalBubble={autoOvalBubble}
              onAutoOvalBubbleChange={setAutoOvalBubble}
              bubblePaddingX={bubblePaddingX}
              onBubblePaddingXChange={setBubblePaddingX}
              bubblePaddingY={bubblePaddingY}
              onBubblePaddingYChange={setBubblePaddingY}
              defaultHyphenation={defaultHyphenation}
              onDefaultHyphenationChange={setDefaultHyphenation}
              hangingPunctuation={hangingPunctuation}
              onHangingPunctuationChange={setHangingPunctuation}
              hangingPunctuationMaxChars={hangingPunctuationMaxChars}
              onHangingPunctuationMaxCharsChange={setHangingPunctuationMaxChars}
              defaultTextAlign={defaultTextAlign}
              onDefaultTextAlignChange={setDefaultTextAlign}
              kerningMode={kerningMode}
              onKerningModeChange={setKerningMode}
              kerningMetricBelow={kerningMetricBelow}
              onKerningMetricBelowChange={setKerningMetricBelow}
              autoFontSize={autoFontSize}
              onAutoFontSizeChange={setAutoFontSize}
              fixedFontSize={fixedFontSize}
              onFixedFontSizeChange={setFixedFontSize}
              defaultStroke={defaultStroke}
              onDefaultStrokeChange={setDefaultStroke}
              strokeWidth={strokeWidth}
              onStrokeWidthChange={setStrokeWidth}
              lineHeight={lineHeight}
              onLineHeightChange={setLineHeight}
              textAntialiasing={textAntialiasing}
              onTextAntialiasingChange={setTextAntialiasing}
              exportFormat={exportFormat}
              onExportFormatChange={setExportFormat}
              autoReshapeFreeText={autoReshapeFreeText}
              onAutoReshapeFreeTextChange={setAutoReshapeFreeText}
              freeTextAspectRatio={freeTextAspectRatio}
              onFreeTextAspectRatioChange={setFreeTextAspectRatio}
              autoAngleBubble={autoAngleBubble}
              onAutoAngleBubbleChange={setAutoAngleBubble}
              autoAngleThought={autoAngleThought}
              onAutoAngleThoughtChange={setAutoAngleThought}
              autoAngleFreeText={autoAngleFreeText}
              onAutoAngleFreeTextChange={setAutoAngleFreeText}
              autoAngleSfx={autoAngleSfx}
              onAutoAngleSfxChange={setAutoAngleSfx}
              cleanLamaBubble={cleanLamaBubble}
              onCleanLamaBubbleChange={setCleanLamaBubble}
              cleanLamaThought={cleanLamaThought}
              onCleanLamaThoughtChange={setCleanLamaThought}
              cleanLamaFreeText={cleanLamaFreeText}
              onCleanLamaFreeTextChange={setCleanLamaFreeText}
              cleanLamaSfx={cleanLamaSfx}
              onCleanLamaSfxChange={setCleanLamaSfx}
              cleanUndoSteps={cleanUndoSteps}
              onCleanUndoStepsChange={setCleanUndoSteps}
            />
          ) : (
            <SettingsParametersTab
              availableDetectors={availableDetectors}
              availableCleaners={availableCleaners}
              detectorModel={detectorModel}
              onDetectorModelChange={setDetectorModel}
              availableOcrModels={availableOcrModels}
              ocrModel={ocrModel}
              onOcrModelChange={setOcrModel}
              cleanModel={cleanModel}
              onCleanModelChange={setCleanModel}
              availableBrushModels={availableBrushModels}
              brushModel={brushModel}
              onBrushModelChange={setBrushModel}
              brushThreshold={brushThreshold}
              onBrushThresholdChange={setBrushThreshold}
              brushExtraDilate={brushExtraDilate}
              onBrushExtraDilateChange={setBrushExtraDilate}
              brushMaxSide={brushMaxSide}
              onBrushMaxSideChange={setBrushMaxSide}
              detectConf={detectConf}
              onDetectConfChange={setDetectConf}
              fontBubble={fontBubble}
              onFontBubbleChange={setFontBubble}
              fontThought={fontThought}
              onFontThoughtChange={setFontThought}
              fontSfx={fontSfx}
              onFontSfxChange={setFontSfx}
              dictNlpMode={dictNlpMode}
              onDictNlpModeChange={setDictNlpMode}
            />
          )}
        </div>

        {/* Футер */}
        <footer className="flex items-center justify-between border-t border-slate-800 bg-slate-950 px-6 py-3.5 text-xs">
          <span className="text-slate-400">Глобальные настройки действуют на всё приложение</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg px-3 py-1.5 font-medium text-slate-400 hover:bg-slate-800 hover:text-white transition-colors"
            >
              Отмена
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving}
              className={[
                "flex items-center gap-1.5 rounded-lg px-4 py-1.5 font-medium text-white transition-all shadow-md",
                savedSuccess ? "bg-emerald-600" : "bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50",
              ].join(" ")}
            >
              {isSaving ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : savedSuccess ? (
                <Check className="h-4 w-4" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              {savedSuccess ? "Сохранено!" : "Сохранить"}
            </button>
          </div>
        </footer>

      </div>
    </div>,
    document.body
  )
}
