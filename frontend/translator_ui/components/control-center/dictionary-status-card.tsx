"use client"

// manga_ui/components/control-center/dictionary-status-card.tsx
// Карточка локального японско-русского словаря (Warodai + JMdict RU)
// и выбора NLP-модели морфологического анализатора.

import { useState, useEffect, useCallback } from "react"
import { BookOpenCheck, Download, RefreshCw, Loader2, Cpu } from "lucide-react"
import {
  getDictionaryStatus,
  triggerDictionaryBuild,
  type DictStatusResponse,
} from "@/lib/api/dictionary"
import { notifyError } from "@/lib/ui-feedback"
import { SettingsCard, SliderField } from "@/components/control-center/primitives"

export type DictNlpMode = "auto" | "sudachi" | "electra" | "bert_large"

export interface DictionaryStatusCardProps {
  dictNlpMode: DictNlpMode
  onDictNlpModeChange: (mode: DictNlpMode) => void
}

export function DictionaryStatusCard({
  dictNlpMode,
  onDictNlpModeChange,
}: DictionaryStatusCardProps) {
  const [status, setStatus] = useState<DictStatusResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [building, setBuilding] = useState(false)

  const fetchStatus = useCallback(async () => {
    try {
      const res = await getDictionaryStatus()
      setStatus(res)
      if (res.build_progress?.is_building) {
        setBuilding(true)
      } else {
        setBuilding(false)
      }
    } catch (e) {
      console.warn("Не удалось получить статус словаря:", e)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchStatus()
  }, [fetchStatus])

  // Опрашиваем прогресс, пока идёт сборка словаря.
  useEffect(() => {
    if (!building) return
    const timer = setInterval(() => {
      fetchStatus()
    }, 1500)
    return () => clearInterval(timer)
  }, [building, fetchStatus])

  const handleBuild = async (forceRebuild: boolean) => {
    if (building) return
    setBuilding(true)
    try {
      const res = await triggerDictionaryBuild(forceRebuild)
      if (res.status) {
        setStatus(res.status)
      } else {
        await fetchStatus()
      }
      // Ошибку сборки бэкенд отдаёт HTTP 200 с success: false — показываем её,
      // кроме информационного случая «сборка уже выполняется».
      const alreadyBuilding = (res.message || "").includes("уже выполняется")
      if (!res.success && res.error && !alreadyBuilding) {
        notifyError("Ошибка сборки словаря: " + res.error)
      }
    } catch (e) {
      notifyError("Ошибка сборки словаря: " + String(e))
    } finally {
      setBuilding(false)
    }
  }

  const totalEntries = status?.total_entries ?? 0
  const warodaiCount = status?.sources?.warodai ?? 0
  const jmdictCount = status?.sources?.jmdict_ru ?? 0
  const isFull = Boolean(status?.is_full_dictionary_loaded)
  const activeBackend = status?.nlp?.active_backend || "sudachipy"

  const statusText = building
    ? "Индексация..."
    : loading
      ? "Проверка..."
      : isFull
        ? `${totalEntries.toLocaleString()} статей`
        : `Стартовый (${totalEntries} ст.)`
  const statusTone = building ? "is-amber" : isFull ? "is-green" : ""

  return (
    <SettingsCard
      icon={BookOpenCheck}
      tone="amber"
      title="Локальный словарь (Warodai + JMdict RU)"
      description={
        <>
          Офлайн-база <span className="cc-mono">data/jp_dict.sqlite</span> · Активный NLP:{" "}
          <span className="cc-mono">{activeBackend}</span>
        </>
      }
      control={
        <>
          <span className={`cc-pill ${statusTone}`}>
            <span className="cc-pill-dot" />
            {statusText}
          </span>
          <button
            type="button"
            className="cc-btn cc-btn-soft cc-btn-sm"
            onClick={() => handleBuild(false)}
            disabled={building}
            title="Скачать и проиндексировать полные словари Warodai и JMdict RU"
          >
            {building ? (
              <Loader2 size={13} className="animate-spin" />
            ) : isFull ? (
              <RefreshCw size={13} />
            ) : (
              <Download size={13} />
            )}
            {isFull ? "Пересобрать" : "Скачать базу"}
          </button>
        </>
      }
    >
      {status && (warodaiCount > 0 || jmdictCount > 0) ? (
        <div className="cc-dict-meta">
          <span>
            Warodai (БЯРС):{" "}
            <strong style={{ color: "var(--cc-amber)" }}>
              {warodaiCount.toLocaleString()}
            </strong>
          </span>
          <span className="cc-muted">•</span>
          <span>
            JMdict RU:{" "}
            <strong style={{ color: "var(--cc-blue)" }}>
              {jmdictCount.toLocaleString()}
            </strong>
          </span>
        </div>
      ) : null}

      {building && status?.build_progress?.message ? (
        <div className="cc-banner-info" style={{ marginTop: 10 }}>
          {status.build_progress.message}
        </div>
      ) : null}

      {!building && status?.build_progress?.error ? (
        <div className="cc-banner-error" style={{ marginTop: 10 }}>
          Ошибка сборки словаря: {status.build_progress.error}
        </div>
      ) : null}

      <div className="cc-dict-divider" />

      <SliderField
        label={
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <Cpu size={13} style={{ color: "var(--cc-accent)" }} />
            Морфологический анализатор японского текста
          </span>
        }
        hint="Разбивает фразы на слова, определяет начальную форму и находит имена персонажей."
      >
        <select
          value={dictNlpMode}
          onChange={(e) => onDictNlpModeChange(e.target.value as DictNlpMode)}
          className="cc-select"
          aria-label="Модель морфологического анализатора"
        >
          <option value="auto">Auto (SudachiPy + GiNZA)</option>
          <option value="sudachi">SudachiPy (Сверхбыстрый CPU, 1 мс)</option>
          <option value="electra">GiNZA Electra (Трансформер GPU)</option>
          <option value="bert_large">GiNZA BERT-large (Макс. точность GPU)</option>
        </select>
      </SliderField>
    </SettingsCard>
  )
}
