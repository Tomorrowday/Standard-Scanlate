"use client"

// Всплывающая подсказка по звуковому эффекту (SFX) из словаря J-E-R_Sounds:
// готовые русские варианты перевода (клик — подставить в блок) и смысл
// из последних двух столбцов таблицы (rough / exact).

import { useEffect, useMemo, useState, type CSSProperties } from "react"
import { Check, Sparkles, Volume2 } from "lucide-react"
import { lookupSfxHints, type SfxHintEntry } from "@/lib/api/dictionary"

export interface SfxHintPopupProps {
  japText: string
  currentRusText?: string
  onPick: (value: string) => void
  /** Абсолютное позиционирование рядом с блоком на скане. */
  floating?: boolean
  anchor?: {
    x: number
    y: number
    width: number
    height: number
  }
  className?: string
}

export function SfxHintPopup({
  japText,
  currentRusText,
  onPick,
  floating = false,
  anchor,
  className,
}: SfxHintPopupProps) {
  const trimmed = (japText || "").trim()
  const [matches, setMatches] = useState<SfxHintEntry[] | null>(null)

  useEffect(() => {
    if (!trimmed) {
      setMatches([])
      return
    }
    let cancelled = false
    setMatches(null)
    lookupSfxHints(trimmed).then((res) => {
      if (!cancelled) setMatches(res)
    })
    return () => {
      cancelled = true
    }
  }, [trimmed])

  const floatingStyle = useMemo<CSSProperties | undefined>(() => {
    if (!floating || !anchor) return undefined
    const { x, y, width, height } = anchor
    const spaceRight = 1 - (x + width)
    const spaceLeft = x
    const spaceBottom = 1 - (y + height)

    if (spaceRight >= 0.26) {
      return { left: `${(x + width) * 100}%`, top: `${y * 100}%` }
    }
    if (spaceLeft >= 0.26) {
      return { right: `${(1 - x) * 100}%`, top: `${y * 100}%` }
    }
    if (spaceBottom >= 0.2) {
      return {
        left: `${(x + width / 2) * 100}%`,
        top: `${(y + height) * 100}%`,
        transform: "translateX(-50%)",
      }
    }
    return {
      left: `${(x + width / 2) * 100}%`,
      bottom: `${(1 - y) * 100}%`,
      transform: "translateX(-50%)",
    }
  }, [floating, anchor])

  if (!trimmed) return null
  if (matches !== null && matches.length === 0) return null

  const containerClass = floating
    ? [
        "absolute z-50 w-[260px] max-w-[320px] max-h-[300px] overflow-y-auto rounded-lg",
        "border border-amber-400/70 bg-slate-950/95 p-2.5 text-slate-100 shadow-2xl backdrop-blur-md",
        "pointer-events-auto",
        className || "",
      ].join(" ")
    : [
        "rounded-md border border-amber-500/40 bg-amber-950/25 p-2 text-slate-100",
        className || "",
      ].join(" ")

  return (
    <div
      onMouseDown={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      className={containerClass}
      style={floating ? floatingStyle : undefined}
    >
      <div className="mb-1 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-amber-300 select-none">
        <Volume2 className="h-3 w-3 shrink-0" />
        <span>SFX подсказка</span>
        <span lang="ja" className="ml-auto font-medium normal-case text-amber-200/80">
          {trimmed}
        </span>
      </div>

      {/* Показываем текущий перевод (в т.ч. от нейросети), чтобы было видно,
          что именно можно заменить своим вариантом из словаря. */}
      {currentRusText?.trim() && (
        <div className="mb-1.5 rounded border border-slate-700/70 bg-slate-900/70 px-1.5 py-1 text-[10px] leading-snug text-slate-300">
          <span className="text-slate-500">Сейчас: </span>
          <span className="break-words font-medium text-slate-100">
            {currentRusText.trim()}
          </span>
        </div>
      )}

      {matches === null ? (
        <div className="flex items-center gap-1.5 py-1 text-[11px] text-slate-400">
          <Sparkles className="h-3 w-3 text-amber-400/80" />
          <span>Поиск в словаре звуков…</span>
        </div>
      ) : (
        <div className="space-y-2">
          {matches.map((entry) => {
            const heading =
              entry.reading_katakana || entry.reading_hiragana || entry.reading_romaji
            return (
              <div
                key={entry.row}
                className="space-y-1 border-t border-amber-500/15 pt-1.5 first:border-t-0 first:pt-0"
              >
                {(heading || entry.reading_ru) && (
                  <div className="flex flex-wrap items-baseline gap-1.5 text-[10px] text-slate-400">
                    {heading && (
                      <span lang="ja" className="font-semibold text-amber-200">
                        {heading}
                      </span>
                    )}
                    {entry.reading_ru && (
                      <span className="text-slate-300">{entry.reading_ru}</span>
                    )}
                    {entry.reading_romaji && (
                      <span className="text-slate-500">{entry.reading_romaji}</span>
                    )}
                  </div>
                )}

                {entry.suggestions.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {entry.suggestions.map((value) => {
                      const active = (currentRusText || "").trim() === value.trim()
                      return (
                        <button
                          key={value}
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            onPick(value)
                          }}
                          className={[
                            "inline-flex items-center gap-0.5 rounded border px-1.5 py-0.5 text-[11px] leading-snug transition-colors",
                            active
                              ? "border-amber-400 bg-amber-500/25 text-amber-100"
                              : "border-slate-700 bg-slate-900/80 text-slate-100 hover:border-amber-400/70 hover:bg-amber-950/60 hover:text-amber-100",
                          ].join(" ")}
                          title={`Подставить «${value}» в перевод`}
                        >
                          {active && <Check className="h-2.5 w-2.5 shrink-0" />}
                          {value}
                        </button>
                      )
                    })}
                  </div>
                )}

                {(entry.rough || entry.exact) && (
                  <div className="space-y-0.5 text-[10px] leading-snug text-slate-300">
                    {entry.rough && (
                      <div>
                        <span className="font-semibold text-amber-300/90">Смысл: </span>
                        <span>{entry.rough}</span>
                      </div>
                    )}
                    {entry.exact && (
                      <div>
                        <span className="font-semibold text-sky-300/90">Точно: </span>
                        <span>{entry.exact}</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
