// manga_ui/__tests__/hotkeys.test.ts
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  DEFAULT_HOTKEYS,
  HOTKEYS_STORAGE_KEY,
  UNASSIGNED_HOTKEY_LABEL,
  fontHotkeyActionId,
  formatKeyEvent,
  loadHotkeys,
  matchHotkey,
  mergeFontHotkeys,
  type HotkeyConfig,
} from "@/lib/hotkeys"
import { MANGA_FONTS, getMangaFonts } from "@/lib/manga-fonts"
import { dispatchMangaHotkey, type HotkeyDispatchContext } from "@/hooks/hotkey-dispatcher"
import type { TextBlock } from "@/lib/types"

class FakeInput {}
class FakeTextArea {}
class FakeSelect {}

beforeEach(() => {
  ;(globalThis as any).HTMLInputElement = FakeInput
  ;(globalThis as any).HTMLTextAreaElement = FakeTextArea
  ;(globalThis as any).HTMLSelectElement = FakeSelect
})

function keyEvent(overrides: Record<string, unknown> = {}): KeyboardEvent {
  const state = { prevented: false }
  const event = {
    code: "",
    key: "",
    ctrlKey: false,
    shiftKey: false,
    altKey: false,
    metaKey: false,
    target: null,
    preventDefault() {
      state.prevented = true
    },
    ...overrides,
  }
  Object.defineProperty(event, "__prevented", { get: () => state.prevented })
  return event as unknown as KeyboardEvent
}

function wasPrevented(event: KeyboardEvent): boolean {
  return Boolean((event as any).__prevented)
}

describe("matchHotkey", () => {
  it("требует точного совпадения модификаторов", () => {
    const ctrlZ = { code: "KeyZ", ctrl: true, label: "Ctrl+Z", name: "", category: "navigation" as const }

    expect(matchHotkey(keyEvent({ code: "KeyZ", ctrlKey: true }), ctrlZ)).toBe(true)
    expect(matchHotkey(keyEvent({ code: "KeyZ" }), ctrlZ)).toBe(false)
    expect(matchHotkey(keyEvent({ code: "KeyZ", ctrlKey: true, shiftKey: true }), ctrlZ)).toBe(false)
  })

  it("понимает Numpad-цифры и клавиши +/−", () => {
    const digit5 = { code: "Digit5", label: "5", name: "", category: "font" as const }
    const equal = { code: "Equal", label: "+", name: "", category: "font" as const }
    const minus = { code: "Minus", label: "-", name: "", category: "font" as const }

    expect(matchHotkey(keyEvent({ code: "Numpad5" }), digit5)).toBe(true)
    expect(matchHotkey(keyEvent({ code: "NumpadAdd" }), equal)).toBe(true)
    expect(matchHotkey(keyEvent({ code: "Something", key: "+" }), equal)).toBe(true)
    expect(matchHotkey(keyEvent({ code: "NumpadSubtract" }), minus)).toBe(true)
  })

  it("не срабатывает для пустого биндинга", () => {
    expect(matchHotkey(keyEvent({ code: "KeyZ" }), {} as any)).toBe(false)
  })
})

describe("formatKeyEvent", () => {
  it("формирует читаемую комбинацию", () => {
    const formatted = formatKeyEvent(
      keyEvent({ code: "KeyZ", ctrlKey: true, shiftKey: true, key: "Z" })
    )

    expect(formatted).toEqual({
      code: "KeyZ",
      ctrl: true,
      shift: true,
      alt: false,
      label: "Ctrl+Shift+Z",
    })
  })

  it("игнорирует одиночные модификаторы", () => {
    expect(formatKeyEvent(keyEvent({ key: "Control", code: "ControlLeft" }))).toBeNull()
    expect(formatKeyEvent(keyEvent({ key: "Shift", code: "ShiftLeft" }))).toBeNull()
  })

  it("украшает цифры и стрелки", () => {
    expect(formatKeyEvent(keyEvent({ code: "Digit1", key: "1" }))?.label).toBe("1")
    expect(formatKeyEvent(keyEvent({ code: "ArrowUp", key: "ArrowUp" }))?.label).toBe("↑")
  })
})

describe("loadHotkeys: миграция KeyC -> Shift+C", () => {
  const storage = new Map<string, string>()

  beforeEach(() => {
    storage.clear()
    ;(globalThis as any).window = {}
    ;(globalThis as any).localStorage = {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => storage.set(key, value),
    }
  })

  afterEach(() => {
    delete (globalThis as any).window
    delete (globalThis as any).localStorage
  })

  it("переносит старый одиночный C на класс бабла в Shift+C, если cleanPage не настроен", () => {
    const oldConfig = {
      setClassBubble: { code: "KeyC", label: "C", name: "Класс: Бабл (0)", category: "bubble" },
    }
    storage.set(HOTKEYS_STORAGE_KEY, JSON.stringify(oldConfig))

    const loaded = loadHotkeys()

    expect(loaded.setClassBubble.code).toBe("KeyC")
    expect(loaded.setClassBubble.shift).toBe(true)
    expect(loaded.setClassBubble.label).toBe("Shift+C")
    expect(loaded.cleanPage.code).toBe("KeyC")
    expect(loaded.cleanPage.shift).toBeFalsy()
  })

  it("не мигрирует, если пользователь уже настроил cleanPage", () => {
    const config = {
      cleanPage: { code: "KeyX", label: "X", name: "Клин", category: "cleaning" },
      setClassBubble: { code: "KeyC", label: "C", name: "Класс", category: "bubble" },
    }
    storage.set(HOTKEYS_STORAGE_KEY, JSON.stringify(config))

    const loaded = loadHotkeys()
    expect(loaded.setClassBubble.label).toBe("C")
    expect(loaded.cleanPage.label).toBe("X")
  })

  it("повреждённый JSON даёт дефолтную раскладку", () => {
    storage.set(HOTKEYS_STORAGE_KEY, "{ not json")
    expect(loadHotkeys()).toEqual(DEFAULT_HOTKEYS)
  })

  it("мигрирует статичные font1..font7 на бинды по id шрифта", () => {
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        font1: { code: "KeyX", label: "X", name: "Шрифт", category: "font" },
      })
    )

    const loaded = loadHotkeys()
    expect(loaded[fontHotkeyActionId("v_CCFaceFront")].code).toBe("KeyX")
    expect((loaded as Record<string, unknown>).font1).toBeUndefined()
  })

  it("сохраняет пользовательские бинды новых шрифтов", () => {
    const fonts = [
      ...getMangaFonts(),
      { id: "CustomFont", label: "CustomFont", index: 8 },
    ]
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        [fontHotkeyActionId("CustomFont")]: {
          code: "KeyK",
          ctrl: true,
          label: "Ctrl+K",
          name: "Шрифт: CustomFont",
          category: "font",
        },
      })
    )

    const loaded = loadHotkeys(fonts)
    expect(loaded[fontHotkeyActionId("CustomFont")].label).toBe("Ctrl+K")
  })

  it("не теряет бинд нового шрифта, если список шрифтов ещё не загружен", () => {
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        [fontHotkeyActionId("CustomFont")]: {
          code: "KeyK",
          ctrl: true,
          label: "Ctrl+K",
          name: "Шрифт: CustomFont",
          category: "font",
        },
      })
    )

    // Стартовый снапшот загружается до ответа /api/fonts, где известны только дефолтные шрифты.
    const early = loadHotkeys()
    expect(early[fontHotkeyActionId("CustomFont")].label).toBe("Ctrl+K")

    // Когда шрифты подгрузились, пользовательский бинд остаётся на месте.
    const merged = mergeFontHotkeys(early, [
      ...getMangaFonts(),
      { id: "CustomFont", label: "CustomFont", index: 8 },
    ])
    expect(merged[fontHotkeyActionId("CustomFont")].code).toBe("KeyK")
    expect(merged[fontHotkeyActionId("CustomFont")].label).toBe("Ctrl+K")
  })

  it("освобождает стрелки вверх/вниз от старого изменения размера кисти", () => {
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        brushSizeUp: { code: "ArrowUp", label: "↑", name: "Кисть: увеличить", category: "tools" },
        brushSizeDown: { code: "ArrowDown", label: "↓", name: "Кисть: уменьшить", category: "tools" },
      })
    )

    const loaded = loadHotkeys()
    expect(loaded.brushSizeUp.code).toBe("")
    expect(loaded.brushSizeDown.code).toBe("")
    expect(loaded.brushSizeUp.label).toBe(UNASSIGNED_HOTKEY_LABEL)
    expect(loaded.brushSizeDown.label).toBe(UNASSIGNED_HOTKEY_LABEL)
  })

  it("сохраняет нестандартные пользовательские бинды размера кисти", () => {
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        brushSizeUp: { code: "BracketRight", label: "]", name: "Кисть: увеличить", category: "tools" },
        brushSizeDown: {
          code: "ArrowDown",
          shift: true,
          label: "Shift+↓",
          name: "Кисть: уменьшить",
          category: "tools",
        },
      })
    )

    const loaded = loadHotkeys()
    expect(loaded.brushSizeUp.code).toBe("BracketRight")
    expect(loaded.brushSizeDown.code).toBe("ArrowDown")
    expect(loaded.brushSizeDown.shift).toBe(true)
  })

  it("удаляет устаревшие действия W&Del / L&Del из сохранённой раскладки", () => {
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        spotWhiteDel: { code: "KeyW", shift: true, label: "Shift+W", name: "Белый + Удалить", category: "cleaning" },
        spotLamaDel: { code: "KeyL", shift: true, label: "Shift+L", name: "LaMa + Удалить", category: "cleaning" },
      })
    )

    const loaded = loadHotkeys() as unknown as Record<string, unknown>
    expect(loaded.spotWhiteDel).toBeUndefined()
    expect(loaded.spotLamaDel).toBeUndefined()
  })
})

describe("dispatchMangaHotkey", () => {
  const activeBlock: TextBlock = {
    id: "b1",
    class_id: 0,
    x: 0.1,
    y: 0.1,
    width: 0.3,
    height: 0.2,
    rotation: 0,
    japText: "",
    rusText: "",
    speaker: "",
    orderIndex: 1,
    fontSize: undefined,
    status: "new",
    fontFamily: "v_CCFaceFront",
    isBold: false,
    isItalic: false,
    isUppercase: false,
    hasStroke: false,
    textColor: "black",
    shape: "rect",
    paddingMode: "auto",
    minHyphens: true,
  }

  function makeCtx(overrides: Partial<HotkeyDispatchContext> = {}): HotkeyDispatchContext {
    return {
      hotkeys: DEFAULT_HOTKEYS as HotkeyConfig,
      selectedId: "b1",
      textBlocks: [activeBlock],
      defaultFontSize: 14,
      onPrevPage: vi.fn(),
      onNextPage: vi.fn(),
      onSave: vi.fn(),
      onDeleteBlock: vi.fn(),
      onMoveBlock: vi.fn(),
      onUpdateBlock: vi.fn(),
      ...overrides,
    }
  }

  it("игнорирует события при открытой модалке (disabled)", () => {
    const ctx = makeCtx({ disabled: true, onUndo: vi.fn() })
    const event = keyEvent({ code: "KeyZ", ctrlKey: true })

    expect(dispatchMangaHotkey(event, ctx)).toBe(false)
    expect(ctx.onUndo).not.toHaveBeenCalled()
  })

  it("игнорирует ввод внутри input/textarea/select/contenteditable", () => {
    const onUndo = vi.fn()
    for (const target of [new FakeInput(), new FakeTextArea(), new FakeSelect(), { isContentEditable: true }]) {
      const ctx = makeCtx({ onUndo })
      const event = keyEvent({ code: "KeyZ", ctrlKey: true, target })
      expect(dispatchMangaHotkey(event, ctx)).toBe(false)
    }
    expect(onUndo).not.toHaveBeenCalled()
  })

  it("вызывает Undo по Ctrl+Z и Redo по Ctrl+Shift+Z", () => {
    const onUndo = vi.fn()
    const onRedo = vi.fn()

    const undoEvent = keyEvent({ code: "KeyZ", ctrlKey: true })
    expect(dispatchMangaHotkey(undoEvent, makeCtx({ onUndo, onRedo }))).toBe(true)
    expect(onUndo).toHaveBeenCalledTimes(1)
    expect(onRedo).not.toHaveBeenCalled()
    expect(wasPrevented(undoEvent)).toBe(true)

    const redoEvent = keyEvent({ code: "KeyZ", ctrlKey: true, shiftKey: true })
    expect(dispatchMangaHotkey(redoEvent, makeCtx({ onUndo, onRedo }))).toBe(true)
    expect(onRedo).toHaveBeenCalledTimes(1)
    expect(onUndo).toHaveBeenCalledTimes(1)
  })

  it("удаляет бабл по Delete и Backspace", () => {
    for (const code of ["Delete", "Backspace"]) {
      const onDeleteBlock = vi.fn()
      const event = keyEvent({ code })
      expect(dispatchMangaHotkey(event, makeCtx({ onDeleteBlock }))).toBe(true)
      expect(onDeleteBlock).toHaveBeenCalledWith("b1")
    }
  })

  it("не удаляет бабл без выделения", () => {
    const onDeleteBlock = vi.fn()
    const event = keyEvent({ code: "Delete" })
    expect(dispatchMangaHotkey(event, makeCtx({ onDeleteBlock, selectedId: null }))).toBe(false)
    expect(onDeleteBlock).not.toHaveBeenCalled()
  })

  it("назначает цифровые хоткеи новым шрифтам и применяет их", () => {
    const customFont = { id: "CustomFont", label: "CustomFont", index: 8 }
    MANGA_FONTS.push(customFont)
    try {
      const extraFonts = [...getMangaFonts()]
      const hotkeys = mergeFontHotkeys(DEFAULT_HOTKEYS, extraFonts)
      const onUpdateBlock = vi.fn()

      expect(hotkeys[fontHotkeyActionId("CustomFont")].code).toBe("Digit8")

      const event = keyEvent({ code: "Digit8" })
      expect(
        dispatchMangaHotkey(event, makeCtx({ hotkeys, onUpdateBlock }))
      ).toBe(true)
      expect(onUpdateBlock).toHaveBeenCalledWith("b1", { fontFamily: "CustomFont" })
    } finally {
      MANGA_FONTS.pop()
    }
  })

  it("применяет переназначенную комбинацию для шрифта", () => {
    const hotkeys = { ...DEFAULT_HOTKEYS }
    hotkeys[fontHotkeyActionId("v_CCFaceFront")] = {
      code: "KeyK",
      ctrl: true,
      label: "Ctrl+K",
      name: "Шрифт",
      category: "font",
    }
    const onUpdateBlock = vi.fn()

    const event = keyEvent({ code: "KeyK", ctrlKey: true })
    expect(dispatchMangaHotkey(event, makeCtx({ hotkeys, onUpdateBlock }))).toBe(true)
    expect(onUpdateBlock).toHaveBeenCalledWith("b1", { fontFamily: "v_CCFaceFront" })
  })

  it("шагает размером шрифта от фактического кегля", () => {
    const onUpdateBlock = vi.fn()
    const minusEvent = keyEvent({ code: "Minus" })
    expect(dispatchMangaHotkey(minusEvent, makeCtx({ onUpdateBlock }))).toBe(true)
    expect(onUpdateBlock).toHaveBeenCalledWith("b1", { fontSize: 13 })

    onUpdateBlock.mockClear()
    const plusEvent = keyEvent({ code: "Equal" })
    expect(dispatchMangaHotkey(plusEvent, makeCtx({ onUpdateBlock }))).toBe(true)
    expect(onUpdateBlock).toHaveBeenCalledWith("b1", { fontSize: 15 })
  })

  it("не перехватывает стрелки вверх/вниз под изменение размера кисти по умолчанию", () => {
    const onBrushResize = vi.fn()
    for (const code of ["ArrowUp", "ArrowDown"]) {
      const event = keyEvent({ code })
      expect(dispatchMangaHotkey(event, makeCtx({ onBrushResize }))).toBe(false)
      expect(wasPrevented(event)).toBe(false)
    }
    expect(onBrushResize).not.toHaveBeenCalled()
    expect(DEFAULT_HOTKEYS.brushSizeUp.code).toBe("")
    expect(DEFAULT_HOTKEYS.brushSizeDown.code).toBe("")
  })

  it("переключает страницы по Q/E", () => {
    const onPrevPage = vi.fn()
    const onNextPage = vi.fn()
    const ctx = makeCtx({ onPrevPage, onNextPage })

    expect(dispatchMangaHotkey(keyEvent({ code: "KeyQ" }), ctx)).toBe(true)
    expect(dispatchMangaHotkey(keyEvent({ code: "KeyE" }), ctx)).toBe(true)
    expect(onPrevPage).toHaveBeenCalledTimes(1)
    expect(onNextPage).toHaveBeenCalledTimes(1)
  })
})

describe("хоткеи инструментов кисти", () => {
  it("новые действия кисти по умолчанию пустые и не занимают клавиши", () => {
    for (const action of [
      "brushTool",
      "brushEraser",
      "brushModeLama",
      "brushModeWhite",
      "brushModeBlack",
      "brushUnetMask",
    ] as const) {
      expect(DEFAULT_HOTKEYS[action].code).toBe("")
      expect(DEFAULT_HOTKEYS[action].label).toBe(UNASSIGNED_HOTKEY_LABEL)
    }
  })

  it("диспетчеризует пользовательские бинды кисти, ластика, LaMa, White и Black", () => {
    const onBrushTool = vi.fn()
    const onBrushEraser = vi.fn()
    const onBrushModeLama = vi.fn()
    const onBrushModeWhite = vi.fn()
    const onBrushModeBlack = vi.fn()
    const hotkeys: HotkeyConfig = {
      ...DEFAULT_HOTKEYS,
      brushTool: { ...DEFAULT_HOTKEYS.brushTool, code: "KeyP", label: "P" },
      brushEraser: { ...DEFAULT_HOTKEYS.brushEraser, code: "KeyX", label: "X" },
      brushModeLama: { ...DEFAULT_HOTKEYS.brushModeLama, code: "KeyM", label: "M" },
      brushModeWhite: {
        ...DEFAULT_HOTKEYS.brushModeWhite,
        code: "KeyW",
        shift: true,
        label: "Shift+W",
      },
      brushModeBlack: { ...DEFAULT_HOTKEYS.brushModeBlack, code: "KeyK", label: "K" },
    }
    const ctx: HotkeyDispatchContext = {
      hotkeys,
      selectedId: null,
      textBlocks: [],
      defaultFontSize: 14,
      onPrevPage: vi.fn(),
      onNextPage: vi.fn(),
      onSave: vi.fn(),
      onDeleteBlock: vi.fn(),
      onMoveBlock: vi.fn(),
      onUpdateBlock: vi.fn(),
      onBrushTool,
      onBrushEraser,
      onBrushModeLama,
      onBrushModeWhite,
      onBrushModeBlack,
    }

    expect(dispatchMangaHotkey(keyEvent({ code: "KeyP" }), ctx)).toBe(true)
    expect(dispatchMangaHotkey(keyEvent({ code: "KeyX" }), ctx)).toBe(true)
    expect(dispatchMangaHotkey(keyEvent({ code: "KeyM" }), ctx)).toBe(true)
    expect(dispatchMangaHotkey(keyEvent({ code: "KeyW", shiftKey: true }), ctx)).toBe(true)
    expect(dispatchMangaHotkey(keyEvent({ code: "KeyK" }), ctx)).toBe(true)

    expect(onBrushTool).toHaveBeenCalledTimes(1)
    expect(onBrushEraser).toHaveBeenCalledTimes(1)
    expect(onBrushModeLama).toHaveBeenCalledTimes(1)
    expect(onBrushModeWhite).toHaveBeenCalledTimes(1)
    expect(onBrushModeBlack).toHaveBeenCalledTimes(1)
  })

  it("диспетчеризует пользовательский бинд U-Net-маски", () => {
    const onBrushUnetMask = vi.fn()
    const hotkeys: HotkeyConfig = {
      ...DEFAULT_HOTKEYS,
      brushUnetMask: { ...DEFAULT_HOTKEYS.brushUnetMask, code: "KeyU", label: "U" },
    }
    const ctx: HotkeyDispatchContext = {
      hotkeys,
      selectedId: null,
      textBlocks: [],
      defaultFontSize: 14,
      onPrevPage: vi.fn(),
      onNextPage: vi.fn(),
      onSave: vi.fn(),
      onDeleteBlock: vi.fn(),
      onMoveBlock: vi.fn(),
      onUpdateBlock: vi.fn(),
      onBrushUnetMask,
    }

    expect(dispatchMangaHotkey(keyEvent({ code: "KeyU" }), ctx)).toBe(true)
    expect(onBrushUnetMask).toHaveBeenCalledTimes(1)
  })

  it("сохраняет пользовательские бинды и не сбрасывает их новыми пустыми дефолтами", () => {
    const storage = new Map<string, string>()
    ;(globalThis as any).window = {}
    ;(globalThis as any).localStorage = {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => storage.set(key, value),
    }
    storage.set(
      HOTKEYS_STORAGE_KEY,
      JSON.stringify({
        cleanPage: { code: "KeyX", label: "X", name: "Клин", category: "cleaning" },
        brushEraser: {
          code: "Minus",
          label: "-",
          name: "Кисть: инструмент «Ластик» (режим Маска)",
          category: "tools",
        },
      })
    )

    const loaded = loadHotkeys()
    expect(loaded.cleanPage.code).toBe("KeyX")
    expect(loaded.brushEraser.code).toBe("Minus")
    expect(loaded.brushEraser.label).toBe("-")
    expect(loaded.brushTool.code).toBe("")
    expect(loaded.brushTool.label).toBe(UNASSIGNED_HOTKEY_LABEL)

    delete (globalThis as any).window
    delete (globalThis as any).localStorage
  })
})
