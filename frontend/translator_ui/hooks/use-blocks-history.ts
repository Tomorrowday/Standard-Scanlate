// manga_ui/hooks/use-blocks-history.ts
// Стек истории Undo / Redo (до 30 шагов) и откат шага клина на бэкенде

import { useState, useRef, useCallback } from "react"
import type { PageItem, PageStatus, TextBlock } from "@/lib/types"
import { undoLastCleanStep } from "@/lib/api"

const MAX_HISTORY_STEPS = 30

interface HistorySnapshot {
  blocks: TextBlock[]
  selectedId: string | null
  hasCleanStep?: boolean
}

function cloneBlocks(blocks: TextBlock[]): TextBlock[] {
  // Глубокая копия вложенных объектов (warp, japOffset, originalInkBox):
  // иначе Undo/Redo делит мутируемые ссылки с текущими блоками.
  return blocks.map((b) => ({
    ...b,
    warp: b.warp
      ? {
          ...b.warp,
          grid: b.warp.grid ? b.warp.grid.map((p) => [p[0], p[1]] as [number, number]) : undefined,
        }
      : undefined,
    japOffset: b.japOffset ? { ...b.japOffset } : undefined,
    originalInkBox: b.originalInkBox ? { ...b.originalInkBox } : undefined,
  }))
}

export interface UseBlocksHistoryProps {
  textBlocksRef: React.MutableRefObject<TextBlock[]>
  selectedIdRef: React.MutableRefObject<string | null>
  currentPageRef: React.MutableRefObject<PageItem | null>
  setTextBlocks: React.Dispatch<React.SetStateAction<TextBlock[]>>
  setSelectedId: React.Dispatch<React.SetStateAction<string | null>>
  /** Помечает страницу грязной и инкрементирует ревизию правок. */
  markDirty: () => void
  onPageStatusUpdate: (pageId: number, status: PageStatus, cleanPath?: string) => void
}

export interface UseBlocksHistoryReturn {
  canUndo: boolean
  canRedo: boolean
  pushUndoSnapshot: (hasCleanStep?: boolean) => void
  recordCleanAction: () => void
  undo: () => Promise<void>
  redo: () => void
  resetHistory: () => void
  discardLastSnapshot: () => void
  getHistoryDepth: () => number
  truncateHistory: (depth: number) => void
}

export function useBlocksHistory({
  textBlocksRef,
  selectedIdRef,
  currentPageRef,
  setTextBlocks,
  setSelectedId,
  markDirty,
  onPageStatusUpdate,
}: UseBlocksHistoryProps): UseBlocksHistoryReturn {
  const [canUndo, setCanUndo] = useState(false)
  const [canRedo, setCanRedo] = useState(false)

  const undoStackRef = useRef<HistorySnapshot[]>([])
  const redoStackRef = useRef<HistorySnapshot[]>([])

  const syncHistoryFlags = useCallback(() => {
    setCanUndo(undoStackRef.current.length > 0)
    setCanRedo(redoStackRef.current.length > 0)
  }, [])

  const resetHistory = useCallback(() => {
    undoStackRef.current = []
    redoStackRef.current = []
    syncHistoryFlags()
  }, [syncHistoryFlags])

  const pushUndoSnapshot = useCallback(
    (hasCleanStep = false) => {
      const snap: HistorySnapshot = {
        blocks: cloneBlocks(textBlocksRef.current),
        selectedId: selectedIdRef.current,
        hasCleanStep,
      }
      undoStackRef.current.push(snap)
      if (undoStackRef.current.length > MAX_HISTORY_STEPS) {
        undoStackRef.current.shift()
      }
      redoStackRef.current = []
      syncHistoryFlags()
    },
    [syncHistoryFlags, textBlocksRef, selectedIdRef]
  )

  const recordCleanAction = useCallback(() => {
    pushUndoSnapshot(true)
  }, [pushUndoSnapshot])

  const discardLastSnapshot = useCallback(() => {
    undoStackRef.current.pop()
    syncHistoryFlags()
  }, [syncHistoryFlags])

  const getHistoryDepth = useCallback(() => undoStackRef.current.length, [])

  /** Обрезает историю до глубины, зафиксированной при открытии редактора. */
  const truncateHistory = useCallback((depth: number) => {
    if (undoStackRef.current.length > depth) {
      undoStackRef.current.length = Math.max(0, depth)
      syncHistoryFlags()
    }
  }, [syncHistoryFlags])

  const undo = useCallback(async () => {
    if (undoStackRef.current.length === 0) return
    const snapshot = undoStackRef.current.pop()!

    redoStackRef.current.push({
      blocks: cloneBlocks(textBlocksRef.current),
      selectedId: selectedIdRef.current,
      hasCleanStep: false,
    })
    if (redoStackRef.current.length > MAX_HISTORY_STEPS) {
      redoStackRef.current.shift()
    }

    markDirty()
    const restored = cloneBlocks(snapshot.blocks)
    setTextBlocks(restored)
    textBlocksRef.current = restored
    setSelectedId(snapshot.selectedId)
    selectedIdRef.current = snapshot.selectedId
    syncHistoryFlags()

    if (snapshot.hasCleanStep && currentPageRef.current) {
      // Страницу фиксируем до await: иначе после отката читаем уже другую.
      const targetPageId = currentPageRef.current.id
      try {
        const res = await undoLastCleanStep(targetPageId)
        if (res?.success && res?.restored_from_backup) {
          onPageStatusUpdate(
            targetPageId,
            (res.page_status as PageStatus) || "cleaned",
            res.clean_path ?? ""
          )
        }
      } catch (e) {
        console.warn("Не удалось откатить шаг клина на бэкенде:", e)
      }
    }
  }, [
    onPageStatusUpdate,
    syncHistoryFlags,
    textBlocksRef,
    selectedIdRef,
    currentPageRef,
    setTextBlocks,
    setSelectedId,
    markDirty,
  ])

  const redo = useCallback(() => {
    if (redoStackRef.current.length === 0) return
    const nextSnap = redoStackRef.current.pop()!

    undoStackRef.current.push({
      blocks: cloneBlocks(textBlocksRef.current),
      selectedId: selectedIdRef.current,
      hasCleanStep: false,
    })
    if (undoStackRef.current.length > MAX_HISTORY_STEPS) {
      undoStackRef.current.shift()
    }

    markDirty()
    const restored = cloneBlocks(nextSnap.blocks)
    setTextBlocks(restored)
    textBlocksRef.current = restored
    setSelectedId(nextSnap.selectedId)
    selectedIdRef.current = nextSnap.selectedId
    syncHistoryFlags()
  }, [syncHistoryFlags, textBlocksRef, selectedIdRef, setTextBlocks, setSelectedId, markDirty])

  return {
    canUndo,
    canRedo,
    pushUndoSnapshot,
    recordCleanAction,
    undo,
    redo,
    resetHistory,
    discardLastSnapshot,
    getHistoryDepth,
    truncateHistory,
  }
}
