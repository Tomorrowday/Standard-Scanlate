"use client"

// manga_ui/components/control-center/settings-export-tab.tsx
// Вкладка «Экспорт»: формат сохранения готовых страниц в папку translated.

import { FileImage } from "lucide-react"
import type { ExportFormat } from "@/lib/types"
import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import {
  PanelHeader,
  SegmentedControl,
  SettingsCard,
} from "@/components/control-center/primitives"

const EXPORT_FORMAT_OPTIONS: Array<{ value: ExportFormat; label: string }> = [
  { value: "png", label: "PNG" },
  { value: "webp", label: "WebP" },
  { value: "avif", label: "AVIF" },
]

const EXPORT_FORMAT_DETAILS: Record<ExportFormat, string> = {
  png: "PNG — сжатие без потерь и максимальное качество. Подходит для исходников и дальнейшей склейки.",
  webp: "WebP — заметно меньше размер при сжатии без видимой потери качества. Хороший баланс для готовых глав.",
  avif: "AVIF — максимальное сжатие и самый маленький размер файла; кодирование занимает больше времени.",
}

export function SettingsExportTab({ draft }: { draft: GlobalSettingsDraft }) {
  const { exportFormat, setExportFormat } = draft
  const selectedLabel =
    EXPORT_FORMAT_OPTIONS.find((option) => option.value === exportFormat)?.label ?? "PNG"

  return (
    <div>
      <PanelHeader
        title="Экспорт"
        description="В каком формате запечённые страницы сохраняются в папку translated."
      />

      <div className="cc-stack">
        <SettingsCard
          icon={FileImage}
          tone="blue"
          title="Формат экспорта готовых страниц (Export Format)"
          description={
            <>
              <strong>PNG</strong> — без потерь, максимальный размер.{" "}
              <strong>WebP</strong> — сжатие без видимой потери качества.{" "}
              <strong>AVIF</strong> — максимальное сжатие.
            </>
          }
          control={
            <SegmentedControl
              value={exportFormat}
              options={EXPORT_FORMAT_OPTIONS}
              onChange={setExportFormat}
              ariaLabel="Формат экспорта готовых страниц"
            />
          }
        >
          <div className="cc-card-extra">
            <div className="cc-dict-meta" style={{ marginTop: 0 }}>
              <span className="cc-pill is-blue">Текущий формат: {selectedLabel}</span>
              <span>{EXPORT_FORMAT_DETAILS[exportFormat]}</span>
            </div>
          </div>
        </SettingsCard>
      </div>
    </div>
  )
}
