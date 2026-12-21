// manga_ui/lib/api/fonts.ts
// Список шрифтов манги из папки fonts/ на бэкенде.

import { API_BASE_URL, handleApiResponse } from "./client"

export interface ApiFont {
  id: string
  label: string
  filename: string
}

export async function fetchFonts(): Promise<ApiFont[]> {
  const res = await fetch(`${API_BASE_URL}/api/fonts`)
  const data = await handleApiResponse<{ success: boolean; fonts: ApiFont[] }>(
    res,
    "Ошибка загрузки шрифтов"
  )
  return Array.isArray(data.fonts) ? data.fonts : []
}
