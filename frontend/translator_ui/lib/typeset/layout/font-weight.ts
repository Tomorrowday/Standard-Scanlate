// manga_ui/lib/typeset/layout/font-weight.ts
// Единая степень жирности для превью, редактора и экспорта.
//
// Манга-шрифты в папке fonts/ обычно содержат только одно начертание
// (Regular/Normal). Запрос font-weight 600/700 заставлял браузер включать
// синтетический bold, который на Canvas/DOM заметно жирнее Photoshop.
// Поэтому базовое начертание остаётся обычным (500 не запускает синтез для
// single-weight шрифтов), а «жирный» добавляет контролируемое утолщение
// штриха — оно одинаково считается для DOM-превью и Canvas-запекания.

/** Насыщенность базового начертания (без синтетического утолщения браузером). */
export const BOLD_FONT_WEIGHT = 500
export const NORMAL_FONT_WEIGHT = 400
/** Толщина дополнительного штриха для «жирного» как доля кегля (lineWidth). */
export const BOLD_THICKEN_RATIO = 0.02
/** Минимальная толщина штриха для «жирного», px. */
export const BOLD_MIN_STROKE_PX = 0.2

/** Суффикс для canvas `ctx.font`: пустая строка для обычного текста. */
export function resolveCanvasFontWeight(isBold?: boolean): string {
  return isBold ? `${BOLD_FONT_WEIGHT} ` : ""
}

/** Числовой font-weight для DOM-превью и инлайн-редактора. */
export function resolveCssFontWeight(isBold?: boolean): number {
  return isBold ? BOLD_FONT_WEIGHT : NORMAL_FONT_WEIGHT
}

/**
 * Ширина штриха (lineWidth / -webkit-text-stroke-width) для имитации
 * полужирного начертания. Штрих центрируется по контуру глифа, поэтому
 * видимое утолщение наружу равно половине этой величины.
 */
export function resolveBoldStrokeWidthPx(fontSizePx: number): number {
  const fontSize = Number(fontSizePx)
  if (!Number.isFinite(fontSize) || fontSize <= 0) return 0
  return Math.max(BOLD_MIN_STROKE_PX, fontSize * BOLD_THICKEN_RATIO)
}
