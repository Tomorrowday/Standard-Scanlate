"use client"

// manga_ui/components/control-center/control-center-modal.tsx
// Единое окно «Центр управления»: настройки (по логичным вкладкам),
// статистика и горячие клавиши — в одном новом интерфейсе.
// Кнопки шапки переводчика открывают окно сразу на нужной вкладке.

import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import {
  BarChart3,
  BookOpenCheck,
  Check,
  CircleDot,
  FileImage,
  Keyboard,
  Languages,
  Loader2,
  Save,
  ScanText,
  Sliders,
  Sparkles,
  Type,
  X,
  type LucideIcon,
} from "lucide-react"
import type { TitleSettings } from "@/lib/types"
import { openUiLayer } from "@/lib/ui-layer-store"
import { useGlobalSettingsDraft } from "@/components/control-center/use-global-settings-draft"
import { SettingsBubbleTab } from "@/components/control-center/settings-bubble-tab"
import { SettingsTextTab } from "@/components/control-center/settings-text-tab"
import { SettingsDetectionTab } from "@/components/control-center/settings-detection-tab"
import { SettingsCleaningTab } from "@/components/control-center/settings-cleaning-tab"
import { SettingsFontsTab } from "@/components/control-center/settings-fonts-tab"
import { SettingsDictionaryTab } from "@/components/control-center/settings-dictionary-tab"
import { SettingsExportTab } from "@/components/control-center/settings-export-tab"
import { StatisticsPanel } from "@/components/control-center/statistics-panel"
import { HotkeysPanel } from "@/components/control-center/hotkeys-panel"

export type ControlCenterEntryTab = "settings" | "statistics" | "hotkeys"

type ControlCenterTab =
  | "bubble"
  | "text"
  | "detection"
  | "cleaning"
  | "fonts"
  | "dictionary"
  | "export"
  | "statistics"
  | "hotkeys"

const SETTINGS_TABS: ControlCenterTab[] = [
  "bubble",
  "text",
  "detection",
  "cleaning",
  "fonts",
  "dictionary",
  "export",
]

interface NavItem {
  id: ControlCenterTab
  label: string
  icon: LucideIcon
}

const SETTINGS_NAV: NavItem[] = [
  { id: "bubble", label: "Баблы и вёрстка", icon: CircleDot },
  { id: "text", label: "Текст и стиль", icon: Type },
  { id: "detection", label: "Детекция и OCR", icon: ScanText },
  { id: "cleaning", label: "Очистка и кисть", icon: Sparkles },
  { id: "fonts", label: "Шрифты", icon: Languages },
  { id: "dictionary", label: "Словарь и NLP", icon: BookOpenCheck },
  { id: "export", label: "Экспорт", icon: FileImage },
]

const TOOLS_NAV: NavItem[] = [
  { id: "statistics", label: "Статистика", icon: BarChart3 },
  { id: "hotkeys", label: "Горячие клавиши", icon: Keyboard },
]

function resolveInitialTab(entry: ControlCenterEntryTab): ControlCenterTab {
  if (entry === "statistics") return "statistics"
  if (entry === "hotkeys") return "hotkeys"
  return "bubble"
}

export interface ControlCenterModalProps {
  initialTab?: ControlCenterEntryTab
  onClose: () => void
  onSettingsUpdated?: (newSettings: Partial<TitleSettings>) => void | Promise<void>
  currentChapterId?: number | null
}

export function ControlCenterModal({
  initialTab = "settings",
  onClose,
  onSettingsUpdated,
  currentChapterId,
}: ControlCenterModalProps) {
  const [mounted, setMounted] = useState(false)
  const [activeTab, setActiveTab] = useState<ControlCenterTab>(() =>
    resolveInitialTab(initialTab)
  )

  // Пока окно открыто, глобальные хоткеи страницы не должны срабатывать.
  useEffect(() => openUiLayer(), [])

  const draft = useGlobalSettingsDraft(onSettingsUpdated)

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

  if (!mounted) return null

  const isSettingsTab = SETTINGS_TABS.includes(activeTab)

  const renderNavItem = (item: NavItem) => {
    const Icon = item.icon
    const active = activeTab === item.id
    return (
      <button
        key={item.id}
        type="button"
        onClick={() => setActiveTab(item.id)}
        className={`cc-nav-item ${active ? "is-active" : ""}`}
        aria-current={active ? "page" : undefined}
      >
        <Icon size={16} strokeWidth={2} />
        <span>{item.label}</span>
      </button>
    )
  }

  const renderContent = () => {
    if (isSettingsTab && draft.loading) {
      return (
        <div className="cc-loading">
          <Loader2 size={20} className="animate-spin" />
          Загрузка глобальных настроек...
        </div>
      )
    }

    switch (activeTab) {
      case "bubble":
        return <SettingsBubbleTab draft={draft} />
      case "text":
        return <SettingsTextTab draft={draft} />
      case "detection":
        return <SettingsDetectionTab draft={draft} />
      case "cleaning":
        return <SettingsCleaningTab draft={draft} />
      case "fonts":
        return <SettingsFontsTab draft={draft} />
      case "dictionary":
        return <SettingsDictionaryTab draft={draft} />
      case "export":
        return <SettingsExportTab draft={draft} />
      case "statistics":
        return <StatisticsPanel currentChapterId={currentChapterId} />
      case "hotkeys":
        return <HotkeysPanel />
    }
  }

  return createPortal(
    <div
      className="cc-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className="cc-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Центр управления"
      >
        <header className="cc-header">
          <div className="cc-brand">
            <span className="cc-brand-mark" aria-hidden="true">
              <Sliders size={20} strokeWidth={2.2} />
            </span>
            <div style={{ minWidth: 0 }}>
              <h2 className="cc-title">Центр управления</h2>
              <div className="cc-subtitle">
                Глобальные настройки, статистика и горячие клавиши переводчика
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="cc-icon-btn"
            title="Закрыть (Esc)"
            aria-label="Закрыть"
          >
            <X size={19} />
          </button>
        </header>

        <div className="cc-layout">
          <nav className="cc-nav" aria-label="Разделы центра управления">
            <div className="cc-nav-group">Настройки</div>
            {SETTINGS_NAV.map(renderNavItem)}
            <div className="cc-nav-group">Инструменты</div>
            {TOOLS_NAV.map(renderNavItem)}
          </nav>

          <section className="cc-content">
            <div className="cc-scroll">{renderContent()}</div>
          </section>
        </div>

        <footer className="cc-footer">
          {isSettingsTab ? (
            <>
              <span className="cc-footer-note">
                Глобальные настройки действуют на всё приложение
              </span>
              <div className="cc-footer-actions">
                <button type="button" onClick={onClose} className="cc-btn cc-btn-ghost">
                  Отмена
                </button>
                <button
                  type="button"
                  onClick={draft.save}
                  disabled={draft.isSaving || draft.loading}
                  className={`cc-btn cc-btn-primary ${draft.savedSuccess ? "is-success" : ""}`}
                >
                  {draft.isSaving ? (
                    <Loader2 size={15} className="animate-spin" />
                  ) : draft.savedSuccess ? (
                    <Check size={15} />
                  ) : (
                    <Save size={15} />
                  )}
                  {draft.savedSuccess ? "Сохранено!" : "Сохранить"}
                </button>
              </div>
            </>
          ) : activeTab === "statistics" ? (
            <>
              <span className="cc-footer-note">
                Данные по всем тайтлам и главам • обновляются кнопкой «Обновить»
              </span>
              <div className="cc-footer-actions">
                <button type="button" onClick={onClose} className="cc-btn">
                  Закрыть
                </button>
              </div>
            </>
          ) : (
            <>
              <span className="cc-footer-note">
                Нажмите Esc для отмены записи или закрытия окна
              </span>
              <div className="cc-footer-actions">
                <button type="button" onClick={onClose} className="cc-btn cc-btn-primary">
                  <Check size={15} />
                  Готово
                </button>
              </div>
            </>
          )}
        </footer>
      </div>
    </div>,
    document.body
  )
}
