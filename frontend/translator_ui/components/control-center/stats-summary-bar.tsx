"use client"

// manga_ui/components/control-center/stats-summary-bar.tsx
// Сводка по всей базе: страницы, переведённые реплики, русские слова и время.

import { BookOpen, MessageSquare, FileText, Clock } from "lucide-react"

export function formatDuration(totalSeconds: number): string {
  if (!totalSeconds || totalSeconds <= 0) return "0м 00с"
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60

  if (hours > 0) {
    return `${hours}ч ${minutes.toString().padStart(2, "0")}м ${seconds.toString().padStart(2, "0")}с`
  }
  return `${minutes}м ${seconds.toString().padStart(2, "0")}с`
}

export interface StatsSummaryBarProps {
  totalPages: number
  totalReplicas: number
  totalWords: number
  totalSeconds: number
}

export function StatsSummaryBar({
  totalPages,
  totalReplicas,
  totalWords,
  totalSeconds,
}: StatsSummaryBarProps) {
  return (
    <div className="cc-stats-summary">
      <div className="cc-stat-card is-accent">
        <div className="cc-stat-top">
          <span className="cc-stat-icon">
            <BookOpen size={16} />
          </span>
          <span className="cc-stat-label">Всего страниц</span>
        </div>
        <div className="cc-stat-value">{totalPages}</div>
      </div>

      <div className="cc-stat-card is-green">
        <div className="cc-stat-top">
          <span className="cc-stat-icon is-green">
            <MessageSquare size={16} />
          </span>
          <span className="cc-stat-label">Переведено реплик</span>
        </div>
        <div className="cc-stat-value">{totalReplicas}</div>
      </div>

      <div className="cc-stat-card is-amber">
        <div className="cc-stat-top">
          <span className="cc-stat-icon is-amber">
            <FileText size={16} />
          </span>
          <span className="cc-stat-label">Слов (русских)</span>
        </div>
        <div className="cc-stat-value">{totalWords.toLocaleString()}</div>
      </div>

      <div className="cc-stat-card is-blue">
        <div className="cc-stat-top">
          <span className="cc-stat-icon is-blue">
            <Clock size={16} />
          </span>
          <span className="cc-stat-label">Затрачено времени</span>
        </div>
        <div className="cc-stat-value">{formatDuration(totalSeconds)}</div>
      </div>
    </div>
  )
}
