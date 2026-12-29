// manga_ui/lib/typeset/layout/line-alignment.ts
// Позиционирование строк внутри внутренней рамки бабла с учётом выравнивания.

import type { TextAlign } from "@/lib/types"
import { getEllipseWidthAtY } from "./ellipse-geometry"
import type { BubbleTextFrame } from "./bubble-padding"

export function normalizeTextAlign(value: unknown): TextAlign {
  return value === "left" || value === "right" ? value : "center"
}

/** Допустимая ширина строки на её вертикальной позиции с учётом формы бабла. */
export function allowedLineWidthFor(
  frame: BubbleTextFrame,
  isEllipse: boolean,
  lineIdx: number,
  totalLines: number,
  lineHeightPx: number
): number {
  const targetMaxW = frame.innerW
  if (!isEllipse) {
    if (totalLines >= 3 && (lineIdx === 0 || lineIdx === totalLines - 1)) {
      return targetMaxW * 0.92
    }
    return targetMaxW
  }
  const yPos = (lineIdx - (totalLines - 1) / 2) * lineHeightPx
  return Math.min(
    targetMaxW,
    getEllipseWidthAtY(yPos, frame.ellipseRx, frame.ellipseRy)
  )
}

export interface LineAnchorBox {
  left: number
  right: number
  centerX: number
}

/**
 * Левая/правая границы строки для выравнивания. Для прямоугольника — края
 * внутренней рамки; для овала — хорда допустимой ширины на высоте строки.
 */
export function resolveLineAnchorBox(
  frame: BubbleTextFrame,
  isEllipse: boolean,
  boxW: number,
  allowedW: number
): LineAnchorBox {
  if (!isEllipse) {
    return {
      left: frame.insetX,
      right: Math.max(frame.insetX + 1, boxW - frame.insetX),
      centerX: frame.centerX,
    }
  }
  const chord = Math.max(1, Math.min(frame.innerW, allowedW))
  return {
    left: frame.centerX - chord / 2,
    right: frame.centerX + chord / 2,
    centerX: frame.centerX,
  }
}
