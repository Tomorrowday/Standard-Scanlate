"use client"

// manga_ui/components/text-block-card/spot-clean-controls.tsx
/**
 * Контракт кнопок точечной очистки бабла (White, LaMa).
 */

import { useState } from "react"
import { Loader2 } from "lucide-react"
import { useHotkeysConfig } from "@/hooks/use-manga-hotkeys"

export interface SpotCleanControlsProps {
  onSpotClean?: (method: "auto" | "lama" | "white") => Promise<void>
}

export function SpotCleanControls({ onSpotClean }: SpotCleanControlsProps) {
  const [loading, setLoading] = useState(false)
  const { hotkeys } = useHotkeysConfig()

  if (!onSpotClean) return null

  const handleClean = async (
    e: React.MouseEvent,
    method: "auto" | "lama" | "white"
  ) => {
    e.stopPropagation()
    setLoading(true)
    try {
      await onSpotClean(method)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div onClick={(e) => e.stopPropagation()} className="flex items-center gap-1">
      <button
        type="button"
        disabled={loading}
        onClick={(e) => handleClean(e, "white")}
        className="h-6 rounded border border-slate-700 bg-slate-900 px-1.5 text-[10px] font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50 transition-colors whitespace-nowrap"
        title={`Белый клин [${hotkeys.spotWhite.label}]`}
      >
        {loading ? <Loader2 className="h-2.5 w-2.5 animate-spin inline mr-0.5" /> : null}
        White [{hotkeys.spotWhite.label}]
      </button>

      <button
        type="button"
        disabled={loading}
        onClick={(e) => handleClean(e, "lama")}
        className="h-6 rounded bg-purple-900/60 px-1.5 text-[10px] font-medium text-purple-200 hover:bg-purple-800 disabled:opacity-50 transition-colors whitespace-nowrap"
        title={`Стереть нейросетью LaMa [${hotkeys.spotLama.label}]`}
      >
        LaMa [{hotkeys.spotLama.label}]
      </button>
    </div>
  )
}
