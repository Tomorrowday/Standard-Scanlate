// manga_ui/hooks/pipelines/clean-pipeline.ts
// Очистка страницы (клин) и откат клина к исходному скану

import { revertCleanPage, runCleanPage } from "@/lib/api"
import type { PageStatus } from "@/lib/types"
import { confirmAction, notifyError, notifyInfo } from "@/lib/ui-feedback"
import type { PagePipelineContext } from "./types"

export async function executeCleanPage(
  ctx: PagePipelineContext,
  mode: "auto" | "lama" | "white" = "auto"
): Promise<void> {
  const {
    textBlocks,
    textBlocksRef,
    applyBlocksForPage,
    saveBlocks,
    setViewMode,
    onPageStatusUpdate,
    setIsCleaning,
    recordCleanAction,
    discardLastSnapshot,
  } = ctx
  const currentPage = ctx.currentPage
  if (!currentPage) return
  if (textBlocks.length === 0) {
    notifyInfo("Сначала добавьте или найдите баблы для очистки.")
    return
  }

  // Фиксируем страницу до await: пользователь мог переключиться, пока идёт клин.
  const targetPageId = currentPage.id
  const { isCurrentPage } = ctx

  setIsCleaning(true)
  try {
    await saveBlocks(true)
    // Бэкенд хранит компактную дельту клина в RAM (глубина из настроек) —
    // добавляем шаг в Undo-стек, чтобы Ctrl+Z откатил и файл клина, а не только разметку.
    recordCleanAction()
    const res = await runCleanPage(targetPageId, mode)
    if (res.success) {
      if (isCurrentPage(targetPageId)) setViewMode("clean")
      onPageStatusUpdate(targetPageId, (res.page_status as PageStatus) || "cleaned", res.clean_path)

      // Бэкенд уже переориентировал Free-Text в БД после клина: обновляем
      // стейт без пометки dirty, иначе повторное сохранение затрёт геометрию.
      const reshaped: Array<{ id: string; x: number; y: number; width: number; height: number }> =
        res.reshaped_boxes || []
      if (reshaped.length > 0 && isCurrentPage(targetPageId)) {
        const byId = new Map(reshaped.map((item) => [item.id, item]))
        const next = textBlocksRef.current.map((block) => {
          const geom = byId.get(block.id)
          return geom
            ? { ...block, x: geom.x, y: geom.y, width: geom.width, height: geom.height }
            : block
        })
        applyBlocksForPage(targetPageId, next)
      }
    } else {
      if (isCurrentPage(targetPageId)) discardLastSnapshot()
      notifyError("Ошибка клина: " + res.error)
    }
  } catch (e) {
    if (isCurrentPage(targetPageId)) discardLastSnapshot()
    console.error(e)
    notifyError("Не удалось очистить страницу")
  } finally {
    setIsCleaning(false)
  }
}

export async function executeRevertClean(ctx: PagePipelineContext): Promise<void> {
  const {
    setCurrentPage,
    setViewMode,
    onPageStatusUpdate,
    setIsRevertingClean,
    isCurrentPage,
  } = ctx
  const currentPage = ctx.currentPage
  if (!currentPage || !currentPage.clean_path) return
  const ok = await confirmAction({
    title: "Откатить клин?",
    message: "Откатить клин этой страницы и вернуться к исходному скану?",
    confirmLabel: "Откатить",
    tone: "danger",
  })
  if (!ok) return

  const targetPageId = currentPage.id

  setIsRevertingClean(true)
  try {
    const res = await revertCleanPage(targetPageId)
    if (res.success) {
      // Не стираем clean_path у другой страницы, если пользователь переключился.
      setCurrentPage((prev) =>
        prev && prev.id === targetPageId ? { ...prev, clean_path: undefined, status: res.page_status } : prev
      )
      if (isCurrentPage(targetPageId)) setViewMode("original")
      onPageStatusUpdate(targetPageId, res.page_status, "")
    } else {
      notifyError("Ошибка отката клина: " + (res.error || res.detail))
    }
  } catch (e) {
    notifyError("Ошибка при откате клина: " + String(e))
  } finally {
    setIsRevertingClean(false)
  }
}
