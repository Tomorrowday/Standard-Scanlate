"use client"

// manga_ui/components/control-center/title-stats-accordion.tsx
// Карточка тайтла со сводными цифрами, раскрывающейся таблицей глав
// и кнопками пересчёта статистики.

import { RefreshCw, ChevronDown, ChevronRight, Loader2 } from "lucide-react"
import type { TitleDetailedItem } from "@/lib/api"
import { formatDuration } from "./stats-summary-bar"

export interface TitleStatsAccordionProps {
  project: TitleDetailedItem
  isExpanded: boolean
  currentChapterId?: number | null
  recalculatingChapterId: number | null
  recalculatingTitleId: number | null
  onToggle: (titleId: number) => void
  onRecalculateTitle: (titleId: number) => void
  onRecalculateChapter: (chapterId: number) => void
}

export function TitleStatsAccordion({
  project,
  isExpanded,
  currentChapterId,
  recalculatingChapterId,
  recalculatingTitleId,
  onToggle,
  onRecalculateTitle,
  onRecalculateChapter,
}: TitleStatsAccordionProps) {
  const isRecalculatingThisTitle = recalculatingTitleId === project.id

  return (
    <div className={`cc-title-card ${isExpanded ? "is-expanded" : ""}`}>
      <div
        className="cc-title-head"
        role="button"
        tabIndex={0}
        aria-expanded={isExpanded}
        onClick={() => onToggle(project.id)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault()
            onToggle(project.id)
          }
        }}
      >
        <div className="cc-title-left">
          <span className="cc-caret">
            {isExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
          </span>
          <div style={{ minWidth: 0 }}>
            <div className="cc-title-name">{project.name}</div>
            <div className="cc-title-meta">
              {project.chapters.length} глав • {project.total_pages} страниц
            </div>
          </div>
        </div>

        <div className="cc-title-right">
          <div className="cc-title-metrics">
            <div className="cc-metric is-green">
              <span>Реплик</span>
              <span>{project.total_replicas}</span>
            </div>
            <div className="cc-metric is-amber">
              <span>Слов</span>
              <span>{project.total_words.toLocaleString()}</span>
            </div>
            <div className="cc-metric is-blue">
              <span>Время</span>
              <span>{formatDuration(project.total_seconds)}</span>
            </div>
          </div>

          <button
            type="button"
            disabled={isRecalculatingThisTitle}
            onClick={(e) => {
              e.stopPropagation()
              onRecalculateTitle(project.id)
            }}
            className="cc-btn cc-btn-soft cc-btn-sm"
            title="Пересчитать реплики и слова во всех главах тайтла"
          >
            {isRecalculatingThisTitle ? (
              <Loader2 size={13} className="animate-spin" />
            ) : (
              <RefreshCw size={13} />
            )}
            Пересчитать тайтл
          </button>
        </div>
      </div>

      {isExpanded ? (
        <div className="cc-table-wrap">
          <table className="cc-table">
            <thead>
              <tr>
                <th>Глава</th>
                <th>Страниц</th>
                <th>Реплик (перевод)</th>
                <th>Русских слов</th>
                <th>Время работы</th>
                <th>Действие</th>
              </tr>
            </thead>
            <tbody>
              {project.chapters.length === 0 ? (
                <tr>
                  <td colSpan={6} className="cc-muted" style={{ textAlign: "center", padding: "18px 8px" }}>
                    Глав нет
                  </td>
                </tr>
              ) : (
                project.chapters.map((ch) => {
                  const isCurrent = ch.id === currentChapterId
                  const isRecalculating = recalculatingChapterId === ch.id

                  return (
                    <tr key={ch.id} className={isCurrent ? "is-current" : ""}>
                      <td>
                        <div className="cc-chapter-cell">
                          {ch.is_timer_running ? (
                            <span
                              className="cc-live-dot"
                              title="Таймер запущен прямо сейчас"
                            />
                          ) : null}
                          <span>Глава {ch.chapter_number}</span>
                          {isCurrent ? <span className="cc-pill is-accent">текущая</span> : null}
                        </div>
                      </td>
                      <td className="is-num cc-muted">{ch.pages_count}</td>
                      <td className="is-num">
                        {ch.replicas_count !== null ? (
                          <span style={{ color: "var(--cc-green)", fontWeight: 700 }}>
                            {ch.replicas_count}
                          </span>
                        ) : (
                          <span className="cc-muted-italic">не считалось</span>
                        )}
                      </td>
                      <td className="is-num">
                        {ch.words_count !== null ? (
                          <span style={{ color: "var(--cc-amber)", fontWeight: 700 }}>
                            {ch.words_count.toLocaleString()}
                          </span>
                        ) : (
                          <span className="cc-muted-italic">не считалось</span>
                        )}
                      </td>
                      <td className="is-num">
                        <span
                          style={{
                            color: ch.is_timer_running ? "var(--cc-green)" : "var(--cc-blue)",
                            fontWeight: ch.is_timer_running ? 700 : 600,
                          }}
                        >
                          {formatDuration(ch.work_seconds)}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          disabled={isRecalculating}
                          onClick={() => onRecalculateChapter(ch.id)}
                          className="cc-btn cc-btn-ghost cc-btn-xs"
                          title="Пересчитать реплики и слова в этой главе"
                        >
                          {isRecalculating ? (
                            <Loader2 size={12} className="animate-spin" />
                          ) : (
                            <RefreshCw size={12} />
                          )}
                          Пересчитать
                        </button>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  )
}
