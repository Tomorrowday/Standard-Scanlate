// manga_ui/components/settings-modal/settings-toggles-tab.tsx
// Вкладка «Тогглы» глобальных настроек: SFX, Downscale, авто-овал, отступ баблов, переносы

"use client"

import { useState } from "react"
import { Volume2, Layers, CircleDot, Maximize2, WrapText, FileImage, Paintbrush, ArrowLeftRight, RotateCw, Sparkles, Quote, Type, History } from "lucide-react"
import type { ExportFormat, KerningMode, TextAlign, TextAntialiasingMode } from "@/lib/types"
import { useMangaFonts } from "@/lib/manga-fonts"
import {
  DEFAULT_KERNING_METRIC_BELOW,
  MAX_KERNING_METRIC_BELOW,
  MIN_KERNING_METRIC_BELOW,
  normalizeKerningMetricBelow,
} from "@/lib/typeset/kerning-settings"
import {
  clampBubblePaddingBase,
  MAX_BUBBLE_PADDING_BASE,
  MIN_BUBBLE_PADDING_BASE,
} from "@/lib/typeset/layout/bubble-padding"
import {
  clampHangingPunctuationMaxChars,
  MAX_HANGING_PUNCTUATION_MAX_CHARS,
  MIN_HANGING_PUNCTUATION_MAX_CHARS,
} from "@/lib/typeset/layout/hanging-punctuation"
import {
  clampLineHeightRatio,
  DEFAULT_LINE_HEIGHT_RATIO,
  MAX_LINE_HEIGHT_RATIO,
  MIN_LINE_HEIGHT_RATIO,
} from "@/lib/typeset/line-height"

const TEXT_ANTIALIASING_OPTIONS: Array<{
  value: TextAntialiasingMode
  label: string
  hint: string
}> = [
  {
    value: "none",
    label: "Не показывать (None)",
    hint: "Полностью отключает сглаживание, оставляя жёсткие пиксельные края.",
  },
  {
    value: "sharp",
    label: "Резкое (Sharp)",
    hint: "Делает контур максимально контрастным и слегка подчёркивает границы.",
  },
  {
    value: "crisp",
    label: "Чёткое (Crisp)",
    hint: "Ровный ясный контур; лёгкое утоньшение краёв для совпадения с Photoshop.",
  },
  {
    value: "strong",
    label: "Насыщенное (Strong)",
    hint: "Визуально утолщает штрихи, делая буквы плотнее и темнее.",
  },
  {
    value: "smooth",
    label: "Плавное (Smooth)",
    hint: "Максимально мягко растушёвывает края шрифта за счёт полупрозрачных пикселей.",
  },
]

const FREE_TEXT_ASPECT_PRESETS: Array<{ label: string; value: number }> = [
  { label: "4:3", value: 1.33 },
  { label: "3:2", value: 1.5 },
  { label: "16:9", value: 1.78 },
  { label: "2:1", value: 2.0 },
]

interface AngleToggleRowProps {
  label: string
  active: boolean
  onToggle: (value: boolean) => void
  dotClass: string
  activeBgClass: string
}

function AngleToggleRow({ label, active, onToggle, dotClass, activeBgClass }: AngleToggleRowProps) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2">
      <div className="flex items-center gap-2">
        <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} />
        <span className="text-[11px] font-medium text-slate-300">{label}</span>
      </div>
      <button
        type="button"
        onClick={() => onToggle(!active)}
        className={[
          "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
          active ? activeBgClass : "bg-slate-800",
        ].join(" ")}
      >
        <span
          className={[
            "pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
            active ? "translate-x-4" : "translate-x-0",
          ].join(" ")}
        />
      </button>
    </div>
  )
}

interface CleanMethodToggleRowProps {
  label: string
  useLama: boolean
  onToggle: (value: boolean) => void
  dotClass: string
  activeBgClass: string
}

function CleanMethodToggleRow({ label, useLama, onToggle, dotClass, activeBgClass }: CleanMethodToggleRowProps) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2">
      <div className="flex items-center gap-2">
        <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} />
        <span className="text-[11px] font-medium text-slate-300">{label}</span>
      </div>
      <div className="flex items-center gap-2.5">
        <span
          className={[
            "w-11 text-right font-mono text-[10px] font-semibold uppercase tracking-wide",
            useLama ? "text-pink-300" : "text-slate-400",
          ].join(" ")}
        >
          {useLama ? "LaMa" : "White"}
        </span>
        <button
          type="button"
          aria-pressed={useLama}
          aria-label={`${label}: ${useLama ? "LaMa" : "White"}`}
          onClick={() => onToggle(!useLama)}
          className={[
            "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
            useLama ? activeBgClass : "bg-slate-800",
          ].join(" ")}
        >
          <span
            className={[
              "pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
              useLama ? "translate-x-4" : "translate-x-0",
            ].join(" ")}
          />
        </button>
      </div>
    </div>
  )
}

export interface SettingsTogglesTabProps {
  showSfx: boolean
  onShowSfxChange: (value: boolean) => void
  lamaDownscale: boolean
  onLamaDownscaleChange: (value: boolean) => void
  autoOvalBubble: boolean
  onAutoOvalBubbleChange: (value: boolean) => void
  bubblePaddingX: number
  onBubblePaddingXChange: (value: number) => void
  bubblePaddingY: number
  onBubblePaddingYChange: (value: number) => void
  defaultHyphenation: boolean
  onDefaultHyphenationChange: (value: boolean) => void
  hangingPunctuation: boolean
  onHangingPunctuationChange: (value: boolean) => void
  hangingPunctuationMaxChars: number
  onHangingPunctuationMaxCharsChange: (value: number) => void
  defaultTextAlign: TextAlign
  onDefaultTextAlignChange: (value: TextAlign) => void
  kerningMode: KerningMode
  onKerningModeChange: (value: KerningMode) => void
  kerningMetricBelow: Record<string, number>
  onKerningMetricBelowChange: (value: Record<string, number>) => void
  autoFontSize: boolean
  onAutoFontSizeChange: (value: boolean) => void
  fixedFontSize: number
  onFixedFontSizeChange: (value: number) => void
  defaultStroke: boolean
  onDefaultStrokeChange: (value: boolean) => void
  strokeWidth: number
  onStrokeWidthChange: (value: number) => void
  lineHeight: number
  onLineHeightChange: (value: number) => void
  textAntialiasing: TextAntialiasingMode
  onTextAntialiasingChange: (value: TextAntialiasingMode) => void
  exportFormat: ExportFormat
  onExportFormatChange: (value: ExportFormat) => void
  autoReshapeFreeText: boolean
  onAutoReshapeFreeTextChange: (value: boolean) => void
  freeTextAspectRatio: number
  onFreeTextAspectRatioChange: (value: number) => void
  autoAngleBubble: boolean
  onAutoAngleBubbleChange: (value: boolean) => void
  autoAngleThought: boolean
  onAutoAngleThoughtChange: (value: boolean) => void
  autoAngleFreeText: boolean
  onAutoAngleFreeTextChange: (value: boolean) => void
  autoAngleSfx: boolean
  onAutoAngleSfxChange: (value: boolean) => void
  cleanLamaBubble: boolean
  onCleanLamaBubbleChange: (value: boolean) => void
  cleanLamaThought: boolean
  onCleanLamaThoughtChange: (value: boolean) => void
  cleanLamaFreeText: boolean
  onCleanLamaFreeTextChange: (value: boolean) => void
  cleanLamaSfx: boolean
  onCleanLamaSfxChange: (value: boolean) => void
  cleanUndoSteps: number
  onCleanUndoStepsChange: (value: number) => void
}

export function SettingsTogglesTab({
  showSfx,
  onShowSfxChange,
  lamaDownscale,
  onLamaDownscaleChange,
  autoOvalBubble,
  onAutoOvalBubbleChange,
  bubblePaddingX,
  onBubblePaddingXChange,
  bubblePaddingY,
  onBubblePaddingYChange,
  defaultHyphenation,
  onDefaultHyphenationChange,
  hangingPunctuation,
  onHangingPunctuationChange,
  hangingPunctuationMaxChars,
  onHangingPunctuationMaxCharsChange,
  defaultTextAlign,
  onDefaultTextAlignChange,
  kerningMode,
  onKerningModeChange,
  kerningMetricBelow,
  onKerningMetricBelowChange,
  autoFontSize,
  onAutoFontSizeChange,
  fixedFontSize,
  onFixedFontSizeChange,
  defaultStroke,
  onDefaultStrokeChange,
  strokeWidth,
  onStrokeWidthChange,
  lineHeight,
  onLineHeightChange,
  textAntialiasing,
  onTextAntialiasingChange,
  exportFormat,
  onExportFormatChange,
  autoReshapeFreeText,
  onAutoReshapeFreeTextChange,
  freeTextAspectRatio,
  onFreeTextAspectRatioChange,
  autoAngleBubble,
  onAutoAngleBubbleChange,
  autoAngleThought,
  onAutoAngleThoughtChange,
  autoAngleFreeText,
  onAutoAngleFreeTextChange,
  autoAngleSfx,
  onAutoAngleSfxChange,
  cleanLamaBubble,
  onCleanLamaBubbleChange,
  cleanLamaThought,
  onCleanLamaThoughtChange,
  cleanLamaFreeText,
  onCleanLamaFreeTextChange,
  cleanLamaSfx,
  onCleanLamaSfxChange,
  cleanUndoSteps,
  onCleanUndoStepsChange,
}: SettingsTogglesTabProps) {
  const mangaFonts = useMangaFonts()
  const thresholdFonts =
    mangaFonts.length > 0
      ? mangaFonts
      : [{ id: "__system__", label: "Системный шрифт (sans-serif)", index: 1 }]
  const [kerningThresholdFont, setKerningThresholdFont] = useState("")
  const selectedThresholdFont = thresholdFonts.some(
    (font) => font.id === kerningThresholdFont
  )
    ? kerningThresholdFont
    : thresholdFonts[0]?.id ?? "__system__"
  const selectedThresholdValue = normalizeKerningMetricBelow(
    kerningMetricBelow[selectedThresholdFont] ?? DEFAULT_KERNING_METRIC_BELOW
  )
  const handleThresholdChange = (value: number) => {
    onKerningMetricBelowChange({
      ...kerningMetricBelow,
      [selectedThresholdFont]: normalizeKerningMetricBelow(value),
    })
  }

  return (
    <div className="space-y-4">

      {/* Формат экспорта готовых страниц */}
      <div className="flex items-start justify-between rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-1 pr-4">
          <div className="flex items-center gap-2">
            <FileImage className="h-4 w-4 text-sky-400" />
            <label className="text-xs font-semibold text-slate-200">
              Формат экспорта готовых страниц (Export Format)
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            В каком формате запечённые страницы сохраняются в папку <strong>translated</strong>.<br />
            <strong>PNG</strong> — без потерь, максимальный размер. <strong>WebP</strong> — сжатие без видимой потери качества. <strong>AVIF</strong> — максимальное сжатие.
          </p>
        </div>

        <div className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-1 shrink-0">
          {(
            [
              { value: "png", label: "PNG" },
              { value: "webp", label: "WebP" },
              { value: "avif", label: "AVIF" },
            ] as Array<{ value: ExportFormat; label: string }>
          ).map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => onExportFormatChange(opt.value)}
              className={[
                "rounded px-2.5 py-1 text-xs font-semibold transition-colors",
                exportFormat === opt.value
                  ? "bg-sky-600 text-white"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {/* Тоггл: Детектирование звуков SFX */}
      <div className="flex items-start justify-between rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-1 pr-4">
          <div className="flex items-center gap-2">
            <Volume2 className="h-4 w-4 text-orange-400" />
            <label className="text-xs font-semibold text-slate-200">
              Детектировать звуки (SFX, класс 3)
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            <strong>Выключено (по умолчанию):</strong> нейросеть при поиске баблов игнорирует звуковые эффекты (они не попадают в разметку, OCR и под автоклин).<br />
            <strong>Включено:</strong> находить звуки SFX на скане для их последующего перевода и тайпсета.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onShowSfxChange(!showSfx)}
          className={[
            "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
            showSfx ? "bg-orange-600" : "bg-slate-800",
          ].join(" ")}
        >
          <span
            className={[
              "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
              showSfx ? "translate-x-5" : "translate-x-0",
            ].join(" ")}
          />
        </button>
      </div>

      {/* Тоггл: Сжатие перед клином */}
      <div className="flex items-start justify-between rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-1 pr-4">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-pink-400" />
            <label className="text-xs font-semibold text-slate-200">
              Сжатие картинок перед клином (Downscale)
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            <strong>Выключено (по умолчанию):</strong> 100% оригинальное разрешение и чёткость. Скринтоны и арт не размываются.<br />
            <strong>Включено:</strong> сжимает огромные сканы (выше 2048px) перед отправкой в нейросеть для экономии VRAM.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onLamaDownscaleChange(!lamaDownscale)}
          className={[
            "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
            lamaDownscale ? "bg-pink-600" : "bg-slate-800",
          ].join(" ")}
        >
          <span
            className={[
              "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
              lamaDownscale ? "translate-x-5" : "translate-x-0",
            ].join(" ")}
          />
        </button>
      </div>

      {/* Тоггл: Авто-овал для баблов речи */}
      <div className="flex items-start justify-between rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-1 pr-4">
          <div className="flex items-center gap-2">
            <CircleDot className="h-4 w-4 text-indigo-400" />
            <label className="text-xs font-semibold text-slate-200">
              Автоматически ставить Овал для баблов речи (тип 0)
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            Баблы речи (класс 0) при появлении перевода сразу получают овальную форму с оптическим центрированием текста.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onAutoOvalBubbleChange(!autoOvalBubble)}
          className={[
            "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
            autoOvalBubble ? "bg-indigo-600" : "bg-slate-800",
          ].join(" ")}
        >
          <span
            className={[
              "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
              autoOvalBubble ? "translate-x-5" : "translate-x-0",
            ].join(" ")}
          />
        </button>
      </div>

      {/* Слайдеры: внутренний отступ баблов по горизонтали и вертикали (типы 0/1) */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <Maximize2 className="h-4 w-4 text-emerald-400" />
            <label className="text-xs font-semibold text-slate-200">
              Внутренний отступ баблов (только типы 0/1)
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            Единый настраиваемый отступ внутренней зоны текста в процентах от внешней рамки бабла (по умолчанию 8% с каждой стороны).
            Отступ можно переопределить у каждого бабла в его карточке или потянуть синюю рамку текста прямо на скане.
            Для овала текст плавно сужается по форме эллипса, для прямоугольника — по рамке.
            Межстрочный интервал не меняется; Free Text и SFX (типы 2/3) не затрагиваются.
          </p>
          {(
            [
              {
                key: "x",
                label: "По горизонтали",
                value: bubblePaddingX,
                onChange: onBubblePaddingXChange,
              },
              {
                key: "y",
                label: "По вертикали",
                value: bubblePaddingY,
                onChange: onBubblePaddingYChange,
              },
            ] as const
          ).map((row) => (
            <div key={row.key} className="flex items-center justify-between gap-3">
              <span className="w-28 text-[11px] text-slate-400">{row.label}</span>
              <input
                type="range"
                min={MIN_BUBBLE_PADDING_BASE}
                max={MAX_BUBBLE_PADDING_BASE}
                step={0.5}
                value={clampBubblePaddingBase(row.value)}
                onChange={(e) => row.onChange(clampBubblePaddingBase(e.target.value))}
                className="flex-1 accent-emerald-500 cursor-pointer"
                aria-label={`Внутренний отступ баблов: ${row.label}`}
              />
              <span className="w-12 text-right text-xs font-semibold text-emerald-300 tabular-nums">
                {clampBubblePaddingBase(row.value).toFixed(1)}%
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Выравнивание новых блоков по умолчанию */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <Type className="h-4 w-4 text-sky-400" />
              <label className="text-xs font-semibold text-slate-200">
                Выравнивание текста по умолчанию
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Применяется к новым блокам; у каждого бабла выравнивание можно переключить в его карточке.
            </p>
          </div>
          <div className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-1 shrink-0">
            {(
              [
                { value: "left", label: "Слева" },
                { value: "center", label: "Центр" },
                { value: "right", label: "Справа" },
              ] as Array<{ value: TextAlign; label: string }>
            ).map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => onDefaultTextAlignChange(option.value)}
                className={[
                  "rounded px-2.5 py-1 text-xs font-semibold transition-colors",
                  defaultTextAlign === option.value
                    ? "bg-sky-600 text-white"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Кёрнинг: оптический / метрический + порог автоперехода по шрифтам */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 space-y-3 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <Type className="h-4 w-4 text-indigo-400" />
              <label className="text-xs font-semibold text-slate-200">
                Кёрнинг текста
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              <strong>Оптический (по умолчанию):</strong> расстояние между соседними буквами подбирается по форме их контуров — как в Photoshop, полезно для крупного текста и заголовков.<br />
              <strong>Метрический:</strong> кернинговые пары и отступы из самого шрифта. Для мелкого текста (примерно до 12–14 pt) лучше выбирать его — как в Photoshop, чтобы буквы не слипались.
            </p>
          </div>
          <div className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-1 shrink-0">
            {(
              [
                { value: "optical", label: "Оптический" },
                { value: "metric", label: "Метрический" },
              ] as Array<{ value: KerningMode; label: string }>
            ).map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => onKerningModeChange(option.value)}
                className={[
                  "rounded px-2.5 py-1 text-xs font-semibold transition-colors",
                  kerningMode === option.value
                    ? "bg-indigo-600 text-white"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 space-y-2">
          <div className="flex items-center justify-between gap-3">
            <label className="text-[11px] font-medium text-slate-300">
              Метрический ниже кегля
            </label>
            <select
              value={selectedThresholdFont}
              onChange={(e) => setKerningThresholdFont(e.target.value)}
              className="max-w-[240px] rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-indigo-500"
            >
              {thresholdFonts.map((font) => (
                <option key={font.id} value={font.id}>
                  {font.label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-3">
            <input
              type="range"
              min={MIN_KERNING_METRIC_BELOW}
              max={MAX_KERNING_METRIC_BELOW}
              step="1"
              value={selectedThresholdValue}
              onChange={(e) => handleThresholdChange(Number(e.target.value))}
              className="h-1.5 flex-1 cursor-pointer accent-indigo-500"
            />
            <span className="w-10 rounded border border-slate-800 bg-slate-900 px-2 py-1 text-center font-mono text-xs font-bold text-indigo-300">
              {selectedThresholdValue}
            </span>
          </div>
          <p className="text-[11px] text-slate-500 leading-relaxed">
            Если выбран оптический кёрнинг, для этого шрифта блоки с кеглем меньше{" "}
            <span className="font-mono text-slate-400">{selectedThresholdValue}</span>{" "}
            (в единицах 1200px) будут набираться метрическим.{" "}
            <span className="font-mono text-slate-400">0</span> — не переключать;
            для шрифтов без своей настройки порог{" "}
            <span className="font-mono text-slate-400">{DEFAULT_KERNING_METRIC_BELOW}</span>.
          </p>
        </div>
      </div>

      {/* Авто / фиксированный размер новых блоков */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <Type className="h-4 w-4 text-emerald-400" />
              <label className="text-xs font-semibold text-slate-200">
                Размер шрифта новых блоков
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              <strong>Авто:</strong> кегль подбирается под бабл и оригинал.<br />
              <strong>Фиксированный:</strong> все новые блоки сразу получают заданный кегль (в единицах базовой страницы 1200px).
              Для уже готовых глав размер можно применить пакетно из панели главы.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <input
              type="number"
              min={8}
              max={60}
              value={fixedFontSize}
              disabled={autoFontSize}
              onChange={(e) =>
                onFixedFontSizeChange(Math.max(8, Math.min(60, Number(e.target.value) || 14)))
              }
              className="w-16 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200 disabled:opacity-40"
              title="Фиксированный кегль (единицы 1200px)"
            />
            <button
              type="button"
              aria-pressed={autoFontSize}
              onClick={() => onAutoFontSizeChange(!autoFontSize)}
              className={[
                "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
                autoFontSize ? "bg-emerald-600" : "bg-slate-800",
              ].join(" ")}
              title={autoFontSize ? "Новые блоки: Авто" : "Новые блоки: Фиксированный размер"}
            >
              <span
                className={[
                  "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                  autoFontSize ? "translate-x-5" : "translate-x-0",
                ].join(" ")}
              />
            </button>
            <span className="w-10 text-[10px] font-semibold text-slate-400">
              {autoFontSize ? "Авто" : "Фикс"}
            </span>
          </div>
        </div>
      </div>

      {/* Тоггл: Переносы по умолчанию */}
      <div className="flex items-start justify-between rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="space-y-1 pr-4">
          <div className="flex items-center gap-2">
            <WrapText className="h-4 w-4 text-teal-400" />
            <label className="text-xs font-semibold text-slate-200">
              Слогоразбивка и переносы (дефисы) по умолчанию
            </label>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            <strong>С переносами:</strong> переносит слова по слогам орфографии при необходимости.<br />
            <strong>Без переносов:</strong> переносит на новую строку только целые слова без дефисов.<br />
            <span className="text-slate-500">
              При изменении и сохранении режим принудительно применяется ко всем баблам текущей главы.
            </span>
          </p>
        </div>

        <button
          type="button"
          onClick={() => onDefaultHyphenationChange(!defaultHyphenation)}
          className={[
            "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
            defaultHyphenation ? "bg-teal-600" : "bg-slate-800",
          ].join(" ")}
        >
          <span
            className={[
              "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
              defaultHyphenation ? "translate-x-5" : "translate-x-0",
            ].join(" ")}
          />
        </button>
      </div>

      {/* Тоггл и лимит: свешивание знаков препинания при центрировании */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <Quote className="h-4 w-4 text-fuchsia-400" />
              <label className="text-xs font-semibold text-slate-200">
                Свешивание знаков препинания (hanging punctuation)
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              <strong>Включено:</strong> знаки препинания и дефис переноса у краёв строки не учитываются при
              выравнивании по центру — строка центрируется по буквам, а знаки выступают за ось.<br />
              <strong>Выключено:</strong> строка центрируется целиком вместе со знаками.<br />
              Для отдельной фразы свешивание можно отключить кнопкой со значком кавычек рядом с «Жирный»
              в карточке блока.
            </p>
          </div>

          <button
            type="button"
            aria-pressed={hangingPunctuation}
            onClick={() => onHangingPunctuationChange(!hangingPunctuation)}
            className={[
              "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
              hangingPunctuation ? "bg-fuchsia-600" : "bg-slate-800",
            ].join(" ")}
          >
            <span
              className={[
                "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                hangingPunctuation ? "translate-x-5" : "translate-x-0",
              ].join(" ")}
            />
          </button>
        </div>

        <div
          className={[
            "mt-3 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3 transition-opacity",
            hangingPunctuation ? "opacity-100" : "opacity-50",
          ].join(" ")}
        >
          <div className="flex items-center justify-between gap-3">
            <span className="text-[11px] font-medium text-slate-300">
              Максимум знаков подряд с одного края
            </span>
            <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-fuchsia-300">
              {clampHangingPunctuationMaxChars(hangingPunctuationMaxChars)}
            </span>
          </div>

          <input
            type="range"
            min={MIN_HANGING_PUNCTUATION_MAX_CHARS}
            max={MAX_HANGING_PUNCTUATION_MAX_CHARS}
            step={1}
            value={clampHangingPunctuationMaxChars(hangingPunctuationMaxChars)}
            disabled={!hangingPunctuation}
            onChange={(e) =>
              onHangingPunctuationMaxCharsChange(
                clampHangingPunctuationMaxChars(Number(e.target.value))
              )
            }
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-700 accent-fuchsia-500 disabled:cursor-not-allowed"
            aria-label="Максимум знаков подряд для свешивания"
          />

          <p className="text-[10px] leading-relaxed text-slate-500">
            Например, при значении <strong>1</strong> в строке «Привет...» за ось выступает только
            последняя точка, а остальные знаки учитываются при центрировании.
          </p>
        </div>
      </div>

      {/* Тоггл и толщина обводки текста */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <Paintbrush className="h-4 w-4 text-amber-400" />
              <label className="text-xs font-semibold text-slate-200">
                Обводка текста по умолчанию (Stroke)
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              <strong>Выключено (по умолчанию):</strong> новый текст создаётся без контурной обводки.<br />
              <strong>Включено:</strong> все новые баблы (автодетект и ручное рисование) сразу получают обводку вокруг букв.
            </p>
          </div>

          <button
            type="button"
            onClick={() => onDefaultStrokeChange(!defaultStroke)}
            className={[
              "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
              defaultStroke ? "bg-amber-600" : "bg-slate-800",
            ].join(" ")}
          >
            <span
              className={[
                "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                defaultStroke ? "translate-x-5" : "translate-x-0",
              ].join(" ")}
            />
          </button>
        </div>

        <div className="mt-3 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">
              Толщина обводки (при высоте страницы 1200 px)
            </span>
            <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
              {strokeWidth.toFixed(2)} px
            </span>
          </div>

          <input
            type="range"
            min={0.5}
            max={10}
            step={0.25}
            value={strokeWidth}
            onChange={(e) => onStrokeWidthChange(Number(e.target.value))}
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-700 accent-amber-500"
          />

          <div className="flex flex-wrap gap-1.5">
            {[
              { label: "Тонкая", value: 1 },
              { label: "Стандарт", value: 2 },
              { label: "Средняя", value: 3.5 },
              { label: "Жирная", value: 5 },
              { label: "Очень жирная", value: 8 },
            ].map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => onStrokeWidthChange(preset.value)}
                className={[
                  "rounded px-2 py-0.5 text-[10px] font-semibold transition-colors",
                  Math.abs(strokeWidth - preset.value) < 0.005
                    ? "bg-amber-600 text-white"
                    : "bg-slate-800 text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {preset.label}
              </button>
            ))}
          </div>

          <p className="text-[10px] leading-relaxed text-slate-500">
            Применяется к превью и запеканию для всех блоков с включённой обводкой, масштабируется вместе со страницей.
          </p>
        </div>
      </div>

      {/* Карточка: межстрочный интервал текста */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-center gap-2">
          <Type className="h-4 w-4 text-emerald-400" />
          <label className="text-xs font-semibold text-slate-200">
            Межстрочный интервал (Line Height)
          </label>
        </div>
        <p className="mt-1 text-[11px] text-slate-400 leading-relaxed">
          Множитель высоты строки относительно кегля. Применяется к превью и запечённым
          страницам. Значение по умолчанию — <strong>{DEFAULT_LINE_HEIGHT_RATIO.toFixed(2)}×</strong>,
          как было в приложении раньше.
        </p>

        <div className="mt-3 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">Высота строки</span>
            <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-300">
              {clampLineHeightRatio(lineHeight).toFixed(2)}×
            </span>
          </div>

          <input
            type="range"
            min={MIN_LINE_HEIGHT_RATIO}
            max={MAX_LINE_HEIGHT_RATIO}
            step={0.05}
            value={clampLineHeightRatio(lineHeight)}
            onChange={(e) => onLineHeightChange(clampLineHeightRatio(Number(e.target.value)))}
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-700 accent-emerald-500"
            aria-label="Межстрочный интервал"
          />

          <div className="flex flex-wrap gap-1.5">
            {[
              { label: "Плотный 1.00", value: 1.0 },
              { label: "По умолчанию 1.15", value: DEFAULT_LINE_HEIGHT_RATIO },
              { label: "Свободный 1.30", value: 1.3 },
              { label: "Широкий 1.50", value: 1.5 },
            ].map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => onLineHeightChange(preset.value)}
                className={[
                  "rounded px-2 py-0.5 text-[10px] font-semibold transition-colors",
                  Math.abs(clampLineHeightRatio(lineHeight) - preset.value) < 0.005
                    ? "bg-emerald-600 text-white"
                    : "bg-slate-800 text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {preset.label}
              </button>
            ))}
          </div>

          <p className="text-[10px] leading-relaxed text-slate-500">
            Меньше 1.00 — строки ближе друг к другу, больше 1.15 — воздушнее. При изменении
            вёрстка и авто-подбор кегля сразу пересчитываются.
          </p>
        </div>
      </div>

      {/* Карточка: режим сглаживания текста */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-center gap-2">
          <Type className="h-4 w-4 text-rose-400" />
          <label className="text-xs font-semibold text-slate-200">
            Сглаживание текста (Anti-aliasing)
          </label>
        </div>
        <p className="mt-1 text-[11px] text-slate-400 leading-relaxed">
          Режим сглаживания краёв букв для превью и запечённых страниц — как в инструменте
          «Текст» Adobe Photoshop. <strong>Чёткое (Crisp)</strong> используется по умолчанию.
        </p>
        <div className="mt-3 grid gap-1.5 sm:grid-cols-2">
          {TEXT_ANTIALIASING_OPTIONS.map((option) => {
            const active = textAntialiasing === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() => onTextAntialiasingChange(option.value)}
                className={[
                  "rounded-lg border px-2.5 py-2 text-left transition-colors",
                  active
                    ? "border-rose-500 bg-rose-600/20 text-white"
                    : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-700 hover:text-slate-100",
                ].join(" ")}
              >
                <span className="block text-[11px] font-semibold">{option.label}</span>
                <span
                  className={[
                    "mt-0.5 block text-[10px] leading-snug",
                    active ? "text-rose-100/80" : "text-slate-500",
                  ].join(" ")}
                >
                  {option.hint}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      {/* Тоггл: Авто-переориентация Free-Text после перевода */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-start justify-between">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2">
              <ArrowLeftRight className="h-4 w-4 text-cyan-400" />
              <label className="text-xs font-semibold text-slate-200">
                Переориентировать Free-Text после перевода (класс 2)
              </label>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              <strong>Выключено (по умолчанию):</strong> рамки Free-Text остаются как были найдены.<br />
              <strong>Включено:</strong> вытянутая вертикальная рамка после появления перевода становится горизонтальной с сохранением площади и центра. Срабатывает только после клина страницы.
            </p>
          </div>

          <button
            type="button"
            onClick={() => onAutoReshapeFreeTextChange(!autoReshapeFreeText)}
            className={[
              "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
              autoReshapeFreeText ? "bg-cyan-600" : "bg-slate-800",
            ].join(" ")}
          >
            <span
              className={[
                "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                autoReshapeFreeText ? "translate-x-5" : "translate-x-0",
              ].join(" ")}
            />
          </button>
        </div>

        <div
          className={[
            "mt-3 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3 transition-opacity",
            autoReshapeFreeText ? "opacity-100" : "opacity-50",
          ].join(" ")}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">Целевые пропорции (ширина / высота)</span>
            <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-cyan-300">
              {freeTextAspectRatio.toFixed(2)}
            </span>
          </div>

          <input
            type="range"
            min={1.0}
            max={3.0}
            step={0.05}
            value={freeTextAspectRatio}
            disabled={!autoReshapeFreeText}
            onChange={(e) => onFreeTextAspectRatioChange(Number(e.target.value))}
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-700 accent-cyan-500 disabled:cursor-not-allowed"
          />

          <div className="flex flex-wrap gap-1.5">
            {FREE_TEXT_ASPECT_PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                disabled={!autoReshapeFreeText}
                onClick={() => onFreeTextAspectRatioChange(preset.value)}
                className={[
                  "rounded px-2 py-0.5 text-[10px] font-semibold transition-colors disabled:cursor-not-allowed",
                  Math.abs(freeTextAspectRatio - preset.value) < 0.005
                    ? "bg-cyan-600 text-white"
                    : "bg-slate-800 text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Карточка: метод клина в умном режиме (Auto) по классам */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-pink-400" />
          <label className="text-xs font-semibold text-slate-200">
            Метод клина в умном режиме (Smart Clean)
          </label>
        </div>
        <p className="mt-1 text-[11px] text-slate-400 leading-relaxed">
          Задаёт метод клина для каждого типа бабла в умном режиме (Auto). <strong>White</strong> —
          заливка белым, <strong>LaMa</strong> — inpainting. Ручные режимы (White / LaMa) по-прежнему
          клинят всю страницу выбранным методом. Отдельный переключатель на каждый класс.
        </p>
        <div className="mt-3 space-y-2">
          <CleanMethodToggleRow
            label="Бабл речи (0)"
            useLama={cleanLamaBubble}
            onToggle={onCleanLamaBubbleChange}
            dotClass="bg-emerald-500"
            activeBgClass="bg-pink-600"
          />
          <CleanMethodToggleRow
            label="Мысли (1)"
            useLama={cleanLamaThought}
            onToggle={onCleanLamaThoughtChange}
            dotClass="bg-sky-500"
            activeBgClass="bg-pink-600"
          />
          <CleanMethodToggleRow
            label="Текст / Free-Text (2)"
            useLama={cleanLamaFreeText}
            onToggle={onCleanLamaFreeTextChange}
            dotClass="bg-purple-500"
            activeBgClass="bg-pink-600"
          />
          <CleanMethodToggleRow
            label="Звук / SFX (3)"
            useLama={cleanLamaSfx}
            onToggle={onCleanLamaSfxChange}
            dotClass="bg-orange-500"
            activeBgClass="bg-pink-600"
          />
        </div>
      </div>

      {/* Карточка: количество шагов отмены клина (Ctrl+Z) */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-center gap-2">
          <History className="h-4 w-4 text-amber-400" />
          <label className="text-xs font-semibold text-slate-200">
            Шагов отмены клина (Ctrl+Z)
          </label>
        </div>
        <p className="mt-1 text-[11px] text-slate-400 leading-relaxed">
          Сколько последних шагов клина (авто, точечный, кисть) можно откатить по Ctrl+Z.
          История хранится только в оперативной памяти и очищается при переходе на другую страницу.
          <strong> 0</strong> — отключить отмену клина.
        </p>
        <div className="mt-3 space-y-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-slate-300">Глубина истории</span>
            <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
              {Math.max(0, Math.min(20, Math.round(cleanUndoSteps)))}
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={20}
            step={1}
            value={Math.max(0, Math.min(20, Math.round(cleanUndoSteps)))}
            onChange={(e) => onCleanUndoStepsChange(Number(e.target.value))}
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-700 accent-amber-500"
            aria-label="Количество шагов отмены клина"
          />
          <div className="flex flex-wrap gap-1.5">
            {[0, 3, 5, 10, 20].map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => onCleanUndoStepsChange(preset)}
                className={[
                  "rounded px-2 py-0.5 text-[10px] font-semibold transition-colors",
                  Math.round(cleanUndoSteps) === preset
                    ? "bg-amber-600 text-white"
                    : "bg-slate-800 text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                {preset}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Карточка: авто-определение угла наклона текста при детекции */}
      <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 transition-colors hover:border-slate-700">
        <div className="flex items-center gap-2">
          <RotateCw className="h-4 w-4 text-indigo-400" />
          <label className="text-xs font-semibold text-slate-200">
            Авто-определение угла наклона текста (при детекции)
          </label>
        </div>
        <p className="mt-1 text-[11px] text-slate-400 leading-relaxed">
          Срабатывает при автодетекте страницы: определяет наклон японского текста, игнорирует мелкий
          наклон <strong>&lt; 5°</strong> и автоматически подгоняет рамку под найденный угол. Отдельный
          переключатель на каждый тип бабла.
        </p>
        <div className="mt-3 space-y-2">
          <AngleToggleRow
            label="Бабл речи (0)"
            active={autoAngleBubble}
            onToggle={onAutoAngleBubbleChange}
            dotClass="bg-emerald-500"
            activeBgClass="bg-emerald-600"
          />
          <AngleToggleRow
            label="Мысли (1)"
            active={autoAngleThought}
            onToggle={onAutoAngleThoughtChange}
            dotClass="bg-sky-500"
            activeBgClass="bg-sky-600"
          />
          <AngleToggleRow
            label="Текст / Free-Text (2)"
            active={autoAngleFreeText}
            onToggle={onAutoAngleFreeTextChange}
            dotClass="bg-purple-500"
            activeBgClass="bg-purple-600"
          />
          <AngleToggleRow
            label="Звук / SFX (3)"
            active={autoAngleSfx}
            onToggle={onAutoAngleSfxChange}
            dotClass="bg-orange-500"
            activeBgClass="bg-orange-600"
          />
        </div>
      </div>

    </div>
  )
}
