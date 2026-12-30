"use client"

// manga_ui/components/control-center/settings-text-tab.tsx
// Вкладка «Текст и стиль»: кегль новых блоков, кёрнинг, интерлиньяж,
// обводка и сглаживание текста.

import { useState } from "react"
import { Paintbrush, Sparkles, Type } from "lucide-react"
import type { KerningMode, TextAntialiasingMode } from "@/lib/types"
import { useMangaFonts } from "@/lib/manga-fonts"
import {
  DEFAULT_KERNING_METRIC_BELOW,
  MAX_KERNING_METRIC_BELOW,
  MIN_KERNING_METRIC_BELOW,
  normalizeKerningMetricBelow,
} from "@/lib/typeset/kerning-settings"
import {
  clampLineHeightRatio,
  DEFAULT_LINE_HEIGHT_RATIO,
  MAX_LINE_HEIGHT_RATIO,
  MIN_LINE_HEIGHT_RATIO,
} from "@/lib/typeset/line-height"
import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import {
  PanelHeader,
  PresetButtons,
  SegmentedControl,
  SettingsCard,
  SliderField,
  SliderRow,
  ToggleSwitch,
} from "@/components/control-center/primitives"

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

const KERNING_OPTIONS: Array<{ value: KerningMode; label: string }> = [
  { value: "optical", label: "Оптический" },
  { value: "metric", label: "Метрический" },
]

const STROKE_PRESETS = [
  { label: "Тонкая", value: 1 },
  { label: "Стандарт", value: 2 },
  { label: "Средняя", value: 3.5 },
  { label: "Жирная", value: 5 },
  { label: "Очень жирная", value: 8 },
]

const LINE_HEIGHT_PRESETS = [
  { label: "Плотный 1.00", value: 1.0 },
  { label: "По умолчанию 1.15", value: DEFAULT_LINE_HEIGHT_RATIO },
  { label: "Свободный 1.30", value: 1.3 },
  { label: "Широкий 1.50", value: 1.5 },
]

export function SettingsTextTab({ draft }: { draft: GlobalSettingsDraft }) {
  const {
    autoFontSize,
    setAutoFontSize,
    fixedFontSize,
    setFixedFontSize,
    kerningMode,
    setKerningMode,
    kerningMetricBelow,
    setKerningMetricBelow,
    lineHeight,
    setLineHeight,
    defaultStroke,
    setDefaultStroke,
    strokeWidth,
    setStrokeWidth,
    textAntialiasing,
    setTextAntialiasing,
  } = draft

  const mangaFonts = useMangaFonts()
  const thresholdFonts =
    mangaFonts.length > 0
      ? mangaFonts
      : [{ id: "__system__", label: "Системный шрифт (sans-serif)", index: 1 }]
  const [kerningThresholdFont, setKerningThresholdFont] = useState("")
  const selectedThresholdFont = thresholdFonts.some((font) => font.id === kerningThresholdFont)
    ? kerningThresholdFont
    : thresholdFonts[0]?.id ?? "__system__"
  const selectedThresholdValue = normalizeKerningMetricBelow(
    kerningMetricBelow[selectedThresholdFont] ?? DEFAULT_KERNING_METRIC_BELOW
  )
  const handleThresholdChange = (value: number) => {
    setKerningMetricBelow({
      ...kerningMetricBelow,
      [selectedThresholdFont]: normalizeKerningMetricBelow(value),
    })
  }

  return (
    <div>
      <PanelHeader
        title="Текст и стиль"
        description="Кегль новых блоков, кёрнинг, межстрочный интервал, обводка и сглаживание для превью и экспорта."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={Type}
          tone="green"
          title="Размер шрифта новых блоков"
          description={
            <>
              <strong>Авто:</strong> кегль подбирается под бабл и оригинал.
              <br />
              <strong>Фиксированный:</strong> все новые блоки сразу получают заданный кегль (в
              единицах базовой страницы 1200px). Для уже готовых глав размер можно применить
              пакетно из панели главы.
            </>
          }
          control={
            <div className="cc-inline-control">
              <input
                type="number"
                min={8}
                max={60}
                value={fixedFontSize}
                disabled={autoFontSize}
                onChange={(e) =>
                  setFixedFontSize(Math.max(8, Math.min(60, Number(e.target.value) || 14)))
                }
                className="cc-input cc-input-sm"
                title="Фиксированный кегль (единицы 1200px)"
                aria-label="Фиксированный кегль"
              />
              <ToggleSwitch
                checked={autoFontSize}
                onChange={setAutoFontSize}
                label={autoFontSize ? "Новые блоки: Авто" : "Новые блоки: Фиксированный размер"}
              />
              <span className="cc-mode-label">{autoFontSize ? "Авто" : "Фикс"}</span>
            </div>
          }
        />

        <SettingsCard
          icon={Type}
          tone="blue"
          title="Кёрнинг текста"
          description={
            <>
              <strong>Оптический (по умолчанию):</strong> расстояние между соседними буквами
              подбирается по форме их контуров — как в Photoshop, полезно для крупного текста и
              заголовков.
              <br />
              <strong>Метрический:</strong> кернинговые пары и отступы из самого шрифта. Для
              мелкого текста (примерно до 12–14 pt) лучше выбирать его — как в Photoshop, чтобы
              буквы не слипались.
            </>
          }
          control={
            <SegmentedControl
              value={kerningMode}
              options={KERNING_OPTIONS}
              onChange={setKerningMode}
              ariaLabel="Режим кёрнинга"
            />
          }
        >
          <div className="cc-card-extra">
            <SliderField label="Метрический ниже кегля">
              <select
                value={selectedThresholdFont}
                onChange={(e) => setKerningThresholdFont(e.target.value)}
                className="cc-select"
                style={{ maxWidth: "none" }}
                aria-label="Шрифт для порога метрического кёрнинга"
              >
                {thresholdFonts.map((font) => (
                  <option key={font.id} value={font.id}>
                    {font.label}
                  </option>
                ))}
              </select>
              <SliderRow
                value={selectedThresholdValue}
                display={String(selectedThresholdValue)}
                min={MIN_KERNING_METRIC_BELOW}
                max={MAX_KERNING_METRIC_BELOW}
                step={1}
                onChange={handleThresholdChange}
                ariaLabel="Порог метрического кёрнинга"
              />
            </SliderField>
            <p className="cc-hint">
              Если выбран оптический кёрнинг, для этого шрифта блоки с кеглем меньше{" "}
              <span className="cc-mono">{selectedThresholdValue}</span> (в единицах 1200px) будут
              набираться метрическим. <span className="cc-mono">0</span> — не переключать; для
              шрифтов без своей настройки порог{" "}
              <span className="cc-mono">{DEFAULT_KERNING_METRIC_BELOW}</span>.
            </p>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Type}
          tone="green"
          title="Межстрочный интервал (Line Height)"
          description={
            <>
              Множитель высоты строки относительно кегля. Применяется к превью и запечённым
              страницам. Значение по умолчанию —{" "}
              <strong>{DEFAULT_LINE_HEIGHT_RATIO.toFixed(2)}×</strong>, как было в приложении
              раньше.
            </>
          }
        >
          <div className="cc-card-extra">
            <SliderField
              label="Высота строки"
              hint="Меньше 1.00 — строки ближе друг к другу, больше 1.15 — воздушнее. При изменении вёрстка и авто-подбор кегля сразу пересчитываются."
            >
              <SliderRow
                value={clampLineHeightRatio(lineHeight)}
                display={`${clampLineHeightRatio(lineHeight).toFixed(2)}×`}
                min={MIN_LINE_HEIGHT_RATIO}
                max={MAX_LINE_HEIGHT_RATIO}
                step={0.05}
                onChange={(v) => setLineHeight(clampLineHeightRatio(v))}
                ariaLabel="Межстрочный интервал"
              />
              <PresetButtons
                presets={LINE_HEIGHT_PRESETS}
                isActive={(v) => Math.abs(clampLineHeightRatio(lineHeight) - v) < 0.005}
                onSelect={setLineHeight}
              />
            </SliderField>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Paintbrush}
          tone="amber"
          title="Обводка текста по умолчанию (Stroke)"
          description={
            <>
              <strong>Выключено (по умолчанию):</strong> новый текст создаётся без контурной
              обводки.
              <br />
              <strong>Включено:</strong> все новые баблы (автодетект и ручное рисование) сразу
              получают обводку вокруг букв.
            </>
          }
          control={
            <ToggleSwitch
              checked={defaultStroke}
              onChange={setDefaultStroke}
              label="Обводка текста по умолчанию"
            />
          }
        >
          <div className="cc-card-extra">
            <SliderField
              label="Толщина обводки (при высоте страницы 1200 px)"
              hint="Применяется к превью и запеканию для всех блоков с включённой обводкой, масштабируется вместе со страницей."
            >
              <SliderRow
                value={strokeWidth}
                display={`${strokeWidth.toFixed(2)} px`}
                min={0.5}
                max={10}
                step={0.25}
                onChange={setStrokeWidth}
                ariaLabel="Толщина обводки"
              />
              <PresetButtons
                presets={STROKE_PRESETS}
                isActive={(v) => Math.abs(strokeWidth - v) < 0.005}
                onSelect={setStrokeWidth}
              />
            </SliderField>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Sparkles}
          tone="blue"
          title="Сглаживание текста (Anti-aliasing)"
          description={
            <>
              Режим сглаживания краёв букв для превью и запечённых страниц — как в инструменте
              «Текст» Adobe Photoshop. <strong>Чёткое (Crisp)</strong> используется по умолчанию.
            </>
          }
        >
          <div className="cc-option-grid">
            {TEXT_ANTIALIASING_OPTIONS.map((option) => {
              const active = textAntialiasing === option.value
              return (
                <button
                  key={option.value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setTextAntialiasing(option.value)}
                  className={`cc-option-card ${active ? "is-active" : ""}`}
                >
                  <span className="cc-option-title">{option.label}</span>
                  <span className="cc-option-hint">{option.hint}</span>
                </button>
              )
            })}
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}
