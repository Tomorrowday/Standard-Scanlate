"use client"

// manga_ui/components/text-block-card/text-color-picker.tsx
// Выбор цвета текста/обводки: палитра, HEX-код или пипетка (EyeDropper API / клик по скану).

import { useEffect, useRef, useState } from "react"
import { Check, Pipette, Palette } from "lucide-react"
import {
  TEXT_COLOR_PALETTE,
  normalizeHexColor,
  normalizeTextColor,
  resolveTextColorHex,
  resolveTextFillColor,
  resolveTextStrokeColor,
  rgbToHex,
} from "@/lib/typeset/text-color"
import { notifyError } from "@/lib/ui-feedback"

export interface TextColorPickerProps {
  value?: string
  onChange: (color: string) => void
  /** Пользовательский цвет обводки; undefined — авто-контраст к тексту. */
  strokeColor?: string
  onStrokeColorChange?: (color: string | undefined) => void
  hotkeyLabel?: string
}

type ColorTarget = "text" | "stroke"

interface EyeDropperResult {
  sRGBHex: string
}

interface EyeDropperInstance {
  open: () => Promise<EyeDropperResult>
}

type EyeDropperCtor = new () => EyeDropperInstance

function getEyeDropperCtor(): EyeDropperCtor | null {
  if (typeof window === "undefined") return null
  const ctor = (window as unknown as { EyeDropper?: EyeDropperCtor }).EyeDropper
  return typeof ctor === "function" ? ctor : null
}

function colorLabel(value: string | undefined): string {
  const normalized = normalizeTextColor(value) || "black"
  if (normalized === "black") return "Black"
  if (normalized === "white") return "White"
  return normalized.toUpperCase()
}

let samplingCleanup: (() => void) | null = null

function startPageImageSampling(onPicked: (hex: string) => void): boolean {
  if (typeof document === "undefined") return false
  const img = document.querySelector<HTMLImageElement>('img[alt="Manga page"]')
  if (!img) {
    notifyError("Скан страницы не найден — пипетка недоступна")
    return false
  }
  samplingCleanup?.()

  const prevCursor = document.body.style.cursor
  document.body.style.cursor = "crosshair"

  const cleanup = () => {
    document.removeEventListener("pointerdown", onPointerDown, true)
    window.removeEventListener("keydown", onKeyDown, true)
    document.body.style.cursor = prevCursor
    if (samplingCleanup === cleanup) samplingCleanup = null
  }

  const onKeyDown = (ev: KeyboardEvent) => {
    if (ev.key === "Escape") {
      ev.preventDefault()
      ev.stopPropagation()
      cleanup()
    }
  }

  const onPointerDown = (ev: PointerEvent) => {
    const rect = img.getBoundingClientRect()
    const inside =
      ev.clientX >= rect.left &&
      ev.clientX <= rect.right &&
      ev.clientY >= rect.top &&
      ev.clientY <= rect.bottom
    if (!inside) {
      cleanup()
      return
    }
    ev.preventDefault()
    ev.stopPropagation()
    try {
      const naturalW = img.naturalWidth || Math.round(rect.width)
      const naturalH = img.naturalHeight || Math.round(rect.height)
      const sx = Math.max(
        0,
        Math.min(naturalW - 1, Math.floor(((ev.clientX - rect.left) / rect.width) * naturalW))
      )
      const sy = Math.max(
        0,
        Math.min(naturalH - 1, Math.floor(((ev.clientY - rect.top) / rect.height) * naturalH))
      )
      const canvas = document.createElement("canvas")
      canvas.width = 1
      canvas.height = 1
      const ctx = canvas.getContext("2d", { willReadFrequently: true })
      if (!ctx) throw new Error("Canvas недоступен")
      ctx.drawImage(img, sx, sy, 1, 1, 0, 0, 1, 1)
      const pixel = ctx.getImageData(0, 0, 1, 1).data
      const picked = normalizeTextColor(rgbToHex(pixel[0], pixel[1], pixel[2]))
      if (picked) onPicked(picked)
    } catch {
      notifyError("Не удалось взять цвет со скана (изображение недоступно для чтения)")
    } finally {
      cleanup()
    }
  }

  document.addEventListener("pointerdown", onPointerDown, true)
  window.addEventListener("keydown", onKeyDown, true)
  samplingCleanup = cleanup
  return true
}

export function TextColorPicker({
  value,
  onChange,
  strokeColor,
  onStrokeColorChange,
  hotkeyLabel,
}: TextColorPickerProps) {
  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState<ColorTarget>("text")
  const [hexInput, setHexInput] = useState(() => resolveTextColorHex(value))
  const [invalidHex, setInvalidHex] = useState(false)
  const [isSampling, setIsSampling] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)

  const currentTextCanonical = normalizeTextColor(value) || "black"
  const currentTextHex = resolveTextFillColor(value)
  const explicitStrokeCanonical = normalizeTextColor(strokeColor)
  const effectiveStrokeHex = resolveTextStrokeColor(value, strokeColor)

  const activeCanonical =
    target === "text" ? currentTextCanonical : explicitStrokeCanonical
  const activeDisplayHex =
    target === "text"
      ? currentTextHex
      : explicitStrokeCanonical
        ? resolveTextFillColor(explicitStrokeCanonical)
        : effectiveStrokeHex

  useEffect(() => {
    setHexInput(activeDisplayHex)
    setInvalidHex(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, strokeColor, target, open])

  useEffect(() => {
    if (!open) return
    const handleOutside = (ev: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(ev.target as Node)) {
        setOpen(false)
      }
    }
    const handleEsc = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setOpen(false)
    }
    document.addEventListener("mousedown", handleOutside)
    window.addEventListener("keydown", handleEsc)
    return () => {
      document.removeEventListener("mousedown", handleOutside)
      window.removeEventListener("keydown", handleEsc)
    }
  }, [open])

  useEffect(() => {
    return () => {
      samplingCleanup?.()
    }
  }, [])

  const applyColor = (raw: string): boolean => {
    const normalized = normalizeTextColor(raw)
    if (!normalized) return false
    if (target === "text") {
      onChange(normalized)
    } else {
      onStrokeColorChange?.(normalized)
    }
    return true
  }

  const resetStrokeToAuto = () => {
    onStrokeColorChange?.(undefined)
    setInvalidHex(false)
  }

  const submitHex = () => {
    const hex = normalizeHexColor(hexInput)
    if (!hex) {
      setInvalidHex(true)
      return
    }
    setInvalidHex(false)
    if (applyColor(hex)) {
      setHexInput(hex)
    }
  }

  const handleDropper = async () => {
    const Ctor = getEyeDropperCtor()
    if (Ctor) {
      try {
        const result = await new Ctor().open()
        const picked = normalizeTextColor(result?.sRGBHex)
        if (picked) {
          applyColor(picked)
          setOpen(false)
        }
      } catch (err) {
        // Пользователь нажал Esc — это не ошибка.
        if ((err as { name?: string })?.name !== "AbortError") {
          notifyError("Не удалось открыть пипетку")
        }
      }
      return
    }
    // Fallback для браузеров без EyeDropper API: клик по скану страницы.
    if (startPageImageSampling((hex) => applyColor(hex))) {
      setOpen(false)
      setIsSampling(true)
      const timer = window.setInterval(() => {
        if (!samplingCleanup) {
          window.clearInterval(timer)
          setIsSampling(false)
        }
      }, 100)
    }
  }

  const activeColorHex = normalizeHexColor(hexInput)

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className={[
          "flex items-center gap-1 px-1.5 h-6 rounded text-[10px] font-bold border transition-colors",
          currentTextCanonical === "white"
            ? "border-slate-300 bg-white text-slate-950 shadow-sm"
            : "border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800",
        ].join(" ")}
        title={
          `Цвет текста: ${colorLabel(value)}` +
          ` · обводка: ${explicitStrokeCanonical ? colorLabel(explicitStrokeCanonical) : "авто"}` +
          (hotkeyLabel ? ` [${hotkeyLabel}]` : "")
        }
        aria-expanded={open}
        aria-haspopup="dialog"
      >
        <span
          className="h-3 w-3 shrink-0 rounded-sm border-2"
          style={{
            backgroundColor: currentTextHex,
            borderColor: effectiveStrokeHex,
          }}
        />
        <Palette className="h-3 w-3" />
        {colorLabel(value)}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Выбор цвета текста и обводки"
          onClick={(e) => e.stopPropagation()}
          className="absolute right-0 top-full z-[80] mt-1 w-60 rounded-lg border border-slate-700 bg-slate-950 p-2.5 shadow-2xl"
        >
          <div className="mb-2 flex rounded-md border border-slate-800 bg-slate-900 p-0.5">
            <button
              type="button"
              onClick={() => setTarget("text")}
              className={[
                "flex-1 rounded px-2 py-1 text-[10px] font-semibold transition-colors",
                target === "text"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
            >
              Текст
            </button>
            <button
              type="button"
              onClick={() => setTarget("stroke")}
              className={[
                "flex-1 rounded px-2 py-1 text-[10px] font-semibold transition-colors",
                target === "stroke"
                  ? "bg-amber-600 text-white"
                  : "text-slate-400 hover:text-slate-200",
              ].join(" ")}
            >
              Обводка
            </button>
          </div>

          {target === "stroke" && (
            <div className="mb-2 flex items-center justify-between gap-2 rounded border border-slate-800 bg-slate-900/60 px-2 py-1.5">
              <div className="flex items-center gap-1.5">
                <span
                  className="h-3 w-3 rounded-sm border border-slate-600"
                  style={{ backgroundColor: effectiveStrokeHex }}
                />
                <span className="text-[10px] text-slate-300">
                  {explicitStrokeCanonical ? "Свой цвет" : "Авто (контраст)"}
                </span>
              </div>
              {explicitStrokeCanonical && (
                <button
                  type="button"
                  onClick={resetStrokeToAuto}
                  className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-300 hover:bg-slate-700 hover:text-white"
                  title="Вернуть автоматический контрастный цвет обводки"
                >
                  Авто
                </button>
              )}
            </div>
          )}

          <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Палитра {target === "stroke" ? "обводки" : "текста"}
          </div>
          <div className="grid grid-cols-8 gap-1">
            {TEXT_COLOR_PALETTE.map((item) => {
              const normalized = normalizeTextColor(item.value)
              const active =
                normalized !== null && normalized === activeCanonical
              return (
                <button
                  key={item.value}
                  type="button"
                  title={item.label}
                  aria-label={item.label}
                  onClick={() => {
                    applyColor(item.value)
                    setOpen(false)
                  }}
                  className={[
                    "flex h-5 w-5 items-center justify-center rounded border transition-transform hover:scale-110",
                    active ? "border-indigo-400 ring-1 ring-indigo-400" : "border-slate-600",
                  ].join(" ")}
                  style={{ backgroundColor: item.value }}
                >
                  {active && (
                    <Check
                      className="h-3 w-3"
                      style={{
                        color:
                          item.value === "#ffffff" ||
                          item.value === "#fde047" ||
                          item.value === "#e5e7eb" ||
                          item.value === "#f472b6"
                            ? "#0f172a"
                            : "#ffffff",
                      }}
                    />
                  )}
                </button>
              )
            })}
          </div>

          <div className="mt-2.5">
            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              HEX-код {target === "stroke" ? "обводки" : "текста"}
            </label>
            <div className="flex items-center gap-1.5">
              <span
                className="h-6 w-6 shrink-0 rounded border border-slate-700"
                style={{ backgroundColor: activeColorHex || activeDisplayHex }}
              />
              <input
                type="text"
                value={hexInput}
                onChange={(e) => {
                  setHexInput(e.target.value)
                  setInvalidHex(false)
                }}
                onKeyDown={(e) => {
                  e.stopPropagation()
                  if (e.key === "Enter") {
                    e.preventDefault()
                    submitHex()
                  }
                }}
                placeholder="#000000"
                spellCheck={false}
                className={[
                  "min-w-0 flex-1 rounded border bg-slate-900 px-2 py-1 font-mono text-[11px] text-slate-100 outline-none",
                  invalidHex
                    ? "border-rose-500 focus:border-rose-400"
                    : "border-slate-700 focus:border-indigo-500",
                ].join(" ")}
              />
              <button
                type="button"
                onClick={submitHex}
                className="rounded border border-indigo-500/60 bg-indigo-600/30 px-2 py-1 text-[10px] font-semibold text-indigo-100 hover:bg-indigo-600/50"
              >
                OK
              </button>
            </div>
            {invalidHex && (
              <p className="mt-1 text-[10px] text-rose-400">
                Введите цвет в формате #RGB или #RRGGBB
              </p>
            )}
          </div>

          <button
            type="button"
            onClick={() => void handleDropper()}
            className="mt-2.5 flex w-full items-center justify-center gap-1.5 rounded border border-slate-700 bg-slate-900 px-2 py-1.5 text-[11px] font-medium text-slate-200 hover:border-indigo-500 hover:text-white"
            title={`Взять цвет пипеткой: ${target === "stroke" ? "для обводки" : "для текста"}`}
          >
            <Pipette className="h-3.5 w-3.5 text-sky-400" />
            Пипетка
          </button>

          <div className="mt-2 flex items-center gap-1.5 border-t border-slate-800 pt-2">
            <button
              type="button"
              onClick={() => {
                applyColor("black")
                setOpen(false)
              }}
              className="flex flex-1 items-center justify-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] font-semibold text-slate-200 hover:bg-slate-800"
            >
              <span className="h-2.5 w-2.5 rounded-sm border border-slate-500 bg-black" />
              Чёрный
            </button>
            <button
              type="button"
              onClick={() => {
                applyColor("white")
                setOpen(false)
              }}
              className="flex flex-1 items-center justify-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] font-semibold text-slate-200 hover:bg-slate-800"
            >
              <span className="h-2.5 w-2.5 rounded-sm border border-slate-500 bg-white" />
              Белый
            </button>
          </div>
        </div>
      )}

      {isSampling && (
        <div className="pointer-events-none fixed left-1/2 top-4 z-[9999] -translate-x-1/2 rounded-lg border border-sky-500/60 bg-slate-950/95 px-3 py-1.5 text-xs font-medium text-sky-200 shadow-2xl">
          Пипетка ({target === "stroke" ? "обводка" : "текст"}): кликните по скану (Esc — отмена)
        </div>
      )}
    </div>
  )
}
