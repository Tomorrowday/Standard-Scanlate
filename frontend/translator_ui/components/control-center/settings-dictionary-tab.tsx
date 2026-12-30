"use client"

// manga_ui/components/control-center/settings-dictionary-tab.tsx
// Вкладка «Словарь»: локальная японско-русская база и NLP-анализатор.

import type { GlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import { PanelHeader } from "@/components/control-center/primitives"
import { DictionaryStatusCard } from "@/components/control-center/dictionary-status-card"

export function SettingsDictionaryTab({ draft }: { draft: GlobalSettingsDraft }) {
  const { dictNlpMode, setDictNlpMode } = draft

  return (
    <div>
      <PanelHeader
        title="Словарь и NLP"
        description="Локальная японско-русская база для поиска слов, имён и терминов без интернета."
      />

      <div className="cc-stack">
        <DictionaryStatusCard
          dictNlpMode={dictNlpMode}
          onDictNlpModeChange={setDictNlpMode}
        />
      </div>
    </div>
  )
}
