// manga_ui/components/image-viewer/viewer-footer-hints.tsx
// Подвал вьювера с подсказками горячих клавиш для режимов Box и Brush

"use client"

import { MousePointerSquareDashed } from "lucide-react"
import {
  BRUSH_WHEEL_MODIFIER_LABEL,
  type BrushMode,
  type BrushPaintTool,
  type BrushWorkflow,
} from "@/hooks/use-brush-tool"
import { assignedHotkeyLabel, type HotkeyConfig } from "@/lib/hotkeys"

export interface ViewerFooterHintsProps {
  activeTool: "box" | "brush"
  brushMode: BrushMode
  brushWorkflow: BrushWorkflow
  brushTool: BrushPaintTool
  warpMode?: boolean
  hotkeys: HotkeyConfig
}

export function ViewerFooterHints({
  activeTool,
  brushMode,
  brushWorkflow,
  brushTool,
  warpMode = false,
  hotkeys,
}: ViewerFooterHintsProps) {
  const applyLabel =
    brushMode === "white" ? "Залить белым" : brushMode === "black" ? "Залить чёрным" : "Очистить LaMa"
  const brushSizeUpLabel = assignedHotkeyLabel(hotkeys.brushSizeUp)
  const brushSizeDownLabel = assignedHotkeyLabel(hotkeys.brushSizeDown)
  const brushHotkeyEntries = [
    { action: "brushModeLama", text: "LaMa", color: "text-pink-300" },
    { action: "brushModeWhite", text: "White", color: "text-slate-200" },
    { action: "brushModeBlack", text: "Black", color: "text-slate-200" },
    { action: "brushTool", text: "кисть", color: "text-pink-300" },
    { action: "brushEraser", text: "ластик", color: "text-amber-300" },
  ]
    .map((entry) => ({
      ...entry,
      keyLabel: assignedHotkeyLabel(hotkeys[entry.action]),
    }))
    .filter((entry) => Boolean(entry.keyLabel))

  return (
    <footer className="flex items-center justify-between border-t border-slate-800 px-5 py-2 text-xs text-slate-400 bg-slate-950/60 shrink-0">
      <div className="flex items-center gap-2 truncate pr-2">
        <MousePointerSquareDashed className="h-3.5 w-3.5 text-slate-500 shrink-0" />
        {activeTool === "brush" ? (
          <span className="text-pink-300 font-medium truncate">
            {brushWorkflow === "deferred"
              ? brushTool === "eraser"
                ? `Маска: ластик | Стирайте лишние участки, затем «${applyLabel}».`
                : `Маска: кисть | Закрасьте области, поправьте ластиком и нажмите «${applyLabel}».`
              : `Режим кисти: ${brushMode.toUpperCase()} | Закрасьте область и отпустите мышь.`}
          </span>
        ) : warpMode ? (
          <span className="truncate text-indigo-300 font-medium">
            Деформация: тяните узлы сетки 4×4, выберите пресет или ползунки. Esc / «Готово» — выйти, деформация останется на тексте.
          </span>
        ) : (
          <span className="truncate">8 точек для размера. Двойной клик — редактирование текста.</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500 shrink-0">
        {activeTool === "brush" ? (
          <>
            <span className="text-slate-400">Размер кисти:</span>
            {brushSizeUpLabel && (
              <>
                <kbd className="inline-flex items-center gap-0.5 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-pink-300 border border-slate-700">
                  {brushSizeUpLabel}
                </kbd>
                больше
              </>
            )}
            {brushSizeDownLabel && (
              <>
                <kbd className="inline-flex items-center gap-0.5 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-pink-300 border border-slate-700">
                  {brushSizeDownLabel}
                </kbd>
                меньше
              </>
            )}
            <span className="inline-flex items-center gap-1">
              <kbd className="inline-flex items-center gap-0.5 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-pink-300 border border-slate-700">
                {BRUSH_WHEEL_MODIFIER_LABEL}
              </kbd>
              +колесо
            </span>
            <span className="mx-1 text-slate-700">|</span>
            {brushHotkeyEntries.length > 0 ? (
              brushHotkeyEntries.map((entry) => (
                <span key={entry.action} className="inline-flex items-center gap-1">
                  <kbd className={`rounded bg-slate-800 px-1.5 py-0.5 font-mono border border-slate-700 ${entry.color}`}>
                    {entry.keyLabel}
                  </kbd>
                  {entry.text}
                </span>
              ))
            ) : (
              <span>Хоткеи кисти не заданы — можно задать в настройках</span>
            )}
          </>
        ) : (
          <>
            <span className="text-amber-400 font-medium">1-7 Font</span>
            <span className="mx-1 text-slate-700">|</span>
            <span>Порядок:</span>
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono font-bold text-violet-300 border border-slate-700">
              {hotkeys.moveOrderUp.label}
            </kbd>{" "}
            /{" "}
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono font-bold text-violet-300 border border-slate-700">
              {hotkeys.moveOrderDown.label}
            </kbd>
            <span className="mx-1 text-slate-700">|</span>
            <span>Spot:</span>
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono text-slate-200 border border-slate-700">
              {hotkeys.spotWhite.label}
            </kbd>{" "}
            White
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono text-purple-300 border border-slate-700">
              {hotkeys.spotLama.label}
            </kbd>{" "}
            LaMa
            <span className="mx-1 text-slate-700">|</span>
            {hotkeys.toggleWarp?.label && (
              <>
                <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-indigo-300 border border-slate-700">
                  {hotkeys.toggleWarp.label}
                </kbd>{" "}
                Warp
                <span className="mx-1 text-slate-700">|</span>
              </>
            )}
            <span>Бабл:</span>
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono text-indigo-300 border border-slate-700">
              {hotkeys.toggleShape.label}
            </kbd>{" "}
            Oval
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono text-sky-300 border border-slate-700">
              {hotkeys.fontSizeDown.label} / {hotkeys.fontSizeUp.label}
            </kbd>{" "}
            Font
            <span className="mx-1 text-slate-700">|</span>
            <kbd className="rounded bg-slate-800 px-1 py-0.5 font-mono text-amber-300 border border-slate-700">
              {hotkeys.toggleJapCheck.label}
            </kbd>{" "}
            JP
          </>
        )}
        <span className="mx-1 text-slate-700">|</span>
        <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300 border border-slate-700">
          {hotkeys.toggleToolMode.label}
        </kbd>{" "}
        Box/Brush
        <span className="mx-1 text-slate-700">|</span>
        <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300 border border-slate-700">
          {hotkeys.toggleViewMode.label}
        </kbd>{" "}
        Scan
        <span className="mx-1 text-slate-700">|</span>
        <span>
          <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300 border border-slate-700">
            Ctrl
          </kbd>
          +колесо — масштаб,{" "}
          <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300 border border-slate-700">
            Space
          </kbd>
          +drag — сдвиг
        </span>
      </div>
    </footer>
  )
}
