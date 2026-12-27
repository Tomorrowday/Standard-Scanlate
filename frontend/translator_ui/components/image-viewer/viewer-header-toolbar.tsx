// manga_ui/components/image-viewer/viewer-header-toolbar.tsx
// Шапка вьювера: заголовок страницы, переключатель Box / Brush, режимы кисти и Original / Cleaned

"use client"

import { BoxSelect, Image as ImageIcon, Paintbrush, Sparkles } from "lucide-react"
import {
  BRUSH_WHEEL_MODIFIER_LABEL,
  type BrushMode,
  type BrushPaintTool,
  type BrushWorkflow,
} from "@/hooks/use-brush-tool"
import { assignedHotkeyLabel, type HotkeyConfig } from "@/lib/hotkeys"

export interface ViewerHeaderToolbarProps {
  pageNumber?: number
  imageSrc: string | null
  activeTool: "box" | "brush"
  brushMode: BrushMode
  brushWorkflow: BrushWorkflow
  brushTool: BrushPaintTool
  brushBusy?: boolean
  brushSize: number
  viewMode: "original" | "clean"
  hasCleanScan: boolean
  hotkeys: HotkeyConfig
  onToolChange: (tool: "box" | "brush") => void
  onBrushModeChange: (mode: BrushMode) => void
  onBrushWorkflowChange: (workflow: BrushWorkflow) => void
  onBrushResize: (delta: number) => void
  onToggleViewMode: () => void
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
  brushSize,
  viewMode,
  hasCleanScan,
  hotkeys,
  onToolChange,
  onBrushModeChange,
  onBrushWorkflowChange,
  onBrushResize,
  onToggleViewMode,
}: ViewerHeaderToolbarProps) {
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
    <header className="flex items-center justify-between border-b border-slate-800 px-5 py-3 shrink-0">
      <div className="flex items-center gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">
            {pageNumber !== undefined ? `Page ${pageNumber}` : "Page Viewer"}
          </h2>
          <p className="text-xs text-slate-500">
            {activeTool === "brush"
              ? brushHint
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
              Размер ({hotkeys.brushSizeUp.label}/{hotkeys.brushSizeDown.label} или {BRUSH_WHEEL_MODIFIER_LABEL}+колесо):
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
      )}
    </header>
  )
}
