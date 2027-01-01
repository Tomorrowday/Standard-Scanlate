// manga_ui/hooks/hotkey-dispatcher.ts
// Сопоставление и диспетчеризация глобальных горячих клавиш: Undo/Redo, навигация,
// OCR, классы баблов, шрифты, клин, порядок чтения и стили выделенного блока

import {
  type HotkeyConfig,
  fontHotkeyActionId,
  matchHotkey,
} from "@/lib/hotkeys"
import { getMangaFonts } from "@/lib/manga-fonts"
import type { TextBlock } from "@/lib/types"
import { MIN_BUBBLE_FONT_SIZE } from "@/lib/typeset/layout/auto-font-size"
import { resolveBubbleRenderSize } from "@/lib/typeset/layout/bubble-display-lines"
import { getBubblePaddingSettings } from "@/lib/typeset/bubble-padding-settings"
import { getPageImageMetrics } from "@/lib/typeset/page-image-metrics"

export interface HotkeyDispatchContext {
  hotkeys: HotkeyConfig
  /** true, когда поверх страницы открыта модалка/другой UI-слой. */
  disabled?: boolean
  selectedId: string | null
  textBlocks: TextBlock[]
  defaultFontSize: number
  /** Умножать Auto-кегль на базовый кегль тайтла. */
  autoFontScaleWithBase?: boolean
  onPrevPage: () => void
  onNextPage: () => void
  onSave: () => void
  onUndo?: () => Promise<void> | void
  onRedo?: () => Promise<void> | void
  onToggleViewMode?: () => void
  onToggleTypeset?: () => void
  onToggleJapCheck?: () => void
  onToggleWarp?: () => void
  onOcrBlock?: (block: TextBlock) => Promise<void> | void
  onSetClass?: (classId: number) => void
  onDeleteBlock: (id: string) => void
  onMoveBlock: (id: string, direction: "up" | "down") => void
  onUpdateBlock: (id: string, patch: Partial<TextBlock>) => void
  onCleanPage?: (mode?: "auto" | "lama" | "white") => void
  onSpotClean?: (block: TextBlock, method: "auto" | "lama" | "white") => Promise<void>
  onBrushResize?: (delta: number) => void
  onToggleToolMode?: () => void
  onBrushTool?: () => void
  onBrushEraser?: () => void
  onBrushModeLama?: () => void
  onBrushModeWhite?: () => void
  onBrushModeBlack?: () => void
  onBrushUnetMask?: () => void
  onChapterDetectAll?: () => void
  onChapterCleanAll?: () => void
  onChapterExportAll?: () => void
  onChapterExportJson?: () => void
  onChapterImportJson?: () => void
}

/** Функциональные клавиши F1–F12 не вводят символы в поля, поэтому работают и при фокусе в textarea/input. */
export function isFunctionKeyCode(code: string | undefined): boolean {
  return Boolean(code && /^F([1-9]|1[0-2])$/.test(code))
}

/** Обрабатывает нажатие; возвращает true, если событие было перехвачено. */
export function dispatchMangaHotkey(e: KeyboardEvent, ctx: HotkeyDispatchContext): boolean {
  // Пока открыта модалка, фоновые хоткеи страницы не должны менять данные.
  if (ctx.disabled) return false

  const target = e.target as HTMLElement | null
  if (
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLInputElement ||
    target instanceof HTMLSelectElement ||
    target?.isContentEditable
  ) {
    // В режиме перевода фокус почти всегда в textarea, но F1–F12 не должны из-за этого теряться.
    if (!isFunctionKeyCode(e.code)) return false
  }

  const { hotkeys, selectedId, textBlocks, defaultFontSize } = ctx

  // 0. Undo / Redo (Ctrl+Z, Ctrl+Y, Ctrl+Shift+Z)
  const isCtrlOrMeta = e.ctrlKey || e.metaKey
  if (
    matchHotkey(e, hotkeys.redoAction) ||
    (isCtrlOrMeta && e.shiftKey && !e.altKey && e.code === "KeyZ")
  ) {
    if (ctx.onRedo) {
      e.preventDefault()
      ctx.onRedo()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.undoAction)) {
    if (ctx.onUndo) {
      e.preventDefault()
      ctx.onUndo()
      return true
    }
  }

  // 1. Навигация по страницам
  if (matchHotkey(e, hotkeys.prevPage) || e.code === "PageUp" || (e.altKey && e.code === "ArrowLeft")) {
    e.preventDefault()
    ctx.onPrevPage()
    return true
  }
  if (matchHotkey(e, hotkeys.nextPage) || e.code === "PageDown" || (e.altKey && e.code === "ArrowRight")) {
    e.preventDefault()
    ctx.onNextPage()
    return true
  }

  // 2. Сохранение страницы
  if (matchHotkey(e, hotkeys.savePage)) {
    e.preventDefault()
    ctx.onSave()
    return true
  }

  // 3. Переключение режима скана (Tab)
  if (matchHotkey(e, hotkeys.toggleViewMode)) {
    if (ctx.onToggleViewMode) {
      e.preventDefault()
      ctx.onToggleViewMode()
      return true
    }
  }

  // 4. Включение / выключение тайпсета (T)
  if (matchHotkey(e, hotkeys.toggleTypeset)) {
    if (ctx.onToggleTypeset) {
      e.preventDefault()
      ctx.onToggleTypeset()
      return true
    }
  }

  // 5. Включение / выключение японских плашек у баблов (J)
  if (matchHotkey(e, hotkeys.toggleJapCheck)) {
    if (ctx.onToggleJapCheck) {
      e.preventDefault()
      ctx.onToggleJapCheck()
      return true
    }
  }

  // 5.1. Переключение инструмента Box / Brush (V)
  if (matchHotkey(e, hotkeys.toggleToolMode)) {
    if (ctx.onToggleToolMode) {
      e.preventDefault()
      ctx.onToggleToolMode()
      return true
    }
  }

  // 5.2. Кисть: инструмент, ластик и заливки White/Black
  if (matchHotkey(e, hotkeys.brushTool)) {
    if (ctx.onBrushTool) {
      e.preventDefault()
      ctx.onBrushTool()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushEraser)) {
    if (ctx.onBrushEraser) {
      e.preventDefault()
      ctx.onBrushEraser()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushModeLama)) {
    if (ctx.onBrushModeLama) {
      e.preventDefault()
      ctx.onBrushModeLama()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushModeWhite)) {
    if (ctx.onBrushModeWhite) {
      e.preventDefault()
      ctx.onBrushModeWhite()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushModeBlack)) {
    if (ctx.onBrushModeBlack) {
      e.preventDefault()
      ctx.onBrushModeBlack()
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushUnetMask)) {
    if (ctx.onBrushUnetMask) {
      e.preventDefault()
      ctx.onBrushUnetMask()
      return true
    }
  }

  // 6. Автоклин текущей страницы (Smart Clean)
  if (matchHotkey(e, hotkeys.cleanPage)) {
    if (ctx.onCleanPage) {
      e.preventDefault()
      ctx.onCleanPage("auto")
      return true
    }
  }

  // 6.1. Клин всей страницы методом LaMa (по умолчанию Alt+L)
  if (matchHotkey(e, hotkeys.cleanPageLama)) {
    if (ctx.onCleanPage) {
      e.preventDefault()
      ctx.onCleanPage("lama")
      return true
    }
  }

  // 7. Действия с главой
  if (matchHotkey(e, hotkeys.chapterDetectAll)) {
    e.preventDefault()
    ctx.onChapterDetectAll?.()
    return true
  }
  if (matchHotkey(e, hotkeys.chapterCleanAll)) {
    e.preventDefault()
    ctx.onChapterCleanAll?.()
    return true
  }
  if (matchHotkey(e, hotkeys.chapterExportAll)) {
    e.preventDefault()
    ctx.onChapterExportAll?.()
    return true
  }
  if (matchHotkey(e, hotkeys.chapterExportJson)) {
    e.preventDefault()
    ctx.onChapterExportJson?.()
    return true
  }
  if (matchHotkey(e, hotkeys.chapterImportJson)) {
    e.preventDefault()
    ctx.onChapterImportJson?.()
    return true
  }

  // 8. Размер кисти (Стрелки вверх/вниз)
  if (matchHotkey(e, hotkeys.brushSizeUp)) {
    if (ctx.onBrushResize) {
      e.preventDefault()
      ctx.onBrushResize(+4)
      return true
    }
  }
  if (matchHotkey(e, hotkeys.brushSizeDown)) {
    if (ctx.onBrushResize) {
      e.preventDefault()
      ctx.onBrushResize(-4)
      return true
    }
  }

  // Все следующие хоткеи требуют выделенного бабла
  if (!selectedId) return false
  const activeBlock = textBlocks.find((b) => b.id === selectedId)
  if (!activeBlock) return false

  // 9. Одиночный OCR выбранного бабла [O]
  if (matchHotkey(e, hotkeys.ocrBlock)) {
    if (!ctx.onOcrBlock) return false
    e.preventDefault()
    ctx.onOcrBlock(activeBlock)
    return true
  }

  // 10. Смена типа бабла
  if (matchHotkey(e, hotkeys.setClassBubble)) {
    e.preventDefault()
    ctx.onSetClass?.(0) // Бабл
    return true
  }
  if (matchHotkey(e, hotkeys.setClassThought)) {
    e.preventDefault()
    ctx.onSetClass?.(1) // Мысли
    return true
  }
  if (matchHotkey(e, hotkeys.setClassText)) {
    e.preventDefault()
    ctx.onSetClass?.(2) // Текст
    return true
  }
  if (matchHotkey(e, hotkeys.setClassSfx)) {
    e.preventDefault()
    ctx.onSetClass?.(3) // SFX (Звук по F4)
    return true
  }

  // 11. Быстрый выбор шрифта (динамические бинды по id шрифта)
  for (const font of getMangaFonts()) {
    const binding = hotkeys[fontHotkeyActionId(font.id)]
    if (binding && matchHotkey(e, binding)) {
      e.preventDefault()
      ctx.onUpdateBlock(selectedId, { fontFamily: font.id })
      return true
    }
  }

  // 12. Точечный клин
  if (matchHotkey(e, hotkeys.spotWhite)) {
    e.preventDefault()
    ctx.onSpotClean?.(activeBlock, "white")
    return true
  }
  if (matchHotkey(e, hotkeys.spotLama)) {
    e.preventDefault()
    ctx.onSpotClean?.(activeBlock, "lama")
    return true
  }

  // 13. Удаление бабла (точечно поддерживаем Backspace, если на удаление назначен Delete)
  const backspaceDeletesBlock =
    hotkeys.deleteBlock.code === "Delete" &&
    e.code === "Backspace" &&
    !isCtrlOrMeta &&
    !e.shiftKey &&
    !e.altKey
  if (backspaceDeletesBlock || matchHotkey(e, hotkeys.deleteBlock)) {
    e.preventDefault()
    ctx.onDeleteBlock(selectedId)
    return true
  }

  // 14. Порядок чтения
  if (matchHotkey(e, hotkeys.moveOrderUp)) {
    e.preventDefault()
    ctx.onMoveBlock(selectedId, "up")
    return true
  }
  if (matchHotkey(e, hotkeys.moveOrderDown)) {
    e.preventDefault()
    ctx.onMoveBlock(selectedId, "down")
    return true
  }

  // 15. Размер шрифта: шагаем от реально отрисованного кегля, а не от
  // стартового потолка Auto. Если текст уже упёрся в бабл, «+» не делает
  // мёртвых нажатий.
  const bubblePadding = getBubblePaddingSettings()
  const renderSize = resolveBubbleRenderSize(
    activeBlock,
    getPageImageMetrics(),
    defaultFontSize,
    ctx.autoFontScaleWithBase ?? true,
    undefined,
    undefined,
    undefined,
    bubblePadding.x,
    bubblePadding.y
  )
  const currentEffectiveFont = renderSize.actualBaseFontSize
  if (matchHotkey(e, hotkeys.fontSizeDown)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, {
      fontSize: Math.max(MIN_BUBBLE_FONT_SIZE, currentEffectiveFont - 1),
    })
    return true
  }
  if (matchHotkey(e, hotkeys.fontSizeUp)) {
    e.preventDefault()
    if (!renderSize.fitLimited) {
      ctx.onUpdateBlock(selectedId, {
        fontSize: currentEffectiveFont + 1,
      })
    }
    return true
  }

  // 16. Геометрия и стили
  if (matchHotkey(e, hotkeys.toggleShape)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { shape: activeBlock.shape === "ellipse" ? "rect" : "ellipse" })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleStroke)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { hasStroke: !activeBlock.hasStroke })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleHyphenation)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { minHyphens: !(activeBlock.minHyphens !== false) })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleBold)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { isBold: !activeBlock.isBold })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleItalic)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { isItalic: !activeBlock.isItalic })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleUppercase)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { isUppercase: !activeBlock.isUppercase })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleTextColor)) {
    e.preventDefault()
    ctx.onUpdateBlock(selectedId, { textColor: activeBlock.textColor === "white" ? "black" : "white" })
    return true
  }
  if (matchHotkey(e, hotkeys.toggleWarp)) {
    if (!ctx.onToggleWarp) return false
    e.preventDefault()
    ctx.onToggleWarp()
    return true
  }

  return false
}
