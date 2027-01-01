// manga_ui/hooks/use-page-actions.ts
// Действия над текущей страницей: кисть, OCR одного блока, смена класса бабла

import { useCallback } from "react"
import type { PageItem, PageStatus, TextBlock, TitleSettings } from "@/lib/types"
import { runBrushClean, runOcr } from "@/lib/api"
import type { BrushMaskRect } from "@/lib/api/pages"
import { notifyError } from "@/lib/ui-feedback"

export interface UsePageActionsProps {
  currentPage: PageItem | null
  globalSettings: TitleSettings
  selectedId: string | null
  textBlocksRef: React.MutableRefObject<TextBlock[]>
  isCurrentPage: (pageId: number) => boolean
  updateBlock: (id: string, patch: Partial<TextBlock>) => void
  setViewMode: React.Dispatch<React.SetStateAction<"original" | "clean">>
  setCleanCacheBuster: (value: number) => void
  setShowTypeset: React.Dispatch<React.SetStateAction<boolean>>
  setShowJapOverlay: React.Dispatch<React.SetStateAction<boolean>>
  setBrushSize: React.Dispatch<React.SetStateAction<number>>
  recordCleanAction: () => void
  discardLastSnapshot: () => void
  handlePageStatusUpdate: (pageId: number, status: PageStatus, cleanPath?: string) => void
}

export interface UsePageActionsReturn {
  handleBrushClean: (
    maskBase64: string,
    mode?: "lama" | "white" | "black",
    maskRect?: BrushMaskRect
  ) => Promise<boolean>
  handleOcrSingleBlock: (block: TextBlock) => Promise<void>
  handleSetBlockClass: (classId: number) => void
  handleBrushResize: (delta: number) => void
  handleToggleViewMode: () => void
  handleToggleTypeset: () => void
  handleToggleJapOverlay: () => void
}

export function usePageActions({
  currentPage,
  globalSettings,
  selectedId,
  textBlocksRef,
  isCurrentPage,
  updateBlock,
  setViewMode,
  setCleanCacheBuster,
  setShowTypeset,
  setShowJapOverlay,
  setBrushSize,
  recordCleanAction,
  discardLastSnapshot,
  handlePageStatusUpdate,
}: UsePageActionsProps): UsePageActionsReturn {
  const handleBrushClean = useCallback(
    async (
      maskBase64: string,
      mode: "lama" | "white" | "black" = "lama",
      maskRect?: BrushMaskRect
    ): Promise<boolean> => {
      if (!currentPage) return false
      const targetPageId = currentPage.id
      try {
        recordCleanAction()
        const res = await runBrushClean(targetPageId, maskBase64, mode, maskRect)
        if (res.success) {
          handlePageStatusUpdate(targetPageId, res.page_status || "cleaned", res.clean_path)
          // UI-мутации — только если пользователь не переключил страницу.
          if (isCurrentPage(targetPageId)) {
            setViewMode("clean")
            setCleanCacheBuster(Date.now())
          }
          return true
        } else {
          if (isCurrentPage(targetPageId)) discardLastSnapshot()
          notifyError("Ошибка кисти: " + (res.error || "Неизвестная ошибка"))
          return false
        }
      } catch (e) {
        if (isCurrentPage(targetPageId)) discardLastSnapshot()
        console.error("Ошибка применения кисти:", e)
        notifyError("Ошибка кисти: " + String(e))
        return false
      }
    },
    [currentPage, isCurrentPage, handlePageStatusUpdate, recordCleanAction, discardLastSnapshot, setViewMode, setCleanCacheBuster]
  )

  const handleOcrSingleBlock = useCallback(
    async (block: TextBlock) => {
      if (!currentPage) return
      const targetPageId = currentPage.id
      try {
        const ocr = await runOcr(
          targetPageId,
          block.x,
          block.y,
          block.width,
          block.height,
          block.rotation || 0,
          block.id,
          block.class_id ?? 0
        )
        // Не трогаем UI, если пользователь уже переключил страницу.
        if (!isCurrentPage(targetPageId)) return
        updateBlock(block.id, {
          japText: ocr.text,
          originalFontSize: ocr.originalFontSize ?? block.originalFontSize,
          originalInkBox: ocr.originalInkBox ?? block.originalInkBox,
          status: block.status === "translated" ? "translated" : "ocr-done",
        })
      } catch (e) {
        console.error("Ошибка OCR блока:", e)
        notifyError("OCR не удался: " + String(e))
      }
    },
    [currentPage, isCurrentPage, updateBlock]
  )

  const handleSetBlockClass = useCallback(
    (classId: number) => {
      if (!selectedId) return
      const targetBlock = textBlocksRef.current.find((b) => b.id === selectedId)
      const hasTranslation = Boolean(targetBlock?.rusText && targetBlock.rusText.trim())
      const autoOval = globalSettings.auto_oval_bubble ?? true
      const shape = classId === 0 && autoOval && hasTranslation ? "ellipse" : "rect"

      let fontFamily = globalSettings.font_bubble || "v_CCFaceFront"
      if (classId === 1) fontFamily = globalSettings.font_thought || "v_CCFaceFront"
      if (classId === 2) fontFamily = globalSettings.font_free_text || "v_CCFaceFront"
      if (classId === 3) fontFamily = globalSettings.font_sfx || "v_Mighty Zeo 2.0"

      updateBlock(selectedId, { class_id: classId, shape, fontFamily })
    },
    [selectedId, globalSettings, updateBlock, textBlocksRef]
  )

  const handleBrushResize = useCallback((delta: number) => {
    setBrushSize((prev) => Math.max(6, Math.min(160, prev + delta)))
  }, [setBrushSize])

  const handleToggleViewMode = useCallback(() => {
    if (currentPage?.clean_path) {
      setViewMode((prev) => (prev === "original" ? "clean" : "original"))
    }
  }, [currentPage?.clean_path, setViewMode])

  const handleToggleTypeset = useCallback(() => {
    setShowTypeset((prev) => !prev)
  }, [setShowTypeset])

  const handleToggleJapOverlay = useCallback(() => {
    setShowJapOverlay((prev) => !prev)
  }, [setShowJapOverlay])

  return {
    handleBrushClean,
    handleOcrSingleBlock,
    handleSetBlockClass,
    handleBrushResize,
    handleToggleViewMode,
    handleToggleTypeset,
    handleToggleJapOverlay,
  }
}
