"use client"

// manga_ui/components/control-center/settings-cleaning-tab.tsx
// Вкладка «Очистка и кисть»: Downscale, метод умного клина по классам,
// история отмены, модель клинера и параметры маски кисти.

import { Brush, History, Layers, Sparkles } from "lucide-react"
import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import {
  CleanMethodRow,
  PanelHeader,
  PresetButtons,
  SettingsCard,
  SliderField,
  SliderRow,
  ToggleSwitch,
} from "@/components/control-center/primitives"

const UNDO_PRESETS = [0, 3, 5, 10, 20].map((value) => ({ label: String(value), value }))
const BRUSH_SIZES = [512, 640, 768, 896, 1024]

export function SettingsCleaningTab({ draft }: { draft: GlobalSettingsDraft }) {
  const {
    lamaDownscale,
    setLamaDownscale,
    cleanLamaBubble,
    setCleanLamaBubble,
    cleanLamaThought,
    setCleanLamaThought,
    cleanLamaFreeText,
    setCleanLamaFreeText,
    cleanLamaSfx,
    setCleanLamaSfx,
    cleanUndoSteps,
    setCleanUndoSteps,
    availableCleaners,
    cleanModel,
    setCleanModel,
    availableBrushModels,
    brushModel,
    setBrushModel,
    brushThreshold,
    setBrushThreshold,
    brushExtraDilate,
    setBrushExtraDilate,
    brushMaxSide,
    setBrushMaxSide,
  } = draft

  const clampedUndoSteps = Math.max(0, Math.min(20, Math.round(cleanUndoSteps)))

  return (
    <div>
      <PanelHeader
        title="Очистка и кисть"
        description="Как удаляется исходный текст: умный клин по типам баблов, LaMa, маска кисти и глубина отмены."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={Layers}
          tone="amber"
          title="Сжатие картинок перед клином (Downscale)"
          description={
            <>
              <strong>Выключено (по умолчанию):</strong> 100% оригинальное разрешение и чёткость.
              Скринтоны и арт не размываются.
              <br />
              <strong>Включено:</strong> сжимает огромные сканы (выше 2048px) перед отправкой в
              нейросеть для экономии VRAM.
            </>
          }
          control={
            <ToggleSwitch
              checked={lamaDownscale}
              onChange={setLamaDownscale}
              label="Сжатие картинок перед клином"
            />
          }
        />

        <SettingsCard
          icon={Sparkles}
          tone="accent"
          title="Метод клина в умном режиме (Smart Clean)"
          description={
            <>
              Задаёт метод клина для каждого типа бабла в умном режиме (Auto).{" "}
              <strong>White</strong> — заливка белым, <strong>LaMa</strong> — inpainting. Ручные
              режимы (White / LaMa) по-прежнему клинят всю страницу выбранным методом.
            </>
          }
        >
          <div className="cc-card-extra">
            <CleanMethodRow
              label="Бабл речи (0)"
              tone="green"
              useLama={cleanLamaBubble}
              onToggle={setCleanLamaBubble}
            />
            <CleanMethodRow
              label="Мысли (1)"
              tone="blue"
              useLama={cleanLamaThought}
              onToggle={setCleanLamaThought}
            />
            <CleanMethodRow
              label="Текст / Free-Text (2)"
              tone="accent"
              useLama={cleanLamaFreeText}
              onToggle={setCleanLamaFreeText}
            />
            <CleanMethodRow
              label="Звук / SFX (3)"
              tone="amber"
              useLama={cleanLamaSfx}
              onToggle={setCleanLamaSfx}
            />
          </div>
        </SettingsCard>

        <SettingsCard
          icon={History}
          tone="amber"
          title="Шагов отмены клина (Ctrl+Z)"
          description={
            <>
              Сколько последних шагов клина (авто, точечный, кисть) можно откатить по Ctrl+Z.
              История хранится только в оперативной памяти и очищается при переходе на другую
              страницу. <strong>0</strong> — отключить отмену клина.
            </>
          }
        >
          <div className="cc-card-extra">
            <SliderField label="Глубина истории">
              <SliderRow
                value={clampedUndoSteps}
                display={String(clampedUndoSteps)}
                min={0}
                max={20}
                step={1}
                onChange={setCleanUndoSteps}
                ariaLabel="Количество шагов отмены клина"
              />
              <PresetButtons
                presets={UNDO_PRESETS}
                isActive={(v) => clampedUndoSteps === v}
                onSelect={setCleanUndoSteps}
              />
            </SliderField>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Sparkles}
          tone="blue"
          title="Модель клина (models/clean-lama)"
          description="Нейросеть Inpainting для удаления звуков и фона."
          control={
            <select
              value={cleanModel}
              onChange={(e) => setCleanModel(e.target.value)}
              className="cc-select"
              aria-label="Модель клина"
            >
              {Object.entries(availableCleaners).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          }
        />

        <SettingsCard
          icon={Brush}
          tone="green"
          title="Модель мазка текста (models/brush)"
          description={
            <>
              U-Net строит маску для Free-Text (класс 2) и для ручного режима LaMa у любого типа
              бабла. Метод клина в умном режиме (White или LaMa) для каждого класса задаётся выше.
            </>
          }
          control={
            <select
              value={brushModel}
              onChange={(e) => setBrushModel(e.target.value)}
              className="cc-select"
              aria-label="Модель мазка текста"
            >
              {Object.entries(availableBrushModels).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          }
        >
          <div className="cc-card-extra">
            <SliderField
              label="Порог маски"
              hint="Ниже — чаще срабатывает, выше — консервативнее."
            >
              <SliderRow
                value={brushThreshold}
                display={brushThreshold.toFixed(2)}
                min={0.2}
                max={0.8}
                step={0.05}
                onChange={setBrushThreshold}
                ariaLabel="Порог маски кисти"
              />
            </SliderField>

            <SliderField
              label="Расширение маски (px)"
              hint="0 — как предсказала сеть, минус — эрозия."
            >
              <SliderRow
                value={brushExtraDilate}
                display={brushExtraDilate > 0 ? `+${brushExtraDilate}` : String(brushExtraDilate)}
                min={-4}
                max={8}
                step={1}
                onChange={setBrushExtraDilate}
                ariaLabel="Расширение маски"
              />
            </SliderField>

            <SliderField
              label="Размер входа"
              hint="Должен совпадать с imgsz обучения модели."
            >
              <select
                value={brushMaxSide}
                onChange={(e) => setBrushMaxSide(parseInt(e.target.value, 10))}
                className="cc-select"
                style={{ maxWidth: "none" }}
                aria-label="Размер входа модели кисти"
              >
                {BRUSH_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </SliderField>
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}
