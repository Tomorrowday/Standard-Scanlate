// manga_ui/components/image-viewer/viewer-header-toolbar.tsx
// Шапка вьювера: заголовок страницы, переключатель Box / Brush, режимы кисти и Original / Cleaned

"use client"

import {
  BoxSelect,
  Grid3x3,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  Minimize2,
  Paintbrush,
  Sparkles,
  ZoomIn,
  ZoomOut,
} from "lucide-react"
import {
  BRUSH_WHEEL_MODIFIER_LABEL,
  type BrushMode,
  type BrushPaintTool,
  type BrushWorkflow,
} from "@/hooks/use-brush-tool"
import { assignedHotkeyLabel, type HotkeyConfig } from "@/lib/hotkeys"
import { MAX_VIEWER_ZOOM, MIN_VIEWER_ZOOM } from "@/lib/viewer-zoom"

export interface ViewerHeaderToolbarProps {
  pageNumber?: number
  imageSrc: string | null
  activeTool: "box" | "brush"
  brushMode: BrushMode
  brushWorkflow: BrushWorkflow
  brushTool: BrushPaintTool
  brushBusy?: boolean
  autoMaskBusy?: boolean
  autoMaskEligibleCount?: number
  onAutoMask?: () => void
  brushSize: number
  viewMode: "original" | "clean"
  hasCleanScan: boolean
  hotkeys: HotkeyConfig
  zoom: number
  isFullscreen?: boolean
  warpMode?: boolean
  canWarp?: boolean
  onToggleWarp?: () => void
  onToolChange: (tool: "box" | "brush") => void
  onBrushModeChange: (mode: BrushMode) => void
  onBrushWorkflowChange: (workflow: BrushWorkflow) => void
  onBrushResize: (delta: number) => void
  onToggleViewMode: () => void
  onZoomIn: () => void
  onZoomOut: () => void
  onZoomReset: () => void
  onToggleFullscreen?: () => void
}

function hotkeyTitleHint(hotkeys: HotkeyConfig, action: string): string {
  const label = assignedHotkeyLabel(hotkeys[action])
  return label ? ` (${label})` : " — хоткей можно задать в настройках"
}

export function ViewerHeaderToolbar({
  pageNumber,
  imageSrc,
  activeTool,
  brushMode,
  brushWorkflow,
  brushTool,
  brushBusy = false,
  autoMaskBusy = false,
  autoMaskEligibleCount = 0,
  onAutoMask,
  brushSize,
  viewMode,
  hasCleanScan,
  hotkeys,
  zoom,
  isFullscreen = false,
  warpMode = false,
  canWarp = false,
  onToggleWarp,
  onToolChange,
  onBrushModeChange,
  onBrushWorkflowChange,
  onBrushResize,
  onToggleViewMode,
  onZoomIn,
  onZoomOut,
  onZoomReset,
  onToggleFullscreen,
}: ViewerHeaderToolbarProps) {
  const brushSizeHotkeyHint = [
    assignedHotkeyLabel(hotkeys.brushSizeUp),
    assignedHotkeyLabel(hotkeys.brushSizeDown),
  ]
    .filter(Boolean)
    .join("/")

  const brushHint =
    brushWorkflow === "deferred"
      ? brushTool === "eraser"
        ? "Маска: ластик — стирайте лишние участки и нажмите кнопку применения"
        : "Маска: закрасьте области, поправьте ластиком и нажмите кнопку применения"
      : brushMode === "lama"
        ? "AI-ретушь: закрасьте дефект для удаления (LaМа)"
        : brushMode === "white"
          ? "Заливка: закрасьте область чистым белым цветом"
          : "Заливка: закрасьте область чистым чёрным цветом"

  return (
    <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-5 py-3 shrink-0">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">
            {pageNumber !== undefined ? `Page ${pageNumber}` : "Page Viewer"}
          </h2>
          <p className="text-xs text-slate-500">
            {activeTool === "brush"
              ? brushHint
              : warpMode
                ? "Деформация текста: тяните узлы сетки или выберите пресет"
                : imageSrc
                  ? "Выделяйте баблы рамкой"
                  : "Выберите страницу"}
          </p>
        </div>

        {imageSrc && (
          <div className="flex items-center rounded-lg border border-slate-800 bg-slate-950 p-1 ml-2">
            <button
              type="button"
              onClick={() => onToolChange("box")}
              disabled={brushBusy}
              className={[
                "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-all disabled:opacity-50",
                activeTool === "box"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={`Инструмент «Рамка бабла» (${hotkeys.toggleToolMode.label})`}
            >
              <BoxSelect className="h-3.5 w-3.5" />
              Box
            </button>

            <button
              type="button"
              onClick={() => onToolChange("brush")}
              className={[
                "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-all",
                activeTool === "brush"
                  ? "bg-pink-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={`Кисть (LaMa, Белый или Чёрный) (${hotkeys.toggleToolMode.label})`}
            >
              <Paintbrush className="h-3.5 w-3.5" />
              Brush
            </button>
          </div>
        )}

        {imageSrc && onToggleWarp && (
          <button
            type="button"
            onClick={onToggleWarp}
            disabled={!warpMode && !canWarp}
            aria-pressed={warpMode}
            className={[
              "flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-all disabled:cursor-not-allowed disabled:opacity-40",
              warpMode
                ? "border-indigo-400 bg-indigo-600 text-white shadow-sm"
                : "border-slate-800 bg-slate-950 text-slate-300 hover:bg-slate-800 hover:text-white",
            ].join(" ")}
            title={
              warpMode
                ? "Выйти из режима деформации (Esc)"
                : canWarp
                  ? `Деформация текста выделенного блока${hotkeys.toggleWarp?.label ? ` (${hotkeys.toggleWarp.label})` : ""}`
                  : "Сначала выделите облачко с переводом — деформация применяется к тексту"
            }
          >
            <Grid3x3 className="h-3.5 w-3.5" />
            Деформация
            {hotkeys.toggleWarp?.label && (
              <kbd className="rounded bg-black/20 px-1 py-0.5 font-mono text-[10px] opacity-80">
                {hotkeys.toggleWarp.label}
              </kbd>
            )}
          </button>
        )}

        {imageSrc && onAutoMask && (
          <button
            type="button"
            onClick={onAutoMask}
            disabled={autoMaskBusy || brushBusy || autoMaskEligibleCount === 0}
            className="flex items-center gap-1.5 rounded-lg border border-pink-500/40 bg-pink-950/40 px-2.5 py-1.5 text-xs font-medium text-pink-200 transition-colors hover:bg-pink-900/50 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
            title={
              autoMaskBusy
                ? "U-Net строит маску по блокам LaMa..."
                : autoMaskEligibleCount === 0
                  ? "На странице нет блоков, у которых в Smart Clean выбран метод LaMa"
                  : `Построить маску U-Net для блоков с клином LaMa (${autoMaskEligibleCount}) и открыть режим «Маска»${hotkeyTitleHint(hotkeys, "brushUnetMask")}`
            }
          >
            {autoMaskBusy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            Маска U-Net
            {assignedHotkeyLabel(hotkeys.brushUnetMask) && (
              <kbd className="rounded bg-black/25 px-1 font-mono text-[10px]">
                {assignedHotkeyLabel(hotkeys.brushUnetMask)}
              </kbd>
            )}
          </button>
        )}

        {activeTool === "brush" && imageSrc && (
          <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => onBrushModeChange("lama")}
              disabled={brushBusy}
              className={[
                "px-2 py-1 rounded text-xs font-medium transition-colors disabled:opacity-50",
                brushMode === "lama"
                  ? "bg-pink-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={`Удаление нейросетью LaMa${hotkeyTitleHint(hotkeys, "brushModeLama")}`}
            >
              LaMa
            </button>

            <button
              type="button"
              onClick={() => onBrushModeChange("white")}
              disabled={brushBusy}
              className={[
                "px-2 py-1 rounded text-xs font-semibold transition-colors disabled:opacity-50",
                brushMode === "white"
                  ? "bg-white text-slate-950 shadow-sm"
                  : "text-slate-300 hover:text-white",
              ].join(" ")}
              title={`Покрасить белым цветом${hotkeyTitleHint(hotkeys, "brushModeWhite")}`}
            >
              White
            </button>

            <button
              type="button"
              onClick={() => onBrushModeChange("black")}
              disabled={brushBusy}
              className={[
                "px-2 py-1 rounded text-xs font-semibold transition-colors border disabled:opacity-50",
                brushMode === "black"
                  ? "bg-slate-900 border-slate-600 text-white shadow-sm"
                  : "border-transparent text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={`Покрасить чёрным цветом${hotkeyTitleHint(hotkeys, "brushModeBlack")}`}
            >
              Black
            </button>
          </div>
        )}

        {activeTool === "brush" && imageSrc && (
          <div
            className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1"
            title="«Сразу» — каждый мазок сразу уходит на очистку. «Маска» — накопить область, поправить ластиком и применить кнопкой."
          >
            <button
              type="button"
              onClick={() => onBrushWorkflowChange("instant")}
              disabled={brushBusy}
              className={[
                "px-2 py-1 rounded text-xs font-medium transition-colors disabled:opacity-50",
                brushWorkflow === "instant"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title="Текущий режим: мазок сразу отправляется на очистку"
            >
              Сразу
            </button>
            <button
              type="button"
              onClick={() => onBrushWorkflowChange("deferred")}
              disabled={brushBusy}
              className={[
                "px-2 py-1 rounded text-xs font-medium transition-colors disabled:opacity-50",
                brushWorkflow === "deferred"
                  ? "bg-pink-600 text-white shadow-sm"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title="Режим маски: накопить область, исправить ластиком и отправить на очистку кнопкой"
            >
              Маска
            </button>
          </div>
        )}

        {activeTool === "brush" && imageSrc && (
          <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs">
            <span className="text-[11px] font-medium text-slate-400">
              Размер ({brushSizeHotkeyHint ? `${brushSizeHotkeyHint} или ` : ""}
              {BRUSH_WHEEL_MODIFIER_LABEL}+колесо):
            </span>
            <input
              type="range"
              min="6"
              max="140"
              value={brushSize}
              onChange={(e) => onBrushResize(Number(e.target.value) - brushSize)}
              className="h-1.5 w-20 cursor-pointer accent-pink-500"
            />
            <span className="w-6 text-[11px] font-mono text-pink-300">{brushSize}px</span>
          </div>
        )}
      </div>

      {imageSrc && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
            <button
              onClick={onToggleViewMode}
              disabled={!hasCleanScan && viewMode === "original"}
              className={[
                "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-all",
                viewMode === "original" ? "bg-slate-800 text-white shadow-sm" : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={`Показать исходный скан (${hotkeys.toggleViewMode.label})`}
            >
              <ImageIcon className="h-3.5 w-3.5 text-slate-400" />
              Original
            </button>

            <button
              onClick={onToggleViewMode}
              disabled={!hasCleanScan}
              className={[
                "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-all disabled:opacity-40",
                viewMode === "clean" ? "bg-purple-600 text-white shadow-sm" : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={hasCleanScan ? `Показать заклиненный скан (${hotkeys.toggleViewMode.label})` : "Сначала выполните клин"}
            >
              <Sparkles className="h-3.5 w-3.5 text-purple-300" />
              Cleaned
            </button>
          </div>

          <div
            className="flex items-center gap-0.5 rounded-lg border border-slate-800 bg-slate-950 p-1"
            title="Масштаб: Ctrl+колесо над сканом. 100% — по ширине окна. Пробел+перетаскивание или средняя кнопка — панорамирование."
          >
            <button
              type="button"
              onClick={onZoomOut}
              disabled={zoom <= MIN_VIEWER_ZOOM + 1e-6}
              className="rounded p-1.5 text-slate-300 transition-colors hover:bg-slate-800 hover:text-white disabled:opacity-30"
              title="Уменьшить (Ctrl+колесо вниз)"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={onZoomReset}
              className="min-w-[48px] rounded px-1.5 py-1 font-mono text-[11px] text-slate-200 transition-colors hover:bg-slate-800 hover:text-white"
              title="Сбросить масштаб на 100% (по ширине окна)"
            >
              {Math.round(zoom * 100)}%
            </button>
            <button
              type="button"
              onClick={onZoomIn}
              disabled={zoom >= MAX_VIEWER_ZOOM - 1e-6}
              className="rounded p-1.5 text-slate-300 transition-colors hover:bg-slate-800 hover:text-white disabled:opacity-30"
              title="Увеличить (Ctrl+колесо вверх)"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
          </div>

          {onToggleFullscreen && (
            <button
              type="button"
              onClick={onToggleFullscreen}
              className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:bg-slate-800 hover:text-white"
              title={
                isFullscreen
                  ? "Выйти из полноэкранного режима (Esc)"
                  : "Развернуть вьювер на весь экран"
              }
            >
              {isFullscreen ? (
                <Minimize2 className="h-3.5 w-3.5" />
              ) : (
                <Maximize2 className="h-3.5 w-3.5" />
              )}
              {isFullscreen ? "Свернуть" : "Во весь экран"}
            </button>
          )}
        </div>
      )}
    </header>
  )
}
