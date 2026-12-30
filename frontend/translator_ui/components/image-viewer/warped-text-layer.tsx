"use client"

// manga_ui/components/image-viewer/warped-text-layer.tsx
// Canvas-превью текста блока с неразрушающей деформацией. Рисует тот же
// текстовый слой и тот же mesh-варп, что и экспорт (baker), поэтому экран
// и запечённая страница совпадают.
//
// Производительность:
// - исходный (недеформированный) текстовый слой кешируется и НЕ перерисовывается
//   при перетаскивании узлов/ползунков и при перемещении блока;
// - рисуем сразу на видимый canvas без промежуточной копии и без getImageData
//   (сглаживание — тем же CSS/SVG-фильтром, что и у DOM-превью);
// - исходник рендерится с 2x суперсэмплингом, чтобы буквы оставались чёткими
//   при растяжении/сжатии деформацией.

import { memo, useEffect, useLayoutEffect, useMemo, useRef } from "react"
import type { CSSProperties } from "react"
import type { TextBlock, TextWarp } from "@/lib/types"
import {
  computeWarpBounds,
  drawWarpedLayer,
  normalizeTextAntialiasingMode,
  renderBlockTextSourceLayer,
  resolveTextAntialiasingCss,
  resolveWarpField,
  resolveWarpFrame,
  type BlockTextRenderEnv,
  type WarpFrame,
  useBubblePaddingSettings,
  useFontsEpoch,
  useHangingPunctuationSettings,
  useKerningSettings,
  useLineHeightSettings,
  usePageImageMetrics,
  useTextAntialiasingSettings,
} from "@/lib/typeset"
import { clampLineHeightRatio, DEFAULT_LINE_HEIGHT_RATIO } from "@/lib/typeset/line-height"

const WARP_SOURCE_MARGIN = 0.25
const WARP_PREVIEW_SUBDIVISION = 4
const WARP_BOUNDS_PAD = 0.03
const MAX_PREVIEW_CANVAS_SIDE = 4096
const MAX_SOURCE_CANVAS_SIDE = 4096
const PREVIEW_SOURCE_SUPERSAMPLE = 2

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect

export interface WarpedTextLayerProps {
  box: TextBlock
  /** Деформация (уже с учётом черновика перетаскивания). */
  warp?: TextWarp | null
  /** Плотная рамка текста (если посчитана снаружи — например, для сетки). */
  frame?: WarpFrame
  defaultFontSize?: number
  autoFontScaleWithBase?: boolean
  strokeWidth: number
}

export const WarpedTextLayer = memo(function WarpedTextLayer({
  box,
  warp,
  frame: frameProp,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  strokeWidth,
}: WarpedTextLayerProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const metrics = usePageImageMetrics()
  const fontsEpoch = useFontsEpoch()
  const globalPadding = useBubblePaddingSettings()
  const hangingSettings = useHangingPunctuationSettings()
  const lineHeightSettings = useLineHeightSettings()
  const kerningSettings = useKerningSettings()
  const textAntialiasing = useTextAntialiasingSettings()

  const env = useMemo<BlockTextRenderEnv>(
    () => ({
      pageWidth: metrics.naturalW,
      pageHeight: metrics.naturalH,
      defaultFontSize,
      autoFontScaleWithBase,
      strokeWidth,
      lineHeightRatio: clampLineHeightRatio(
        lineHeightSettings.ratio ?? DEFAULT_LINE_HEIGHT_RATIO
      ),
      antialiasingMode: normalizeTextAntialiasingMode(textAntialiasing.mode),
      kerningSettings,
      bubblePadding: { x: globalPadding.x, y: globalPadding.y },
      hangingPunctuation: hangingSettings,
    }),
    [
      metrics.naturalW,
      metrics.naturalH,
      defaultFontSize,
      autoFontScaleWithBase,
      strokeWidth,
      lineHeightSettings.ratio,
      textAntialiasing.mode,
      kerningSettings,
      globalPadding.x,
      globalPadding.y,
      hangingSettings,
    ]
  )

  const baseScale = useMemo(() => {
    if (!(metrics.naturalW > 0) || !(metrics.naturalH > 0)) return 0
    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1
    const screenScale = metrics.clientH > 0 ? metrics.clientH / metrics.naturalH : 1
    return Math.min(4, Math.max(1, screenScale * dpr))
  }, [metrics.naturalW, metrics.naturalH, metrics.clientH])

  // Кешируемый недеформированный слой: зависит только от текста/стиля/размера
  // блока и масштаба, но НЕ от warp — при перетаскивании узлов не перерисовывается.
  const sourceLayer = useMemo(() => {
    if (!(env.pageWidth > 0) || !(env.pageHeight > 0) || baseScale <= 0) return null
    const maxBlockDim = Math.max(
      box.width * env.pageWidth,
      box.height * env.pageHeight,
      1
    )
    let sourceScale = baseScale * PREVIEW_SOURCE_SUPERSAMPLE
    const maxSide =
      maxBlockDim * sourceScale * (1 + 2 * WARP_SOURCE_MARGIN)
    if (maxSide > MAX_SOURCE_CANVAS_SIDE) {
      sourceScale *= MAX_SOURCE_CANVAS_SIDE / maxSide
    }
    return renderBlockTextSourceLayer(box, env, {
      scale: Math.max(0.5, sourceScale),
      margin: WARP_SOURCE_MARGIN,
    })
  }, [box, env, baseScale])

  const field = useMemo(() => resolveWarpField(warp), [warp])
  const frame = useMemo(
    () =>
      frameProp ??
      sourceLayer?.frame ??
      resolveWarpFrame(box, { x: globalPadding.x, y: globalPadding.y }),
    [frameProp, sourceLayer, box, globalPadding.x, globalPadding.y]
  )

  const geometry = useMemo(() => {
    if (!(metrics.naturalW > 0) || !(metrics.naturalH > 0) || baseScale <= 0) {
      return null
    }
    const bounds = computeWarpBounds(field, frame, {
      sourceMargin: WARP_SOURCE_MARGIN,
      subdivision: WARP_PREVIEW_SUBDIVISION,
    })
    const pad = WARP_BOUNDS_PAD
    const x0 = bounds.minX - pad
    const y0 = bounds.minY - pad
    const spanX = Math.max(0.05, bounds.maxX - bounds.minX + pad * 2)
    const spanY = Math.max(0.05, bounds.maxY - bounds.minY + pad * 2)
    let blockWpx = box.width * metrics.naturalW * baseScale
    let blockHpx = box.height * metrics.naturalH * baseScale
    let destW = Math.max(1, Math.ceil(spanX * blockWpx))
    let destH = Math.max(1, Math.ceil(spanY * blockHpx))
    const maxSide = Math.max(destW, destH)
    if (maxSide > MAX_PREVIEW_CANVAS_SIDE) {
      const k = MAX_PREVIEW_CANVAS_SIDE / maxSide
      blockWpx *= k
      blockHpx *= k
      destW = Math.max(1, Math.floor(destW * k))
      destH = Math.max(1, Math.floor(destH * k))
    }
    return {
      x0,
      y0,
      spanX,
      spanY,
      blockWpx,
      blockHpx,
      destW,
      destH,
    }
  }, [
    box.width,
    box.height,
    field,
    frame,
    baseScale,
    metrics.naturalW,
    metrics.naturalH,
  ])

  useIsomorphicLayoutEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !geometry || !sourceLayer) return
    const { x0, y0, blockWpx, blockHpx, destW, destH } = geometry
    if (canvas.width !== destW || canvas.height !== destH) {
      canvas.width = destW
      canvas.height = destH
    }
    const ctx = canvas.getContext("2d")
    if (!ctx) return
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, destW, destH)
    drawWarpedLayer(ctx, sourceLayer.canvas, field, frame, {
      sourceMargin: WARP_SOURCE_MARGIN,
      subdivision: WARP_PREVIEW_SUBDIVISION,
      blockDestW: blockWpx,
      blockDestH: blockHpx,
      offsetX: -x0 * blockWpx,
      offsetY: -y0 * blockHpx,
    })
  }, [sourceLayer, field, frame, geometry, fontsEpoch])

  const aaMode = normalizeTextAntialiasingMode(textAntialiasing.mode)
  const aaStyle = useMemo<CSSProperties>(() => {
    // Strong уже утолщён при отрисовке исходного слоя; для остальных режимов
    // используем те же CSS/SVG-фильтры, что и DOM-превью (без getImageData).
    if (aaMode === "strong") return {}
    return resolveTextAntialiasingCss(aaMode, {
      fontSizePx: 1,
      pageHeightPx: metrics.clientH,
    })
  }, [aaMode, metrics.clientH])

  if (!geometry) return null

  return (
    <canvas
      ref={canvasRef}
      data-warped-text={box.id}
      className="pointer-events-none absolute z-10 block"
      style={{
        ...aaStyle,
        left: `${geometry.x0 * 100}%`,
        top: `${geometry.y0 * 100}%`,
        width: `${geometry.spanX * 100}%`,
        height: `${geometry.spanY * 100}%`,
      }}
    />
  )
})
