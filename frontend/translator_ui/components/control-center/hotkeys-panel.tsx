"use client"

// manga_ui/components/control-center/hotkeys-panel.tsx
// Вкладка «Горячие клавиши»: поиск, фильтр по категориям, запись комбинаций
// и быстрый выбор шрифта. Категории заданы по действиям, а не по сохранённому
// полю category, поэтому старые пользовательские конфиги остаются на месте.

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import {
  AlertTriangle,
  BoxSelect,
  Eye,
  Languages,
  Layers,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Type,
} from "lucide-react"
import {
  type HotkeyActionId,
  UNASSIGNED_HOTKEY_LABEL,
  createDefaultFontHotkey,
  fontHotkeyActionId,
  formatKeyEvent,
  isFontHotkeyActionId,
} from "@/lib/hotkeys"
import { ensureMangaFontsLoaded, useMangaFonts } from "@/lib/manga-fonts"
import { useHotkeysConfig } from "@/hooks/use-manga-hotkeys"
import { PanelHeader } from "@/components/control-center/primitives"

type HotkeySectionId = "page" | "blocks" | "text" | "clean" | "chapter" | "fonts" | "other"

interface HotkeySectionDef {
  id: HotkeySectionId
  title: string
  description: string
  actions: HotkeyActionId[]
}

const HOTKEY_SECTIONS: HotkeySectionDef[] = [
  {
    id: "page",
    title: "Страница и просмотр",
    description: "Навигация по страницам, режимы оригинала/клина, тайпсет и сохранение.",
    actions: [
      "prevPage",
      "nextPage",
      "savePage",
      "toggleViewMode",
      "toggleTypeset",
      "toggleJapCheck",
    ],
  },
  {
    id: "blocks",
    title: "Блоки и разметка",
    description: "Undo/Redo, OCR, классы баблов, порядок и геометрия рамок.",
    actions: [
      "undoAction",
      "redoAction",
      "ocrBlock",
      "deleteBlock",
      "moveOrderUp",
      "moveOrderDown",
      "setClassBubble",
      "setClassThought",
      "setClassText",
      "setClassSfx",
      "toggleShape",
    ],
  },
  {
    id: "text",
    title: "Текст и оформление",
    description: "Кегль, начертание, цвет, обводка, переносы и деформация текста.",
    actions: [
      "fontSizeUp",
      "fontSizeDown",
      "toggleStroke",
      "toggleHyphenation",
      "toggleBold",
      "toggleItalic",
      "toggleUppercase",
      "toggleTextColor",
      "toggleWarp",
    ],
  },
  {
    id: "clean",
    title: "Очистка и кисть",
    description: "Клин страницы, точечная очистка, размер кисти, инструменты и режимы.",
    actions: [
      "cleanPage",
      "cleanPageLama",
      "spotWhite",
      "spotLama",
      "toggleToolMode",
      "brushSizeUp",
      "brushSizeDown",
      "brushTool",
      "brushEraser",
      "brushModeLama",
      "brushModeWhite",
      "brushModeBlack",
      "brushUnetMask",
    ],
  },
  {
    id: "chapter",
    title: "Глава",
    description: "Пакетные действия с текущей главой: детекция, клин и экспорт.",
    actions: [
      "chapterDetectAll",
      "chapterCleanAll",
      "chapterExportAll",
      "chapterExportJson",
      "chapterImportJson",
    ],
  },
  {
    id: "fonts",
    title: "Шрифты",
    description: "Быстрый выбор шрифта для выделенного блока.",
    actions: [],
  },
]

const FONT_ICONS: Record<Exclude<HotkeySectionId, "fonts" | "other">, typeof Eye> = {
  page: Eye,
  blocks: BoxSelect,
  text: Type,
  clean: Sparkles,
  chapter: Layers,
}

type CategoryFilter = "all" | Exclude<HotkeySectionId, "other">

const CATEGORY_FILTERS: Array<{ id: CategoryFilter; label: string }> = [
  { id: "all", label: "Все" },
  { id: "page", label: "Страница" },
  { id: "blocks", label: "Блоки" },
  { id: "text", label: "Текст" },
  { id: "clean", label: "Очистка" },
  { id: "chapter", label: "Глава" },
  { id: "fonts", label: "Шрифты" },
]

const KNOWN_ACTION_IDS = new Set<string>(HOTKEY_SECTIONS.flatMap((section) => section.actions))

export function HotkeysPanel() {
  const { hotkeys, updateHotkey, resetHotkeys } = useHotkeysConfig()
  const mangaFonts = useMangaFonts()
  const [recordingAction, setRecordingAction] = useState<HotkeyActionId | null>(null)
  const [conflictMessage, setConflictMessage] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>("all")
  const [refreshingFonts, setRefreshingFonts] = useState(false)
  const conflictTimerRef = useRef<number | null>(null)

  const showConflict = useCallback((message: string) => {
    if (conflictTimerRef.current !== null) {
      window.clearTimeout(conflictTimerRef.current)
    }
    setConflictMessage(message)
    conflictTimerRef.current = window.setTimeout(() => {
      setConflictMessage(null)
      conflictTimerRef.current = null
    }, 3500)
  }, [])

  useEffect(() => {
    return () => {
      if (conflictTimerRef.current !== null) {
        window.clearTimeout(conflictTimerRef.current)
      }
    }
  }, [])

  // Запись новой комбинации: перехватываем клавишу в capture-фазе, чтобы
  // она не сработала как действие и не закрыла окно.
  useEffect(() => {
    if (!recordingAction) return
    const handleKey = (e: KeyboardEvent) => {
      e.preventDefault()
      e.stopPropagation()

      if (e.key === "Escape") {
        setRecordingAction(null)
        return
      }

      const formatted = formatKeyEvent(e)
      if (!formatted) return

      const existingConflict = (Object.keys(hotkeys) as HotkeyActionId[]).find((key) => {
        if (key === recordingAction) return false
        const b = hotkeys[key]
        if (!b || !b.code) return false
        return (
          b.code === formatted.code &&
          Boolean(b.ctrl) === formatted.ctrl &&
          Boolean(b.shift) === formatted.shift &&
          Boolean(b.alt) === formatted.alt
        )
      })

      if (existingConflict) {
        showConflict(
          `Клавиша ${formatted.label} переназначена (снята с действия "${hotkeys[existingConflict].name}")`
        )
        updateHotkey(existingConflict, {
          code: "",
          ctrl: false,
          shift: false,
          alt: false,
          label: UNASSIGNED_HOTKEY_LABEL,
        })
      }

      updateHotkey(recordingAction, {
        code: formatted.code,
        ctrl: formatted.ctrl,
        shift: formatted.shift,
        alt: formatted.alt,
        label: formatted.label,
      })

      setRecordingAction(null)
    }

    window.addEventListener("keydown", handleKey, true)
    return () => window.removeEventListener("keydown", handleKey, true)
  }, [recordingAction, hotkeys, updateHotkey, showConflict])

  const fontEntries = useMemo(
    () =>
      mangaFonts.map((font) => {
        const actionId = fontHotkeyActionId(font.id)
        return {
          font,
          actionId,
          binding: hotkeys[actionId] ?? createDefaultFontHotkey(font),
        }
      }),
    [mangaFonts, hotkeys]
  )

  const assignedFontsCount = fontEntries.filter(({ binding }) => Boolean(binding.code)).length

  const unknownActions = useMemo(
    () =>
      (Object.keys(hotkeys) as HotkeyActionId[]).filter(
        (key) => !isFontHotkeyActionId(key) && !KNOWN_ACTION_IDS.has(key)
      ),
    [hotkeys]
  )

  const normalizedQuery = query.trim().toLowerCase()

  const matchesActionQuery = (actionId: HotkeyActionId): boolean => {
    if (!normalizedQuery) return true
    const item = hotkeys[actionId]
    if (!item) return false
    return (
      item.name.toLowerCase().includes(normalizedQuery) ||
      item.label.toLowerCase().includes(normalizedQuery) ||
      actionId.toLowerCase().includes(normalizedQuery)
    )
  }

  const filteredFontEntries = normalizedQuery
    ? fontEntries.filter(
        ({ font, binding }) =>
          font.label.toLowerCase().includes(normalizedQuery) ||
          font.id.toLowerCase().includes(normalizedQuery) ||
          binding.label.toLowerCase().includes(normalizedQuery)
      )
    : fontEntries

  const handleRefreshFonts = async () => {
    if (refreshingFonts) return
    setRefreshingFonts(true)
    try {
      await ensureMangaFontsLoaded(true)
    } finally {
      setRefreshingFonts(false)
    }
  }

  const sectionsToShow = HOTKEY_SECTIONS.filter(
    (section) => categoryFilter === "all" || categoryFilter === section.id
  )

  const hasVisibleContent = sectionsToShow.some((section) => {
    if (section.id === "fonts") return filteredFontEntries.length > 0
    return section.actions.some((actionId) => hotkeys[actionId] && matchesActionQuery(actionId))
  })
  const showOtherSection = unknownActions.length > 0 && categoryFilter === "all"

  return (
    <div>
      <PanelHeader
        title="Горячие клавиши"
        description="Кликните на клавишу, чтобы назначить или переназначить её. «Не задано» — хоткей не назначен."
        actions={
          <button
            type="button"
            onClick={resetHotkeys}
            className="cc-btn cc-btn-sm"
            title="Сбросить все бинды к исходным"
          >
            <RotateCcw size={13} />
            Сбросить всё
          </button>
        }
      />

      {conflictMessage ? (
        <div className="cc-banner-warning" role="status">
          <AlertTriangle size={15} style={{ flex: "none" }} />
          <span>{conflictMessage}</span>
        </div>
      ) : null}

      <div className="cc-hotkeys-toolbar">
        <div className="cc-search">
          <Search size={14} />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск действия, клавиши или шрифта..."
            aria-label="Поиск горячих клавиш"
          />
        </div>
        <div className="cc-chips" role="group" aria-label="Категории горячих клавиш">
          {CATEGORY_FILTERS.map((filter) => (
            <button
              key={filter.id}
              type="button"
              aria-pressed={categoryFilter === filter.id}
              onClick={() => setCategoryFilter(filter.id)}
              className={`cc-chip ${categoryFilter === filter.id ? "is-active" : ""}`}
            >
              {filter.label}
            </button>
          ))}
        </div>
      </div>

      {!hasVisibleContent && !showOtherSection ? (
        <div className="cc-empty">Ничего не найдено. Измените запрос или выберите другую категорию.</div>
      ) : null}

      {sectionsToShow.map((section) => {
        const isFonts = section.id === "fonts"
        const actions = isFonts
          ? []
          : section.actions.filter(
              (actionId) => hotkeys[actionId] && matchesActionQuery(actionId)
            )
        const fonts = isFonts ? filteredFontEntries : []

        if (actions.length === 0 && fonts.length === 0) return null

        const Icon = isFonts ? Languages : FONT_ICONS[section.id as Exclude<HotkeySectionId, "fonts" | "other">]
        const count = isFonts ? fontEntries.length : actions.length

        return (
          <section key={section.id} className="cc-card cc-hotkey-section">
            <div className="cc-hotkey-section-head">
              <div className="cc-hotkey-section-title">
                <span className="cc-card-icon">
                  <Icon size={15} strokeWidth={2} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                    <h3>{section.title}</h3>
                    <span className="cc-hotkey-count">
                      {isFonts ? `${assignedFontsCount}/${count}` : count}
                    </span>
                  </div>
                  <p className="cc-card-desc" style={{ marginTop: 1 }}>
                    {section.description}
                  </p>
                </div>
              </div>
              {isFonts ? (
                <button
                  type="button"
                  onClick={handleRefreshFonts}
                  disabled={refreshingFonts}
                  className="cc-icon-btn"
                  title="Обновить список шрифтов из папки fonts/"
                >
                  <RefreshCw size={14} className={refreshingFonts ? "animate-spin" : ""} />
                </button>
              ) : null}
            </div>

            {isFonts ? (
              <div className="cc-fonts-list" style={{ marginTop: 10 }}>
                <div className="cc-hotkey-grid" style={{ marginTop: 0 }}>
                  {fonts.map(({ font, actionId, binding }) => {
                    const isRec = recordingAction === actionId
                    const assigned = Boolean(binding.code)
                    return (
                      <div key={actionId} className="cc-hotkey-row">
                        <span className="cc-hotkey-name" title={font.label}>
                          {font.label}
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setConflictMessage(null)
                            setRecordingAction(actionId)
                          }}
                          title="Нажмите, чтобы назначить или переназначить клавишу"
                          className={`cc-key-btn ${isRec ? "is-recording" : ""} ${
                            !assigned && !isRec ? "is-unassigned" : ""
                          }`}
                        >
                          {isRec ? "Нажмите..." : assigned ? binding.label : UNASSIGNED_HOTKEY_LABEL}
                        </button>
                      </div>
                    )
                  })}
                </div>
              </div>
            ) : (
              <div className="cc-hotkey-grid">
                {actions.map((actionId) => {
                  const item = hotkeys[actionId]
                  const isRec = recordingAction === actionId
                  const assigned = Boolean(item.code)
                  return (
                    <div key={actionId} className="cc-hotkey-row">
                      <span className="cc-hotkey-name" title={item.name}>
                        {item.name}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setConflictMessage(null)
                          setRecordingAction(actionId)
                        }}
                        title="Нажмите, чтобы назначить или переназначить клавишу"
                        className={`cc-key-btn ${isRec ? "is-recording" : ""} ${
                          !assigned && !isRec ? "is-unassigned" : ""
                        }`}
                      >
                        {isRec ? "Нажмите..." : assigned ? item.label : UNASSIGNED_HOTKEY_LABEL}
                      </button>
                    </div>
                  )
                })}
              </div>
            )}
          </section>
        )
      })}

      {showOtherSection ? (
        <section className="cc-card cc-hotkey-section">
          <div className="cc-hotkey-section-head">
            <div className="cc-hotkey-section-title">
              <div>
                <h3>Прочее</h3>
                <p className="cc-card-desc" style={{ marginTop: 1 }}>
                  Дополнительные действия из сохранённой раскладки.
                </p>
              </div>
            </div>
          </div>
          <div className="cc-hotkey-grid">
            {unknownActions
              .filter((actionId) => matchesActionQuery(actionId))
              .map((actionId) => {
                const item = hotkeys[actionId]
                const isRec = recordingAction === actionId
                const assigned = Boolean(item?.code)
                if (!item) return null
                return (
                  <div key={actionId} className="cc-hotkey-row">
                    <span className="cc-hotkey-name" title={item.name}>
                      {item.name || actionId}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setConflictMessage(null)
                        setRecordingAction(actionId)
                      }}
                      title="Нажмите, чтобы назначить или переназначить клавишу"
                      className={`cc-key-btn ${isRec ? "is-recording" : ""} ${
                        !assigned && !isRec ? "is-unassigned" : ""
                      }`}
                    >
                      {isRec ? "Нажмите..." : assigned ? item.label : UNASSIGNED_HOTKEY_LABEL}
                    </button>
                  </div>
                )
              })}
          </div>
        </section>
      ) : null}
    </div>
  )
}
