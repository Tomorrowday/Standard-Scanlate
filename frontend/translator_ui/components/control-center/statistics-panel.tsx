"use client"

// manga_ui/components/control-center/statistics-panel.tsx
// Вкладка «Статистика»: сводка по всей базе и аккордеоны тайтлов с главами.

import { useCallback, useEffect, useState } from "react"
import { Loader2, RefreshCw } from "lucide-react"
import {
  getAllDetailedStats,
  recalculateChapterStats,
  recalculateTitleStats,
  type TitleDetailedItem,
} from "@/lib/api"
import { notifyError } from "@/lib/ui-feedback"
import { PanelHeader } from "@/components/control-center/primitives"
import { StatsSummaryBar } from "@/components/control-center/stats-summary-bar"
import { TitleStatsAccordion } from "@/components/control-center/title-stats-accordion"

export interface StatisticsPanelProps {
  currentChapterId?: number | null
}

export function StatisticsPanel({ currentChapterId }: StatisticsPanelProps) {
  const [loading, setLoading] = useState(true)
  const [projects, setProjects] = useState<TitleDetailedItem[]>([])
  const [expandedTitles, setExpandedTitles] = useState<Record<number, boolean>>({})
  const [recalculatingChapterId, setRecalculatingChapterId] = useState<number | null>(null)
  const [recalculatingTitleId, setRecalculatingTitleId] = useState<number | null>(null)

  const loadData = useCallback(
    async (isInitial = false) => {
      setLoading(true)
      try {
        const res = await getAllDetailedStats()
        if (res.success && res.projects) {
          setProjects(res.projects)

          // Раскрываем тайтл текущей главы ТОЛЬКО при самом первом открытии вкладки.
          if (isInitial) {
            const exp: Record<number, boolean> = {}
            for (const p of res.projects) {
              const hasCurrent = p.chapters.some((c) => c.id === currentChapterId)
              exp[p.id] = Boolean(hasCurrent || res.projects.length === 1)
            }
            setExpandedTitles(exp)
          }
        }
      } catch (e) {
        console.error("Ошибка загрузки статистики:", e)
      } finally {
        setLoading(false)
      }
    },
    [currentChapterId]
  )

  useEffect(() => {
    loadData(true)
  }, [loadData])

  const toggleTitleExpand = (titleId: number) => {
    setExpandedTitles((prev) => ({ ...prev, [titleId]: !prev[titleId] }))
  }

  const handleRecalculateChapter = async (chapterId: number) => {
    setRecalculatingChapterId(chapterId)
    try {
      const res = await recalculateChapterStats(chapterId)
      if (res.success) {
        setProjects((prev) =>
          prev.map((p) => {
            let sumRep = 0
            let sumWords = 0
            const updatedChs = p.chapters.map((ch) => {
              if (ch.id === chapterId) {
                const updated = {
                  ...ch,
                  replicas_count: res.replicas_count,
                  words_count: res.words_count,
                }
                sumRep += updated.replicas_count || 0
                sumWords += updated.words_count || 0
                return updated
              }
              sumRep += ch.replicas_count || 0
              sumWords += ch.words_count || 0
              return ch
            })
            return {
              ...p,
              total_replicas: sumRep,
              total_words: sumWords,
              chapters: updatedChs,
            }
          })
        )
      }
    } catch (e) {
      notifyError("Ошибка пересчёта главы: " + String(e))
    } finally {
      setRecalculatingChapterId(null)
    }
  }

  const handleRecalculateTitle = async (titleId: number) => {
    setRecalculatingTitleId(titleId)
    try {
      const res = await recalculateTitleStats(titleId)
      if (res.success) {
        // Обновляем цифры без сброса и изменения раскрытых тайтлов.
        await loadData(false)
      }
    } catch (e) {
      notifyError("Ошибка пересчёта тайтла: " + String(e))
    } finally {
      setRecalculatingTitleId(null)
    }
  }

  const totalAllPages = projects.reduce((acc, p) => acc + p.total_pages, 0)
  const totalAllReplicas = projects.reduce((acc, p) => acc + p.total_replicas, 0)
  const totalAllWords = projects.reduce((acc, p) => acc + p.total_words, 0)
  const totalAllTime = projects.reduce((acc, p) => acc + p.total_seconds, 0)

  return (
    <div>
      <PanelHeader
        title="Статистика проектов и глав"
        description="Количество страниц, переведённых реплик, русских слов и учтённое рабочее время по всем тайтлам."
        actions={
          <button
            type="button"
            className="cc-btn cc-btn-sm"
            onClick={() => loadData(false)}
            disabled={loading}
            title="Обновить данные"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
            Обновить
          </button>
        }
      />

      <StatsSummaryBar
        totalPages={totalAllPages}
        totalReplicas={totalAllReplicas}
        totalWords={totalAllWords}
        totalSeconds={totalAllTime}
      />

      {loading && projects.length === 0 ? (
        <div className="cc-loading">
          <Loader2 size={20} className="animate-spin" />
          Загрузка статистики...
        </div>
      ) : projects.length === 0 ? (
        <div className="cc-empty">
          В базе пока нет проектов. Добавьте первый проект через боковую панель.
        </div>
      ) : (
        <div className="cc-titles">
          {projects.map((project) => (
            <TitleStatsAccordion
              key={project.id}
              project={project}
              isExpanded={!!expandedTitles[project.id]}
              currentChapterId={currentChapterId}
              recalculatingChapterId={recalculatingChapterId}
              recalculatingTitleId={recalculatingTitleId}
              onToggle={toggleTitleExpand}
              onRecalculateTitle={handleRecalculateTitle}
              onRecalculateChapter={handleRecalculateChapter}
            />
          ))}
        </div>
      )}
    </div>
  )
}
