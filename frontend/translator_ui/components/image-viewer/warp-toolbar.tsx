"use client"

// manga_ui/components/image-viewer/warp-toolbar.tsx
// Панель режима деформации текста: пресеты как в Photoshop Warped Text,
// ползунки Изгиб / Гор. искажение / Верт. искажение, сброс и выход.

import { Check, FlipHorizontal2, FlipVertical2, Grid3x3, RotateCcw } from "lucide-react"
import type { TextWarp, WarpPreset } from "@/lib/types"
import {
  normalizeTextWarp,
  WARP_PARAM_MAX,
  WARP_PARAM_MIN,
  WARP_PRESETS,
} from "@/lib/typeset"

export type WarpParamKey = "bend" | "distortH" | "distortV"

export interface WarpToolbarProps {
  warp?: TextWarp | null
  hotkeyLabel?: string
  onPresetChange: (preset: WarpPreset) => void
  onParamPreview: (key: WarpParamKey, value: number) => void
  onParamCommit: () => void
  onToggleFlip: (axis: "h" | "v") => void
  onReset: () => void
  onDone: () => void
}

const PARAM_FIELDS: { key: WarpParamKey; label: string; hint: string }[] = [
  { key: "bend", label: "Изгиб", hint: "Основной изгиб пресета (-100…100)" },
  {
    key: "distortH",
    label: "Гор. искажение",
    hint: "Горизонтальное искажение формы (-100…100)",
  },
  {
    key: "distortV",
    label: "Верт. искажение",
    hint: "Вертикальное искажение формы (-100…100)",
  },
]

export function WarpToolbar({
  warp,
  hotkeyLabel,
  onPresetChange,
  onParamPreview,
  onParamCommit,
  onToggleFlip,
  onReset,
  onDone,
}: WarpToolbarProps) {
  const normalized = normalizeTextWarp(warp)
  const preset: WarpPreset = normalized?.preset ?? "none"
  const currentInfo = WARP_PRESETS.find((p) => p.id === preset) ?? WARP_PRESETS[0]
  const slidersDisabled =
    preset === "none" || preset === "custom" || preset === "perspective"
  const flipH = Boolean(normalized?.flipH)
  const flipV = Boolean(normalized?.flipV)
  const hasWarp = Boolean(normalized)

  return (
    <div
      data-warp-toolbar="true"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-indigo-500/30 bg-indigo-950/30 px-5 py-2 text-xs shrink-0"
    >
      <div className="flex items-center gap-1.5 text-indigo-200">
        <Grid3x3 className="h-3.5 w-3.5 text-indigo-400" />
        <span className="font-semibold">Деформация</span>
        {hotkeyLabel && (
          <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300 border border-slate-700">
            {hotkeyLabel}
          </kbd>
        )}
      </div>

      <label className="flex items-center gap-1.5" title={currentInfo.description}>
        <span className="text-slate-400">Режим:</span>
        <select
          value={preset}
          onChange={(e) => {
            onPresetChange(e.target.value as WarpPreset)
            e.currentTarget.blur()
          }}
          className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-100 outline-none focus:border-indigo-500"
        >
          {WARP_PRESETS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </select>
        <span className="hidden text-[10px] text-slate-500 lg:inline">
          {currentInfo.description}
        </span>
      </label>

      {PARAM_FIELDS.map((field) => {
        const value = normalized ? normalized[field.key] : 0
        return (
          <label
            key={field.key}
            className={[
              "flex items-center gap-1.5",
              slidersDisabled ? "opacity-45" : "",
            ].join(" ")}
            title={
              slidersDisabled
                ? preset === "custom"
                  ? "В свободном режиме тяните узлы сетки мышкой"
                  : preset === "perspective"
                    ? "В перспективе тяните 4 угла текста мышкой"
                    : "Сначала выберите пресет деформации"
                : field.hint
            }
          >
            <span className="text-slate-400">{field.label}</span>
            <input
              type="range"
              min={WARP_PARAM_MIN}
              max={WARP_PARAM_MAX}
              step={1}
              value={value}
              disabled={slidersDisabled}
              onChange={(e) => onParamPreview(field.key, Number(e.target.value))}
              onPointerUp={onParamCommit}
              onTouchEnd={onParamCommit}
              onKeyUp={onParamCommit}
              onBlur={onParamCommit}
              className="w-24 cursor-pointer accent-indigo-500 disabled:cursor-not-allowed"
            />
            <span className="w-9 text-right tabular-nums text-slate-300">
              {Math.round(value)}
            </span>
          </label>
        )
      })}

      <div className="flex items-center gap-1" title="Отражение текста">
        <button
          type="button"
          onClick={() => onToggleFlip("h")}
          aria-pressed={flipH}
          title="Отразить текст по горизонтали (влево-вправо)"
          className={[
            "flex items-center gap-1 rounded border px-1.5 py-1 text-[11px] transition-colors",
            flipH
              ? "border-indigo-400 bg-indigo-600/50 text-white"
              : "border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800 hover:text-slate-200",
          ].join(" ")}
        >
          <FlipHorizontal2 className="h-3 w-3" />
          Гор.
        </button>
        <button
          type="button"
          onClick={() => onToggleFlip("v")}
          aria-pressed={flipV}
          title="Отразить текст по вертикали (вверх-вниз)"
          className={[
            "flex items-center gap-1 rounded border px-1.5 py-1 text-[11px] transition-colors",
            flipV
              ? "border-indigo-400 bg-indigo-600/50 text-white"
              : "border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800 hover:text-slate-200",
          ].join(" ")}
        >
          <FlipVertical2 className="h-3 w-3" />
          Верт.
        </button>
      </div>

      <div className="ml-auto flex items-center gap-2">
        {preset === "custom" && (
          <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-medium text-indigo-200">
            Свободная сетка 4×4
          </span>
        )}
        {preset === "perspective" && (
          <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-medium text-indigo-200">
            Перспектива: 4 угла
          </span>
        )}
        <button
          type="button"
          onClick={onReset}
          disabled={!hasWarp}
          title="Убрать деформацию и вернуть обычный текст"
          className="flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 transition-colors hover:bg-slate-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
        >
          <RotateCcw className="h-3 w-3" />
          Сброс
        </button>
        <button
          type="button"
          onClick={onDone}
          title="Выйти из режима деформации (Esc)"
          className="flex items-center gap-1 rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-indigo-500"
        >
          <Check className="h-3 w-3" />
          Готово
        </button>
      </div>
    </div>
  )
}
