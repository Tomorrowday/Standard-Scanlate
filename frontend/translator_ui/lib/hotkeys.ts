// manga_ui/lib/hotkeys.ts
/**
 * Реестр шрифтов манги, типы горячих клавиш, раскладка по умолчанию,
 * матчинг событий и персистентность настроек.
 */

import {
  DEFAULT_MANGA_FONTS,
  getMangaFonts,
  type MangaFontOption,
} from "@/lib/manga-fonts"

export type { MangaFontOption } from "@/lib/manga-fonts"

export type HotkeyCategory = "navigation" | "bubble" | "font" | "cleaning" | "tools" | "chapter"

/** Динамический id действия для горячей клавиши шрифта. */
export type FontHotkeyActionId = `font:${string}`

export type HotkeyActionId =
  | "prevPage"
  | "nextPage"
  | "savePage"
  | "undoAction"
  | "redoAction"
  | "toggleViewMode"
  | "toggleTypeset"
  | "toggleJapCheck"
  | "fontSizeUp"
  | "fontSizeDown"
  | "ocrBlock"
  | "deleteBlock"
  | "moveOrderUp"
  | "moveOrderDown"
  | "toggleShape"
  | "toggleStroke"
  | "toggleHyphenation"
  | "toggleBold"
  | "toggleItalic"
  | "toggleUppercase"
  | "toggleTextColor"
  | "toggleWarp"
  | "setClassBubble"
  | "setClassThought"
  | "setClassText"
  | "setClassSfx"
  | "cleanPage"
  | "cleanPageLama"
  | "spotWhite"
  | "spotLama"
  | "brushSizeUp"
  | "brushSizeDown"
  | "toggleToolMode"
  | "brushTool"
  | "brushEraser"
  | "brushModeLama"
  | "brushModeWhite"
  | "brushModeBlack"
  | "brushUnetMask"
  | "chapterDetectAll"
  | "chapterCleanAll"
  | "chapterExportAll"
  | "chapterExportJson"
  | "chapterImportJson"
  | FontHotkeyActionId

export interface HotkeyBinding {
  code: string
  shift?: boolean
  ctrl?: boolean
  alt?: boolean
  label: string
  name: string
  category: HotkeyCategory
}

export type HotkeyConfig = Record<string, HotkeyBinding>

export const HOTKEYS_STORAGE_KEY = "manga_translator_hotkeys_v2"
export const HOTKEYS_UPDATED_EVENT = "hotkeys-updated"

export const FONT_HOTKEY_PREFIX = "font:"

/** Подпись действия без назначенной клавиши (вместо непонятного «—»). */
export const UNASSIGNED_HOTKEY_LABEL = "Не задано"

/** Назначена ли у действия реальная клавиша. Пустой code = «Не задано». */
export function isHotkeyAssigned(binding?: Pick<HotkeyBinding, "code"> | null): boolean {
  return Boolean(binding?.code)
}

/** Подпись назначенной клавиши или null, если хоткей пустой. */
export function assignedHotkeyLabel(
  binding?: Pick<HotkeyBinding, "code" | "label"> | null
): string | null {
  if (!binding?.code) return null
  return binding.label || binding.code
}

export function fontHotkeyActionId(fontId: string): FontHotkeyActionId {
  return `${FONT_HOTKEY_PREFIX}${fontId}`
}

export function isFontHotkeyActionId(action: string): action is FontHotkeyActionId {
  return action.startsWith(FONT_HOTKEY_PREFIX)
}

function fontHotkeyDigit(index: number): string | null {
  return index >= 1 && index <= 9 ? String(index) : null
}

export function createDefaultFontHotkey(font: MangaFontOption): HotkeyBinding {
  const digit = fontHotkeyDigit(font.index)
  return {
    code: digit ? `Digit${digit}` : "",
    label: digit ?? UNASSIGNED_HOTKEY_LABEL,
    name: `Шрифт: ${font.label}`,
    category: "font",
  }
}

function bindingSignature(binding: HotkeyBinding): string {
  return [
    binding.code,
    Boolean(binding.ctrl) ? "c" : "",
    Boolean(binding.shift) ? "s" : "",
    Boolean(binding.alt) ? "a" : "",
  ].join(":")
}

/**
 * Добавляет к конфигу динамические действия для всех доступных шрифтов.
 * Привязанные к шрифту клавиши хранятся по стабильному id шрифта, поэтому
 * добавление новых файлов в fonts/ не сдвигает уже настроенные бинды.
 */
export function mergeFontHotkeys(
  config: HotkeyConfig,
  fonts: MangaFontOption[] = getMangaFonts()
): HotkeyConfig {
  const next: HotkeyConfig = {}
  const usedKeys = new Set<string>()

  for (const [action, binding] of Object.entries(config)) {
    if (!binding) continue
    // Сохранённые бинды шрифтов переносим как есть: список шрифтов может
    // загрузиться позже (или временно не содержать новый шрифт), и терять
    // пользовательские комбинации при этом нельзя.
    next[action] = binding
    if (binding.code) usedKeys.add(bindingSignature(binding))
  }

  for (const font of fonts) {
    const actionId = fontHotkeyActionId(font.id)
    const existing = config[actionId]
    const fallback = createDefaultFontHotkey(font)
    let binding: HotkeyBinding

    if (existing) {
      binding = { ...existing, name: fallback.name, category: "font" }
    } else if (fallback.code && !usedKeys.has(bindingSignature(fallback))) {
      binding = fallback
    } else {
      // Для шрифтов без свободной цифры (или при конфликте с другим биндом)
      // клавиша не назначается — её можно задать в окне горячих клавиш.
      binding = { ...fallback, code: "", label: UNASSIGNED_HOTKEY_LABEL }
    }

    next[actionId] = binding
    if (binding.code) usedKeys.add(bindingSignature(binding))
  }

  return next
}

export function getDefaultHotkeys(fonts: MangaFontOption[] = getMangaFonts()): HotkeyConfig {
  return mergeFontHotkeys(BASE_HOTKEYS, fonts)
}

/**
 * ВАЖНО при добавлении новых или изменении существующих биндов:
 * 1. Сохранённые настройки пользователя (localStorage) всегда главнее базы:
 *    loadHotkeys накладывает их поверх BASE_HOTKEYS и никогда не перезаписывает
 *    сохранённое действие «дефолтом».
 * 2. Новые действия добавляйте с пустым code — пользователь сам назначит клавишу.
 *    Это гарантирует, что обновление не отнимет клавишу у его старых биндов.
 * 3. Если новому действию всё же нужен дефолт, проверяйте занятость клавиши
 *    не только по BASE_HOTKEYS, но и по объединённому конфигу (база + настройки
 *    пользователя) — см. проверку newBrushActions в loadHotkeys. При конфликте
 *    новый бинд остаётся пустым, пользовательский не трогаем.
 */
const BASE_HOTKEYS: HotkeyConfig = {
  // Навигация и просмотр
  prevPage: { code: "KeyQ", label: "Q", name: "Предыдущая страница", category: "navigation" },
  nextPage: { code: "KeyE", label: "E", name: "Следующая страница", category: "navigation" },
  savePage: { code: "KeyS", ctrl: true, label: "Ctrl+S", name: "Сохранить страницу", category: "navigation" },
  undoAction: { code: "KeyZ", ctrl: true, label: "Ctrl+Z", name: "Отменить действие (Undo)", category: "navigation" },
  redoAction: { code: "KeyY", ctrl: true, label: "Ctrl+Y", name: "Повторить действие (Redo)", category: "navigation" },
  toggleViewMode: { code: "Tab", label: "Tab", name: "Оригинал / Клин", category: "navigation" },
  toggleTypeset: { code: "KeyT", label: "T", name: "Вкл/Выкл Тайпсет", category: "navigation" },
  toggleJapCheck: { code: "KeyJ", label: "J", name: "Вкл/Выкл Японский текст у баблов", category: "navigation" },

  // Размер шрифта (быстрый выбор шрифтов добавляется динамически в getDefaultHotkeys)
  fontSizeUp: { code: "Equal", label: "+", name: "Увеличить шрифт", category: "font" },
  fontSizeDown: { code: "Minus", label: "-", name: "Уменьшить шрифт", category: "font" },

  // Стили, OCR и типы бабла
  ocrBlock: { code: "KeyO", label: "O", name: "Распознать OCR бабла", category: "bubble" },
  setClassBubble: { code: "KeyC", shift: true, label: "Shift+C", name: "Класс: Бабл (0)", category: "bubble" },
  // Клавиша V отдана переключению Box/Brush (см. toggleToolMode), поэтому
  // класс «Мысли» переехал на Shift+V.
  setClassThought: { code: "KeyV", shift: true, label: "Shift+V", name: "Класс: Мысли (1)", category: "bubble" },
  setClassText: { code: "KeyG", label: "G", name: "Класс: Текст (2)", category: "bubble" },
  setClassSfx: { code: "F4", label: "F4", name: "Класс: Звук SFX (3)", category: "bubble" },
  deleteBlock: { code: "Delete", label: "Delete", name: "Удалить бабл", category: "bubble" },
  moveOrderUp: { code: "KeyA", label: "A", name: "Порядок: выше", category: "bubble" },
  moveOrderDown: { code: "KeyD", label: "D", name: "Порядок: ниже", category: "bubble" },
  toggleShape: { code: "KeyR", label: "R", name: "Форма: Овал/Прямоугольник", category: "bubble" },
  toggleStroke: { code: "KeyS", label: "S", name: "Обводка текста", category: "bubble" },
  toggleHyphenation: { code: "KeyH", label: "H", name: "Мин. переносов", category: "bubble" },
  // Клавиша B отдана переключению цвета текста Black/White, поэтому
  // «Жирный шрифт» переехал на Shift+B.
  toggleBold: { code: "KeyB", shift: true, label: "Shift+B", name: "Жирный шрифт", category: "bubble" },
  toggleItalic: { code: "KeyI", label: "I", name: "Курсив", category: "bubble" },
  toggleUppercase: { code: "KeyU", label: "U", name: "Все заглавные", category: "bubble" },
  toggleTextColor: { code: "KeyB", label: "B", name: "Цвет текста: Black / White", category: "bubble" },
  toggleWarp: { code: "KeyW", shift: true, label: "Shift+W", name: "Деформация текста (Warp)", category: "bubble" },

  // Клин и инструменты
  cleanPage: { code: "KeyC", label: "C", name: "Автоклин страницы (Smart Clean)", category: "cleaning" },
  cleanPageLama: { code: "KeyL", alt: true, label: "Alt+L", name: "Клин всей страницы: LaMa", category: "cleaning" },
  spotWhite: { code: "KeyW", label: "W", name: "Точечный клин: Белый", category: "cleaning" },
  spotLama: { code: "KeyL", label: "L", name: "Точечный клин: LaMa", category: "cleaning" },
  // Стрелки оставлены для прокрутки скана; размер кисти меняется Shift+колесом
  // или слайдером в шапке. Пользователь может назначить свои клавиши.
  brushSizeUp: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: увеличить", category: "tools" },
  brushSizeDown: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: уменьшить", category: "tools" },
  toggleToolMode: { code: "KeyV", label: "V", name: "Инструмент: Box / Brush", category: "tools" },
  // Новые инструменты кисти по умолчанию без клавиш: пользователь назначает
  // их сам, а обновление не конфликтует с уже настроенными хоткеями.
  brushTool: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: инструмент «Кисть»", category: "tools" },
  brushEraser: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: инструмент «Ластик» (режим Маска)", category: "tools" },
  brushModeLama: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: режим LaMa", category: "tools" },
  brushModeWhite: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: заливка белым", category: "tools" },
  brushModeBlack: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Кисть: заливка чёрным", category: "tools" },
  brushUnetMask: { code: "", label: UNASSIGNED_HOTKEY_LABEL, name: "Маска U-Net по LaMa-блокам", category: "tools" },

  // Действия с главой
  chapterDetectAll: { code: "KeyD", alt: true, label: "Alt+D", name: "Глава: Detect & OCR", category: "chapter" },
  chapterCleanAll: { code: "KeyC", alt: true, label: "Alt+C", name: "Глава: Smart Clean", category: "chapter" },
  chapterExportAll: { code: "KeyE", alt: true, label: "Alt+E", name: "Глава: Экспорт всех страниц", category: "chapter" },
  chapterExportJson: { code: "KeyJ", alt: true, label: "Alt+J", name: "Глава: Экспорт JSON", category: "chapter" },
  chapterImportJson: { code: "KeyI", alt: true, label: "Alt+I", name: "Глава: Импорт JSON", category: "chapter" },
}

export const DEFAULT_HOTKEYS: HotkeyConfig = mergeFontHotkeys(BASE_HOTKEYS, DEFAULT_MANGA_FONTS)

export function matchHotkey(e: KeyboardEvent, binding: HotkeyBinding): boolean {
  if (!binding || !binding.code) return false
  const reqCtrl = Boolean(binding.ctrl)
  const reqShift = Boolean(binding.shift)
  const reqAlt = Boolean(binding.alt)

  const isCtrl = e.ctrlKey || e.metaKey
  const isShift = e.shiftKey
  const isAlt = e.altKey

  if (reqCtrl !== isCtrl || reqShift !== isShift || reqAlt !== isAlt) {
    return false
  }

  if (e.code === binding.code) return true

  if (binding.code.startsWith("Digit")) {
    const digitChar = binding.code.replace("Digit", "")
    if (e.code === `Numpad${digitChar}`) return true
  }

  if (binding.code === "Equal" && (e.code === "NumpadAdd" || e.key === "+")) return true
  if (binding.code === "Minus" && (e.code === "NumpadSubtract" || e.key === "-")) return true

  return false
}

export function formatKeyEvent(e: KeyboardEvent): {
  code: string
  shift: boolean
  ctrl: boolean
  alt: boolean
  label: string
} | null {
  if (["Control", "Shift", "Alt", "Meta"].includes(e.key)) {
    return null
  }

  const ctrl = e.ctrlKey || e.metaKey
  const shift = e.shiftKey
  const alt = e.altKey

  let keyName = e.code
  if (!keyName) {
    keyName = "Не назначено"
  } else if (keyName.startsWith("Key")) keyName = keyName.replace("Key", "")
  else if (keyName.startsWith("Digit")) keyName = keyName.replace("Digit", "")
  else if (keyName === "Equal") keyName = "+"
  else if (keyName === "Minus") keyName = "-"
  else if (keyName === "ArrowUp") keyName = "↑"
  else if (keyName === "ArrowDown") keyName = "↓"
  else if (keyName === "ArrowLeft") keyName = "←"
  else if (keyName === "ArrowRight") keyName = "→"

  const parts: string[] = []
  if (ctrl) parts.push("Ctrl")
  if (alt) parts.push("Alt")
  if (shift) parts.push("Shift")
  parts.push(keyName)

  return {
    code: e.code,
    ctrl,
    shift,
    alt,
    label: parts.join("+"),
  }
}

export function loadHotkeys(fonts: MangaFontOption[] = getMangaFonts()): HotkeyConfig {
  if (typeof window === "undefined") return getDefaultHotkeys(fonts)
  try {
    const raw = localStorage.getItem(HOTKEYS_STORAGE_KEY)
    if (!raw) return getDefaultHotkeys(fonts)
    const parsed = JSON.parse(raw) as Partial<HotkeyConfig>
    const merged: HotkeyConfig = { ...BASE_HOTKEYS }
    for (const [action, binding] of Object.entries(parsed)) {
      if (binding) merged[action] = binding
    }

    // Миграция старых конфигов со статичными font1..font7 на динамические
    // действия, привязанные к id шрифта.
    for (const key of Object.keys(merged)) {
      const match = /^font(\d+)$/.exec(key)
      if (!match) continue
      const legacy = merged[key]
      delete merged[key]
      if (!legacy) continue
      const index = Number(match[1])
      const font =
        fonts.find((item) => item.index === index) ??
        DEFAULT_MANGA_FONTS.find((item) => item.index === index)
      if (!font) continue
      const actionId = fontHotkeyActionId(font.id)
      if (!merged[actionId]) {
        merged[actionId] = {
          ...legacy,
          name: `Шрифт: ${font.label}`,
          category: "font",
        }
      }
    }

    // Миграция старых конфигов: клавиша "C" перешла от класса бабла к автоклину
    // страницы. Если пользователь не перенастраивал класс бабла, переносим его
    // на новый дефолт (Shift+C), чтобы хоткеи не перекрывали друг друга.
    if (!parsed.cleanPage) {
      const bubble = merged.setClassBubble
      if (bubble && bubble.code === "KeyC" && !bubble.ctrl && !bubble.shift && !bubble.alt) {
        merged.setClassBubble = { ...DEFAULT_HOTKEYS.setClassBubble }
      }
    }

    // Миграция: одиночная клавиша "V" перешла от класса «Мысли» к
    // переключению инструментов Box / Brush. Если пользователь ещё не трогал
    // новый бинд, а у «Мыслей» остался старый одиночный V — переносим его на
    // Shift+V, чтобы хоткеи не перекрывали друг друга.
    const toggleTool = merged.toggleToolMode
    if (toggleTool && toggleTool.code === "KeyV" && !toggleTool.ctrl && !toggleTool.shift && !toggleTool.alt) {
      const thought = merged.setClassThought
      if (thought && thought.code === "KeyV" && !thought.ctrl && !thought.shift && !thought.alt) {
        merged.setClassThought = { ...DEFAULT_HOTKEYS.setClassThought }
      }
    }

    // Миграция: клавиша "B" перешла от «Жирного шрифта» к переключению цвета
    // текста Black/White. Если пользователь ещё не трогал новый бинд, а у
    // жирного остался старый одиночный B — переносим его на Shift+B.
    if (!parsed.toggleTextColor) {
      const bold = merged.toggleBold
      if (bold && bold.code === "KeyB" && !bold.ctrl && !bold.shift && !bold.alt) {
        merged.toggleBold = { ...DEFAULT_HOTKEYS.toggleBold }
      }
    }

    // Миграция: стрелки вверх/вниз больше не меняют размер кисти (они
    // прокручивают скан). Старые дефолтные бинды ArrowUp/ArrowDown очищаем,
    // пользовательские нестандартные назначения сохраняем.
    const legacyBrushSizeArrowMigrations: Array<
      ["brushSizeUp" | "brushSizeDown", string]
    > = [
      ["brushSizeUp", "ArrowUp"],
      ["brushSizeDown", "ArrowDown"],
    ]
    for (const [action, legacyCode] of legacyBrushSizeArrowMigrations) {
      if (!parsed[action]) continue
      const binding = merged[action]
      if (
        binding &&
        binding.code === legacyCode &&
        !binding.ctrl &&
        !binding.shift &&
        !binding.alt
      ) {
        merged[action] = { ...BASE_HOTKEYS[action] }
      }
    }

    // Новые хоткеи кисти не должны отбирать клавиши у действий, которые
    // пользователь уже переназначил в старом сохранённом конфиге. Проверяем
    // именно merged (BASE_HOTKEYS + сохранённые настройки), а не только базу.
    const newBrushActions: HotkeyActionId[] = [
      "brushTool",
      "brushEraser",
      "brushModeLama",
      "brushModeWhite",
      "brushModeBlack",
    ]
    for (const action of newBrushActions) {
      if (parsed[action]) continue
      const fallback = BASE_HOTKEYS[action]
      if (!fallback?.code) continue
      const signature = bindingSignature(fallback)
      const hasConflict = Object.entries(merged).some(
        ([key, binding]) =>
          key !== action && Boolean(binding?.code) && bindingSignature(binding) === signature
      )
      if (hasConflict) {
        merged[action] = { ...fallback, code: "", label: UNASSIGNED_HOTKEY_LABEL }
      }
    }

    // Убираем из старых сохранённых конфигов удалённые действия spotWhiteDel/spotLamaDel.
    const mergedRecord = merged as Record<string, unknown>
    delete mergedRecord.spotWhiteDel
    delete mergedRecord.spotLamaDel

    return mergeFontHotkeys(merged, fonts)
  } catch {
    return getDefaultHotkeys(fonts)
  }
}

export function saveHotkeys(config: HotkeyConfig) {
  if (typeof window === "undefined") return
  try {
    localStorage.setItem(HOTKEYS_STORAGE_KEY, JSON.stringify(config))
    queueMicrotask(() => {
      window.dispatchEvent(new Event(HOTKEYS_UPDATED_EVENT))
    })
  } catch (err) {
    console.error("Ошибка сохранения хоткеев:", err)
  }
}
