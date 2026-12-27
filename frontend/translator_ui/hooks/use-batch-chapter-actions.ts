// manga_ui/hooks/use-batch-chapter-actions.ts
// Бизнес-логика пакетных операций над главой: Detect, Clean, Translate, Export и импорт/экспорт JSON

"use client"

import { useState, useRef, useEffect } from "react"
import type { PageItem } from "@/lib/types"
import {
  runPageAutoDetect,
  runCleanPage,
  openChapterRawFolder,
} from "@/lib/api"
import { notifyError, notifyWarning } from "@/lib/ui-feedback"
import {
  exportBakePageOp,
  exportChapterScriptOp,
  importChapterScriptFileOp,
  importChapterScriptOp,
  type BatchChapterOpsContext,
} from "./pipelines/batch-chapter-ops"
import type {
  BatchChapterActionsProps,
  BatchChapterActionsController,
  BatchAction,
  BatchProgress,
  ChapterCleanMode,
} from "@/components/batch-chapter-actions"

const ACTION_LABELS: Record<BatchAction, string> = {
  detect: "Detecting & OCR",
  clean: "Smart Cleaning & Retouching (AI)",
  export: "Exporting pages",
  "script-export": "Exporting JSON script to folder...",
  "script-import": "Importing JSON script...",
}

export type UseBatchChapterActionsReturn = BatchChapterActionsController

export function useBatchChapterActions({
  pages,
  titleDefaultFontSize = 14,
  titleAutoFontScaleWithBase = true,
  titleStrokeWidth,
  titleTextAntialiasing,
  titleLineHeight,
  onSaveCurrentPage,
  onPageStatusUpdate,
  onRefreshCurrent,
  onCompleteBatch,
}: BatchChapterActionsProps): UseBatchChapterActionsReturn {
  const [progress, setProgress] = useState<BatchProgress | null>(null)
  const [justFinished, setJustFinished] = useState<BatchAction | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Длинные async-операции замкнуты на коллбэки момента старта. Держим их
  // в ref и обновляем каждый рендер, чтобы финал батча вызывал свежие
  // обработчики (иначе пользователя перебрасывало на старую страницу и
  // затирало несохранённые правки).
  const onRefreshCurrentRef = useRef(onRefreshCurrent)
  const onPageStatusUpdateRef = useRef(onPageStatusUpdate)
  const onCompleteBatchRef = useRef(onCompleteBatch)
  useEffect(() => {
    onRefreshCurrentRef.current = onRefreshCurrent
    onPageStatusUpdateRef.current = onPageStatusUpdate
    onCompleteBatchRef.current = onCompleteBatch
  }, [onRefreshCurrent, onPageStatusUpdate, onCompleteBatch])

  const isRunning = progress !== null
  const percent = progress && progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : 0
  const chapterId = pages[0]?.chapter_id

  const ensureCurrentPageSaved = async () => {
    if (onSaveCurrentPage) {
      try {
        await onSaveCurrentPage()
      } catch (err) {
        console.warn("Не удалось сохранить текущую страницу перед пакетным действием:", err)
      }
    }
  }

  const runBatch = async (
    action: BatchAction,
    worker: (page: PageItem, index: number) => Promise<void>,
    labelOverride?: string
  ) => {
    if (pages.length === 0 || isRunning) return

    const baseLabel = labelOverride || ACTION_LABELS[action]
    await ensureCurrentPageSaved()

    setJustFinished(null)
    setProgress({ action, done: 0, total: pages.length, label: baseLabel })

    const failedPages: string[] = []

    try {
      for (let i = 0; i < pages.length; i++) {
        const page = pages[i]
        setProgress({ action, done: i, total: pages.length, label: `${baseLabel} · p.${page.page_number}` })
        try {
          await worker(page, i)
        } catch (e) {
          console.error(`Пакетная ошибка (${action}) на странице ${page.id}:`, e)
          failedPages.push(`стр. ${page.page_number} (${e instanceof Error ? e.message : String(e)})`)
        }
      }

      if (failedPages.length < pages.length) {
        setProgress({ action, done: pages.length, total: pages.length, label: "Done" })
        setJustFinished(action)
        setTimeout(() => setJustFinished(null), 2500)
      }

      if (failedPages.length > 0) {
        notifyWarning(
          `Операция "${ACTION_LABELS[action]}" завершена с ошибками (${failedPages.length} из ${pages.length}):\n` +
          failedPages.slice(0, 10).join("\n")
        )
      }
    } finally {
      setProgress(null)
      onCompleteBatchRef.current?.()
      onRefreshCurrentRef.current(action)
    }
  }

  const detectAll = () =>
    runBatch("detect", async (page) => {
      if (page.status !== "raw" && page.status !== "new") {
        return
      }
      const res = await runPageAutoDetect(page.id)
      if (!res || res.success === false) {
        throw new Error(res?.error || "Ошибка детекции")
      }
      onPageStatusUpdateRef.current?.(page.id, res.page_status || "detected")
    })

  const cleanChapter = (mode: ChapterCleanMode = "auto") => {
    const modeLabel =
      mode === "lama"
        ? "Smart Cleaning & Retouching (LaMa)"
        : mode === "white"
          ? "Smart Cleaning & Retouching (White)"
          : ACTION_LABELS.clean
    return runBatch(
      "clean",
      async (page) => {
        const res = await runCleanPage(page.id, mode)
        if (!res || res.success === false) {
          throw new Error(res?.error || "Ошибка клина")
        }
        // Пустая страница без блоков: бэкенд вернул skipped и не менял clean_path.
        if (res.skipped) return
        onPageStatusUpdateRef.current?.(page.id, res.page_status || "cleaned", res.clean_path)
      },
      modeLabel
    )
  }

  const handleOpenRawFolder = async () => {
    if (!chapterId) return
    try {
      await openChapterRawFolder(chapterId)
    } catch (e) {
      console.error("Не удалось открыть папку raw:", e)
      notifyError("Не удалось открыть папку raw: " + String(e))
    }
  }

  const buildOpsCtx = (): BatchChapterOpsContext => ({
    pages,
    chapterId,
    titleDefaultFontSize,
    titleAutoFontScaleWithBase,
    titleStrokeWidth,
    titleTextAntialiasing,
    titleLineHeight,
    ensureCurrentPageSaved,
    setProgress,
    setJustFinished,
    fileInputRef,
    onPageStatusUpdate: (pageId, status, cleanPath) =>
      onPageStatusUpdateRef.current?.(pageId, status, cleanPath),
    onCompleteBatch: () => onCompleteBatchRef.current?.(),
    onRefreshCurrent: (action) => onRefreshCurrentRef.current(action),
  })

  const exportAll = () =>
    runBatch("export", (page) => exportBakePageOp(buildOpsCtx(), page))

  const handleExportScript = () => exportChapterScriptOp(buildOpsCtx())

  const handleImportClick = () => importChapterScriptOp(buildOpsCtx(), isRunning)

  const handleImportScriptFile = (e: React.ChangeEvent<HTMLInputElement>) =>
    importChapterScriptFileOp(buildOpsCtx(), e)

  return {
    progress,
    justFinished,
    fileInputRef,
    isRunning,
    percent,
    detectAll,
    cleanChapter,
    exportAll,
    handleExportScript,
    handleImportClick,
    handleImportScriptFile,
    handleOpenRawFolder,
  }
}
