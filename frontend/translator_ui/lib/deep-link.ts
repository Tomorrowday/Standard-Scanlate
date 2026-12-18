// lib/deep-link.ts
// Разбор параметров адреса редактора: ?title=<id>&chapter=<id>&page=<id>.
// Используется для перехода из карточки главы библиотеки сразу в нужную главу.

export interface TranslatorDeepLink {
  titleId: number | null
  chapterId: number | null
  pageId: number | null
}

function parsePositiveInt(value: string | null): number | null {
  if (!value) return null
  if (!/^\d+$/.test(value.trim())) return null
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

export function parseTranslatorDeepLink(search: string): TranslatorDeepLink {
  const params = new URLSearchParams(search || "")
  return {
    titleId: parsePositiveInt(params.get("title")),
    chapterId: parsePositiveInt(params.get("chapter")),
    pageId: parsePositiveInt(params.get("page")),
  }
}

export function currentTranslatorDeepLink(): TranslatorDeepLink {
  if (typeof window === "undefined") {
    return { titleId: null, chapterId: null, pageId: null }
  }
  return parseTranslatorDeepLink(window.location.search)
}
