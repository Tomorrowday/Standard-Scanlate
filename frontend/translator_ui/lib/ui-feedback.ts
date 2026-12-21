// Несистемные уведомления и подтверждения переводчика.
// Заменяют браузерные alert()/confirm(): сообщения показываются тостами,
// а подтверждения — модальным окном по центру экрана.

export type FeedbackTone = "info" | "success" | "warning" | "error"

export interface FeedbackNotice {
  id: number
  message: string
  tone: FeedbackTone
  durationMs: number
}

export interface ConfirmOptions {
  title?: string
  message: string
  confirmLabel?: string
  cancelLabel?: string
  tone?: "default" | "danger"
}

export interface FeedbackConfirmRequest extends Required<Omit<ConfirmOptions, "message" | "title">> {
  id: number
  message: string
  title: string
  resolve: (ok: boolean) => void
}

export interface FeedbackSnapshot {
  notices: FeedbackNotice[]
  confirms: FeedbackConfirmRequest[]
}

const listeners = new Set<() => void>()
let notices: FeedbackNotice[] = []
let confirms: FeedbackConfirmRequest[] = []
let nextId = 1
let snapshot: FeedbackSnapshot = { notices, confirms }

function emit() {
  snapshot = { notices: [...notices], confirms: [...confirms] }
  listeners.forEach((listener) => listener())
}

export function subscribeFeedback(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function getFeedbackSnapshot(): FeedbackSnapshot {
  return snapshot
}

const DEFAULT_DURATION: Record<FeedbackTone, number> = {
  info: 4000,
  success: 3500,
  warning: 6000,
  error: 8000,
}

export function notify(
  message: string,
  tone: FeedbackTone = "info",
  options?: { durationMs?: number }
): number {
  const text = String(message ?? "").trim()
  if (!text) return 0
  const id = nextId++
  const durationMs = options?.durationMs ?? DEFAULT_DURATION[tone]
  notices = [...notices.slice(-4), { id, message: text, tone, durationMs }]
  emit()
  if (durationMs > 0 && typeof window !== "undefined") {
    window.setTimeout(() => dismissNotice(id), durationMs)
  }
  return id
}

export function notifyInfo(message: string, durationMs?: number): number {
  return notify(message, "info", { durationMs })
}

export function notifySuccess(message: string, durationMs?: number): number {
  return notify(message, "success", { durationMs })
}

export function notifyWarning(message: string, durationMs?: number): number {
  return notify(message, "warning", { durationMs })
}

export function notifyError(message: string, durationMs?: number): number {
  return notify(message, "error", { durationMs })
}

export function dismissNotice(id: number): void {
  const next = notices.filter((notice) => notice.id !== id)
  if (next.length === notices.length) return
  notices = next
  emit()
}

export function confirmAction(input: string | ConfirmOptions): Promise<boolean> {
  const options: ConfirmOptions = typeof input === "string" ? { message: input } : input
  return new Promise<boolean>((resolve) => {
    const request: FeedbackConfirmRequest = {
      id: nextId++,
      title: options.title || "Подтвердите действие",
      message: options.message,
      confirmLabel: options.confirmLabel || "Подтвердить",
      cancelLabel: options.cancelLabel || "Отмена",
      tone: options.tone || "default",
      resolve,
    }
    confirms = [...confirms, request]
    emit()
  })
}

export function resolveConfirm(id: number, ok: boolean): void {
  const request = confirms.find((item) => item.id === id)
  if (!request) return
  confirms = confirms.filter((item) => item.id !== id)
  emit()
  request.resolve(ok)
}
