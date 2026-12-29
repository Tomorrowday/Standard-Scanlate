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
 *
 * Ink-метрики снимаются один раз в эталонном крупном кегле и хранятся в em.
 * Canvas в Chromium/Edge на Windows возвращает actualBoundingBoxLeft/Right
 * в целых пикселях: при замере прямо в мелком кегле (14–20 px) округление
 * в 1 px оказывается больше целевого зазора, и оптический кёрнинг
 * превращается в равномерный трекинг. Нормировка в em убирает зависимость
 * от кегля: превью, вёрстка и экспорт получают одинаковые сдвиги.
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
  advanceEm: number
  inkLeftEm: number
  inkRightEm: number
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

/** Эталонный кегль для снятия ink-метрик (до порога, где Chromium меняет округление). */
const METRICS_FONT_SIZE = 256
/**
 * Целевые видимые просветы между буквами. Не опускаем их ниже ~0.064 em:
 * иначе на мелком кегле (21 px даёт меньше 1.5 px просвета) отдельные глифы
 * касаются краями, а антиалиасинг оставляет светлую щель. Это не «оптика
 * Photoshop», а просто слипшийся текст.
 */
const OPTICAL_ROUND_GAP_EM = 0.056
const OPTICAL_STRAIGHT_GAP_EM = 0.076
const OPTICAL_MIXED_GAP_EM = 0.064
const OPTICAL_MAX_TIGHTEN_EM = -0.035
const OPTICAL_MAX_LOOSEN_EM = 0.065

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

/** Тот же шрифт, но в эталонном кегле — для стабильных ink-метрик. */
function buildMetricsFont(font: string): string {
  if (!/(\d+(?:\.\d+)?)px/.test(font)) return font
  return font.replace(/(\d+(?:\.\d+)?)px/, `${METRICS_FONT_SIZE}px`)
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
  const advance = Number(metrics.width) / METRICS_FONT_SIZE
  const hasInk = !/^\s$/.test(char)
  const rawLeft = Number((metrics as TextMetrics).actualBoundingBoxLeft) / METRICS_FONT_SIZE
  const rawRight = Number((metrics as TextMetrics).actualBoundingBoxRight) / METRICS_FONT_SIZE
  if (!Number.isFinite(advance)) {
    glyphCache.set(key, null)
    return null
  }
  // Пробелы и прочие «пустые» глифы не имеют ink-контура, но их advance нужен.
  if (!hasInk) {
    const spaceInfo: GlyphInfo = {
      char,
      advanceEm: advance,
      inkLeftEm: 0,
      inkRightEm: 0,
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
    advanceEm: advance,
    // Canvas: actualBoundingBoxLeft — расстояние влево от точки привязки,
    // поэтому координата левого края ink = -actualBoundingBoxLeft.
    inkLeftEm: -rawLeft,
    inkRightEm: rawRight,
    hasInk: true,
  }
  if (glyphCache.size >= CACHE_LIMIT) glyphCache.clear()
  glyphCache.set(key, info)
  return info
}

/** Оптический сдвиг пары в долях em (не зависит от текущего кегля). */
function opticalPairDeltaEm(a: GlyphInfo, b: GlyphInfo): number {
  if (!a.hasInk || !b.hasInk) return 0
  if (!isLetterLike(a.char) || !isLetterLike(b.char)) return 0
  const naturalGap = a.advanceEm + b.inkLeftEm - a.inkRightEm
  const inkWa = a.inkRightEm - a.inkLeftEm
  const inkWb = b.inkRightEm - b.inkLeftEm
  const ratioA = inkWa / Math.max(a.advanceEm, 0.001)
  const ratioB = inkWb / Math.max(b.advanceEm, 0.001)
  // Круглые буквы визуально «съедают» больше пространства — поджимаем чуть сильнее.
  const bothRound = ratioA < 0.78 && ratioB < 0.78
  const bothStraight = ratioA > 0.88 && ratioB > 0.88
  const targetGap = bothRound
    ? OPTICAL_ROUND_GAP_EM
    : bothStraight
      ? OPTICAL_STRAIGHT_GAP_EM
      : OPTICAL_MIXED_GAP_EM
  const delta = targetGap - naturalGap
  return Math.max(OPTICAL_MAX_TIGHTEN_EM, Math.min(OPTICAL_MAX_LOOSEN_EM, delta))
}

function measureRawText(
  ctx: CanvasRenderingContext2D,
  text: string,
  kerning: "normal" | "none"
): number {
  const prevKerning = (ctx as unknown as { fontKerning?: string }).fontKerning
  setFontKerning(ctx, kerning)
  try {
    return ctx.measureText(text).width
  } finally {
    if (prevKerning !== undefined) setFontKerning(ctx, prevKerning)
  }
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

  const chars = Array.from(text)
  if (mode !== "optical" || typeof ctx.measureText !== "function") {
    const width = measureRawText(ctx, text, "normal")
    const result: PositionedText = {
      glyphs: [{ char: text, x: 0, advance: width, kerningAfter: 0 }],
      width,
      optical: false,
    }
    layoutCache.set(key, result)
    return result
  }

  const fontSize = fontSizeFromCtx(ctx)
  const prevFont = ctx.font
  const prevKerning = (ctx as unknown as { fontKerning?: string }).fontKerning
  const metricsFont = buildMetricsFont(prevFont)
  let infos: Array<GlyphInfo | null>
  try {
    if (metricsFont !== prevFont) ctx.font = metricsFont
    setFontKerning(ctx, "none")
    infos = chars.map((ch) => measureGlyph(ctx, ch))
  } finally {
    if (ctx.font !== prevFont) ctx.font = prevFont
    if (prevKerning !== undefined) setFontKerning(ctx, prevKerning)
  }

  // Если контекст не даёт ink-метрик — используем обычный замер строки.
  if (infos.some((info) => info === null)) {
    const width = measureRawText(ctx, text, "none")
    const result: PositionedText = {
      glyphs: [{ char: text, x: 0, advance: width, kerningAfter: 0 }],
      width,
      optical: false,
    }
    if (layoutCache.size >= CACHE_LIMIT) layoutCache.clear()
    layoutCache.set(key, result)
    return result
  }

  const glyphs: PositionedGlyph[] = []
  let cursor = 0
  for (let i = 0; i < chars.length; i++) {
    const info = infos[i]!
    const next = i + 1 < chars.length ? infos[i + 1]! : null
    const deltaEm = next ? opticalPairDeltaEm(info, next) : 0
    const advance = info.advanceEm * fontSize
    const kerningAfter = deltaEm * fontSize
    glyphs.push({
      char: chars[i],
      x: cursor,
      advance,
      kerningAfter,
    })
    cursor += advance + kerningAfter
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
    return measureRawText(ctx, text, "normal")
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
