// manga_ui/hooks/use-page-pipelines.ts
/**
 * Хук конвейеров обработки страницы (AutoDetect, Clean, Export, FullAuto).
 * Оркестратор пайплайнов: стейты загрузки и делегирование в hooks/pipelines/*
 */

import { useState } from "react"
import type { PageItem, PageStatus, TextBlock, TitleSettings } from "@/lib/types"
import type { PagePipelineContext } from "./pipelines/types"
import { executeAutoDetect, executeOcrAllBlocks } from "./pipelines/detect-ocr-pipeline"
import { executeCleanPage, executeRevertClean } from "./pipelines/clean-pipeline"
import { executeExportPage, executeFullAuto } from "./pipelines/export-fullauto-pipeline"

export interface UsePagePipelinesProps {
  currentPage: PageItem | null
  setCurrentPage: React.Dispatch<React.SetStateAction<PageItem | null>>
  textBlocks: TextBlock[]
  setTextBlocks: React.Dispatch<React.SetStateAction<TextBlock[]>>
  textBlocksRef: React.MutableRefObject<TextBlock[]>
  globalSettings: TitleSettings
  setSelectedId: (id: string | null) => void
  saveBlocks: (refreshSpeakers?: boolean) => Promise<void>
  saveBlocksExplicit: (
    targetPageId: number,
    blocksToSave: TextBlock[],
    refreshSpeakers?: boolean
  ) => Promise<void>
  markDirty: () => void
  isCurrentPage: (pageId: number) => boolean
  applyBlocksForPage: (pageId: number, next: TextBlock[]) => void
  recordCleanAction: () => void
  discardLastSnapshot: () => void
  onPageStatusUpdate: (pageId: number, status: PageStatus, cleanPath?: string) => void
  setShowTypeset: (show: boolean) => void
  setViewMode: (mode: "original" | "clean") => void
  cleanCacheBuster: number
}

export interface UsePagePipelinesReturn {
  isDetecting: boolean
  setIsDetecting: (value: boolean) => void
  isOcrRunning: boolean
  isCleaning: boolean
  isRevertingClean: boolean
  isFullAuto: boolean
  isExporting: boolean
  isExportSuccess: boolean
  handleAutoDetect: () => Promise<void>
  handleOcrAllBlocks: () => Promise<void>
  handleCleanPage: (mode?: "auto" | "lama" | "white") => Promise<void>
  handleRevertClean: () => Promise<void>
  handleExportPage: () => Promise<void>
  handleFullAuto: () => Promise<void>
}

export function usePagePipelines(props: UsePagePipelinesProps): UsePagePipelinesReturn {
  const [isDetecting, setIsDetecting] = useState(false)
  const [isOcrRunning, setIsOcrRunning] = useState(false)
  const [isCleaning, setIsCleaning] = useState(false)
  const [isRevertingClean, setIsRevertingClean] = useState(false)
  const [isFullAuto, setIsFullAuto] = useState(false)
  const [isExporting, setIsExporting] = useState(false)
  const [isExportSuccess, setIsExportSuccess] = useState(false)

  const ctx: PagePipelineContext = {
    ...props,
    setIsDetecting,
    setIsOcrRunning,
    setIsCleaning,
    setIsRevertingClean,
    setIsFullAuto,
    setIsExporting,
    setIsExportSuccess,
  }

  const handleAutoDetect = () => executeAutoDetect(ctx)
  const handleOcrAllBlocks = () => executeOcrAllBlocks(ctx)
  const handleCleanPage = (mode: "auto" | "lama" | "white" = "auto") => executeCleanPage(ctx, mode)
  const handleRevertClean = () => executeRevertClean(ctx)
  const handleExportPage = () => executeExportPage(ctx)
  const handleFullAuto = () => executeFullAuto(ctx, handleAutoDetect)

  return {
    isDetecting,
    setIsDetecting,
    isOcrRunning,
    isCleaning,
    isRevertingClean,
    isFullAuto,
    isExporting,
    isExportSuccess,
    handleAutoDetect,
    handleOcrAllBlocks,
    handleCleanPage,
    handleRevertClean,
    handleExportPage,
    handleFullAuto,
  }
}
