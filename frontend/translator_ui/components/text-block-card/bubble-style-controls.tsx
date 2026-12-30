"use client"

// manga_ui/components/text-block-card/bubble-style-controls.tsx
/**
 * Контракт панели управления стилями текста и бабла (шрифты, кегль, форма, обводка, цвет).
 */

import type { TextBlock } from "@/lib/types"
import {
  Bold,
  Italic,
  Square,
  CircleDot,
  WrapText,
  Quote,
  AlignLeft,
  AlignCenter,
  AlignRight,
  Grid3x3,
} from "lucide-react"
import { useMangaFonts, withCurrentFontOption } from "@/lib/manga-fonts"
import { useHotkeysConfig } from "@/hooks/use-manga-hotkeys"
import { fontHotkeyActionId } from "@/lib/hotkeys"
import {
  MIN_BUBBLE_FONT_SIZE,
  resolveBubbleBaseFontSize,
} from "@/lib/typeset/layout/auto-font-size"
import {
  MAX_AUTO_FONT_GROWTH,
  MAX_AUTO_TEXT_ASPECT,
} from "@/lib/typeset/layout/bubble-layout-engine"
import { useBubblePaddingSettings } from "@/lib/typeset/bubble-padding-settings"
import { useHangingPunctuationSettings } from "@/lib/typeset/hanging-punctuation-settings"
import {
  clampBubblePaddingBase,
  isBubbleClass,
  MAX_BUBBLE_PADDING_BASE,
  MIN_BUBBLE_PADDING_BASE,
  resolveBubblePaddingValues,
} from "@/lib/typeset/layout/bubble-padding"
import { normalizeTextAlign } from "@/lib/typeset/layout/line-alignment"
import { isWarpActive } from "@/lib/typeset/warp"
import { TextColorPicker } from "@/components/text-block-card/text-color-picker"

export interface BubbleStyleControlsProps {
  block: TextBlock
  defaultFontSize?: number
  autoFontScaleWithBase?: boolean
  /** Фактически отрисованный кегль (единицы 1200px), а не стартовый потолок Auto. */
  actualFontSize?: number
  /** true, если текст упёрся в границы бабла и увеличивать его уже некуда. */
  fitLimited?: boolean
  /** Войти в режим деформации текста на скане (если передан). */
  onEnterWarp?: () => void
  onChange: (patch: Partial<TextBlock>) => void
}

export function BubbleStyleControls({
  block,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  actualFontSize,
  fitLimited = false,
  onEnterWarp,
  onChange,
}: BubbleStyleControlsProps) {
  const isWarped = isWarpActive(block.warp)
  const { hotkeys } = useHotkeysConfig()
  const mangaFonts = useMangaFonts()
  const globalPadding = useBubblePaddingSettings()
  const hangingPunctuation = useHangingPunctuationSettings()
  const isHangingPunctuationEnabled = block.hangingPunctuation !== false
  const fontOptions = withCurrentFontOption(mangaFonts, block.fontFamily || "v_CCFaceFront")

  const isBubble = isBubbleClass(block.class_id)
  const resolvedPadding = resolveBubblePaddingValues(
    block,
    globalPadding.x,
    globalPadding.y
  )
  const effectivePaddingX = resolvedPadding.x
  const effectivePaddingY = resolvedPadding.y
  const hasCustomPadding =
    (block.paddingX !== undefined && block.paddingX !== null) ||
    (block.paddingY !== undefined && block.paddingY !== null)
  const paddingOriginLabel = (origin: "custom" | "global") =>
    origin === "custom" ? "индивидуальный" : "глобальный"
  const isEllipse = block.shape === "ellipse"
  const textAlign = normalizeTextAlign(block.textAlign)
  const isMinHyphens = block.minHyphens !== false
  const isManual = block.fontSize !== undefined
  // Шаг +/- и фиксация идут от реально отрисованного кегля, поэтому каждое
  // нажатие «−» сразу меняет картинку, а не ждёт, пока ручной потолок
  // опустится ниже предела влезания.
  const currentEffectiveSize = Math.max(
    MIN_BUBBLE_FONT_SIZE,
    Math.round(
      actualFontSize ??
        resolveBubbleBaseFontSize(block, defaultFontSize, autoFontScaleWithBase)
    )
  )
  const isAtFitLimit = Boolean(fitLimited)

  return (
    <div
      onClick={(e) => e.stopPropagation()}
      className="mt-2 space-y-1.5 rounded-md border border-slate-800 bg-slate-950/40 p-1.5 text-xs"
    >
      {/* Динамический селектор шрифтов из реестра MANGA_FONTS */}
      <div className="flex items-center gap-1.5">
        <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Font:</span>
        <select
          value={block.fontFamily || "v_CCFaceFront"}
          onChange={(e) => onChange({ fontFamily: e.target.value })}
          className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 outline-none focus:border-indigo-500"
        >
          {fontOptions.map((f) => {
            const binding = hotkeys[fontHotkeyActionId(f.id)]
            const hotkeyPrefix = binding?.code ? `[${binding.label}] ` : ""
            return (
              <option key={f.id} value={f.id}>
                {hotkeyPrefix}{f.label}
              </option>
            )
          })}
        </select>
      </div>

      {isBubble && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded border border-slate-800/80 bg-slate-900/40 px-1.5 py-1 text-[10px] text-slate-400">
          <span className="font-semibold uppercase tracking-wider text-slate-500">Отступ</span>
          {!hasCustomPadding && (
            <span
              className="rounded bg-slate-800/70 px-1 py-0.5 text-[9px] text-slate-400"
              title="Глобальный внутренний отступ баблов из настроек (% от внешней рамки). Потяните синюю рамку на скане или ползунки, чтобы переопределить для этого бабла."
            >
              глобальный
            </span>
          )}
          <label
            className="flex items-center gap-1"
            title="Горизонтальный отступ от краёв бабла. У выделенного бабла на скане синюю рамку можно тянуть мышкой за края/углы"
          >
            <span>Гор</span>
            <input
              type="range"
              min={MIN_BUBBLE_PADDING_BASE}
              max={MAX_BUBBLE_PADDING_BASE}
              step={0.5}
              value={effectivePaddingX}
              onChange={(e) =>
                onChange({ paddingX: clampBubblePaddingBase(e.target.value) })
              }
              className="w-16 accent-emerald-500 cursor-pointer"
            />
            <span className="w-9 tabular-nums text-slate-300">
              {effectivePaddingX.toFixed(1)}%
            </span>
          </label>
          <label
            className="flex items-center gap-1"
            title="Вертикальный отступ от краёв бабла. У выделенного бабла на скане синюю рамку можно тянуть мышкой за края/углы"
          >
            <span>Верт</span>
            <input
              type="range"
              min={MIN_BUBBLE_PADDING_BASE}
              max={MAX_BUBBLE_PADDING_BASE}
              step={0.5}
              value={effectivePaddingY}
              onChange={(e) =>
                onChange({ paddingY: clampBubblePaddingBase(e.target.value) })
              }
              className="w-16 accent-emerald-500 cursor-pointer"
            />
            <span className="w-9 tabular-nums text-slate-300">
              {effectivePaddingY.toFixed(1)}%
            </span>
          </label>
          {hasCustomPadding && (
            <button
              type="button"
              onClick={() => onChange({ paddingX: undefined, paddingY: undefined })}
              className="rounded px-1 h-4 text-[10px] text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              title="Сбросить индивидуальные отступы бабла к глобальной настройке"
            >
              ↺
            </button>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-1">
        {/* Управление размером шрифта с отображением текущего реального кегля */}
        <div className="flex items-center gap-1 text-slate-400">
          <button
            type="button"
            onClick={() =>
              onChange({ fontSize: Math.max(MIN_BUBBLE_FONT_SIZE, currentEffectiveSize - 1) })
            }
            className="h-6 w-6 rounded bg-slate-800 text-slate-300 hover:bg-slate-700 hover:text-white transition-colors font-mono font-bold"
            title={`Уменьшить шрифт [${hotkeys.fontSizeDown.label}]`}
          >
            -
          </button>

          <button
            type="button"
            onClick={() => onChange({ fontSize: isManual ? undefined : currentEffectiveSize })}
            className={[
              "px-2 h-6 rounded text-[10px] font-bold transition-all border",
              !isManual
                ? "border-indigo-500/60 bg-indigo-600/30 text-indigo-200"
                : "border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700",
            ].join(" ")}
            title={
              !isManual
                ? `Авто: фактический кегль ${currentEffectiveSize}px` +
                  (block.originalFontSize
                    ? ` (оригинал ~${Math.round(block.originalFontSize)}px)`
                    : " (замер оригинала ещё не выполнен)") +
                  `. Текущий отступ бабла: Гор ${effectivePaddingX}% (${paddingOriginLabel(resolvedPadding.originX)}) / Верт ${effectivePaddingY}% (${paddingOriginLabel(resolvedPadding.originY)})` +
                  ". " +
                  `Максимум — самый крупный кегль, который влезает в бабл с этим отступом, не вытягивает блок сильнее ${MAX_AUTO_TEXT_ASPECT}:1 по высоте и не больше ${MAX_AUTO_FONT_GROWTH}× исходного ориентира.` +
                  (isAtFitLimit
                    ? " Сейчас упёрся в границы бабла/ограничение вытягивания/переносы."
                    : " Сейчас сработал верхний предел роста; дальше можно увеличить вручную.") +
                  " Нажмите, чтобы зафиксировать."
                : `Кегль зафиксирован: ${currentEffectiveSize}px` +
                  (block.fontSize !== undefined && block.fontSize !== currentEffectiveSize
                    ? ` (задано ${block.fontSize}px)`
                    : "") +
                  (isAtFitLimit ? ", уменьшен под бабл." : ".") +
                  " Нажмите, чтобы вернуть Auto."
            }
          >
            {!isManual ? `Auto · ${currentEffectiveSize}px` : `${currentEffectiveSize}px (Фикс)`}
          </button>

          <button
            type="button"
            disabled={isAtFitLimit}
            onClick={() => onChange({ fontSize: currentEffectiveSize + 1 })}
            className={[
              "h-6 w-6 rounded font-mono font-bold transition-colors",
              isAtFitLimit
                ? "bg-slate-900 text-slate-600 cursor-not-allowed"
                : "bg-slate-800 text-slate-300 hover:bg-slate-700 hover:text-white",
            ].join(" ")}
            title={
              isAtFitLimit
                ? "Максимум для текущего бабла — увеличить без выхода за границы нельзя"
                : `Увеличить шрифт [${hotkeys.fontSizeUp.label}]`
            }
          >
            +
          </button>
        </div>

        {/* Форма, отступ, режим переносов, цвет и начертание */}
        <div className="flex items-center gap-1">
          <div className="flex items-center rounded border border-slate-800 bg-slate-900 p-0.5">
            {(
              [
                { value: "left", title: "Выравнивание по левому краю", Icon: AlignLeft },
                { value: "center", title: "Выравнивание по центру", Icon: AlignCenter },
                { value: "right", title: "Выравнивание по правому краю", Icon: AlignRight },
              ] as const
            ).map(({ value, title, Icon }) => (
              <button
                key={value}
                type="button"
                title={title}
                aria-pressed={textAlign === value}
                onClick={() => onChange({ textAlign: value })}
                className={[
                  "flex h-5 w-5 items-center justify-center rounded transition-colors",
                  textAlign === value
                    ? "bg-indigo-600 text-white"
                    : "text-slate-400 hover:bg-slate-800 hover:text-slate-200",
                ].join(" ")}
              >
                <Icon className="h-3 w-3" />
              </button>
            ))}
          </div>

          {onEnterWarp && (
            <button
              type="button"
              onClick={onEnterWarp}
              disabled={!block.rusText?.trim()}
              className={[
                "flex items-center gap-1 px-1.5 h-6 rounded text-[10px] font-medium border transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                isWarped
                  ? "border-indigo-400 bg-indigo-600/40 text-indigo-100"
                  : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200",
              ].join(" ")}
              title={
                block.rusText?.trim()
                  ? "Режим деформации текста: пресеты (дуга, сжатие, волна…) и свободная сетка 4×4"
                  : "Сначала введите перевод — деформация применяется к тексту"
              }
            >
              <Grid3x3 className="h-3 w-3" />
              {isWarped ? "Warp ✓" : "Warp"}
            </button>
          )}

          <TextColorPicker
            value={block.textColor}
            onChange={(textColor) => onChange({ textColor: textColor as TextBlock["textColor"] })}
            strokeColor={block.strokeColor}
            onStrokeColorChange={(strokeColor) =>
              onChange({ strokeColor: strokeColor as TextBlock["strokeColor"] })
            }
            hotkeyLabel={hotkeys.toggleTextColor.label}
          />

          <button
            type="button"
            onClick={() => onChange({ shape: isEllipse ? "rect" : "ellipse" })}
            className={[
              "flex items-center gap-1 px-1.5 h-6 rounded text-[10px] font-medium border transition-colors",
              isEllipse
                ? "border-indigo-500 bg-indigo-600/30 text-indigo-200"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200",
            ].join(" ")}
            title={`Форма [${hotkeys.toggleShape.label}]: Овал / Прямоугольник`}
          >
            {isEllipse ? <CircleDot className="h-3 w-3 text-indigo-400" /> : <Square className="h-3 w-3" />}
            {isEllipse ? `Oval [${hotkeys.toggleShape.label}]` : `Rect [${hotkeys.toggleShape.label}]`}
          </button>

          <button
            type="button"
            onClick={() => onChange({ minHyphens: !isMinHyphens })}
            className={[
              "flex items-center gap-1 px-1.5 h-6 rounded text-[10px] font-medium border transition-colors",
              isMinHyphens
                ? "border-teal-500 bg-teal-600/30 text-teal-200"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200",
            ].join(" ")}
            title={`Переносы [${hotkeys.toggleHyphenation.label}]`}
          >
            <WrapText className="h-3 w-3" />
            {isMinHyphens ? `No-Hyph [${hotkeys.toggleHyphenation.label}]` : `Hyph [${hotkeys.toggleHyphenation.label}]`}
          </button>

          {hangingPunctuation.enabled && (
            <button
              type="button"
              aria-pressed={isHangingPunctuationEnabled}
              onClick={() =>
                onChange({ hangingPunctuation: !isHangingPunctuationEnabled })
              }
              className={[
                "p-1 rounded transition-colors",
                isHangingPunctuationEnabled
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:bg-slate-800",
              ].join(" ")}
              title={
                isHangingPunctuationEnabled
                  ? `Свешивание знаков включено для этой фразы (до ${hangingPunctuation.maxChars} знак. подряд с края). Нажмите, чтобы выключить для фразы`
                  : "Свешивание знаков выключено для этой фразы. Нажмите, чтобы включить"
              }
            >
              <Quote className="h-3.5 w-3.5" />
            </button>
          )}

          <button
            type="button"
            onClick={() => onChange({ isBold: !block.isBold })}
            className={[
              "p-1 rounded transition-colors",
              block.isBold ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-800",
            ].join(" ")}
            title={`Жирный [${hotkeys.toggleBold.label}]`}
          >
            <Bold className="h-3.5 w-3.5" />
          </button>

          <button
            type="button"
            onClick={() => onChange({ isItalic: !block.isItalic })}
            className={[
              "p-1 rounded transition-colors",
              block.isItalic ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-800",
            ].join(" ")}
            title={`Курсив [${hotkeys.toggleItalic.label}]`}
          >
            <Italic className="h-3.5 w-3.5" />
          </button>

          <button
            type="button"
            onClick={() => onChange({ isUppercase: !block.isUppercase })}
            className={[
              "px-1 h-6 rounded text-[11px] font-extrabold transition-colors",
              block.isUppercase ? "bg-indigo-600 text-white" : "text-slate-400 hover:bg-slate-800",
            ].join(" ")}
            title={`Все заглавные [${hotkeys.toggleUppercase.label}]`}
          >
            TT
          </button>

          <button
            type="button"
            onClick={() => onChange({ hasStroke: !block.hasStroke })}
            className={[
              "px-1.5 h-6 rounded text-[10px] font-bold border transition-colors",
              block.hasStroke
                ? "border-amber-400 bg-amber-400/20 text-amber-300"
                : "border-slate-800 bg-slate-900 text-slate-400",
            ].join(" ")}
            title={`Обводка текста [${hotkeys.toggleStroke.label}]`}
          >
            Stroke [{hotkeys.toggleStroke.label}]
          </button>
        </div>
      </div>
    </div>
  )
}
