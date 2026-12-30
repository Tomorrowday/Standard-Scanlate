"use client"

// manga_ui/components/control-center/settings-bubble-tab.tsx
// Вкладка «Баблы и вёрстка»: овал, отступы, выравнивание, Free-Text,
// переносы и свешивание знаков препинания.

import { CircleDot, Maximize2, Type, WrapText, Quote, ArrowLeftRight } from "lucide-react"
import type { TextAlign } from "@/lib/types"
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

const FREE_TEXT_ASPECT_PRESETS: Array<{ label: string; value: number }> = [
  { label: "4:3", value: 1.33 },
  { label: "3:2", value: 1.5 },
  { label: "16:9", value: 1.78 },
  { label: "2:1", value: 2.0 },
]

const TEXT_ALIGN_OPTIONS: Array<{ value: TextAlign; label: string }> = [
  { value: "left", label: "Слева" },
  { value: "center", label: "Центр" },
  { value: "right", label: "Справа" },
]

export function SettingsBubbleTab({ draft }: { draft: GlobalSettingsDraft }) {
  const {
    autoOvalBubble,
    setAutoOvalBubble,
    bubblePaddingX,
    setBubblePaddingX,
    bubblePaddingY,
    setBubblePaddingY,
    defaultTextAlign,
    setDefaultTextAlign,
    autoReshapeFreeText,
    setAutoReshapeFreeText,
    freeTextAspectRatio,
    setFreeTextAspectRatio,
    defaultHyphenation,
    setDefaultHyphenation,
    hangingPunctuation,
    setHangingPunctuation,
    hangingPunctuationMaxChars,
    setHangingPunctuationMaxChars,
  } = draft

  return (
    <div>
      <PanelHeader
        title="Баблы и вёрстка"
        description="Форма, внутренние отступы и правила переноса для новых блоков и текущей главы."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={CircleDot}
          tone="accent"
          title="Автоматически ставить овал для баблов речи (тип 0)"
          description="Баблы речи (класс 0) при появлении перевода сразу получают овальную форму с оптическим центрированием текста."
          control={
            <ToggleSwitch
              checked={autoOvalBubble}
              onChange={setAutoOvalBubble}
              label="Автоматически ставить овал для баблов речи"
            />
          }
        />

        <SettingsCard
          icon={Maximize2}
          tone="green"
          title="Внутренний отступ баблов (только типы 0/1)"
          description={
            <>
              Единый настраиваемый отступ внутренней зоны текста в процентах от внешней рамки
              бабла (по умолчанию 8% с каждой стороны). Его можно переопределить у каждого бабла
              в карточке или потянуть рамку текста прямо на скане. Межстрочный интервал не
              меняется; Free Text и SFX (типы 2/3) не затрагиваются.
            </>
          }
        >
          <div className="cc-card-extra cc-slider-stack">
            <SliderRow
              label="По горизонтали"
              value={clampBubblePaddingBase(bubblePaddingX)}
              display={`${clampBubblePaddingBase(bubblePaddingX).toFixed(1)}%`}
              min={MIN_BUBBLE_PADDING_BASE}
              max={MAX_BUBBLE_PADDING_BASE}
              step={0.5}
              onChange={(v) => setBubblePaddingX(clampBubblePaddingBase(v))}
              ariaLabel="Внутренний отступ баблов: по горизонтали"
            />
            <SliderRow
              label="По вертикали"
              value={clampBubblePaddingBase(bubblePaddingY)}
              display={`${clampBubblePaddingBase(bubblePaddingY).toFixed(1)}%`}
              min={MIN_BUBBLE_PADDING_BASE}
              max={MAX_BUBBLE_PADDING_BASE}
              step={0.5}
              onChange={(v) => setBubblePaddingY(clampBubblePaddingBase(v))}
              ariaLabel="Внутренний отступ баблов: по вертикали"
            />
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Type}
          tone="blue"
          title="Выравнивание текста по умолчанию"
          description="Применяется к новым блокам; у каждого бабла выравнивание можно переключить в его карточке."
          control={
            <SegmentedControl
              value={defaultTextAlign}
              options={TEXT_ALIGN_OPTIONS}
              onChange={setDefaultTextAlign}
              ariaLabel="Выравнивание текста по умолчанию"
            />
          }
        />

        <SettingsCard
          icon={ArrowLeftRight}
          tone="blue"
          title="Переориентировать Free-Text после перевода (класс 2)"
          description={
            <>
              <strong>Выключено (по умолчанию):</strong> рамки Free-Text остаются как были
              найдены.
              <br />
              <strong>Включено:</strong> вытянутая вертикальная рамка после появления перевода
              становится горизонтальной с сохранением площади и центра. Срабатывает только после
              клина страницы.
            </>
          }
          control={
            <ToggleSwitch
              checked={autoReshapeFreeText}
              onChange={setAutoReshapeFreeText}
              label="Переориентировать Free-Text после перевода"
            />
          }
        >
          <div className={`cc-card-extra ${autoReshapeFreeText ? "" : "is-disabled"}`}>
            <SliderField label="Целевые пропорции (ширина / высота)">
              <SliderRow
                value={freeTextAspectRatio}
                display={freeTextAspectRatio.toFixed(2)}
                min={1.0}
                max={3.0}
                step={0.05}
                disabled={!autoReshapeFreeText}
                onChange={setFreeTextAspectRatio}
                ariaLabel="Целевые пропорции Free-Text"
              />
              <PresetButtons
                presets={FREE_TEXT_ASPECT_PRESETS}
                isActive={(v) => Math.abs(freeTextAspectRatio - v) < 0.02}
                onSelect={setFreeTextAspectRatio}
                disabled={!autoReshapeFreeText}
              />
            </SliderField>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={WrapText}
          tone="green"
          title="Слогоразбивка и переносы (дефисы) по умолчанию"
          description={
            <>
              <strong>С переносами:</strong> переносит слова по слогам орфографии при
              необходимости.
              <br />
              <strong>Без переносов:</strong> переносит на новую строку только целые слова без
              дефисов.
              <br />
              <span className="cc-muted">
                При изменении и сохранении режим принудительно применяется ко всем баблам текущей
                главы.
              </span>
            </>
          }
          control={
            <ToggleSwitch
              checked={defaultHyphenation}
              onChange={setDefaultHyphenation}
              label="Слогоразбивка и переносы по умолчанию"
            />
          }
        />

        <SettingsCard
          icon={Quote}
          tone="amber"
          title="Свешивание знаков препинания (hanging punctuation)"
          description={
            <>
              <strong>Включено:</strong> знаки препинания и дефис переноса у краёв строки не
              учитываются при выравнивании по центру — строка центрируется по буквам, а знаки
              выступают за ось.
              <br />
              <strong>Выключено:</strong> строка центрируется целиком вместе со знаками. Для
              отдельной фразы свешивание можно отключить кнопкой со значком кавычек в карточке
              блока.
            </>
          }
          control={
            <ToggleSwitch
              checked={hangingPunctuation}
              onChange={setHangingPunctuation}
              label="Свешивание знаков препинания"
            />
          }
        >
          <div className={`cc-card-extra ${hangingPunctuation ? "" : "is-disabled"}`}>
            <SliderField
              label="Максимум знаков подряд с одного края"
              hint={
                <>
                  Например, при значении <strong>1</strong> в строке «Привет...» за ось выступает
                  только последняя точка, а остальные знаки учитываются при центрировании.
                </>
              }
            >
              <SliderRow
                value={clampHangingPunctuationMaxChars(hangingPunctuationMaxChars)}
                display={String(clampHangingPunctuationMaxChars(hangingPunctuationMaxChars))}
                min={MIN_HANGING_PUNCTUATION_MAX_CHARS}
                max={MAX_HANGING_PUNCTUATION_MAX_CHARS}
                step={1}
                disabled={!hangingPunctuation}
                onChange={(v) => setHangingPunctuationMaxChars(clampHangingPunctuationMaxChars(v))}
                ariaLabel="Максимум знаков подряд для свешивания"
              />
            </SliderField>
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}
