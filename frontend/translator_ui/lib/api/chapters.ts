// manga_ui/lib/api/chapters.ts
/**
 * API-запросы операций с главами, экспорта/импорта скриптов, таймера и статистики.
 * Реализация запросов операций с главами, скриптами диалогов и таймером.
 */

import { API_BASE_URL, handleApiResponse } from "./client"

export async function openChapterRawFolder(chapterId: number): Promise<{ success: boolean; path?: string }> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/open-raw-folder`, {
    method: "POST",
  })
  return handleApiResponse(res, "Не удалось открыть папку raw")
}

export async function deleteChapter(chapterId: number): Promise<{ success: boolean; message: string }> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}`, {
    method: "DELETE",
  })
  return handleApiResponse(res, "Ошибка удаления главы")
}

export async function applyChapterFontSize(
  chapterId: number,
  fontSize: number
): Promise<{ success: boolean; updated_count: number }> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/apply-font-size?font_size=${fontSize}`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка применения шрифта ко всей главе")
}

export async function resetChapterFontSize(
  chapterId: number
): Promise<{ success: boolean; updated_count: number }> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/reset-fonts`, {
    method: "POST",
  })
  return handleApiResponse(res, "Не удалось вернуть Auto всем блокам главы")
}

export async function applyChapterHyphenation(
  chapterId: number,
  minHyphens: boolean
): Promise<{ success: boolean; updated_count: number }> {
  const res = await fetch(
    `${API_BASE_URL}/api/chapters/${chapterId}/apply-hyphenation?min_hyphens=${minHyphens}`,
    { method: "POST" }
  )
  return handleApiResponse(res, "Ошибка применения переносов ко всей главе")
}

export async function exportChapterScriptToFolder(chapterId: number): Promise<{
  success: boolean
  message: string
  saved_path: string
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/export-dialogue-to-folder`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка сохранения скриптов в папку")
}

export async function uploadChapterScript(
  chapterId: number,
  file: File
): Promise<{
  success: boolean
  message: string
  updated_count: number
  updated_speakers_count?: number
  updated_page_ids?: number[]
  total_records: number
}> {
  const formData = new FormData()
  formData.append("file", file)

  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/import-dialogue`, {
    method: "POST",
    body: formData,
  })
  return handleApiResponse(res, "Ошибка загрузки файла перевода")
}

export async function pickAndImportChapterScript(chapterId: number): Promise<{
  success: boolean
  auto_found?: boolean
  cancelled?: boolean
  message?: string
  file_path?: string
  file_used?: string
  updated_count?: number
  updated_speakers_count?: number
  updated_page_ids?: number[]
  total_records?: number
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/pick-and-import-dialogue`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка автоматического поиска файла перевода")
}

// ---- Таймер и пересчет статистики главы ----

export async function getChapterTimerStatus(chapterId: number): Promise<{
  success: boolean
  chapter_id: number
  is_running: boolean
  work_seconds: number
  current_session_seconds: number
  total_seconds: number
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/timer/status`)
  return handleApiResponse(res, "Ошибка получения статуса таймера")
}

export async function startChapterTimer(chapterId: number): Promise<{
  success: boolean
  is_running: boolean
  work_seconds: number
  total_seconds: number
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/timer/start`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка запуска таймера")
}

export async function stopChapterTimer(chapterId: number): Promise<{
  success: boolean
  is_running: boolean
  work_seconds: number
  total_seconds: number
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/timer/stop`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка остановки таймера")
}

export async function recalculateChapterStats(chapterId: number): Promise<{
  success: boolean
  chapter_id: number
  replicas_count: number
  words_count: number
}> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/recalculate-stats`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка пересчёта статистики главы")
}

export interface ChapterSyncResult {
  success: boolean
  message: string
  chapter_id: number
  chapter_number?: string
  added_pages: number
  removed_pages: number
  updated_pages: number
  orphan_files: string[]
  warnings: string[]
}

export async function syncChapterFiles(chapterId: number): Promise<ChapterSyncResult> {
  const res = await fetch(`${API_BASE_URL}/api/chapters/${chapterId}/sync-files`, {
    method: "POST",
  })
  return handleApiResponse(res, "Ошибка сверки главы с диском")
}
