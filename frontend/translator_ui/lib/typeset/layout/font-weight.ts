// manga_ui/lib/typeset/layout/font-weight.ts
// Единая степень жирности для превью, редактора и экспорта.

/** Полужирное начертание вместо прежнего «bold» (700) — текст не выглядит чрезмерно жирным. */
export const BOLD_FONT_WEIGHT = 600
export const NORMAL_FONT_WEIGHT = 400

/** Суффикс для canvas `ctx.font`: пустая строка для обычного текста. */
export function resolveCanvasFontWeight(isBold?: boolean): string {
  return isBold ? `${BOLD_FONT_WEIGHT} ` : ""
}

/** Числовой font-weight для DOM-превью и инлайн-редактора. */
export function resolveCssFontWeight(isBold?: boolean): number {
  return isBold ? BOLD_FONT_WEIGHT : NORMAL_FONT_WEIGHT
}
