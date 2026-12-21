"use client"

import { useEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
  XCircle,
} from "lucide-react"
import {
  dismissNotice,
  getFeedbackSnapshot,
  resolveConfirm,
  subscribeFeedback,
  type FeedbackSnapshot,
  type FeedbackTone,
} from "@/lib/ui-feedback"

const TONE_STYLES: Record<
  FeedbackTone,
  { box: string; icon: string; Icon: typeof Info }
> = {
  info: {
    box: "border-sky-500/40 bg-slate-900/95",
    icon: "text-sky-400",
    Icon: Info,
  },
  success: {
    box: "border-emerald-500/40 bg-slate-900/95",
    icon: "text-emerald-400",
    Icon: CheckCircle2,
  },
  warning: {
    box: "border-amber-500/50 bg-slate-900/95",
    icon: "text-amber-400",
    Icon: AlertTriangle,
  },
  error: {
    box: "border-rose-500/50 bg-slate-900/95",
    icon: "text-rose-400",
    Icon: XCircle,
  },
}

const EMPTY_SNAPSHOT: FeedbackSnapshot = { notices: [], confirms: [] }

export function UiFeedbackHost() {
  const [mounted, setMounted] = useState(false)
  const [state, setState] = useState<FeedbackSnapshot>(EMPTY_SNAPSHOT)
  const confirmButtonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    setMounted(true)
    setState(getFeedbackSnapshot())
    return subscribeFeedback(() => setState(getFeedbackSnapshot()))
  }, [])

  const activeConfirm = state.confirms[0] || null

  useEffect(() => {
    if (!activeConfirm) return
    confirmButtonRef.current?.focus()
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        resolveConfirm(activeConfirm.id, false)
      } else if (e.key === "Enter") {
        e.preventDefault()
        resolveConfirm(activeConfirm.id, true)
      }
    }
    window.addEventListener("keydown", handleKey)
    return () => window.removeEventListener("keydown", handleKey)
  }, [activeConfirm])

  if (!mounted) return null

  const isDanger = activeConfirm?.tone === "danger"

  return createPortal(
    <>
      <div
        className="pointer-events-none fixed bottom-4 right-4 z-[10002] flex w-[min(420px,calc(100vw-2rem))] flex-col gap-2"
        aria-live="polite"
      >
        {state.notices.map((notice) => {
          const tone = TONE_STYLES[notice.tone] || TONE_STYLES.info
          const ToneIcon = tone.Icon
          return (
            <div
              key={notice.id}
              role={notice.tone === "error" ? "alert" : "status"}
              className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-xs shadow-2xl backdrop-blur-sm animate-in fade-in slide-in-from-bottom-2 duration-150 ${tone.box}`}
            >
              <ToneIcon className={`mt-0.5 h-4 w-4 shrink-0 ${tone.icon}`} />
              <div className="min-w-0 flex-1 whitespace-pre-line break-words leading-relaxed text-slate-100">
                {notice.message}
              </div>
              <button
                type="button"
                onClick={() => dismissNotice(notice.id)}
                className="shrink-0 rounded p-0.5 text-slate-500 transition-colors hover:bg-slate-800 hover:text-slate-200"
                aria-label="Закрыть уведомление"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )
        })}
      </div>

      {activeConfirm ? (
        <div
          className="fixed inset-0 z-[10001] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) resolveConfirm(activeConfirm.id, false)
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={activeConfirm.title}
            className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 shadow-2xl animate-in fade-in zoom-in-95 duration-150"
          >
            <div className="flex items-start gap-3">
              <div
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${
                  isDanger
                    ? "border-rose-500/40 bg-rose-950/60 text-rose-400"
                    : "border-indigo-500/40 bg-indigo-950/60 text-indigo-400"
                }`}
              >
                {isDanger ? (
                  <AlertTriangle className="h-4 w-4" />
                ) : (
                  <Info className="h-4 w-4" />
                )}
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="text-sm font-semibold text-white">{activeConfirm.title}</h3>
                <p className="mt-1.5 whitespace-pre-line break-words text-xs leading-relaxed text-slate-300">
                  {activeConfirm.message}
                </p>
              </div>
            </div>

            <div className="mt-5 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => resolveConfirm(activeConfirm.id, false)}
                className="rounded-lg px-3.5 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:bg-slate-800 hover:text-white"
              >
                {activeConfirm.cancelLabel}
              </button>
              <button
                ref={confirmButtonRef}
                type="button"
                onClick={() => resolveConfirm(activeConfirm.id, true)}
                className={`rounded-lg px-4 py-1.5 text-xs font-medium text-white shadow-md transition-colors ${
                  isDanger
                    ? "bg-rose-600 hover:bg-rose-500"
                    : "bg-indigo-600 hover:bg-indigo-500"
                }`}
              >
                {activeConfirm.confirmLabel}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </>,
    document.body
  )
}
