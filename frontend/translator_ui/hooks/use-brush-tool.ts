// manga_ui/hooks/use-brush-tool.ts
/**
 * Хук кисти ретуши и очистки (холст, мазки, экспорт маски).
 *
 * Два режима нанесения:
 * - instant  — текущее поведение: мазок сразу уходит на очистку;
 * - deferred — мазки копятся в маске, ластик корректирует её, а отправка
 *   на очистку происходит по кнопке «Применить».
 */

import { useRef, useState, useCallback, useEffect } from "react"
import type { BrushMaskRect } from "@/lib/api/pages"
import { notifyError, notifyWarning } from "@/lib/ui-feedback"
import {
  MASK_OVERLAY_COLOR,
  clientToImagePoint,
  createMaskRasterLayer,
  drawMaskDot,
  drawMaskSegment,
  redrawMaskCanvas,
  renderMaskExport,
  type BrushPaintTool,
  type BrushWorkflow,
  type MaskLayer,
  type MaskStroke,
} from "@/lib/brush-mask"

export type BrushMode = "lama" | "white" | "black"
export type { BrushPaintTool, BrushWorkflow }

export type BrushWheelModifier = "shift" | "ctrl" | "alt"

/**
 * Модификатор, который нужно зажать вместе с колесом мыши, чтобы изменить
 * размер кисти. Поменяйте значение на "ctrl" или "alt" — обработчик ниже
 * подхватит изменение автоматически.
 */
export const BRUSH_WHEEL_MODIFIER: BrushWheelModifier = "shift"

/** Человекочитаемая подпись модификатора для подсказок в UI. */
export function brushWheelModifierLabel(modifier: BrushWheelModifier): string {
  if (modifier === "ctrl") return "Ctrl"
  if (modifier === "alt") return "Alt"
  return "Shift"
}

export const BRUSH_WHEEL_MODIFIER_LABEL = brushWheelModifierLabel(BRUSH_WHEEL_MODIFIER)

/** Шаг изменения размера кисти за один «щелчок» колеса, px. */
const BRUSH_WHEEL_STEP = 4

/** Прозрачность накопленной маски на экране (цвет непрозрачный, чтобы не было швов). */
const DEFERRED_OVERLAY_OPACITY = "0.62"

function isBrushWheelModifierPressed(e: WheelEvent, modifier: BrushWheelModifier): boolean {
  if (modifier === "ctrl") return e.ctrlKey || e.metaKey
  if (modifier === "alt") return e.altKey
  return e.shiftKey
}

export interface UseBrushToolProps {
  imgRef: React.RefObject<HTMLImageElement | null>
  /** id открытой страницы: при смене недорисованная маска сбрасывается. */
  pageId?: number | null
  brushSize: number
  brushMode: BrushMode
  brushWorkflow: BrushWorkflow
  brushTool: BrushPaintTool
  imageSrc: string | null
  /** Увеличивается родителем, когда нужно принудительно сбросить накопленную маску. */
  maskResetKey?: number
  /** true — маска применена успешно; false — запрос не удался и маску нужно сохранить. */
  onBrushClean?: (maskBase64: string, mode: BrushMode, maskRect?: BrushMaskRect) => Promise<boolean | void>
  /** Изменение размера кисти (вызывается колесом мыши с зажатым модификатором). */
  onBrushResize?: (delta: number) => void
  /** Сообщает родителю, есть ли непустой набросок маски. */
  onDraftChange?: (hasDraft: boolean) => void
}

export interface UseBrushToolReturn {
  brushCanvasRef: React.RefObject<HTMLCanvasElement | null>
  cursorRef: React.RefObject<HTMLDivElement | null>
  isBrushProcessing: boolean
  /** Количество мазков в накопленной маске. */
  maskStrokeCount: number
  handleBrushMouseDown: (e: React.MouseEvent<HTMLCanvasElement>) => void
  handleBrushMouseMove: (e: React.MouseEvent<HTMLCanvasElement>) => void
  handleBrushMouseUp: () => Promise<void>
  handleBrushMouseLeave: () => void
  handleApplyMask: () => Promise<boolean>
  handleClearMask: () => void
  /** Добавляет растровую U-Net-маску в текущий набросок (режим «Маска»). */
  handleAddRasterMask: (maskBase64: string, maskRect: BrushMaskRect) => Promise<boolean>
}

export function useBrushTool({
  imgRef,
  pageId = null,
  brushSize,
  brushMode,
  brushWorkflow,
  brushTool,
  imageSrc,
  maskResetKey = 0,
  onBrushClean,
  onBrushResize,
  onDraftChange,
}: UseBrushToolProps): UseBrushToolReturn {
  const brushCanvasRef = useRef<HTMLCanvasElement>(null)
  const cursorRef = useRef<HTMLDivElement>(null)

  const [isBrushProcessing, setIsBrushProcessing] = useState<boolean>(false)
  const [maskStrokeCount, setMaskStrokeCount] = useState<number>(0)

  // Пока идёт мазок, ResizeObserver/resize не должны перезаписывать размер
  // холста: это мгновенно стирает рисуемый мазок.
  const isBrushPaintingRef = useRef(false)
  const isBrushProcessingRef = useRef(false)

  // Накопленная маска (только для deferred): упорядоченные слои мазков и
  // растровых U-Net-областей. Мазки хранятся в координатах страницы, поэтому
  // переживают изменение размера окна/панелей.
  const layersRef = useRef<MaskLayer[]>([])
  const activeStrokeRef = useRef<MaskStroke | null>(null)
  const lastScreenPointRef = useRef<{ x: number; y: number } | null>(null)

  const pageIdRef = useRef(pageId)
  pageIdRef.current = pageId
  const workflowRef = useRef(brushWorkflow)
  workflowRef.current = brushWorkflow
  const toolRef = useRef(brushTool)
  toolRef.current = brushTool

  // Bounding box текущего мазка в координатах экранного канваса (instant).
  // Позволяет отправлять на бэкенд только кроп маски, а не полноразмерный PNG.
  const strokeBoundsRef = useRef<{
    minX: number
    minY: number
    maxX: number
    maxY: number
  } | null>(null)

  const extendStrokeBounds = useCallback(
    (x: number, y: number) => {
      const r = brushSize / 2 + 2
      const b = strokeBoundsRef.current
      if (!b) {
        strokeBoundsRef.current = { minX: x - r, minY: y - r, maxX: x + r, maxY: y + r }
        return
      }
      b.minX = Math.min(b.minX, x - r)
      b.minY = Math.min(b.minY, y - r)
      b.maxX = Math.max(b.maxX, x + r)
      b.maxY = Math.max(b.maxY, y + r)
    },
    [brushSize]
  )

  const clearCanvas = useCallback(() => {
    const canvas = brushCanvasRef.current
    const ctx = canvas?.getContext("2d")
    if (!canvas || !ctx) return
    ctx.save()
    ctx.globalCompositeOperation = "source-over"
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.restore()
  }, [])

  const redrawStoredMask = useCallback(() => {
    const canvas = brushCanvasRef.current
    if (!canvas) return
    canvas.style.opacity = workflowRef.current === "deferred" ? DEFERRED_OVERLAY_OPACITY : "1"
    if (workflowRef.current === "deferred") {
      const img = imgRef.current
      redrawMaskCanvas(
        canvas,
        layersRef.current,
        img?.naturalWidth ?? 0,
        img?.naturalHeight ?? 0
      )
    } else {
      clearCanvas()
    }
  }, [clearCanvas, imgRef])

  const dropDraft = useCallback(() => {
    layersRef.current = []
    activeStrokeRef.current = null
    lastScreenPointRef.current = null
    setMaskStrokeCount(0)
    redrawStoredMask()
  }, [redrawStoredMask])

  const syncBrushCanvasSize = useCallback(() => {
    const canvas = brushCanvasRef.current
    const img = imgRef.current
    if (!canvas || !img) return
    if (isBrushPaintingRef.current) return
    // offsetWidth/Height включают рамку img: канвас позиционирован по
    // внешнему краю страницы, поэтому его bitmap должен совпадать с ним,
    // иначе при масштабировании кисть смещается относительно курсора.
    const targetWidth = img.offsetWidth
    const targetHeight = img.offsetHeight
    if (targetWidth > 0 && targetHeight > 0) {
      if (canvas.width !== targetWidth || canvas.height !== targetHeight) {
        canvas.width = targetWidth
        canvas.height = targetHeight
      }
    }
    // Размер canvas сбрасывает bitmap — восстанавливаем накопленную маску.
    redrawStoredMask()
  }, [imgRef, redrawStoredMask])

  useEffect(() => {
    syncBrushCanvasSize()
    const img = imgRef.current
    let observer: ResizeObserver | null = null

    if (img && typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        syncBrushCanvasSize()
      })
      observer.observe(img)
    }

    window.addEventListener("resize", syncBrushCanvasSize)
    return () => {
      if (observer) observer.disconnect()
      window.removeEventListener("resize", syncBrushCanvasSize)
    }
  }, [syncBrushCanvasSize, imageSrc, imgRef])

  // Переключение режима нанесения: сразу приводим холст к нужному виду.
  useEffect(() => {
    const canvas = brushCanvasRef.current
    if (!canvas) return
    canvas.style.opacity = brushWorkflow === "deferred" ? DEFERRED_OVERLAY_OPACITY : "1"
    if (brushWorkflow === "deferred") {
      const img = imgRef.current
      redrawMaskCanvas(
        canvas,
        layersRef.current,
        img?.naturalWidth ?? 0,
        img?.naturalHeight ?? 0
      )
    } else {
      clearCanvas()
    }
  }, [brushWorkflow, clearCanvas, imgRef])

  // Принудительный сброс маски родителем (подтверждённая смена инструмента/страницы).
  const lastResetKeyRef = useRef(maskResetKey)
  useEffect(() => {
    if (lastResetKeyRef.current === maskResetKey) return
    lastResetKeyRef.current = maskResetKey
    dropDraft()
  }, [maskResetKey, dropDraft])

  // Смена страницы без явного сброса: предупреждаем о потере наброска.
  const prevPageIdRef = useRef(pageId)
  useEffect(() => {
    if (prevPageIdRef.current === pageId) return
    prevPageIdRef.current = pageId
    const hadDraft = layersRef.current.length > 0
    dropDraft()
    if (hadDraft) {
      notifyWarning("Неприменённая маска сброшена при переходе на другую страницу")
    }
  }, [pageId, dropDraft])

  // Внешнее изменение изображения (очистка/откат) делает старую маску неактуальной.
  const prevImageSrcRef = useRef(imageSrc)
  useEffect(() => {
    if (prevImageSrcRef.current === imageSrc) return
    prevImageSrcRef.current = imageSrc
    if (isBrushProcessingRef.current) return
    if (layersRef.current.length > 0) {
      dropDraft()
      notifyWarning("Изображение изменилось — неприменённая маска сброшена")
    }
  }, [imageSrc, dropDraft])

  const hasDraft = maskStrokeCount > 0
  useEffect(() => {
    onDraftChange?.(hasDraft)
  }, [hasDraft, onDraftChange])

  // Колесо мыши с зажатым модификатором меняет размер кисти. Слушатель нативный:
  // React-обёртка onWheel пассивная и не может отменить прокрутку/зум страницы.
  // Канвас существует только в режиме кисти, поэтому в Box колесо не вмешивается.
  useEffect(() => {
    const canvas = brushCanvasRef.current
    if (!canvas || !onBrushResize) return

    const handleWheel = (e: WheelEvent) => {
      if (!isBrushWheelModifierPressed(e, BRUSH_WHEEL_MODIFIER) || e.deltaY === 0) return
      e.preventDefault()
      onBrushResize(e.deltaY < 0 ? BRUSH_WHEEL_STEP : -BRUSH_WHEEL_STEP)
    }

    canvas.addEventListener("wheel", handleWheel, { passive: false })
    return () => canvas.removeEventListener("wheel", handleWheel)
  }, [onBrushResize, imageSrc])

  const getBrushStrokeStyle = useCallback(() => {
    if (brushWorkflow === "deferred") return MASK_OVERLAY_COLOR
    if (brushMode === "white") return "rgba(255, 255, 255, 0.95)"
    if (brushMode === "black") return "rgba(0, 0, 0, 0.95)"
    return "rgba(236, 72, 153, 0.65)"
  }, [brushMode, brushWorkflow])

  const getCanvasCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = brushCanvasRef.current
    if (!canvas) return { x: 0, y: 0 }
    const rect = canvas.getBoundingClientRect()
    return {
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
    }
  }, [])

  const handleBrushMouseDown = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      // Рисуем кистью только левой кнопкой.
      if (e.button !== 0) return
      if (isBrushProcessingRef.current || !onBrushClean) return
      syncBrushCanvasSize()
      const canvas = brushCanvasRef.current
      if (!canvas) return
      const ctx = canvas.getContext("2d")
      if (!ctx) return

      isBrushPaintingRef.current = true
      const { x, y } = getCanvasCoords(e)
      strokeBoundsRef.current = null
      extendStrokeBounds(x, y)

      if (cursorRef.current) {
        cursorRef.current.style.display = "block"
        cursorRef.current.style.transform = `translate3d(${x}px, ${y}px, 0) translate(-50%, -50%)`
      }

      if (brushWorkflow === "deferred") {
        const rect = canvas.getBoundingClientRect()
        const point = clientToImagePoint(e.clientX, e.clientY, rect)
        const size = rect.width > 0 ? brushSize / rect.width : 0.01
        const erase = brushTool === "eraser"
        activeStrokeRef.current = { points: [point], size, erase }
        lastScreenPointRef.current = { x, y }
        drawMaskDot(ctx, x, y, brushSize, erase)
        return
      }

      ctx.globalCompositeOperation = "source-over"
      const color = getBrushStrokeStyle()
      ctx.strokeStyle = color
      ctx.fillStyle = color
      ctx.lineWidth = brushSize
      ctx.lineCap = "round"
      ctx.lineJoin = "round"

      ctx.beginPath()
      ctx.arc(x, y, brushSize / 2, 0, Math.PI * 2)
      ctx.fill()

      ctx.beginPath()
      ctx.moveTo(x, y)
    },
    [
      onBrushClean,
      syncBrushCanvasSize,
      getCanvasCoords,
      extendStrokeBounds,
      brushWorkflow,
      brushSize,
      brushTool,
      getBrushStrokeStyle,
    ]
  )

  const handleBrushMouseMove = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      const { x, y } = getCanvasCoords(e)

      if (cursorRef.current) {
        cursorRef.current.style.display = "block"
        cursorRef.current.style.transform = `translate3d(${x}px, ${y}px, 0) translate(-50%, -50%)`
      }

      if (!isBrushPaintingRef.current) return
      const canvas = brushCanvasRef.current
      if (!canvas) return
      const ctx = canvas.getContext("2d")
      if (!ctx) return

      if (workflowRef.current === "deferred") {
        const stroke = activeStrokeRef.current
        if (!stroke) return
        const rect = canvas.getBoundingClientRect()
        const point = clientToImagePoint(e.clientX, e.clientY, rect)
        const prev = stroke.points[stroke.points.length - 1]
        // Не копим микродвижения мыши на одном месте.
        if (Math.abs(point.x - prev.x) + Math.abs(point.y - prev.y) > 0.00005) {
          stroke.points.push(point)
        }
        const prevScreen = lastScreenPointRef.current ?? { x, y }
        drawMaskSegment(ctx, prevScreen, { x, y }, brushSize, stroke.erase)
        lastScreenPointRef.current = { x, y }
        return
      }

      ctx.lineTo(x, y)
      ctx.stroke()
      extendStrokeBounds(x, y)
    },
    [getCanvasCoords, extendStrokeBounds, brushSize]
  )

  const finishDeferredStroke = useCallback(() => {
    const stroke = activeStrokeRef.current
    activeStrokeRef.current = null
    lastScreenPointRef.current = null
    if (stroke && stroke.points.length > 0) {
      layersRef.current = [...layersRef.current, { kind: "stroke", stroke }]
      setMaskStrokeCount(layersRef.current.length)
    }
  }, [])

  const handleBrushMouseUp = useCallback(async () => {
    if (!isBrushPaintingRef.current) return
    isBrushPaintingRef.current = false

    const screenCanvas = brushCanvasRef.current
    const img = imgRef.current
    if (!screenCanvas || !img || !onBrushClean) {
      activeStrokeRef.current = null
      return
    }

    if (workflowRef.current === "deferred") {
      // В режиме маски отпускание мыши лишь фиксирует мазок — запрос не отправляем.
      finishDeferredStroke()
      return
    }

    // Клик кистью до фактической загрузки картинки/канваса не должен давать Infinity.
    if (
      screenCanvas.width <= 0 ||
      screenCanvas.height <= 0 ||
      img.naturalWidth <= 0 ||
      img.naturalHeight <= 0
    ) {
      console.warn("Кисть: канвас или изображение ещё не готовы")
      return
    }

    isBrushProcessingRef.current = true
    setIsBrushProcessing(true)

    try {
      const scaleX = img.naturalWidth / screenCanvas.width
      const scaleY = img.naturalHeight / screenCanvas.height
      if (!Number.isFinite(scaleX) || !Number.isFinite(scaleY)) {
        console.warn("Кисть: некорректный масштаб канваса", { scaleX, scaleY })
        return
      }

      // Отправляем только кроп маски по bbox мазка (обычно ~200×200 вместо
      // полноразмерного 4K PNG): меньше трафика, CPU и времени отклика.
      const bounds = strokeBoundsRef.current
      strokeBoundsRef.current = null
      const pad = 2
      const cropX = Math.max(0, Math.floor((bounds?.minX ?? 0) - pad))
      const cropY = Math.max(0, Math.floor((bounds?.minY ?? 0) - pad))
      const cropRight = Math.min(screenCanvas.width, Math.ceil((bounds?.maxX ?? screenCanvas.width) + pad))
      const cropBottom = Math.min(screenCanvas.height, Math.ceil((bounds?.maxY ?? screenCanvas.height) + pad))
      const cropW = Math.max(1, cropRight - cropX)
      const cropH = Math.max(1, cropBottom - cropY)

      const natX = Math.max(0, Math.min(img.naturalWidth - 1, Math.floor(cropX * scaleX)))
      const natY = Math.max(0, Math.min(img.naturalHeight - 1, Math.floor(cropY * scaleY)))
      const natW = Math.max(1, Math.min(img.naturalWidth - natX, Math.ceil(cropW * scaleX)))
      const natH = Math.max(1, Math.min(img.naturalHeight - natY, Math.ceil(cropH * scaleY)))

      const offscreen = document.createElement("canvas")
      offscreen.width = natW
      offscreen.height = natH
      const oCtx = offscreen.getContext("2d")

      if (oCtx) {
        oCtx.clearRect(0, 0, natW, natH)
        oCtx.drawImage(screenCanvas, cropX, cropY, cropW, cropH, 0, 0, natW, natH)

        const imgData = oCtx.getImageData(0, 0, natW, natH)
        const d = imgData.data

        for (let i = 0; i < d.length; i += 4) {
          if (d[i + 3] > 15) {
            d[i] = 255
            d[i + 1] = 255
            d[i + 2] = 255
            d[i + 3] = 255
          } else {
            d[i] = 0
            d[i + 1] = 0
            d[i + 2] = 0
            d[i + 3] = 255
          }
        }
        oCtx.putImageData(imgData, 0, 0)

        const maskBase64 = offscreen.toDataURL("image/png")
        clearCanvas()

        await onBrushClean(maskBase64, brushMode, {
          x: natX,
          y: natY,
          width: natW,
          height: natH,
        })
      }
    } catch (err) {
      console.error("Ошибка применения кисти:", err)
    } finally {
      isBrushProcessingRef.current = false
      setIsBrushProcessing(false)
    }
  }, [imgRef, onBrushClean, brushMode, clearCanvas, finishDeferredStroke])

  const handleBrushMouseLeave = useCallback(() => {
    if (cursorRef.current) {
      cursorRef.current.style.display = "none"
    }
    if (isBrushPaintingRef.current) {
      void handleBrushMouseUp()
    }
  }, [handleBrushMouseUp])

  const handleApplyMask = useCallback(async (): Promise<boolean> => {
    if (isBrushProcessingRef.current || !onBrushClean) return false
    if (workflowRef.current !== "deferred") return false
    if (layersRef.current.length === 0) {
      notifyWarning("Маска пуста — закрасьте область кистью")
      return false
    }
    const img = imgRef.current
    if (!img || img.naturalWidth <= 0 || img.naturalHeight <= 0) return false

    const targetPageId = pageIdRef.current
    const layers = layersRef.current
    isBrushProcessingRef.current = true
    setIsBrushProcessing(true)

    try {
      const exported = renderMaskExport(layers, img.naturalWidth, img.naturalHeight)
      if (!exported) {
        notifyWarning("Маска пуста — все области стёрты ластиком")
        dropDraft()
        return false
      }

      const ok = await onBrushClean(exported.maskBase64, brushMode, exported.maskRect)
      if (ok === true && pageIdRef.current === targetPageId) {
        dropDraft()
      }
      return ok === true
    } catch (err) {
      console.error("Ошибка применения маски:", err)
      notifyError("Не удалось подготовить маску: " + String(err))
      return false
    } finally {
      isBrushProcessingRef.current = false
      setIsBrushProcessing(false)
    }
  }, [imgRef, onBrushClean, brushMode, dropDraft])

  const handleClearMask = useCallback(() => {
    if (isBrushProcessingRef.current) return
    dropDraft()
  }, [dropDraft])

  const handleAddRasterMask = useCallback(
    async (maskBase64: string, maskRect: BrushMaskRect): Promise<boolean> => {
      const targetPageId = pageIdRef.current
      const layer = await createMaskRasterLayer(maskBase64, maskRect)
      if (!layer) {
        notifyError("Не удалось загрузить U-Net-маску")
        return false
      }
      if (pageIdRef.current !== targetPageId) return false
      if (workflowRef.current !== "deferred") return false
      layersRef.current = [...layersRef.current, layer]
      setMaskStrokeCount(layersRef.current.length)
      syncBrushCanvasSize()
      redrawStoredMask()
      return true
    },
    [syncBrushCanvasSize, redrawStoredMask]
  )

  return {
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
  }
}
