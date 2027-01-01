// manga_ui/components/image-viewer/brush-mask-toolbar.tsx
// Панель режима «Маска»: кисть/ластик, сброс наброска и применение к очистке.

"use client"

import { Eraser, Loader2, Paintbrush, Sparkles, Trash2 } from "lucide-react"
import type { BrushMode, BrushPaintTool } from "@/hooks/use-brush-tool"
import { assignedHotkeyLabel, type HotkeyConfig } from "@/lib/hotkeys"

export interface BrushMaskToolbarProps {
  brushMode: BrushMode
  brushTool: BrushPaintTool
  isProcessing: boolean
  maskStrokeCount: number
  hotkeys: HotkeyConfig
  onBrushToolChange: (tool: BrushPaintTool) => void
  onClearMask: () => void
  onApplyMask: () => void
}

function hotkeyTitleHint(hotkeys: HotkeyConfig, action: keyof HotkeyConfig): string {
  const label = assignedHotkeyLabel(hotkeys[action])
  return label ? ` (${label})` : " — хоткей можно задать в настройках"
}

function applyLabel(mode: BrushMode): string {
  if (mode === "white") return "Залить белым"
  if (mode === "black") return "Залить чёрным"
  return "Очистить LaMa"
}

export function BrushMaskToolbar({
  brushMode,
  brushTool,
  isProcessing,
  maskStrokeCount,
  hotkeys,
  onBrushToolChange,
  onClearMask,
  onApplyMask,
}: BrushMaskToolbarProps) {
  const hasMask = maskStrokeCount > 0
  const disabled = isProcessing
  const brushHotkey = assignedHotkeyLabel(hotkeys.brushTool)
  const eraserHotkey = assignedHotkeyLabel(hotkeys.brushEraser)

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 bg-slate-950/70 px-5 py-2 shrink-0">
      <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
        <button
          type="button"
          onClick={() => onBrushToolChange("brush")}
          disabled={disabled}
          className={[
            "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-50",
            brushTool === "brush"
              ? "bg-pink-600 text-white shadow-sm"
              : "text-slate-400 hover:text-slate-200",
          ].join(" ")}
          title={`Кисть по маске${hotkeyTitleHint(hotkeys, "brushTool")}`}
        >
          <Paintbrush className="h-3.5 w-3.5" />
          Кисть
          {brushHotkey && (
            <kbd className="ml-0.5 rounded bg-black/25 px-1 font-mono text-[10px]">
              {brushHotkey}
            </kbd>
          )}
        </button>

        <button
          type="button"
          onClick={() => onBrushToolChange("eraser")}
          disabled={disabled}
          className={[
            "flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-50",
            brushTool === "eraser"
              ? "bg-amber-500 text-slate-950 shadow-sm"
              : "text-slate-400 hover:text-slate-200",
          ].join(" ")}
          title={`Ластик: стирает участки маски, не меняя изображение${hotkeyTitleHint(hotkeys, "brushEraser")}`}
        >
          <Eraser className="h-3.5 w-3.5" />
          Ластик
          {eraserHotkey && (
            <kbd className="ml-0.5 rounded bg-black/25 px-1 font-mono text-[10px]">
              {eraserHotkey}
            </kbd>
          )}
        </button>
      </div>

      <span className="text-[11px] text-slate-500">
        {hasMask
          ? `Элементов маски: ${maskStrokeCount}`
          : "Закрасьте области кистью или постройте маску U-Net — они уйдут на очистку только по кнопке"}
      </span>

      <div className="ml-auto flex items-center gap-2">
        <button
          type="button"
          onClick={onClearMask}
          disabled={disabled || !hasMask}
          className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-300 transition-colors hover:bg-slate-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
          title="Сбросить всю нанесённую маску"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Сбросить маску
        </button>

        <button
          type="button"
          onClick={onApplyMask}
          disabled={disabled || !hasMask}
          className="flex items-center gap-1.5 rounded-lg bg-pink-600 px-3 py-1 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-pink-500 disabled:cursor-not-allowed disabled:opacity-40"
          title="Отправить всю маску на очистку"
        >
          {isProcessing ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Sparkles className="h-3.5 w-3.5" />
          )}
          {isProcessing ? "Обработка..." : applyLabel(brushMode)}
        </button>
      </div>
    </div>
  )
}
