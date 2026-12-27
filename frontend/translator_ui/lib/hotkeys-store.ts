"use client"

// manga_ui/lib/hotkeys-store.ts
/**
 * Синглтон-стор конфигурации горячих клавиш.
 *
 * Раньше каждый экземпляр useHotkeysConfig (десятки на страницу) парсил
 * localStorage и вешал собственные слушатели window/storage. Теперь состояние
 * живёт в модуле, а компоненты подписываются через useSyncExternalStore.
 */

import { useCallback, useSyncExternalStore } from "react"
import {
  type HotkeyBinding,
  type HotkeyConfig,
  type HotkeyActionId,
  DEFAULT_HOTKEYS,
  FONT_HOTKEY_PREFIX,
  HOTKEYS_UPDATED_EVENT,
  UNASSIGNED_HOTKEY_LABEL,
  getDefaultHotkeys,
  isFontHotkeyActionId,
  loadHotkeys,
  mergeFontHotkeys,
  saveHotkeys,
} from "@/lib/hotkeys"
import { getMangaFonts, subscribeMangaFonts } from "@/lib/manga-fonts"

let snapshot: HotkeyConfig | null = null
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((listener) => listener())
}

function getSnapshot(): HotkeyConfig {
  if (snapshot === null) snapshot = loadHotkeys()
  return snapshot
}

// Один общий слушатель на весь модуль вместо подписки в каждом компоненте.
let globalListenersAttached = false
function ensureGlobalListeners(): void {
  if (globalListenersAttached || typeof window === "undefined") return
  globalListenersAttached = true
  const syncFromStorage = () => {
    snapshot = loadHotkeys()
    emit()
  }
  window.addEventListener(HOTKEYS_UPDATED_EVENT, syncFromStorage)
  window.addEventListener("storage", syncFromStorage)

  // Список шрифтов подгружается асинхронно из папки fonts/. Когда он
  // обновится, добавляем/обновляем динамические действия шрифтов.
  subscribeMangaFonts(() => {
    const current = getSnapshot()
    snapshot = mergeFontHotkeys(current, getMangaFonts())
    emit()
  })
}

function subscribe(listener: () => void): () => void {
  ensureGlobalListeners()
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export interface UseHotkeysConfigReturn {
  hotkeys: HotkeyConfig
  updateHotkey: (action: HotkeyActionId, patch: Partial<HotkeyBinding>) => void
  resetHotkeys: () => void
}

export function useHotkeysConfig(): UseHotkeysConfigReturn {
  const hotkeys = useSyncExternalStore(subscribe, getSnapshot, () => DEFAULT_HOTKEYS)

  const updateHotkey = useCallback(
    (action: HotkeyActionId, patch: Partial<HotkeyBinding>) => {
      const prev = getSnapshot()
      const fontId = isFontHotkeyActionId(action)
        ? action.slice(FONT_HOTKEY_PREFIX.length)
        : null
      const font = fontId ? getMangaFonts().find((item) => item.id === fontId) : undefined
      const fallback: HotkeyBinding = {
        code: "",
        label: UNASSIGNED_HOTKEY_LABEL,
        name: fontId ? `Шрифт: ${font?.label ?? fontId}` : action,
        category: fontId ? "font" : "tools",
      }
      const next: HotkeyConfig = {
        ...prev,
        [action]: { ...(prev[action] ?? fallback), ...patch },
      }
      snapshot = next
      saveHotkeys(next)
      emit()
    },
    []
  )

  const resetHotkeys = useCallback(() => {
    const next = getDefaultHotkeys(getMangaFonts())
    snapshot = next
    saveHotkeys(next)
    emit()
  }, [])

  return { hotkeys, updateHotkey, resetHotkeys }
}
