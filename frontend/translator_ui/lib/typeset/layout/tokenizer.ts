// manga_ui/lib/typeset/layout/tokenizer.ts
// Токенизация манга-фразы: склейка частиц, деление дефисных слов и дробление слишком длинных токенов

import type { KerningMode } from "@/lib/types"
import { cleanLeadingPunct, getWordHyphenSplits, appendHyphenSafe } from "../hyphenation"
import { measureTextWidth } from "../kerning"
import { getKerningMode } from "../kerning-settings"

// Короткие предлоги, союзы и частицы для мягкого балансирования (без принудительной склейки)
export const NON_BREAKING_PREPOSITIONS = new Set([
  "а", "в", "и", "к", "о", "с", "у", "я",
  "не", "ни", "на", "но", "по", "за", "из", "от", "до", "во", "со", "ко", "об",
  "ну", "ах", "ох", "эх", "уж", "ух",
])

// Частицы и тире, приклеивающиеся к предыдущему слову
export const ATTACH_TO_PREV_WORDS = new Set(["—", "–", "-", "же", "бы", "б", "ли", "ль"])

const DASH_ONLY_RE = /^[-—–−]+$/

const HYPHENATED_WORD_RE =
  /^([^а-яА-ЯёЁa-zA-Z0-9]*)([а-яА-ЯёЁa-zA-Z0-9]+(?:-[а-яА-ЯёЁa-zA-Z0-9]+)+)(.*)$/

/**
 * Делит слово по ВСЕМ внутренним дефисам, сохраняя дефис на левой части.
 * Короткие однобуквенные вставки приклеиваются к левой части:
 *   "точь-в-точь" -> ["точь-в-", "точь"]
 *   "рок-н-ролл"  -> ["рок-н-", "ролл"]
 *   "кто-нибудь-то" -> ["кто-", "нибудь-", "то"]
 */
function splitHyphenatedToken(token: string): string[] | null {
  if (!token.includes("-") || token.endsWith("-") || token.length < 6) return null

  const match = token.match(HYPHENATED_WORD_RE)
  if (!match) return null

  const leadPunct = match[1]
  const core = match[2]
  const trailPunct = match[3]
  const parts = core.split("-")
  if (parts.length < 2) return null

  const segments: string[] = []
  let acc = `${leadPunct}${parts[0]}`

  for (let i = 1; i < parts.length; i++) {
    const part = parts[i]

    // Однобуквенные вставки (-в-, -н-) остаются с левой частью
    if (part.length < 2) {
      acc += `-${part}`
      continue
    }

    const leftCore = acc.replace(/^[^а-яА-ЯёЁa-zA-Z0-9]*/, "")
    if (leftCore.replace(/-/g, "").length < 2) {
      acc += `-${part}`
      continue
    }

    segments.push(`${acc}-`)
    acc = part
  }

  segments.push(`${acc}${trailPunct}`)

  return segments.length > 1 ? segments : null
}

export function cleanAndTrimLines(rawLines: string[]): string[] {
  const result: string[] = []

  for (let i = 0; i < rawLines.length; i++) {
    const trimmed = rawLines[i].trim()
    if (trimmed || rawLines.length === 1) {
      result.push(trimmed)
    }
  }

  for (let i = result.length - 1; i > 0; i--) {
    const cur = result[i]
    if (!cur) continue
    if (/^[.,!?:;…«»"'\)\]\s]+$/.test(cur)) {
      result[i - 1] = (result[i - 1] + cur).trim()
      result.splice(i, 1)
    } else if (/^[-—–−]+$/.test(cur)) {
      result[i - 1] = (result[i - 1] + " " + cur).trim()
      result.splice(i, 1)
    }
  }

  return result
}

export interface TokenizedPhrase {
  tokens: string[]
  /** true для i-го токена означает: следующий токен — продолжение слова, пробел не ставится. */
  joinWithoutSpaceAfter: boolean[]
}

export function tokenizeMangaPhrase(text: string): TokenizedPhrase {
  const rawTokens = text.trim().split(/\s+/).filter(Boolean)
  if (rawTokens.length === 0) return { tokens: [], joinWithoutSpaceAfter: [] }

  // Шаг 1: Приклеиваем только закрывающие тире/частицы ("ли", "же", "бы", "б") к предыдущему слову
  const step1: string[] = []
  for (let i = 0; i < rawTokens.length; i++) {
    const token = rawTokens[i]
    const cleanLower = token.replace(/[.,!?:;…«»"'\)\]]+$/g, "").toLowerCase()

    if (step1.length > 0 && ATTACH_TO_PREV_WORDS.has(cleanLower)) {
      step1[step1.length - 1] = `${step1[step1.length - 1]} ${token}`
    } else {
      step1.push(token)
    }
  }

  // Тире в начале реплики ("— Привет") не должно отрываться от первого слова.
  // Внутри фразы тире уже приклеено к предыдущему слову и остаётся в конце строки.
  for (let i = 0; i < step1.length - 1; i++) {
    if (DASH_ONLY_RE.test(step1[i].trim())) {
      step1[i + 1] = `${step1[i]} ${step1[i + 1]}`
      step1.splice(i, 1)
      i--
    }
  }

  // Шаг 2: Дефисные составные слова («Ямада-сэмпай», «интернет-кафе», «точь-в-точь»)
  // делим на самостоятельные части ["Ямада-", "сэмпай"], чтобы их можно было переносить
  // по дефису без уменьшения кегля. Разбиение идёт по ВСЕМ внутренним дефисам.
  // ПРИМЕЧАНИЕ: Предлоги («из», «в», «на») НЕ свариваются намертво со следующим словом,
  // что позволяет свободно переносить их по строкам
  const tokens: string[] = []
  const joinWithoutSpaceAfter: boolean[] = []
  for (const token of step1) {
    const hyphenParts = splitHyphenatedToken(token)
    if (hyphenParts) {
      for (let i = 0; i < hyphenParts.length; i++) {
        tokens.push(hyphenParts[i])
        // Все части, кроме последней, — продолжение одного слова без пробела.
        joinWithoutSpaceAfter.push(i < hyphenParts.length - 1)
      }
    } else {
      tokens.push(token)
      joinWithoutSpaceAfter.push(false)
    }
  }

  return { tokens, joinWithoutSpaceAfter }
}

/**
 * Все допустимые точки слогового переноса внутри одного слова.
 * Возвращает сами куски БЕЗ добавленного дефиса: дефис ставится только
 * тогда, когда строка реально заканчивается на этой границе.
 */
function splitTokenAtHyphenSplits(token: string): string[] | null {
  const splits = getWordHyphenSplits(token)
  if (splits.length === 0) return null

  const breakIndices = new Set<number>()
  for (const split of splits) {
    // Родные дефисы уже разбиты токенизатором на отдельные единицы.
    if (split.isNativeHyphen) continue
    if (!split.prefix.endsWith("-")) continue
    const left = split.prefix.slice(0, -1)
    if (left.length >= 2 && left.length <= token.length - 2) {
      breakIndices.add(left.length)
    }
  }

  if (breakIndices.size === 0) return null

  const sorted = [...breakIndices].sort((a, b) => a - b)
  const pieces: string[] = []
  let prev = 0
  for (const idx of sorted) {
    if (idx <= prev) continue
    pieces.push(token.slice(prev, idx))
    prev = idx
  }
  pieces.push(token.slice(prev))
  return pieces.filter(Boolean)
}

/** Принудительное дробление слишком длинного токена по символам. */
function splitTokenByChars(
  ctx: CanvasRenderingContext2D,
  token: string,
  maxLineWidth: number,
  kerningMode: KerningMode
): string[] {
  const chunks: string[] = []
  let rest = token

  while (rest.length > 0) {
    if (measureTextWidth(ctx, rest, kerningMode) <= maxLineWidth) {
      chunks.push(rest)
      break
    }

    let splitIdx = -1
    let part = ""
    for (let cIdx = 0; cIdx < rest.length; cIdx++) {
      const char = rest[cIdx]
      const test = appendHyphenSafe(part + char)
      if (measureTextWidth(ctx, test, kerningMode) > maxLineWidth && part.length >= 2) {
        splitIdx = cIdx
        break
      }
      part += char
    }

    if (splitIdx <= 0) {
      chunks.push(rest)
      break
    }

    chunks.push(part)
    rest = cleanLeadingPunct(rest.slice(splitIdx))
  }

  return chunks
}

export function expandOversizedTokens(
  ctx: CanvasRenderingContext2D,
  tokens: string[],
  maxLineWidth: number,
  minHyphens: boolean,
  joinFlags?: boolean[],
  kerningMode: KerningMode = getKerningMode()
): {
  units: string[]
  /** true, если разрыв строки после этой единицы — слоговой перенос с дефисом. */
  softBreakAfter: boolean[]
  joinWithoutSpaceAfter: boolean[]
  hadHyphenation: boolean
  hadForcedCharSplit: boolean
} {
  const units: string[] = []
  const softBreakAfter: boolean[] = []
  const joinWithoutSpaceAfter: boolean[] = []
  let hadHyphenation = false
  let hadForcedCharSplit = false

  const pushAtomic = (text: string, joinAfter: boolean) => {
    units.push(text)
    softBreakAfter.push(false)
    joinWithoutSpaceAfter.push(joinAfter)
  }

  const pushWordPieces = (token: string, joinAfter: boolean) => {
    const tokenWidth = measureTextWidth(ctx, token, kerningMode)
    const allowSyllableSplit = !minHyphens || tokenWidth > maxLineWidth
    let pieces: string[] | null = allowSyllableSplit
      ? splitTokenAtHyphenSplits(token)
      : null

    if (!pieces && tokenWidth > maxLineWidth) {
      hadForcedCharSplit = true
      pieces = splitTokenByChars(ctx, token, maxLineWidth, kerningMode)
    } else if (pieces) {
      // Сами слоговые куски тоже могут не влезать в строку (очень узкий бабл).
      const expanded: string[] = []
      for (const piece of pieces) {
        if (measureTextWidth(ctx, piece, kerningMode) > maxLineWidth) {
          hadForcedCharSplit = true
          expanded.push(...splitTokenByChars(ctx, piece, maxLineWidth, kerningMode))
        } else {
          expanded.push(piece)
        }
      }
      pieces = expanded
    }

    if (!pieces || pieces.length <= 1) {
      if (tokenWidth > maxLineWidth) hadForcedCharSplit = true
      pushAtomic(token, joinAfter)
      return
    }

    hadHyphenation = true
    for (let i = 0; i < pieces.length; i++) {
      units.push(pieces[i])
      // Внутри слова куски склеиваются без пробела; разрыв строки после
      // любого куска, кроме последнего, рисует дефис.
      softBreakAfter.push(i < pieces.length - 1)
      joinWithoutSpaceAfter.push(i === pieces.length - 1 ? joinAfter : true)
    }
  }

  // Очередь единиц: флаг joinAfter означает «следующая единица без пробела».
  const queue: { text: string; joinAfter: boolean }[] = tokens.map((text, i) => ({
    text,
    joinAfter: Boolean(joinFlags?.[i]),
  }))

  while (queue.length > 0) {
    const { text: token, joinAfter } = queue.shift()!
    if (!token) continue

    const tokenWidth = measureTextWidth(ctx, token, kerningMode)

    if (token.includes(" ")) {
      // Составные частицы («Ты же») пока влезают целиком — не разрываем.
      if (tokenWidth <= maxLineWidth) {
        pushAtomic(token, joinAfter)
        continue
      }
      const subParts = token.split(/\s+/).filter(Boolean)
      queue.unshift(
        ...subParts.map((text, i) => ({
          text,
          // Продолжение исходного слова без пробела — только у последней части.
          joinAfter: i === subParts.length - 1 ? joinAfter : false,
        }))
      )
      continue
    }

    if (tokenWidth <= maxLineWidth && minHyphens) {
      pushAtomic(token, joinAfter)
      continue
    }

    pushWordPieces(token, joinAfter)
  }

  return {
    units,
    softBreakAfter,
    joinWithoutSpaceAfter,
    hadHyphenation,
    hadForcedCharSplit,
  }
}
