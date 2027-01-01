"use client"

// manga_ui/components/manga-translator.tsx
/**
 * Корневой компонент-оркестратор рабочего пространства Manga Translator.
 *
 *
 * Управляемые стейты:
 * - currentPage, chapterPages, viewMode ('original' | 'clean'), cleanCacheBuster
 * - panelWidth (изменяемый сплиттером размер правой панели), isResizing
 * - globalSettings (настройки моделей, формы бабла, шрифтов, LaMa)
 * - titleFontSize (базовый кегль текущего тайтла)
 * - модальные окна: hotkeysModal, settingsModal
 *
 */

import { useState, useCallback, useMemo, useEffect, useRef } from "react"
import type { PageItem, ProjectTree, TextBlock, TitleSettings } from "@/lib/types"
import { ImageViewer, type BrushAutoMaskRequest } from "@/components/image-viewer"
import type {
  BrushMode,
  BrushPaintTool,
  BrushWorkflow,
} from "@/hooks/use-brush-tool"
import { Sidebar } from "@/components/sidebar"
import { BatchChapterActions, type BatchAction } from "@/components/batch-chapter-actions"
import { TranslatorHeader } from "@/components/translator-header"
import { TranslationToolbar } from "@/components/translation-toolbar"
import { TextBlocksList } from "@/components/text-blocks-list"
import {
  ControlCenterModal,
  type ControlCenterEntryTab,
} from "@/components/control-center/control-center-modal"
import { UiFeedbackHost } from "@/components/ui-feedback-host"
import {
  applyChapterFontSize,
  applyChapterHyphenation,
  resetChapterFontSize,
  getPageImageUrl,
  getPageCleanImageUrl,
  preloadAllModels,
  unloadAllModels,
  runBrushUnetMask,
} from "@/lib/api"
import { selectLamaCleanBlocks } from "@/lib/auto-mask"
import { confirmAction, notifyError, notifyInfo, notifySuccess, notifyWarning } from "@/lib/ui-feedback"
import { useMangaFonts } from "@/lib/manga-fonts"
import { useMangaHotkeys } from "@/hooks/use-manga-hotkeys"
import { usePageBlocks } from "@/hooks/use-page-blocks"
import { usePagePipelines } from "@/hooks/use-page-pipelines"
import { usePanelResize } from "@/hooks/use-panel-resize"
import { usePageNavigation } from "@/hooks/use-page-navigation"
import { useMangaSettings } from "@/hooks/use-manga-settings"
import { useMangaPageState } from "@/hooks/use-manga-page-state"
import { usePageActions } from "@/hooks/use-page-actions"
import { useBatchChapterActions } from "@/hooks/use-batch-chapter-actions"
import { useUiLayerOpen } from "@/lib/ui-layer-store"
import { useUnsavedGuard } from "@/hooks/use-unsaved-guard"
import { DEFAULT_STROKE_WIDTH } from "@/lib/typeset/stroke"
import { DEFAULT_LINE_HEIGHT_RATIO } from "@/lib/typeset/line-height"
import {
  DEFAULT_BUBBLE_PADDING_BASE,
} from "@/lib/typeset/layout/bubble-padding"
import { setBubblePaddingSettings } from "@/lib/typeset/bubble-padding-settings"
import { setHangingPunctuationSettings } from "@/lib/typeset/hanging-punctuation-settings"
import { setLineHeightSettings } from "@/lib/typeset/line-height-settings"
import { setKerningSettings } from "@/lib/typeset/kerning-settings"
import { setTextAntialiasingSettings } from "@/lib/typeset/text-antialiasing-settings"

export interface MangaTranslatorProps {}

export function MangaTranslator(_props: MangaTranslatorProps) {
  // Загружаем реестр шрифтов из папки fonts/ (шрифты регистрируются в FontFace).
  useMangaFonts()
  const [currentPage, setCurrentPage] = useState<PageItem | null>(null)
  const [chapterPages, setChapterPages] = useState<PageItem[]>([])
  const [viewMode, setViewMode] = useState<"original" | "clean">("original")
  const [cleanCacheBuster, setCleanCacheBuster] = useState<number>(Date.now())
  const [showTypeset, setShowTypeset] = useState(false)
  const [showJapOverlay, setShowJapOverlay] = useState(false)
  const [brushSize, setBrushSize] = useState<number>(32)
  const [brushMode, setBrushMode] = useState<BrushMode>("lama")
  // «Сразу» — мазок сразу уходит на очистку; «Маска» — копим область,
  // правим ластиком и отправляем всё одной кнопкой.
  const [brushWorkflow, setBrushWorkflow] = useState<BrushWorkflow>("instant")
  const [brushTool, setBrushTool] = useState<BrushPaintTool>("brush")
  // Счётчик принудительного сброса накопленной маски во вьювере.
  const [brushMaskResetKey, setBrushMaskResetKey] = useState(0)
  const hasBrushDraftRef = useRef(false)
  // Активный инструмент вьювера: рамка бабла или кисть ретуши. Живёт здесь,
  // чтобы переключаться и кнопкой в шапке, и глобальным хоткеем (V).
  const [activeTool, setActiveTool] = useState<"box" | "brush">("box")
  // Режим деформации текста (Photoshop-like Warp) для выделенного блока.
  const [warpMode, setWarpMode] = useState(false)
  const [sidebarRefreshTrigger, setSidebarRefreshTrigger] = useState(0)

  // Единое окно «Центр управления»: открывается сразу на нужной вкладке.
  const [controlCenterTab, setControlCenterTab] = useState<ControlCenterEntryTab | null>(null)

  // Полноэкранный режим вьювера. Нативный Fullscreen API разворачивает весь
  // документ редактора (включая модалки/уведомления), а layout-флаг скрывает
  // окружающие панели. Если браузер запретил fullscreen, остаётся fallback
  // «во всё окно» внутри приложения.
  const [isFullscreen, setIsFullscreen] = useState(false)
  const nativeFullscreenRef = useRef(false)
  useEffect(() => {
    const handleFullscreenChange = () => {
      if (document.fullscreenElement) {
        nativeFullscreenRef.current = true
        setIsFullscreen(true)
      } else if (nativeFullscreenRef.current) {
        nativeFullscreenRef.current = false
        setIsFullscreen(false)
      }
    }
    document.addEventListener("fullscreenchange", handleFullscreenChange)
    return () => document.removeEventListener("fullscreenchange", handleFullscreenChange)
  }, [])

  // Fallback-режим без нативного fullscreen выходим по Esc вручную.
  useEffect(() => {
    if (!isFullscreen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || nativeFullscreenRef.current) return
      setIsFullscreen(false)
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [isFullscreen])

  const handleToggleFullscreen = useCallback(() => {
    if (isFullscreen) {
      nativeFullscreenRef.current = false
      setIsFullscreen(false)
      if (document.fullscreenElement) {
        void document.exitFullscreen().catch(() => {})
      }
      return
    }

    setIsFullscreen(true)
    const root = document.documentElement
    if (typeof root.requestFullscreen === "function") {
      void root
        .requestFullscreen()
        .then(() => {
          nativeFullscreenRef.current = true
        })
        .catch(() => {
          nativeFullscreenRef.current = false
        })
    }
  }, [isFullscreen])

  // Прогрев моделей в VRAM/RAM (кнопка в шапке)
  const [isPreloadingModels, setIsPreloadingModels] = useState(false)
  const [preloadMessage, setPreloadMessage] = useState<string | null>(null)

  const handlePreloadModels = useCallback(async () => {
    if (isPreloadingModels) return
    setIsPreloadingModels(true)
    setPreloadMessage(null)
    try {
      const res = await preloadAllModels()
      const errors = res?.errors || {}
      if (!res?.success) {
        console.warn("Часть моделей не загрузилась:", errors)
        setPreloadMessage("Ошибка загрузки")
      } else {
        setPreloadMessage("Модели загружены")
      }
    } catch (err) {
      console.warn("Не удалось прогреть модели:", err)
      setPreloadMessage("Ошибка загрузки")
    } finally {
      setIsPreloadingModels(false)
      setTimeout(() => setPreloadMessage(null), 2500)
    }
  }, [isPreloadingModels])

  // Полная выгрузка моделей из VRAM/RAM (кнопка в шапке)
  const [isUnloadingModels, setIsUnloadingModels] = useState(false)
  const [unloadMessage, setUnloadMessage] = useState<string | null>(null)

  const handleUnloadModels = useCallback(async () => {
    if (isUnloadingModels) return
    setIsUnloadingModels(true)
    setUnloadMessage(null)
    try {
      const res = await unloadAllModels()
      if (!res?.success) throw new Error(res?.error || "Ошибка выгрузки")
      const freed = res.freed_mb ?? 0
      setUnloadMessage(freed > 0 ? `Освобождено: ${Math.round(freed)} МБ` : "Память очищена")
    } catch (err) {
      console.warn("Не удалось выгрузить модели:", err)
      setUnloadMessage("Ошибка очистки")
    } finally {
      setIsUnloadingModels(false)
      setTimeout(() => setUnloadMessage(null), 2500)
    }
  }, [isUnloadingModels])

  const currentChapterId = currentPage?.chapter_id || chapterPages[0]?.chapter_id || null

  // U-Net-маска по всем блокам, у которых в Smart Clean выбран LaMa.
  const [autoMaskRequest, setAutoMaskRequest] = useState<BrushAutoMaskRequest | null>(null)
  const [isAutoMaskProcessing, setIsAutoMaskProcessing] = useState(false)
  const autoMaskBusyRef = useRef(false)
  const autoMaskSeqRef = useRef(0)
  const autoMaskEligibleRef = useRef<TextBlock[]>([])
  // Текущий список нужен и в hotkey-колбэке без переподписки; ref обновляется ниже.

  const { panelWidth, isResizing, startResizing } = usePanelResize()
  const settings = useMangaSettings()
  const pageState = useMangaPageState({
    setCurrentPage,
    setChapterPages,
    setViewMode,
    setCleanCacheBuster,
    currentPageId: currentPage?.id ?? null,
  })

  const handleBrushDraftChange = useCallback((hasDraft: boolean) => {
    hasBrushDraftRef.current = hasDraft
  }, [])

  const discardBrushDraft = useCallback(() => {
    hasBrushDraftRef.current = false
    setBrushMaskResetKey((prev) => prev + 1)
  }, [])

  const confirmDiscardBrushDraft = useCallback(
    async (message = "Нанесённая маска ещё не применена. Сбросить её?") => {
      if (!hasBrushDraftRef.current) return true
      const ok = await confirmAction({
        title: "Неприменённая маска",
        message,
        confirmLabel: "Сбросить маску",
        cancelLabel: "Остаться",
        tone: "danger",
      })
      if (ok) discardBrushDraft()
      return ok
    },
    [discardBrushDraft]
  )

  // Глобальные настройки с базовым кеглем текущего тайтла. useMemo сохраняет
  // ссылочную стабильность, иначе React.memo карточек не работает.
  const globalSettings = useMemo(
    () => ({
      ...settings.globalSettings,
      default_font_size: settings.titleFontSize,
      auto_font_scale_with_base: settings.autoFontScaleWithBase,
    }),
    [settings.globalSettings, settings.titleFontSize, settings.autoFontScaleWithBase]
  )

  useEffect(() => {
    setBubblePaddingSettings(
      settings.globalSettings.bubble_padding_x ?? DEFAULT_BUBBLE_PADDING_BASE,
      settings.globalSettings.bubble_padding_y ?? DEFAULT_BUBBLE_PADDING_BASE
    )
  }, [
    settings.globalSettings.bubble_padding_x,
    settings.globalSettings.bubble_padding_y,
  ])

  useEffect(() => {
    setHangingPunctuationSettings(
      settings.globalSettings.hanging_punctuation,
      settings.globalSettings.hanging_punctuation_max_chars
    )
  }, [
    settings.globalSettings.hanging_punctuation,
    settings.globalSettings.hanging_punctuation_max_chars,
  ])

  useEffect(() => {
    setTextAntialiasingSettings(settings.globalSettings.text_antialiasing)
  }, [settings.globalSettings.text_antialiasing])

  useEffect(() => {
    setLineHeightSettings(
      settings.globalSettings.line_height ?? DEFAULT_LINE_HEIGHT_RATIO
    )
  }, [settings.globalSettings.line_height])

  useEffect(() => {
    setKerningSettings(
      settings.globalSettings.kerning_mode ?? "optical",
      settings.globalSettings.kerning_metric_below ?? {}
    )
  }, [
    settings.globalSettings.kerning_mode,
    settings.globalSettings.kerning_metric_below,
  ])

  const blocks = usePageBlocks(
    currentPage,
    globalSettings,
    pageState.handlePageStatusUpdate,
    pageState.refreshSpeakersList
  )

  useUnsavedGuard({
    isDirtyRef: blocks.isDirtyRef,
    currentPageRef: blocks.currentPageRef,
    textBlocksRef: blocks.textBlocksRef,
  })

  const pipelines = usePagePipelines({
    currentPage,
    setCurrentPage,
    textBlocks: blocks.textBlocks,
    setTextBlocks: blocks.setTextBlocks,
    textBlocksRef: blocks.textBlocksRef,
    globalSettings,
    setSelectedId: blocks.setSelectedId,
    saveBlocks: blocks.saveBlocks,
    saveBlocksExplicit: blocks.saveBlocksExplicit,
    markDirty: blocks.markDirty,
    isCurrentPage: blocks.isCurrentPage,
    applyBlocksForPage: blocks.applyBlocksForPage,
    recordCleanAction: blocks.recordCleanAction,
    discardLastSnapshot: blocks.discardLastSnapshot,
    onPageStatusUpdate: pageState.handlePageStatusUpdate,
    setShowTypeset,
    setViewMode,
    cleanCacheBuster,
  })

  const navigation = usePageNavigation({
    currentPage,
    chapterPages,
    setCurrentPage,
    setChapterPages,
    setCurrentTitleId: settings.setCurrentTitleId,
    setTitleFontSize: settings.setTitleFontSize,
    setAutoFontScaleWithBase: settings.setAutoFontScaleWithBase,
    setIsDetecting: pipelines.setIsDetecting,
    setViewMode,
    setCleanCacheBuster,
    globalSettings,
    saveBlocksExplicit: blocks.saveBlocksExplicit,
    isDirtyRef: blocks.isDirtyRef,
    textBlocksRef: blocks.textBlocksRef,
    clearBlocks: blocks.clearBlocks,
    setNewPageBlocks: blocks.setNewPageBlocks,
    setSelectedId: blocks.setSelectedId,
    onPageStatusUpdate: pageState.handlePageStatusUpdate,
    onRefreshSpeakers: pageState.refreshSpeakersList,
    beforePageChange: () =>
      confirmDiscardBrushDraft(
        "Нанесённая маска ещё не применена и будет потеряна при переходе на другую страницу. Сбросить её?"
      ),
  })

  const actions = usePageActions({
    currentPage,
    globalSettings,
    selectedId: blocks.selectedId,
    textBlocksRef: blocks.textBlocksRef,
    isCurrentPage: blocks.isCurrentPage,
    updateBlock: blocks.updateBlock,
    setViewMode,
    setCleanCacheBuster,
    setShowTypeset,
    setShowJapOverlay,
    setBrushSize,
    recordCleanAction: blocks.recordCleanAction,
    discardLastSnapshot: blocks.discardLastSnapshot,
    handlePageStatusUpdate: pageState.handlePageStatusUpdate,
  })

  const autoMaskEligibleBlocks = useMemo(
    () => selectLamaCleanBlocks(blocks.textBlocks, settings.globalSettings),
    [blocks.textBlocks, settings.globalSettings]
  )
  autoMaskEligibleRef.current = autoMaskEligibleBlocks

  const handleAutoMaskHandled = useCallback((id: number) => {
    setAutoMaskRequest((prev) => (prev && prev.id === id ? null : prev))
  }, [])

  const handleAutoMask = useCallback(async () => {
    if (!currentPage || autoMaskBusyRef.current) return
    const eligible = autoMaskEligibleRef.current
    if (eligible.length === 0) {
      notifyWarning("Нет блоков, у которых в Smart Clean выбран метод клина LaMa")
      return
    }
    const targetPageId = currentPage.id
    const payload = eligible.map((block) => ({
      x: block.x,
      y: block.y,
      width: block.width,
      height: block.height,
      rotation: block.rotation || 0,
    }))

    // Сначала переключаем просмотр на Cleaned (пока маска ещё не добавлена):
    // U-Net считает маску по тому же источнику, к которому применится кисть.
    if (currentPage.clean_path && viewMode !== "clean" && !hasBrushDraftRef.current) {
      actions.handleToggleViewMode()
    }

    autoMaskBusyRef.current = true
    setIsAutoMaskProcessing(true)
    try {
      const res = await runBrushUnetMask(targetPageId, payload)
      if (!blocks.isCurrentPage(targetPageId)) return

      setActiveTool("brush")
      setBrushWorkflow("deferred")
      setBrushMode("lama")

      if (res.success && !res.empty && res.mask_base64 && res.mask_rect) {
        const id = ++autoMaskSeqRef.current
        setAutoMaskRequest({
          id,
          pageId: targetPageId,
          maskBase64: res.mask_base64,
          maskRect: res.mask_rect,
        })
        notifySuccess(
          `Маска U-Net построена (блоков: ${res.blocks_total ?? payload.length}). Поправьте кистью/ластиком и примените.`
        )
      } else {
        notifyWarning("U-Net не нашла текст в выбранных блоках")
      }
    } catch (e) {
      console.error("Ошибка U-Net-маски:", e)
      if (blocks.isCurrentPage(targetPageId)) {
        notifyError("Ошибка U-Net-маски: " + String(e))
      }
    } finally {
      autoMaskBusyRef.current = false
      setIsAutoMaskProcessing(false)
    }
  }, [currentPage, viewMode, actions, blocks.isCurrentPage])

  // Смена глобального тоггла переносов принудительно применяется ко всем
  // баблам текущей главы (в БД и в открытой странице), чтобы старые блоки
  // не остались с сохранённым индивидуальным min_hyphens.
  const handleSettingsUpdated = useCallback(
    async (newSettings: Partial<TitleSettings>) => {
      const prevHyphenation = settings.globalSettings.default_hyphenation
      settings.setGlobalSettings((prev) => ({ ...prev, ...newSettings }))

      const nextHyphenation = newSettings.default_hyphenation
      if (
        nextHyphenation === undefined ||
        prevHyphenation === undefined ||
        Boolean(prevHyphenation) === Boolean(nextHyphenation)
      ) {
        return
      }

      const targetChapterId = currentPage?.chapter_id ?? chapterPages[0]?.chapter_id
      if (!targetChapterId) return

      const targetPageId = currentPage?.id ?? null
      const minHyphens = !Boolean(nextHyphenation)
      try {
        await blocks.saveBlocks(true)
        await applyChapterHyphenation(targetChapterId, minHyphens)
        if (targetPageId != null && blocks.isCurrentPage(targetPageId)) {
          const next = blocks.textBlocksRef.current.map((b) => ({ ...b, minHyphens }))
          blocks.textBlocksRef.current = next
          blocks.setTextBlocks(next)
        }
        notifySuccess(
          Boolean(nextHyphenation)
            ? "Слогоразбивка и переносы включены для всех баблов главы"
            : "Слогоразбивка и переносы отключены для всех баблов главы"
        )
      } catch (err) {
        console.error("Не удалось применить режим переносов к главе:", err)
        notifyError("Не удалось применить режим переносов к главе: " + String(err))
      }
    },
    [
      settings.globalSettings.default_hyphenation,
      settings.setGlobalSettings,
      currentPage?.chapter_id,
      currentPage?.id,
      chapterPages,
      blocks,
    ]
  )

  const handleChapterDeleted = useCallback((deletedChapterId: number) => {
    // Глава может быть активной и без открытой страницы (chapterPages[0]).
    const activeChapterId = currentPage?.chapter_id ?? chapterPages[0]?.chapter_id
    if (activeChapterId === deletedChapterId) {
      blocks.clearBlocks()
      setCurrentPage(null)
      setChapterPages([])
    }
  }, [currentPage?.chapter_id, chapterPages, blocks.clearBlocks])

  const handleTitleDeleted = useCallback((deletedTitleId: number) => {
    // Открытая страница и выбранный в сайдбаре тайтл могут относиться
    // к разным тайтлам — очищаем их независимо.
    if (currentPage?.title_id === deletedTitleId) {
      blocks.clearBlocks()
      setCurrentPage(null)
      setChapterPages([])
    }
    if (settings.currentTitleId === deletedTitleId) {
      settings.setCurrentTitleId(null)
    }
  }, [
    currentPage?.title_id,
    settings.currentTitleId,
    settings.setCurrentTitleId,
    blocks.clearBlocks,
  ])

  // После принудительной сверки с диском список страниц главы в состоянии
  // мог измениться (страницу удалили/добавили с диска), а версии файлов —
  // обновиться. Синхронизируем открытую страницу с новым деревом.
  const handleDiskSynced = useCallback(
    async (tree: ProjectTree | null) => {
      if (!currentPage || !tree) return
      const chapter = (tree.chapters || []).find((c) => c.id === currentPage.chapter_id)
      if (!chapter) return
      const pages = chapter.pages || []
      setChapterPages(pages)
      const still = pages.find((p) => p.id === currentPage.id)
      if (!still) {
        if (pages.length > 0) {
          const index = Math.min(
            Math.max(0, (currentPage.page_number || 1) - 1),
            pages.length - 1
          )
          await navigation.handleSelectPage(pages[index], true, pages)
        } else {
          blocks.clearBlocks()
          setCurrentPage(null)
          setChapterPages([])
        }
        return
      }
      if (blocks.isDirtyRef.current) {
        // Не затираем несохранённые правки: обновляем только метаданные файлов.
        setCurrentPage((prev) => {
          if (!prev || prev.id !== still.id) return prev
          return {
            ...still,
            title_id: prev.title_id,
            default_font_size: prev.default_font_size,
            auto_font_scale_with_base: prev.auto_font_scale_with_base,
          }
        })
        setViewMode(still.clean_path ? "clean" : "original")
        setCleanCacheBuster(Date.now())
        return
      }
      await navigation.handleSelectPage(still, true, pages)
      setCleanCacheBuster(Date.now())
    },
    [
      currentPage,
      navigation,
      blocks,
      setChapterPages,
      setCurrentPage,
      setViewMode,
      setCleanCacheBuster,
    ]
  )

  // Стабильные обработчики перемещения: inline-стрелки в пропсах отключали
  // React.memo у каждой карточки бабла.
  const handleMoveBlockUp = useCallback(
    (id: string) => blocks.moveBlock(id, "up"),
    [blocks.moveBlock]
  )
  const handleMoveBlockDown = useCallback(
    (id: string) => blocks.moveBlock(id, "down"),
    [blocks.moveBlock]
  )

  // Пакетные действия главы подняты в родителя: одни и те же обработчики
  // используются панелью <BatchChapterActions /> и глобальными хоткеями (Alt+D/C/E/J/I).
  const handleApplyChapterFontMode = useCallback(
    async (mode: "auto" | "fixed", size?: number) => {
      const chapterId = chapterPages[0]?.chapter_id
      if (!chapterId) return
      await blocks.saveBlocks(true)
      if (mode === "fixed") {
        const fixed = Math.max(8, Math.min(60, Math.round(size ?? 14)))
        await applyChapterFontSize(chapterId, fixed)
        const next = blocks.textBlocksRef.current.map((b) => ({ ...b, fontSize: fixed }))
        blocks.textBlocksRef.current = next
        blocks.setTextBlocks(next)
      } else {
        await resetChapterFontSize(chapterId)
        const next = blocks.textBlocksRef.current.map((b) => {
          const copy = { ...b }
          delete copy.fontSize
          return copy
        })
        blocks.textBlocksRef.current = next
        blocks.setTextBlocks(next)
      }
    },
    [chapterPages, blocks]
  )

  const batchChapterProps = {
    pages: chapterPages,
    currentPageId: currentPage?.id ?? null,
    onApplyChapterFontMode: handleApplyChapterFontMode,
    fixedFontSizeDefault: Math.max(
      8,
      Math.min(60, Number(settings.globalSettings.fixed_font_size ?? 14) || 14)
    ),
    titleDefaultFontSize: settings.titleFontSize,
    titleAutoFontScaleWithBase: settings.autoFontScaleWithBase,
    titleStrokeWidth: settings.globalSettings.stroke_width ?? DEFAULT_STROKE_WIDTH,
    titleTextAntialiasing: settings.globalSettings.text_antialiasing,
    titleLineHeight:
      settings.globalSettings.line_height ?? DEFAULT_LINE_HEIGHT_RATIO,
    onSaveCurrentPage: () => blocks.saveBlocks(true),
    onPageStatusUpdate: pageState.handlePageStatusUpdate,
    onCompleteBatch: () => setSidebarRefreshTrigger((prev) => prev + 1),
    onRefreshCurrent: (action?: BatchAction) => {
      // Clean / Export / Script-Export не меняют text_blocks в БД — перезагружать
      // текущую страницу и сбрасывать правки не нужно (clean_path уже обновлён).
      if (action === "clean" || action === "export" || action === "script-export") return
      const activePage = blocks.currentPageRef.current
      if (!activePage) return
      // Не затираем несохранённые правки пользователя на открытой странице.
      if (blocks.isDirtyRef.current) return
      void navigation.handleSelectPage(activePage, true)
    },
  }

  const batchActions = useBatchChapterActions(batchChapterProps)

  const uiLayerOpen = useUiLayerOpen()

  const handleEnterWarp = useCallback(
    (id?: string) => {
      const targetId = id ?? blocks.selectedId
      const target = blocks.textBlocks.find((b) => b.id === targetId)
      if (!target || !target.rusText?.trim()) {
        notifyInfo("Выделите облачко с переводом — деформация применяется к тексту блока.")
        return
      }
      if (targetId && targetId !== blocks.selectedId) blocks.setSelectedId(targetId)
      if (activeTool !== "box") setActiveTool("box")
      setWarpMode(true)
    },
    [blocks.textBlocks, blocks.selectedId, blocks.setSelectedId, activeTool]
  )

  const handleToggleWarpMode = useCallback(() => {
    if (warpMode) {
      setWarpMode(false)
      return
    }
    handleEnterWarp()
  }, [warpMode, handleEnterWarp])

  // Выход из деформации при смене страницы, уходе с Box или потере перевода.
  useEffect(() => {
    if (!warpMode) return
    if (activeTool !== "box") {
      setWarpMode(false)
      return
    }
    const sel = blocks.textBlocks.find((b) => b.id === blocks.selectedId)
    if (!sel || !sel.rusText?.trim()) setWarpMode(false)
  }, [warpMode, activeTool, blocks.textBlocks, blocks.selectedId])

  useEffect(() => {
    setWarpMode(false)
  }, [currentPage?.id])

  const handleToolChange = useCallback(
    (next: "box" | "brush") => {
      if (next === activeTool) return
      if (next === "brush") setWarpMode(false)
      if (next === "box" && hasBrushDraftRef.current) {
        void (async () => {
          const ok = await confirmDiscardBrushDraft(
            "Нанесённая маска ещё не применена и будет потеряна при переходе к рамке бабла. Сбросить её?"
          )
          if (ok) setActiveTool("box")
        })()
        return
      }
      setActiveTool(next)
    },
    [activeTool, confirmDiscardBrushDraft]
  )

  // Box <-> Brush по хоткею. Без открытой страницы инструменты недоступны.
  const handleToggleToolMode = useCallback(() => {
    if (!currentPage) return
    handleToolChange(activeTool === "box" ? "brush" : "box")
  }, [activeTool, currentPage, handleToolChange])

  const handleBrushWorkflowChange = useCallback(
    (next: BrushWorkflow) => {
      if (next === brushWorkflow) return
      if (next === "instant" && hasBrushDraftRef.current) {
        void (async () => {
          const ok = await confirmDiscardBrushDraft(
            "Нанесённая маска ещё не применена. При переходе в режим «Сразу» она будет сброшена."
          )
          if (ok) setBrushWorkflow("instant")
        })()
        return
      }
      setBrushWorkflow(next)
    },
    [brushWorkflow, confirmDiscardBrushDraft]
  )

  const handleBrushToolChange = useCallback((tool: BrushPaintTool) => {
    setBrushTool(tool)
  }, [])

  // Хоткеи инструментов кисти (по умолчанию пустые, назначаются пользователем):
  // ластик сразу включает режим маски.
  const handleSelectBrushTool = useCallback(
    (tool: BrushPaintTool) => {
      if (!currentPage) return
      setActiveTool("brush")
      setBrushTool(tool)
      if (tool === "eraser") setBrushWorkflow("deferred")
    },
    [currentPage]
  )

  // Хоткеи заливок White/Black сразу включают кисть с нужным цветом.
  const handleSelectBrushMode = useCallback(
    (mode: BrushMode) => {
      if (!currentPage) return
      setActiveTool("brush")
      setBrushMode(mode)
    },
    [currentPage]
  )

  // Переключать Original/Cleaned можно свободно, пока маска пустая.
  // Блокируем только непустую маску: иначе она рисовалась бы поверх одного
  // изображения, а применялась к другому. При первом мазке в режиме маски
  // вьювер сам переключит на Cleaned, если очищенная версия уже есть.
  const handleToggleViewMode = useCallback(() => {
    if (hasBrushDraftRef.current) {
      notifyWarning("Маска уже содержит мазки. Сначала примените или сбросьте её, затем переключайте Original/Cleaned.")
      return
    }
    actions.handleToggleViewMode()
  }, [actions.handleToggleViewMode])

  useMangaHotkeys({
    disabled: uiLayerOpen,
    selectedId: blocks.selectedId,
    textBlocks: blocks.textBlocks,
    defaultFontSize: settings.titleFontSize,
    autoFontScaleWithBase: settings.autoFontScaleWithBase,
    onPrevPage: navigation.handlePrevPage,
    onNextPage: navigation.handleNextPage,
    onSave: () => blocks.saveBlocks(true),
    onUndo: blocks.undo,
    onRedo: blocks.redo,
    onToggleViewMode: handleToggleViewMode,
    onToggleTypeset: actions.handleToggleTypeset,
    onToggleJapCheck: actions.handleToggleJapOverlay,
    onToggleWarp: handleToggleWarpMode,
    onOcrBlock: actions.handleOcrSingleBlock,
    onSetClass: actions.handleSetBlockClass,
    onDeleteBlock: blocks.deleteBlock,
    onMoveBlock: blocks.moveBlock,
    onUpdateBlock: blocks.updateBlock,
    onCleanPage: (mode) => void pipelines.handleCleanPage(mode),
    onSpotClean: blocks.spotCleanBlock,
    onBrushResize: actions.handleBrushResize,
    onToggleToolMode: handleToggleToolMode,
    onBrushTool: () => handleSelectBrushTool("brush"),
    onBrushEraser: () => handleSelectBrushTool("eraser"),
    onBrushModeLama: () => handleSelectBrushMode("lama"),
    onBrushModeWhite: () => handleSelectBrushMode("white"),
    onBrushModeBlack: () => handleSelectBrushMode("black"),
    onBrushUnetMask: () => void handleAutoMask(),
    onChapterDetectAll: batchActions.detectAll,
    onChapterCleanAll: () => batchActions.cleanChapter("auto"),
    onChapterExportAll: batchActions.exportAll,
    onChapterExportJson: batchActions.handleExportScript,
    onChapterImportJson: batchActions.handleImportClick,
  })

  const currentSpeakers = blocks.textBlocks.map((b) => b.speaker?.trim()).filter((s): s is string => !!s)
  const allSpeakerSuggestions = Array.from(new Set([...pageState.knownSpeakers, ...currentSpeakers])).sort()

  const activeImageSrc = currentPage
    ? viewMode === "clean" && currentPage.clean_path
      ? getPageCleanImageUrl(currentPage.id, currentPage.clean_version, cleanCacheBuster)
      : getPageImageUrl(currentPage.id, currentPage.source_version, cleanCacheBuster)
    : null

  return (
    <div className={`flex h-screen flex-col bg-slate-900 text-slate-100 ${isResizing ? "select-none" : ""}`}>
      <datalist id="manga-speakers">
        {allSpeakerSuggestions.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>

      {!isFullscreen && (
        <TranslatorHeader
          currentPage={currentPage}
          currentIndex={navigation.currentPageIdx}
          totalPages={chapterPages.length}
          currentChapterId={currentChapterId}
          isSaving={blocks.isSaving}
          isExporting={pipelines.isExporting}
          isExportSuccess={pipelines.isExportSuccess}
          isUnloadingModels={isUnloadingModels}
          unloadMessage={unloadMessage}
          onUnloadModels={handleUnloadModels}
          isPreloadingModels={isPreloadingModels}
          preloadMessage={preloadMessage}
          onPreloadModels={handlePreloadModels}
          onExportPage={pipelines.handleExportPage}
          onSaveBlocks={() => blocks.saveBlocks(true)}
          onPrevPage={navigation.handlePrevPage}
          onNextPage={navigation.handleNextPage}
          onOpenHotkeys={() => setControlCenterTab("hotkeys")}
          onOpenSettings={() => setControlCenterTab("settings")}
          onOpenStatistics={() => setControlCenterTab("statistics")}
        />
      )}

      {!isFullscreen && (
        <BatchChapterActions {...batchChapterProps} controller={batchActions} />
      )}

      <div className="flex min-h-0 flex-1 overflow-hidden relative">
        <div className={isFullscreen ? "hidden" : "contents"}>
          <Sidebar
            currentPageId={currentPage?.id || null}
            activePageUpdate={pageState.activePageUpdate}
            refreshTrigger={sidebarRefreshTrigger}
            onSelectPage={(page, pages) => navigation.handleSelectPage(page, false, pages)}
            onChapterDeleted={handleChapterDeleted}
            onDiskSynced={handleDiskSynced}
            onTitleSelected={settings.handleTitleSelected}
            onTitleDeleted={handleTitleDeleted}
          />
        </div>

        <ImageViewer
          imageSrc={activeImageSrc}
          pageId={currentPage?.id ?? null}
          textBlocks={blocks.textBlocks}
          selectedId={blocks.selectedId}
          titleId={currentPage?.title_id ?? settings.currentTitleId}
          showTypeset={showTypeset}
          showJapOverlay={showJapOverlay}
          pageNumber={currentPage?.page_number}
          hasCleanScan={Boolean(currentPage?.clean_path)}
          viewMode={viewMode}
          defaultFontSize={settings.titleFontSize}
          autoFontScaleWithBase={settings.autoFontScaleWithBase}
          autoOvalBubble={settings.globalSettings.auto_oval_bubble ?? true}
          autoReshapeFreeText={settings.globalSettings.auto_reshape_free_text ?? false}
          freeTextAspectRatio={settings.globalSettings.free_text_aspect_ratio ?? 1.5}
          strokeWidth={settings.globalSettings.stroke_width ?? DEFAULT_STROKE_WIDTH}
          brushSize={brushSize}
          brushMode={brushMode}
          brushWorkflow={brushWorkflow}
          brushTool={brushTool}
          brushMaskResetKey={brushMaskResetKey}
          onBrushResize={actions.handleBrushResize}
          onBrushModeChange={handleSelectBrushMode}
          onBrushWorkflowChange={handleBrushWorkflowChange}
          onBrushToolChange={handleBrushToolChange}
          onBrushDraftChange={handleBrushDraftChange}
          autoMaskRequest={autoMaskRequest}
          autoMaskBusy={isAutoMaskProcessing}
          autoMaskEligibleCount={autoMaskEligibleBlocks.length}
          onAutoMask={handleAutoMask}
          onAutoMaskHandled={handleAutoMaskHandled}
          activeTool={activeTool}
          warpMode={warpMode}
          onToggleWarp={handleToggleWarpMode}
          isFullscreen={isFullscreen}
          onToolChange={handleToolChange}
          onToggleViewMode={handleToggleViewMode}
          onToggleFullscreen={handleToggleFullscreen}
          onSelect={blocks.setSelectedId}
          onDrawComplete={blocks.addOrUpdateDrawnBlock}
          onUpdateBlock={blocks.updateBlock}
          onUpdateBlockTransient={blocks.updateBlockTransient}
          getHistoryDepth={blocks.getHistoryDepth}
          onTruncateHistory={blocks.truncateHistory}
          onBrushClean={actions.handleBrushClean}
        />

        {!isFullscreen && (
          <div
            onMouseDown={startResizing}
            className={[
              "w-1.5 shrink-0 cursor-col-resize select-none transition-colors relative z-30 group",
              isResizing ? "bg-indigo-500" : "bg-slate-800 hover:bg-indigo-500/70",
            ].join(" ")}
            title="Потяните, чтобы изменить ширину правой панели"
          >
            <div className="absolute inset-y-0 -left-1 -right-1" />
          </div>
        )}

        <section
          style={isFullscreen ? undefined : { width: `${panelWidth}px` }}
          className={[
            "min-h-0 shrink-0 flex-col overflow-hidden bg-slate-950/60",
            isFullscreen ? "hidden" : "flex",
          ].join(" ")}
        >
          <TranslationToolbar
            hasCurrentPage={Boolean(currentPage)}
            hasBlocks={blocks.textBlocks.length > 0}
            hasCleanScan={Boolean(currentPage?.clean_path)}
            isFullAuto={pipelines.isFullAuto}
            isDetecting={pipelines.isDetecting}
            isOcrRunning={pipelines.isOcrRunning}
            isCleaning={pipelines.isCleaning}
            isRevertingClean={pipelines.isRevertingClean}
            showTypeset={showTypeset}
            showJapOverlay={showJapOverlay}
            onFullAuto={pipelines.handleFullAuto}
            onAutoDetect={pipelines.handleAutoDetect}
            onOcrAllBlocks={pipelines.handleOcrAllBlocks}
            onCleanPage={pipelines.handleCleanPage}
            onRevertClean={pipelines.handleRevertClean}
            onToggleTypeset={actions.handleToggleTypeset}
            onToggleJapOverlay={actions.handleToggleJapOverlay}
          />

          <TextBlocksList
            currentPage={currentPage}
            textBlocks={blocks.textBlocks}
            selectedId={blocks.selectedId}
            titleId={currentPage?.title_id ?? settings.currentTitleId}
            showJapOverlay={showJapOverlay}
            defaultFontSize={settings.titleFontSize}
            autoFontScaleWithBase={settings.autoFontScaleWithBase}
            autoOvalBubble={settings.globalSettings.auto_oval_bubble ?? true}
            autoReshapeFreeText={settings.globalSettings.auto_reshape_free_text ?? false}
            freeTextAspectRatio={settings.globalSettings.free_text_aspect_ratio ?? 1.5}
            hasCleanScan={Boolean(currentPage?.clean_path)}
            fontBubble={settings.globalSettings.font_bubble}
            fontThought={settings.globalSettings.font_thought}
            fontFreeText={settings.globalSettings.font_free_text}
            fontSfx={settings.globalSettings.font_sfx}
            onSelect={blocks.setSelectedId}
            onUpdate={blocks.updateBlock}
            onDelete={blocks.deleteBlock}
            onMoveUp={handleMoveBlockUp}
            onMoveDown={handleMoveBlockDown}
            onSpotClean={blocks.spotCleanBlock}
            onEnterWarp={handleEnterWarp}
          />
        </section>
      </div>

      {controlCenterTab && (
        <ControlCenterModal
          initialTab={controlCenterTab}
          onClose={() => setControlCenterTab(null)}
          onSettingsUpdated={handleSettingsUpdated}
          currentChapterId={currentChapterId}
        />
      )}

      <UiFeedbackHost />
    </div>
  )
}
