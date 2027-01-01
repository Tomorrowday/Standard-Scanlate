// manga_ui/lib/auto-mask.ts
/**
 * Отбор блоков для U-Net-маски: только те классы, у которых в Smart Clean
 * выбран метод LaMa (настройки clean_lama_*).
 */

import type { TextBlock, TitleSettings } from "@/lib/types"

export type LamaClassSettingKey =
  | "clean_lama_bubble"
  | "clean_lama_thought"
  | "clean_lama_free_text"
  | "clean_lama_sfx"

const LAMA_CLASS_SETTINGS: Record<number, { key: LamaClassSettingKey; fallback: boolean }> = {
  0: { key: "clean_lama_bubble", fallback: false },
  1: { key: "clean_lama_thought", fallback: false },
  2: { key: "clean_lama_free_text", fallback: true },
  3: { key: "clean_lama_sfx", fallback: true },
}

export function isLamaCleanClass(settings: Partial<TitleSettings>, classId: number): boolean {
  const spec = LAMA_CLASS_SETTINGS[classId]
  if (!spec) return false
  const value = settings[spec.key]
  return value === undefined || value === null ? spec.fallback : Boolean(value)
}

export function selectLamaCleanBlocks(
  blocks: TextBlock[],
  settings: Partial<TitleSettings>
): TextBlock[] {
  return blocks.filter((block) => isLamaCleanClass(settings, block.class_id ?? 0))
}
