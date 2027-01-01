"use client"

// manga_ui/components/image-viewer.tsx
/**
 * Контракт вьювера страницы манги (разметка баблов, масштабирование, ретушь кистью, режим проверки японского текста).
 */

import type React from "react"
import { useRef, useState, useCallback, useEffect, useLayoutEffect, useMemo } from "react"
import { FolderOpen, Loader2 } from "lucide-react"
import type { TextBlock, TextWarp, WarpPreset } from "@/lib/types"
import {
  createPresetWarp,
  DEFAULT_STROKE_WIDTH,
  normalizeTextWarp,
  setPageImageMetrics,
  usePageImageMetrics,
} from "@/lib/typeset"
import { releaseVram, type BrushMaskRect } from "@/lib/api/pages"
import { notifyInfo } from "@/lib/ui-feedback"
import { useUiLayerOpen } from "@/lib/ui-layer-store"
import {
  anchorUnderPoint,
  clampViewerZoom,
  scrollDeltaForAnchor,
  stepViewerZoom,
  zoomForWheelDelta,
  type ViewportAnchor,
} from "@/lib/viewer-zoom"
import { useHotkeysConfig } from "@/hooks/use-manga-hotkeys"
import { useBoxTransform, type DrawRect } from "@/hooks/use-box-transform"
import {
  useBrushTool,
  type BrushMode,
  type BrushPaintTool,
  type BrushWorkflow,
} from "@/hooks/use-brush-tool"
import { BubbleOverlayItem } from "@/components/image-viewer/bubble-overlay-item"
import { TextAntialiasingDefs } from "@/components/image-viewer/text-antialiasing-defs"
import { computeJapPlatePlacements } from "@/components/image-viewer/jap-overlay-placement"
import { ViewerHeaderToolbar } from "@/components/image-viewer/viewer-header-toolbar"
import { ViewerFooterHints } from "@/components/image-viewer/viewer-footer-hints"
import { BrushMaskToolbar } from "@/components/image-viewer/brush-mask-toolbar"
import { WarpToolbar, type WarpParamKey } from "@/components/image-viewer/warp-toolbar"

export interface BrushAutoMaskRequest {
  id: number
  pageId: number
  maskBase64: string
  maskRect: BrushMaskRect
}

export interface ImageViewerProps {
  imageSrc: string | null
  pageId?: number | null
  textBlocks: TextBlock[]
  selectedId: string | null
  titleId?: number | null
  showTypeset?: boolean
  showJapOverlay: boolean
  pageNumber?: number
  hasCleanScan?: boolean
  viewMode: "original" | "clean"
  defaultFontSize?: number
  /** Умножать Auto-кегль на базовый кегль тайтла. */
  autoFontScaleWithBase?: boolean
  /** Автоматически превращать пустой бабл речи в овал после ввода перевода. */
  autoOvalBubble?: boolean
  /** Авто-переориентация Free-Text (класс 2) после первого перевода. */
  autoReshapeFreeText?: boolean
  freeTextAspectRatio?: number
  /** Толщина обводки текста в px базовой страницы 1200px. */
  strokeWidth?: number
  brushSize: number
  brushMode: BrushMode
  brushWorkflow: BrushWorkflow
  brushTool: BrushPaintTool
  /** Сбрасывает накопленную маску (после подтверждённой смены инструмента/страницы). */
  brushMaskResetKey?: number
  onBrushResize: (delta: number) => void
  onBrushModeChange: (mode: BrushMode) => void
  onBrushWorkflowChange: (workflow: BrushWorkflow) => void
  onBrushToolChange: (tool: BrushPaintTool) => void
  onBrushDraftChange?: (hasDraft: boolean) => void
  /** Результат U-Net-маски для добавления в текущий набросок. */
  autoMaskRequest?: BrushAutoMaskRequest | null
  autoMaskBusy?: boolean
  autoMaskEligibleCount?: number
  onAutoMask?: () => void
  onAutoMaskHandled?: (id: number) => void
  activeTool: "box" | "brush"
  /** Режим деформации текста выделенного блока. */
  warpMode?: boolean
  onToggleWarp?: () => void
  isFullscreen?: boolean
  onToolChange: (tool: "box" | "brush") => void
  onToggleViewMode: () => void
  onToggleFullscreen?: () => void
  onSelect: (id: string | null) => void
  onDrawComplete: (rect: DrawRect, img: HTMLImageElement, existingId?: string, rotation?: number) => void
  onUpdateBlock?: (id: string, patch: Partial<TextBlock>) => void
  onUpdateBlockTransient?: (id: string, patch: Partial<TextBlock>) => void
  getHistoryDepth?: () => number
  onTruncateHistory?: (depth: number) => void
  onBrushClean?: (
    maskBase64: string,
    mode: BrushMode,
    maskRect?: BrushMaskRect
  ) => Promise<boolean | void>
}

function normalize(a: number, b: number) {
  return { start: Math.min(a, b), size: Math.abs(a - b) }
}

const useIsomorphicLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect

/** Внутренние отступы области просмотра (p-12 = 48px с каждой стороны). */
const VIEWPORT_PADDING = 48
const MIN_PAGE_WIDTH = 160
const KEYBOARD_PAN_STEP = 96

function isEditableEventTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  return (
    target.isContentEditable ||
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT"
  )
}

export function ImageViewer({
  imageSrc,
  pageId = null,
  textBlocks,
  selectedId,
  titleId,
  showTypeset = false,
  showJapOverlay,
  pageNumber,
  hasCleanScan = false,
  viewMode,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  autoOvalBubble = true,
  autoReshapeFreeText = false,
  freeTextAspectRatio = 1.5,
  strokeWidth = DEFAULT_STROKE_WIDTH,
  brushSize,
  brushMode,
  brushWorkflow,
  brushTool,
  brushMaskResetKey = 0,
  onBrushResize,
  onBrushModeChange,
  onBrushWorkflowChange,
  onBrushToolChange,
  onBrushDraftChange,
  autoMaskRequest = null,
  autoMaskBusy = false,
  autoMaskEligibleCount = 0,
  onAutoMask,
  onAutoMaskHandled,
  activeTool,
  warpMode = false,
  onToggleWarp,
  isFullscreen = false,
  onToolChange,
  onToggleViewMode,
  onToggleFullscreen,
  onSelect,
  onDrawComplete,
  onUpdateBlock,
  onUpdateBlockTransient,
  getHistoryDepth,
  onTruncateHistory,
  onBrushClean,
}: ImageViewerProps) {
  const imgRef = useRef<HTMLImageElement | null>(null)
  // DOM-узел картинки как state: на первом рендере ref ещё null, а дочерним
  // компонентам он нужен сразу для расчёта вёрстки.
  const [imgEl, setImgEl] = useState<HTMLImageElement | null>(null)
  const setImgRef = useCallback((el: HTMLImageElement | null) => {
    imgRef.current = el
    setImgEl(el)
  }, [])
  const { hotkeys } = useHotkeysConfig()
  const uiLayerOpen = useUiLayerOpen()

  const [origin, setOrigin] = useState<{ x: number; y: number } | null>(null)
  const [draft, setDraft] = useState<DrawRect | null>(null)

  // Черновик деформации: живёт, пока тянут узел сетки или ползунок, и
  // коммитится одним шагом Undo в onUpdateBlock (без транзиентной записи в блок).
  const [warpDraft, setWarpDraft] = useState<TextWarp | null>(null)
  const warpDraftRef = useRef<TextWarp | null>(null)
  const selectedBlock = useMemo(
    () => textBlocks.find((b) => b.id === selectedId) ?? null,
    [textBlocks, selectedId]
  )
  const selectedWarp = useMemo(
    () => normalizeTextWarp(selectedBlock?.warp),
    [selectedBlock?.warp]
  )
  const effectiveSelectedWarp = warpDraft ?? selectedWarp
  const canWarp = Boolean(selectedBlock && selectedBlock.rusText?.trim())

  useEffect(() => {
    warpDraftRef.current = null
    setWarpDraft(null)
  }, [selectedId, warpMode, pageId])

  // Масштаб вьювера: 1 = страница по ширине области просмотра.
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const [zoom, setZoom] = useState(1)
  const zoomRef = useRef(zoom)
  zoomRef.current = zoom
  const [fitWidth, setFitWidth] = useState(0)
  const pendingAnchorRef = useRef<ViewportAnchor | null>(null)
  const imageSrcRef = useRef(imageSrc)
  imageSrcRef.current = imageSrc

  // Панорамирование: средняя кнопка мыши или Space + левая кнопка.
  const [panning, setPanning] = useState(false)
  const [spacePanReady, setSpacePanReady] = useState(false)
  const spacePanReadyRef = useRef(false)
  const panSessionRef = useRef<{
    startX: number
    startY: number
    scrollLeft: number
    scrollTop: number
  } | null>(null)

  // Единственный ResizeObserver на <img>: публикует natural + отображаемый
  // размер в общий стор, из которого читают все баблы и JP-плашки.
  useEffect(() => {
    const img = imgEl
    if (!img) return

    const publish = () => {
      if (!img.naturalWidth || !img.clientWidth || !img.clientHeight) return
      setPageImageMetrics(
        img.naturalWidth,
        img.naturalHeight,
        img.clientWidth,
        img.clientHeight
      )
    }

    publish()
    const observer = new ResizeObserver(publish)
    observer.observe(img)
    window.addEventListener("resize", publish)
    return () => {
      observer.disconnect()
      window.removeEventListener("resize", publish)
    }
  }, [imgEl, imageSrc])

  const pageMetrics = usePageImageMetrics()

  // Ширина страницы в режиме 100%: область просмотра минус внутренние отступы.
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return

    const measure = () => {
      const width = Math.max(
        MIN_PAGE_WIDTH,
        viewport.clientWidth - VIEWPORT_PADDING * 2
      )
      setFitWidth((prev) => (Math.abs(prev - width) < 0.5 ? prev : width))
    }

    measure()
    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(measure)
      observer.observe(viewport)
    }
    window.addEventListener("resize", measure)
    return () => {
      observer?.disconnect()
      window.removeEventListener("resize", measure)
    }
  }, [])

  const applyZoom = useCallback((nextZoom: number, clientX: number, clientY: number) => {
    const clamped = clampViewerZoom(nextZoom)
    if (Math.abs(clamped - zoomRef.current) < 0.0005) return
    const img = imgRef.current
    if (!img) return
    pendingAnchorRef.current = anchorUnderPoint(
      img.getBoundingClientRect(),
      clientX,
      clientY
    )
    zoomRef.current = clamped
    setZoom(clamped)
  }, [])

  const zoomAtViewportCenter = useCallback(
    (nextZoom: number) => {
      const viewport = viewportRef.current
      if (!viewport) return
      const rect = viewport.getBoundingClientRect()
      applyZoom(
        nextZoom,
        rect.left + viewport.clientWidth / 2,
        rect.top + viewport.clientHeight / 2
      )
    },
    [applyZoom]
  )

  const handleZoomIn = useCallback(() => {
    zoomAtViewportCenter(stepViewerZoom(zoomRef.current, 1))
  }, [zoomAtViewportCenter])

  const handleZoomOut = useCallback(() => {
    zoomAtViewportCenter(stepViewerZoom(zoomRef.current, -1))
  }, [zoomAtViewportCenter])

  const handleZoomReset = useCallback(() => {
    pendingAnchorRef.current = null
    zoomRef.current = 1
    setZoom(1)
    viewportRef.current?.scrollTo({ left: 0, top: 0 })
  }, [])

  // При смене страницы сохраняем установленный масштаб, но возвращаем
  // прокрутку в начало новой страницы.
  const previousPageIdRef = useRef(pageId)
  useEffect(() => {
    if (previousPageIdRef.current === pageId) return
    previousPageIdRef.current = pageId
    pendingAnchorRef.current = null
    viewportRef.current?.scrollTo({ left: 0, top: 0 })
  }, [pageId])

  // После пересчёта ширины страницы возвращаем точку под курсором на место.
  useIsomorphicLayoutEffect(() => {
    const anchor = pendingAnchorRef.current
    if (!anchor) return
    const viewport = viewportRef.current
    const img = imgRef.current
    if (!viewport || !img) {
      pendingAnchorRef.current = null
      return
    }
    const delta = scrollDeltaForAnchor(img.getBoundingClientRect(), anchor)
    viewport.scrollLeft += delta.left
    viewport.scrollTop += delta.top
    pendingAnchorRef.current = null
  }, [zoom, fitWidth])

  const prevToolRef = useRef(activeTool)
  useEffect(() => {
    if (prevToolRef.current === "brush" && activeTool !== "brush") {
      releaseVram()
    }
    prevToolRef.current = activeTool
  }, [activeTool])

  // Один unmount-cleanup: при смене инструмента VRAM освобождает эффект выше,
  // иначе releaseVram() вызывался дважды (на смене и в cleanup).
  const activeToolRef = useRef(activeTool)
  activeToolRef.current = activeTool
  useEffect(() => {
    return () => {
      if (activeToolRef.current === "brush") {
        releaseVram()
      }
    }
  }, [])

  const pointFromEvent = useCallback((e: React.MouseEvent | MouseEvent) => {
    const img = imgRef.current
    if (!img) return null
    const rect = img.getBoundingClientRect()
    // Не ограничиваем [0, 1]: баблы можно выносить за пределы страницы.
    const x = (e.clientX - rect.left) / rect.width
    const y = (e.clientY - rect.top) / rect.height
    return { x, y }
  }, [])

  const handleTransformComplete = useCallback(
    (rect: DrawRect, img: HTMLImageElement, id: string, rot: number) => {
      onDrawComplete(rect, img, id, rot)
    },
    [onDrawComplete]
  )

  const { isEditing, editId, editType, activeBox, activeRotation, startTransform } = useBoxTransform(
    imgRef,
    pointFromEvent,
    handleTransformComplete
  )

  const {
    brushCanvasRef,
    cursorRef,
    isBrushProcessing,
    maskStrokeCount,
    handleBrushMouseDown,
    handleBrushMouseMove,
    handleBrushMouseUp,
    handleBrushMouseLeave,
    handleApplyMask,
    handleClearMask,
    handleAddRasterMask,
  } = useBrushTool({
    imgRef,
    pageId,
    brushSize,
    brushMode,
    brushWorkflow,
    brushTool,
    imageSrc,
    maskResetKey: brushMaskResetKey,
    onBrushClean,
    onBrushResize,
    onDraftChange: onBrushDraftChange,
  })

  const isBrushProcessingRef = useRef(isBrushProcessing)
  isBrushProcessingRef.current = isBrushProcessing

  // Добавление U-Net-маски в набросок после успешного ответа бэкенда.
  useEffect(() => {
    if (!autoMaskRequest) return
    const request = autoMaskRequest
    let cancelled = false
    void (async () => {
      if (request.pageId !== pageId) {
        onAutoMaskHandled?.(request.id)
        return
      }
      await handleAddRasterMask(request.maskBase64, request.maskRect)
      if (!cancelled) onAutoMaskHandled?.(request.id)
    })()
    return () => {
      cancelled = true
    }
  }, [autoMaskRequest, pageId, handleAddRasterMask, onAutoMaskHandled])

  // Ctrl+колесо — масштаб. Нативный не-пассивный слушатель нужен, чтобы
  // отменить встроенный зум браузера; Shift+колесо (размер кисти) обрабатывает
  // useBrushTool на канвасе и сюда не попадает.
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return

    const handleWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      if (!imageSrcRef.current || !imgRef.current) return
      e.preventDefault()
      // Не меняем геометрию под активным мазком или во время обработки.
      if (e.buttons !== 0 || isBrushProcessingRef.current) return
      applyZoom(zoomForWheelDelta(zoomRef.current, e.deltaY), e.clientX, e.clientY)
    }

    viewport.addEventListener("wheel", handleWheel, { passive: false })
    return () => viewport.removeEventListener("wheel", handleWheel)
  }, [applyZoom])

  // Панорамирование: движение/отпускание мыши слушаем на window, чтобы
  // перетаскивание не обрывалось при выходе курсора за пределы вьювера.
  useEffect(() => {
    const handleMove = (e: MouseEvent) => {
      const session = panSessionRef.current
      const viewport = viewportRef.current
      if (!session || !viewport) return
      viewport.scrollLeft = session.scrollLeft - (e.clientX - session.startX)
      viewport.scrollTop = session.scrollTop - (e.clientY - session.startY)
    }
    const handleUp = () => {
      if (!panSessionRef.current) return
      panSessionRef.current = null
      setPanning(false)
    }
    window.addEventListener("mousemove", handleMove)
    window.addEventListener("mouseup", handleUp)
    window.addEventListener("blur", handleUp)
    return () => {
      window.removeEventListener("mousemove", handleMove)
      window.removeEventListener("mouseup", handleUp)
      window.removeEventListener("blur", handleUp)
    }
  }, [])

  // Space временно включает режим панорамирования, не переключая инструмент.
  useEffect(() => {
    const resetSpacePan = () => {
      spacePanReadyRef.current = false
      setSpacePanReady(false)
    }
    if (uiLayerOpen) {
      resetSpacePan()
      return
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat) return
      if (isEditableEventTarget(e.target) || !imageSrcRef.current) return
      e.preventDefault()
      spacePanReadyRef.current = true
      setSpacePanReady(true)
      if (cursorRef.current) cursorRef.current.style.display = "none"
    }
    const handleKeyUp = (e: KeyboardEvent) => {
      if (e.code !== "Space") return
      resetSpacePan()
    }

    window.addEventListener("keydown", handleKeyDown)
    window.addEventListener("keyup", handleKeyUp)
    window.addEventListener("blur", resetSpacePan)
    return () => {
      window.removeEventListener("keydown", handleKeyDown)
      window.removeEventListener("keyup", handleKeyUp)
      window.removeEventListener("blur", resetSpacePan)
    }
  }, [uiLayerOpen])

  // Стрелки прокручивают увеличенный скан по всем четырём направлениям.
  // Слушатель всплывающий: если действие перехватил глобальный хоткей
  // (capture-фаза), событие уже помечено defaultPrevented и мы его не трогаем.
  useEffect(() => {
    if (uiLayerOpen) return
    const handleArrowKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return
      if (isEditableEventTarget(e.target) || !imageSrcRef.current) return
      const viewport = viewportRef.current
      if (!viewport) return

      let dx = 0
      let dy = 0
      if (e.code === "ArrowLeft") dx = -KEYBOARD_PAN_STEP
      else if (e.code === "ArrowRight") dx = KEYBOARD_PAN_STEP
      else if (e.code === "ArrowUp") dy = -KEYBOARD_PAN_STEP
      else if (e.code === "ArrowDown") dy = KEYBOARD_PAN_STEP
      else return

      e.preventDefault()
      viewport.scrollLeft += dx
      viewport.scrollTop += dy
    }

    window.addEventListener("keydown", handleArrowKey)
    return () => window.removeEventListener("keydown", handleArrowKey)
  }, [uiLayerOpen])

  const handleViewportMouseDownCapture = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!imageSrc) return
    const wantsPan = e.button === 1 || (e.button === 0 && spacePanReadyRef.current)
    if (!wantsPan) return
    const viewport = viewportRef.current
    if (!viewport) return
    e.preventDefault()
    e.stopPropagation()
    if (cursorRef.current) cursorRef.current.style.display = "none"
    panSessionRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      scrollLeft: viewport.scrollLeft,
      scrollTop: viewport.scrollTop,
    }
    setPanning(true)
  }

  const handleToolChange = (tool: "box" | "brush") => {
    onToolChange(tool)
    if (tool === "box" && cursorRef.current) cursorRef.current.style.display = "none"
  }

  const commitWarp = useCallback(
    (next: TextWarp | undefined) => {
      if (!selectedId) return
      const normalized = next ? normalizeTextWarp(next) : undefined
      onUpdateBlock?.(selectedId, { warp: normalized })
      warpDraftRef.current = null
      setWarpDraft(null)
    },
    [onUpdateBlock, selectedId]
  )

  const commitWarpDraft = useCallback(() => {
    const draftWarp = warpDraftRef.current
    if (draftWarp) commitWarp(draftWarp)
  }, [commitWarp])

  const handleDoneWarp = useCallback(() => {
    const draftWarp = warpDraftRef.current
    if (draftWarp) commitWarp(draftWarp)
    onToggleWarp?.()
  }, [commitWarp, onToggleWarp])

  const handleToolbarToggleWarp = useCallback(() => {
    if (warpMode) handleDoneWarp()
    else onToggleWarp?.()
  }, [warpMode, handleDoneWarp, onToggleWarp])

  const handleWarpPresetChange = useCallback(
    (preset: WarpPreset) => {
      if (!selectedBlock) return
      if (preset === "none") {
        commitWarp(undefined)
        return
      }
      const base = warpDraftRef.current ?? selectedWarp
      if (preset === "custom") {
        // Из пресета — запекаем текущую форму в сетку; из «Нет» — ровная сетка.
        commitWarp(createPresetWarp("custom", base))
        return
      }
      if (preset === "perspective") {
        // Из «Нет» — ровный квад (углы сразу на тексте), из другой формы — её 4 угла.
        commitWarp(createPresetWarp("perspective", base))
        return
      }
      const isParametric =
        base &&
        base.preset !== "none" &&
        base.preset !== "custom" &&
        base.preset !== "perspective"
      let seed = isParametric
        ? base
        : {
            preset: "arc" as WarpPreset,
            bend: 50,
            distortH: 0,
            distortV: 0,
            flipH: Boolean(base?.flipH),
            flipV: Boolean(base?.flipV),
          }
      // Первый выбор пресета (или после свободной сетки/перспективы) не должен быть плоским.
      if (
        seed.bend === 0 &&
        seed.distortH === 0 &&
        seed.distortV === 0
      ) {
        seed = { ...seed, bend: 50 }
      }
      commitWarp(createPresetWarp(preset, seed))
    },
    [selectedBlock, selectedWarp, commitWarp]
  )

  const handleWarpToggleFlip = useCallback(
    (axis: "h" | "v") => {
      if (!selectedBlock) return
      const base: TextWarp =
        warpDraftRef.current ?? selectedWarp ?? createPresetWarp("none")
      const key = axis === "h" ? "flipH" : "flipV"
      const next: TextWarp = { ...base, [key]: !base[key] }
      commitWarp(next)
    },
    [selectedBlock, selectedWarp, commitWarp]
  )

  const handleWarpParamPreview = useCallback(
    (key: WarpParamKey, value: number) => {
      if (!selectedBlock) return
      const base = warpDraftRef.current ?? selectedWarp
      if (!base || base.preset === "none" || base.preset === "custom") return
      const next: TextWarp = { ...base, [key]: value }
      warpDraftRef.current = next
      setWarpDraft(next)
    },
    [selectedBlock, selectedWarp]
  )

  const handleWarpPreviewFromMesh = useCallback((next: TextWarp) => {
    warpDraftRef.current = next
    setWarpDraft(next)
  }, [])

  const handleWarpCommitFromMesh = useCallback(
    (next: TextWarp | undefined) => {
      commitWarp(next)
    },
    [commitWarp]
  )

  const handleWarpReset = useCallback(() => {
    commitWarp(undefined)
  }, [commitWarp])

  useEffect(() => {
    if (!warpMode || uiLayerOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      const target = e.target instanceof HTMLElement ? e.target : null
      // Из полей панели деформации Esc тоже выходит из режима,
      // а из textarea/полей карточки редактирования — нет.
      if (isEditableEventTarget(e.target) && !target?.closest("[data-warp-toolbar]")) {
        return
      }
      e.preventDefault()
      handleDoneWarp()
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [warpMode, uiLayerOpen, handleDoneWarp])

  // В режиме маски применять её к Cleaned, если она есть, а рисовать можно
  // было бы поверх Original — при первом мазке переключаем просмотр на Cleaned.
  // Сам мазок не начинаем: изображение под курсором успеет смениться.
  const handleCanvasBrushMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (brushWorkflow === "deferred" && hasCleanScan && viewMode !== "clean") {
      onToggleViewMode()
      notifyInfo("Маска применяется к очищенной версии — переключил на Cleaned. Нарисуйте область ещё раз.")
      return
    }
    handleBrushMouseDown(e)
  }

  const handleMouseDown = (e: React.MouseEvent) => {
    if (activeTool === "brush" || warpMode) return
    // Правый/средний клик не должен начинать рисовать рамку.
    if (e.button !== 0) return
    if (!imageSrc || isEditing) return
    const p = pointFromEvent(e)
    if (!p) return
    onSelect(null)
    setOrigin(p)
    setDraft({ x: p.x, y: p.y, width: 0, height: 0, rotation: 0 })
  }

  // Свежий черновик для обработчиков window: не пересоздаём подписки на каждый mousemove.
  const draftRef = useRef<DrawRect | null>(null)
  draftRef.current = draft

  const finishDraw = useCallback(() => {
    if (activeTool === "brush" || warpMode) return
    const currentDraft = draftRef.current
    // Гасим черновик сразу: mouseup приходит и в React-обработчик, и в window —
    // повторный вызов не должен создать второй бабл.
    draftRef.current = null
    if (currentDraft && imgRef.current && currentDraft.width > 0.01 && currentDraft.height > 0.01) {
      onDrawComplete(currentDraft, imgRef.current, undefined, 0)
    }
    setOrigin(null)
    setDraft(null)
  }, [activeTool, warpMode, onDrawComplete])

  // Рисование рамки продолжается, даже если курсор вышел за пределы картинки:
  // завершаем только по mouseup в любом месте окна.
  useEffect(() => {
    if (!origin || activeTool === "brush") return

    const handleWindowMove = (e: MouseEvent) => {
      const p = pointFromEvent(e)
      if (!p) return
      const hx = normalize(origin.x, p.x)
      const hy = normalize(origin.y, p.y)
      setDraft({ x: hx.start, y: hy.start, width: hx.size, height: hy.size, rotation: 0 })
    }

    window.addEventListener("mousemove", handleWindowMove)
    window.addEventListener("mouseup", finishDraw)
    return () => {
      window.removeEventListener("mousemove", handleWindowMove)
      window.removeEventListener("mouseup", finishDraw)
    }
  }, [origin, activeTool, pointFromEvent, finishDraw])

  const visibleBoxes = useMemo(() => {
    return draft ? [...textBlocks, { id: "__draft__", ...draft } as TextBlock] : textBlocks
  }, [textBlocks, draft])

  // Стабильный ключ только от геометрии и japText: правка перевода/стиля не
  // должна пересчитывать тысячи пересечений плашек.
  const japPlacementKey = useMemo(
    () =>
      textBlocks
        .map((b) => `${b.id}|${b.x}|${b.y}|${b.width}|${b.height}|${b.japText ?? ""}`)
        .join("\n"),
    [textBlocks]
  )

  // Централизованный расчёт свободных позиций всех JP-плашек страницы:
  // без перекрытий с баблами и между самими плашками.
  const japPlatePlacements = useMemo(() => {
    if (!showJapOverlay) return {}
    return computeJapPlatePlacements(textBlocks, {
      width: pageMetrics.clientW,
      height: pageMetrics.clientH,
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [japPlacementKey, showJapOverlay, pageMetrics.clientW, pageMetrics.clientH])

  return (
    <section className="flex min-h-0 flex-1 min-w-0 flex-col overflow-hidden">
      <TextAntialiasingDefs />
      <ViewerHeaderToolbar
        pageNumber={pageNumber}
        imageSrc={imageSrc}
        activeTool={activeTool}
        brushMode={brushMode}
        brushWorkflow={brushWorkflow}
        brushTool={brushTool}
        brushBusy={isBrushProcessing}
        autoMaskBusy={autoMaskBusy}
        autoMaskEligibleCount={autoMaskEligibleCount}
        onAutoMask={onAutoMask}
        brushSize={brushSize}
        viewMode={viewMode}
        hasCleanScan={hasCleanScan}
        hotkeys={hotkeys}
        zoom={zoom}
        isFullscreen={isFullscreen}
        warpMode={warpMode}
        canWarp={canWarp}
        onToggleWarp={handleToolbarToggleWarp}
        onToolChange={handleToolChange}
        onBrushModeChange={onBrushModeChange}
        onBrushWorkflowChange={onBrushWorkflowChange}
        onBrushResize={onBrushResize}
        onToggleViewMode={onToggleViewMode}
        onZoomIn={handleZoomIn}
        onZoomOut={handleZoomOut}
        onZoomReset={handleZoomReset}
        onToggleFullscreen={onToggleFullscreen}
      />

      {activeTool === "box" && warpMode && imageSrc && (
        <WarpToolbar
          warp={effectiveSelectedWarp}
          hotkeyLabel={hotkeys.toggleWarp?.label || undefined}
          onPresetChange={handleWarpPresetChange}
          onParamPreview={handleWarpParamPreview}
          onParamCommit={commitWarpDraft}
          onToggleFlip={handleWarpToggleFlip}
          onReset={handleWarpReset}
          onDone={handleDoneWarp}
        />
      )}

      {activeTool === "brush" && imageSrc && brushWorkflow === "deferred" && (
        <BrushMaskToolbar
          brushMode={brushMode}
          brushTool={brushTool}
          isProcessing={isBrushProcessing}
          maskStrokeCount={maskStrokeCount}
          hotkeys={hotkeys}
          onBrushToolChange={onBrushToolChange}
          onClearMask={handleClearMask}
          onApplyMask={() => void handleApplyMask()}
        />
      )}

      <div
        ref={viewportRef}
        className={[
          "min-h-0 flex-1 overflow-auto overscroll-contain",
          panning
            ? "cursor-grabbing select-none"
            : spacePanReady
              ? "cursor-grab select-none"
              : "",
        ].join(" ")}
        onMouseDownCapture={handleViewportMouseDownCapture}
      >
        {!imageSrc ? (
          <div className="h-full p-12">
            <div className="flex h-full min-h-[420px] w-full flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-slate-800 bg-slate-900/30 text-slate-500">
              <div className="rounded-full bg-slate-800 p-4 text-indigo-400">
                <FolderOpen className="h-7 w-7" />
              </div>
              <p className="text-sm font-medium text-slate-300">No page selected</p>
              <p className="text-xs text-slate-500">Select a chapter page in the Project Explorer to begin</p>
            </div>
          </div>
        ) : (
          <div className="flex min-h-full w-max min-w-full items-start p-12">
            <div
              className="relative mx-auto shrink-0 select-none"
              style={{
                width:
                  fitWidth > 0
                    ? Math.max(1, Math.round(fitWidth * zoom))
                    : "100%",
              }}
              onMouseDown={handleMouseDown}
              onMouseUp={finishDraw}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                ref={setImgRef}
                crossOrigin="anonymous"
                src={imageSrc}
                alt="Manga page"
                draggable={false}
                onLoad={(e) => {
                  const el = e.currentTarget
                  setPageImageMetrics(
                    el.naturalWidth,
                    el.naturalHeight,
                    el.clientWidth,
                    el.clientHeight
                  )
                }}
                className="block w-full rounded-lg border border-slate-800"
              />

              <canvas
                ref={brushCanvasRef}
                onMouseDown={handleCanvasBrushMouseDown}
                onMouseMove={(e) => {
                  if (panSessionRef.current || spacePanReadyRef.current) return
                  handleBrushMouseMove(e)
                }}
                onMouseUp={handleBrushMouseUp}
                onMouseLeave={handleBrushMouseLeave}
                className={[
                  "absolute inset-0 z-30 touch-none",
                  activeTool === "brush" && !warpMode
                    ? panning
                      ? "pointer-events-auto cursor-grabbing"
                      : spacePanReady
                        ? "pointer-events-auto cursor-grab"
                        : "pointer-events-auto cursor-none"
                    : "pointer-events-none hidden",
                ].join(" ")}
              />

            {activeTool === "brush" && (
              <div
                ref={cursorRef}
                className={[
                  "pointer-events-none absolute left-0 top-0 z-50 rounded-full border-2 shadow-[0_0_0_1.5px_rgba(0,0,0,0.85)] will-change-transform",
                  brushWorkflow === "deferred" && brushTool === "eraser"
                    ? "border-amber-400 bg-amber-400/10"
                    : "border-white",
                ].join(" ")}
                style={{
                  width: brushSize,
                  height: brushSize,
                  display: "none",
                }}
              >
                <div
                  className={[
                    "absolute left-1/2 top-1/2 h-1.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full shadow-[0_0_0_1px_rgba(0,0,0,0.9)]",
                    brushWorkflow === "deferred" && brushTool === "eraser"
                      ? "bg-amber-400"
                      : "bg-white",
                  ].join(" ")}
                />
              </div>
            )}

            {isBrushProcessing && (
              <div className="absolute inset-0 z-40 flex items-center justify-center bg-black/40 backdrop-blur-[1px] rounded-lg">
                <div className="flex items-center gap-2 rounded-lg border border-pink-500/50 bg-slate-950/90 px-3 py-2 text-xs font-medium text-pink-300 shadow-2xl">
                  <Loader2 className="h-4 w-4 animate-spin text-pink-400" />
                  {brushWorkflow === "deferred"
                    ? brushMode === "lama"
                      ? "Очистка маски (LaMa)..."
                      : "Применение заливки..."
                    : brushMode === "lama"
                      ? "LaMa Inpainting..."
                      : "Applying fill..."}
                </div>
              </div>
            )}

            {activeTool === "box" &&
              visibleBoxes.map((box, index) => {
                // Транзиентные drag/rotate-данные передаём только текущему баблу:
                // иначе перетаскивание одного ререндерит остальные 25 на 60 fps.
                const isCurrentEdit = isEditing && editId === box.id
                return (
                <BubbleOverlayItem
                  key={box.id}
                  box={box}
                  index={index}
                  titleId={titleId}
                  isSelected={box.id === selectedId}
                  showTypeset={showTypeset}
                  showJapOverlay={showJapOverlay}
                  warpMode={warpMode}
                  warpOverride={warpMode && box.id === selectedId ? warpDraft : null}
                  onWarpPreview={handleWarpPreviewFromMesh}
                  onWarpCommit={handleWarpCommitFromMesh}
                  autoJapPlacement={japPlatePlacements[box.id] ?? null}
                  imgElement={imgEl}
                  isEditingCurrent={isCurrentEdit}
                  editType={isCurrentEdit ? editType : null}
                  activeBox={isCurrentEdit ? activeBox : null}
                  activeRotation={isCurrentEdit ? activeRotation : 0}
                  defaultFontSize={defaultFontSize}
                  autoFontScaleWithBase={autoFontScaleWithBase}
                  autoOvalBubble={autoOvalBubble}
                  autoReshapeFreeText={autoReshapeFreeText}
                  freeTextAspectRatio={freeTextAspectRatio}
                  strokeWidth={strokeWidth}
                  hasCleanScan={hasCleanScan}
                  onStartTransform={startTransform}
                  onSelect={onSelect}
                  onUpdate={onUpdateBlock}
                  onUpdateTransient={onUpdateBlockTransient}
                  getHistoryDepth={getHistoryDepth}
                  onTruncateHistory={onTruncateHistory}
                />
                )
              })}
            </div>
          </div>
        )}
      </div>

      {imageSrc && (
        <ViewerFooterHints
          activeTool={activeTool}
          brushMode={brushMode}
          brushWorkflow={brushWorkflow}
          brushTool={brushTool}
          warpMode={warpMode}
          hotkeys={hotkeys}
        />
      )}
    </section>
  )
}
