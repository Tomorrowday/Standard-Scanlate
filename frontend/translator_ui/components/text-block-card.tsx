"use client"

// manga_ui/components/text-block-card.tsx
/**
 * Контракт карточки текстового блока (бабла) в списке.
 */

import type { TextBlock } from "@/lib/types"
import { useState, useRef, useEffect, useCallback, memo } from "react"
import { WrapText, Languages, Pencil, Volume2 } from "lucide-react"
import {
  analyzeBubbleJapText,
  DICT_GLOSSARY_UPDATED_EVENT,
  type TokenSpan,
} from "@/lib/api/dictionary"
import { TokenizedBubbleText } from "@/components/image-viewer/tokenized-bubble-text"
import { BubbleStyleControls } from "@/components/text-block-card/bubble-style-controls"
import { BlockCardHeader } from "@/components/text-block-card/block-card-header"
import { useCardRusEditor } from "@/components/text-block-card/use-card-rus-editor"
import { SfxHintPopup } from "@/components/sfx-hint-popup"

export interface TextBlockCardProps {
  block: TextBlock
  index: number
  pageId?: number
  titleId?: number | null
  showJapOverlay?: boolean
  defaultFontSize?: number
  autoFontScaleWithBase?: boolean
  autoOvalBubble?: boolean
  autoReshapeFreeText?: boolean
  freeTextAspectRatio?: number
  hasCleanScan?: boolean
  fontBubble?: string
  fontThought?: string
  fontFreeText?: string
  fontSfx?: string
  isSelected: boolean
  onSelect: (id: string) => void
  onChange: (id: string, patch: Partial<TextBlock>) => void
  onDelete: (id: string) => void
  onMoveUp: (id: string) => void
  onMoveDown: (id: string) => void
  canMoveUp: boolean
  canMoveDown: boolean
  onSpotClean?: (
    block: TextBlock,
    method: "auto" | "lama" | "white"
  ) => Promise<void>
  onEnterWarp?: (id: string) => void
}

export const TextBlockCard = memo(function TextBlockCard({
  block,
  index,
  pageId,
  titleId,
  showJapOverlay = false,
  defaultFontSize = 14,
  autoFontScaleWithBase = true,
  autoOvalBubble = true,
  autoReshapeFreeText = false,
  freeTextAspectRatio = 1.5,
  hasCleanScan = false,
  fontBubble,
  fontThought,
  fontFreeText,
  fontSfx,
  isSelected,
  onSelect,
  onChange,
  onDelete,
  onMoveUp,
  onMoveDown,
  canMoveUp,
  canMoveDown,
  onSpotClean,
  onEnterWarp,
}: TextBlockCardProps) {
  const cardRef = useRef<HTMLElement>(null)
  const [localDictMode, setLocalDictMode] = useState(false)
  const [isEditingJapField, setIsEditingJapField] = useState(false)
  const [tokens, setTokens] = useState<TokenSpan[] | null>(null)
  const [glossaryTick, setGlossaryTick] = useState(0)
  const [sfxHintsOpen, setSfxHintsOpen] = useState(false)
  const isSfxBlock = block.class_id === 3 && Boolean(block.japText?.trim())

  // Стабильные обёртки с id внутри карточки: родитель передаёт неизменные
  // колбэки, поэтому React.memo не ломается.
  const blockId = block.id
  const handleSelect = useCallback(() => onSelect(blockId), [onSelect, blockId])
  const handleChange = useCallback(
    (patch: Partial<TextBlock>) => onChange(blockId, patch),
    [onChange, blockId]
  )
  const handleDelete = useCallback(() => onDelete(blockId), [onDelete, blockId])
  const handleMoveUp = useCallback(() => onMoveUp(blockId), [onMoveUp, blockId])
  const handleMoveDown = useCallback(() => onMoveDown(blockId), [onMoveDown, blockId])
  const handleSpotClean = useCallback(
    (method: "auto" | "lama" | "white") =>
      onSpotClean ? onSpotClean(block, method) : Promise.resolve(),
    [onSpotClean, block]
  )
  const handleEnterWarp = useCallback(() => {
    onEnterWarp?.(blockId)
  }, [onEnterWarp, blockId])

  const isDictActive = (showJapOverlay || localDictMode) && !isEditingJapField && Boolean(block.japText?.trim())

  const {
    actualBaseFontSize,
    fitLimited,
    localRusText,
    rusTextareaRef,
    setIsFocusedRus,
    snapshotLinesRef,
    saveStorageTextToBlock,
    beginRusEditSession,
    buildRusStorageText,
    handleRusKeyDown,
    handleRusTextChange,
    handleClearManualBreaks,
    hasManualNewlines,
    rusRows,
  } = useCardRusEditor({
    block,
    defaultFontSize,
    autoFontScaleWithBase,
    autoOvalBubble,
    autoReshapeFreeText,
    freeTextAspectRatio,
    hasCleanScan,
    onChange: handleChange,
  })

  useEffect(() => {
    if (isSelected && cardRef.current) {
      cardRef.current.scrollIntoView({ behavior: "auto", block: "nearest" })
    }
  }, [isSelected])

  // При выборе SFX-блока подсказка открывается сразу — в том числе если
  // перевод уже подставлен нейросетью. Кнопкой её можно свернуть/открыть снова.
  useEffect(() => {
    if (isSelected && isSfxBlock) {
      setSfxHintsOpen(true)
    } else if (!isSelected) {
      setSfxHintsOpen(false)
    }
  }, [isSelected, isSfxBlock, block.id])

  useEffect(() => {
    const onGlossaryUpdate = () => setGlossaryTick((t) => t + 1)
    window.addEventListener(DICT_GLOSSARY_UPDATED_EVENT, onGlossaryUpdate)
    return () => window.removeEventListener(DICT_GLOSSARY_UPDATED_EVENT, onGlossaryUpdate)
  }, [])

  useEffect(() => {
    const raw = (block.japText || "").trim()
    if (!isDictActive || !raw) {
      // Сбрасываем старые токены/подсветку при очистке japText или выключении словаря.
      setTokens(null)
      return
    }
    let cancelled = false
    analyzeBubbleJapText(raw, titleId).then((res) => {
      if (!cancelled) setTokens(res)
    })
    return () => {
      cancelled = true
    }
  }, [isDictActive, block.japText, titleId, glossaryTick])

  return (
    <article
      ref={cardRef}
      onClick={handleSelect}
      className={[
        "cursor-pointer rounded-lg border bg-slate-800/60 p-2.5 transition-colors",
        isSelected ? "border-amber-400/80 ring-1 ring-amber-400/40" : "border-slate-700/80 hover:border-slate-600",
      ].join(" ")}
    >
      <BlockCardHeader
        block={block}
        index={index}
        pageId={pageId}
        autoOvalBubble={autoOvalBubble}
        fontBubble={fontBubble}
        fontThought={fontThought}
        fontFreeText={fontFreeText}
        fontSfx={fontSfx}
        onChange={handleChange}
        onDelete={handleDelete}
        onMoveUp={handleMoveUp}
        onMoveDown={handleMoveDown}
        canMoveUp={canMoveUp}
        canMoveDown={canMoveDown}
        onSpotClean={handleSpotClean}
      />

      {isSfxBlock && sfxHintsOpen && (
        <div className="mt-2">
          <SfxHintPopup
            japText={block.japText || ""}
            currentRusText={block.rusText}
            onPick={(value) => handleChange({ rusText: value, status: "translated" })}
          />
        </div>
      )}

      <div className="mt-2 space-y-1.5">
        <div>
          <div className="flex items-center justify-between mb-0.5">
            <span className="block text-[9px] font-semibold uppercase tracking-wider text-slate-500">
              Japanese
            </span>
            {block.japText?.trim() && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  if (isDictActive) {
                    setIsEditingJapField(true)
                  } else {
                    setIsEditingJapField(false)
                    setLocalDictMode((prev) => !prev)
                  }
                }}
                className={[
                  "flex items-center gap-1 rounded px-1.5 py-0.2 text-[9px] font-medium transition-colors",
                  isDictActive
                    ? "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                    : "text-slate-400 hover:bg-slate-700 hover:text-slate-200",
                ].join(" ")}
              >
                {isDictActive ? (
                  <>
                    <Pencil className="h-2.5 w-2.5" />
                    <span>Ред.</span>
                  </>
                ) : (
                  <>
                    <Languages className="h-2.5 w-2.5 text-amber-400" />
                    <span>Словарь</span>
                  </>
                )}
              </button>
            )}
          </div>

          {isDictActive ? (
            <div
              onClick={(e) => e.stopPropagation()}
              className="w-full min-h-[30px] rounded border border-amber-500/40 bg-slate-950/80 px-2.5 py-1.5 text-sm text-slate-100"
            >
              <TokenizedBubbleText
                japText={block.japText}
                tokens={tokens}
                titleId={titleId}
                onStartEdit={() => setIsEditingJapField(true)}
                onSetSpeaker={(speakerName) => handleChange({ speaker: speakerName })}
              />
            </div>
          ) : (
            <textarea
              value={block.japText}
              onChange={(e) => {
                const japText = e.target.value
                // Правка японского текста меняет стадию блока: перевод важнее OCR.
                const status = block.rusText?.trim()
                  ? "translated"
                  : japText.trim()
                    ? "ocr-done"
                    : "new"
                handleChange({ japText, status })
              }}
              onFocus={handleSelect}
              onBlur={() => setIsEditingJapField(false)}
              onClick={(e) => e.stopPropagation()}
              placeholder="Японский текст…"
              rows={1}
              className="w-full min-h-[30px] resize-y rounded border border-slate-700 bg-slate-950/60 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600 focus:border-indigo-500 focus:outline-none"
            />
          )}
        </div>
        <div>
          <div className="flex items-center justify-between mb-0.5">
            <span className="block text-[9px] font-semibold uppercase tracking-wider text-slate-500">Russian</span>
            <div className="flex items-center gap-1">
              {isSfxBlock && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    setSfxHintsOpen((prev) => !prev)
                  }}
                  className={[
                    "flex items-center gap-0.5 rounded px-1 py-0.2 text-[9px] font-medium transition-colors",
                    sfxHintsOpen
                      ? "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                      : "text-slate-400 hover:bg-slate-700 hover:text-amber-200",
                  ].join(" ")}
                  title="Показать/скрыть варианты перевода SFX из словаря звуков"
                >
                  <Volume2 className="h-2.5 w-2.5" />
                  <span>SFX варианты</span>
                </button>
              )}
              {hasManualNewlines && (
                <button
                  type="button"
                  onClick={handleClearManualBreaks}
                  className="flex items-center gap-0.5 rounded px-1 py-0.2 text-[9px] text-amber-300/90 hover:bg-amber-950/50 hover:text-amber-200 transition-colors"
                  title="Сбросить все ручные переносы строк (вернуть полный автоперенос)"
                >
                  <WrapText className="h-2.5 w-2.5" />
                  <span>Авто-баланс</span>
                </button>
              )}
            </div>
          </div>
          <textarea
            ref={rusTextareaRef}
            value={localRusText}
            onFocus={() => {
              handleSelect()
              setIsFocusedRus(true)
              beginRusEditSession()
            }}
            onBlur={() => {
              setIsFocusedRus(false)
              if (localRusText.trim() !== snapshotLinesRef.current.join("\n").trim()) {
                saveStorageTextToBlock(buildRusStorageText(localRusText.trim()))
              }
            }}
            onChange={(e) => {
              handleRusTextChange(e.target.value)
            }}
            onKeyDown={handleRusKeyDown}
            onClick={(e) => e.stopPropagation()}
            placeholder="Перевод на русский…"
            rows={rusRows}
            className="w-full min-h-[30px] resize-y rounded border border-slate-700 bg-slate-950/60 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      <BubbleStyleControls
        block={block}
        defaultFontSize={defaultFontSize}
        autoFontScaleWithBase={autoFontScaleWithBase}
        actualFontSize={actualBaseFontSize}
        fitLimited={fitLimited}
        onEnterWarp={onEnterWarp ? handleEnterWarp : undefined}
        onChange={handleChange}
      />
    </article>
  )
})
