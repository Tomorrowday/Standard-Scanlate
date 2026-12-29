// manga_ui/lib/typeset/kerning.ts
/**
 * Единые замеры и отрисовка текста с поддержкой кёрнинга.
 *
 * metric  — родной кёрнинг шрифта (таблицы пар, fontKerning = normal).
 * optical — оптический кёрнинг: расстояние между соседними глифами считается
 *           по их видимым ink-границам (actualBoundingBoxLeft/Right), а не по
 *           таблице пар шрифта. Особенно заметно на кириллице, где во многих
 *           шрифтах пар нет вовсе. Если контекст не отдаёт ink-метрики
 *           (например, лёгкий мок в тестах), откатываемся к обычному замеру.
 */

import { registerLayoutCacheClearer } from "./layout/fonts-epoch"
import { resolveCanvasFontWeight } from "./layout/font-weight"
import { getKerningMode } from "./kerning-settings"
import type { KerningMode } from "@/lib/types"

/**
 * Собирает валидную строку для `ctx.font`. Между начертанием и кеглем
 * обязателен пробел: иначе `"50023px"` Canvas разбирает как размер 50023px.
 */
export function buildCanvasFont(
  fontFamily: string,
  fontSize: number,
  isBold?: boolean,
  isItalic?: boolean
): string {
  const style = isItalic ? "italic " : ""
  return `${style}${resolveCanvasFontWeight(isBold)}${fontSize}px '${fontFamily}', sans-serif`
}

interface GlyphInfo {
  char: string
  advance: number
  inkLeft: number
  inkRight: number
  hasInk: boolean
}

interface PositionedGlyph {
  char: string
  x: number
  advance: number
  kerningAfter: number
}

export interface PositionedText {
  glyphs: PositionedGlyph[]
  width: number
  optical: boolean
}

const glyphCache = new Map<string, GlyphInfo | null>()
const widthCache = new Map<string, number>()
const layoutCache = new Map<string, PositionedText>()
const CACHE_LIMIT = 12000

registerLayoutCacheClearer(() => {
  glyphCache.clear()
  widthCache.clear()
  layoutCache.clear()
})

function fontKey(ctx: CanvasRenderingContext2D): string {
  return `${ctx.font}\u0000${(ctx as unknown as { fontKerning?: string }).fontKerning || ""}`
}

function fontSizeFromCtx(ctx: CanvasRenderingContext2D): number {
  const match = /(\d+(?:\.\d+)?)px/.exec(ctx.font || "")
  return match ? Number(match[1]) : 16
}

const PUNCT_RE = /[\s.,!?;:…‥。、！？，．：；·«»""''()[\]{}<>—–\-‐‑/\\|]/

function isLetterLike(ch: string): boolean {
  return Boolean(ch) && !PUNCT_RE.test(ch)
}

function setFontKerning(ctx: CanvasRenderingContext2D, value: string): void {
  try {
    ;(ctx as unknown as { fontKerning?: string }).fontKerning = value
  } catch {
    // Старые/мок-контексты могут не поддерживать свойство.
  }
}

function measureGlyph(ctx: CanvasRenderingContext2D, char: string): GlyphInfo | null {
  const key = `${ctx.font}\u0000${char}`
  if (glyphCache.has(key)) return glyphCache.get(key) ?? null
  let metrics: TextMetrics
  try {
    metrics = ctx.measureText(char)
  } catch {
    glyphCache.set(key, null)
    return null
  }
  const advance = Number(metrics.width)
  const hasInk = !/^\s$/.test(char)
  const rawLeft = Number((metrics as TextMetrics).actualBoundingBoxLeft)
  const rawRight = Number((metrics as TextMetrics).actualBoundingBoxRight)
  if (!Number.isFinite(advance)) {
    glyphCache.set(key, null)
    return null
  }
  // Пробелы и прочие «пустые» глифы не имеют ink-контура, но их advance нужен.
  if (!hasInk) {
    const spaceInfo: GlyphInfo = {
      char,
      advance,
      inkLeft: 0,
      inkRight: 0,
      hasInk: false,
    }
    if (glyphCache.size >= CACHE_LIMIT) glyphCache.clear()
    glyphCache.set(key, spaceInfo)
    return spaceInfo
  }
  if (!Number.isFinite(rawLeft) || !Number.isFinite(rawRight) || rawRight <= 0) {
    glyphCache.set(key, null)
    return null
  }
  const info: GlyphInfo = {
    char,
    advance,
    // Canvas: actualBoundingBoxLeft — расстояние влево от точки привязки,
    // поэтому координата левого края ink = -actualBoundingBoxLeft.
    inkLeft: -rawLeft,
    inkRight: rawRight,
    hasInk: true,
  }
  if (glyphCache.size >= CACHE_LIMIT) glyphCache.clear()
  glyphCache.set(key, info)
  return info
}

function opticalPairDelta(
  a: GlyphInfo,
  b: GlyphInfo,
  fontSize: number
): number {
  if (!a.hasInk || !b.hasInk) return 0
  if (!isLetterLike(a.char) || !isLetterLike(b.char)) return 0
  const naturalGap = a.advance + b.inkLeft - a.inkRight
  const inkWa = a.inkRight - a.inkLeft
  const inkWb = b.inkRight - b.inkLeft
  const ratioA = inkWa / Math.max(a.advance, 1)
  const ratioB = inkWb / Math.max(b.advance, 1)
  // Круглые буквы визуально «съедают» больше пространства — поджимаем чуть сильнее.
  const bothRound = ratioA < 0.78 && ratioB < 0.78
  const bothStraight = ratioA > 0.88 && ratioB > 0.88
  const targetGap = fontSize * (bothRound ? 0.03 : bothStraight ? 0.055 : 0.042)
  const delta = targetGap - naturalGap
  const maxTighten = -fontSize * 0.13
  const maxLoosen = fontSize * 0.09
  return Math.max(maxTighten, Math.min(maxLoosen, delta))
}

/** Раскладка строки по глифам с оптическими попарными сдвигами. */
export function layoutTextGlyphs(
  ctx: CanvasRenderingContext2D,
  text: string,
  mode: KerningMode = getKerningMode()
): PositionedText {
  if (!text) return { glyphs: [], width: 0, optical: mode === "optical" }
  const key = `${fontKey(ctx)}\u0000${mode}\u0000${text}`
  const cached = layoutCache.get(key)
  if (cached) return cached

  if (mode !== "optical" || typeof ctx.measureText !== "function") {
    const width = ctx.measureText(text).width
    const result: PositionedText = {
      glyphs: [{ char: text, x: 0, advance: width, kerningAfter: 0 }],
      width,
      optical: false,
    }
    layoutCache.set(key, result)
    return result
  }

  const prevKerning = (ctx as unknown as { fontKerning?: string }).fontKerning
  setFontKerning(ctx, "none")
  const chars = Array.from(text)
  const infos: Array<GlyphInfo | null> = chars.map((ch) => measureGlyph(ctx, ch))
  if (prevKerning !== undefined) setFontKerning(ctx, prevKerning)

  // Если контекст не даёт ink-метрик — используем обычный замер строки.
  if (infos.some((info) => info === null)) {
    const width = (() => {
      setFontKerning(ctx, "none")
      const w = ctx.measureText(text).width
      if (prevKerning !== undefined) setFontKerning(ctx, prevKerning)
      return w
    })()
    const result: PositionedText = {
      glyphs: [{ char: text, x: 0, advance: width, kerningAfter: 0 }],
      width,
      optical: false,
    }
    if (layoutCache.size >= CACHE_LIMIT) layoutCache.clear()
    layoutCache.set(key, result)
    return result
  }

  const fontSize = fontSizeFromCtx(ctx)
  const glyphs: PositionedGlyph[] = []
  let cursor = 0
  for (let i = 0; i < chars.length; i++) {
    const info = infos[i]!
    const next = i + 1 < chars.length ? infos[i + 1]! : null
    const delta = next ? opticalPairDelta(info, next, fontSize) : 0
    glyphs.push({
      char: chars[i],
      x: cursor,
      advance: info.advance,
      kerningAfter: delta,
    })
    cursor += info.advance + delta
  }
  const result: PositionedText = { glyphs, width: cursor, optical: true }
  if (layoutCache.size >= CACHE_LIMIT) layoutCache.clear()
  layoutCache.set(key, result)
  return result
}

/** Ширина текста с учётом выбранного режима кёрнинга. */
export function measureTextWidth(
  ctx: CanvasRenderingContext2D,
  text: string,
  mode: KerningMode = getKerningMode()
): number {
  if (!text) return 0
  if (mode !== "optical" || typeof ctx.measureText !== "function") {
    return ctx.measureText(text).width
  }
  const key = `${fontKey(ctx)}\u0000${mode}\u0000${text}`
  const cached = widthCache.get(key)
  if (cached !== undefined) return cached
  const width = layoutTextGlyphs(ctx, text, mode).width
  if (widthCache.size >= CACHE_LIMIT) widthCache.clear()
  widthCache.set(key, width)
  return width
}

/**
 * Рисует строку с текущим кёрнингом. Вызывающий код задаёт textAlign = "left"
 * и передаёт x — левую границу строки (уже с учётом выравнивания/висячих знаков).
 */
export function drawTextWithKerning(
  ctx: CanvasRenderingContext2D,
  text: string,
  x: number,
  y: number,
  draw: (ctx: CanvasRenderingContext2D, text: string, x: number, y: number) => void,
  mode: KerningMode = getKerningMode()
): void {
  if (!text) return
  if (mode !== "optical") {
    const prev = (ctx as unknown as { fontKerning?: string }).fontKerning
    setFontKerning(ctx, "normal")
    draw(ctx, text, x, y)
    if (prev !== undefined) setFontKerning(ctx, prev)
    return
  }
  const prevKerning = (ctx as unknown as { fontKerning?: string }).fontKerning
  const prevAlign = ctx.textAlign
  setFontKerning(ctx, "none")
  ctx.textAlign = "left"
  const layout = layoutTextGlyphs(ctx, text, "optical")
  for (const glyph of layout.glyphs) {
    draw(ctx, glyph.char, x + glyph.x, y)
  }
  ctx.textAlign = prevAlign
  if (prevKerning !== undefined) setFontKerning(ctx, prevKerning)
}

export function kerningCacheKeySuffix(): string {
  return getKerningMode()
}
