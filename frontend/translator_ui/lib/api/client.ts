// lib/api/client.ts
// Базовый HTTP-клиент для взаимодействия с локальным FastAPI BFF.
// Ошибки бэкенд отдаёт HTTP-кодами 4xx/5xx (HTTPException); `success: false`
// с HTTP 200 остаётся только для информационных ответов (отмена, пустой список).

/**
 * Базовый адрес API переводчика.
 *
 * В единой оболочке редактор отдаётся тем же backend'ом с /translator-ui,
 * поэтому по умолчанию используется относительный путь /translator.
 * При отдельном запуске `next dev` на порту 3000/3001 запросы идут на
 * локальный backend 8765. Явное значение NEXT_PUBLIC_API_BASE_URL имеет приоритет.
 */
function resolveApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim()
  if (configured) return configured.replace(/\/+$/, "")
  if (typeof window !== "undefined") {
    const { protocol, hostname, port, origin } = window.location
    if (port === "3000" || port === "3001") {
      return `${protocol}//${hostname}:8765/translator`
    }
    return `${origin}/translator`
  }
  return "/translator"
}

export const API_BASE_URL = resolveApiBaseUrl()

/** Ошибка API с HTTP-статусом — позволяет различать 404/409/500 на клиенте. */
export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

export async function handleApiResponse<T>(response: Response, defaultErrorMessage: string): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}))
    throw new ApiError(
      errorData.detail || errorData.error || `${defaultErrorMessage}: ${response.statusText}`,
      response.status
    )
  }
  return response.json()
}
