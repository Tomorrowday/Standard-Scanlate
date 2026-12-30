"use client"

// manga_ui/components/control-center/settings-detection-tab.tsx
// Вкладка «Детекция и OCR»: поиск SFX, авто-угол наклона, модель детектора
// с порогом уверенности и модель распознавания текста.

import { RotateCw, Scan, ScanText, Volume2 } from "lucide-react"
import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import {
  PanelHeader,
  SettingsCard,
  SliderField,
  SliderRow,
  SubToggleRow,
  ToggleSwitch,
} from "@/components/control-center/primitives"

export function SettingsDetectionTab({ draft }: { draft: GlobalSettingsDraft }) {
  const {
    showSfx,
    setShowSfx,
    autoAngleBubble,
    setAutoAngleBubble,
    autoAngleThought,
    setAutoAngleThought,
    autoAngleFreeText,
    setAutoAngleFreeText,
    autoAngleSfx,
    setAutoAngleSfx,
    availableDetectors,
    detectorModel,
    setDetectorModel,
    detectConf,
    setDetectConf,
    availableOcrModels,
    ocrModel,
    setOcrModel,
  } = draft

  return (
    <div>
      <PanelHeader
        title="Детекция и OCR"
        description="Поиск баблов и звуковых эффектов, выравнивание наклонного текста и выбор моделей распознавания."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={Volume2}
          tone="amber"
          title="Детектировать звуки (SFX, класс 3)"
          description={
            <>
              <strong>Выключено (по умолчанию):</strong> нейросеть при поиске баблов игнорирует
              звуковые эффекты (они не попадают в разметку, OCR и под автоклин).
              <br />
              <strong>Включено:</strong> находить звуки SFX на скане для их последующего перевода
              и тайпсета.
            </>
          }
          control={
            <ToggleSwitch
              checked={showSfx}
              onChange={setShowSfx}
              label="Детектировать звуки SFX"
            />
          }
        />

        <SettingsCard
          icon={RotateCw}
          tone="accent"
          title="Авто-определение угла наклона текста (при детекции)"
          description={
            <>
              Срабатывает при автодетекте страницы: определяет наклон японского текста, игнорирует
              мелкий наклон <strong>&lt; 5°</strong> и автоматически подгоняет рамку под найденный
              угол. Отдельный переключатель на каждый тип бабла.
            </>
          }
        >
          <div className="cc-card-extra">
            <SubToggleRow
              label="Бабл речи (0)"
              tone="green"
              checked={autoAngleBubble}
              onChange={setAutoAngleBubble}
            />
            <SubToggleRow
              label="Мысли (1)"
              tone="blue"
              checked={autoAngleThought}
              onChange={setAutoAngleThought}
            />
            <SubToggleRow
              label="Текст / Free-Text (2)"
              tone="accent"
              checked={autoAngleFreeText}
              onChange={setAutoAngleFreeText}
            />
            <SubToggleRow
              label="Звук / SFX (3)"
              tone="amber"
              checked={autoAngleSfx}
              onChange={setAutoAngleSfx}
            />
          </div>
        </SettingsCard>

        <SettingsCard
          icon={Scan}
          tone="blue"
          title="Модель детектора (models/detect-bubble)"
          description="Нейросеть YOLO для поиска баблов и текста."
          control={
            <select
              value={detectorModel}
              onChange={(e) => setDetectorModel(e.target.value)}
              className="cc-select"
              aria-label="Модель детектора"
            >
              {Object.entries(availableDetectors).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          }
        >
          <div className="cc-card-extra">
            <SliderField
              label="Порог срабатывания детектора (Confidence)"
              hint="Регулирует чувствительность к мелким звукам и артефактам."
            >
              <SliderRow
                value={detectConf}
                display={detectConf.toFixed(2)}
                min={0.1}
                max={0.8}
                step={0.05}
                onChange={setDetectConf}
                ariaLabel="Порог срабатывания детектора"
              />
            </SliderField>
          </div>
        </SettingsCard>

        <SettingsCard
          icon={ScanText}
          tone="green"
          title="Модель распознавания OCR (models/ocr)"
          description="Нейросеть для чтения текста в баблах. Базовая — Hayai OCR v2.7 Supernova; также доступны MangaOCR, CPT и PaddleOCR-VL."
          control={
            <select
              value={ocrModel}
              onChange={(e) => setOcrModel(e.target.value)}
              className="cc-select"
              aria-label="Модель распознавания OCR"
            >
              {Object.entries(availableOcrModels).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          }
        />
      </div>
    </div>
  )
}
