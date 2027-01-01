import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, ErrorBanner, LoadingBlock, ProgressBar, useToast } from "../components/ui";
import { JOB_STATUS_NAMES, JOB_TYPE_NAMES, fmtDateTime, relativeTime, truncate } from "../format";
import type { Job } from "../types";

type JobFilter = "all" | "active" | "failed" | "done";

const FILTERS: Array<{ value: JobFilter; label: string }> = [
  { value: "all", label: "Все" },
  { value: "active", label: "В работе" },
  { value: "failed", label: "С ошибкой" },
  { value: "done", label: "Завершённые" },
];

function isActive(job: Job) {
  return job.status === "queued" || job.status === "running" || job.status === "cancelling";
}

function isCancellable(job: Job) {
  return job.status === "queued" || job.status === "running";
}

export function JobsPage() {
  const toast = useToast();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<JobFilter>("all");
  const [retrying, setRetrying] = useState<Record<number, boolean>>({});
  const [cancelling, setCancelling] = useState<Record<number, boolean>>({});
  const [cancellingAll, setCancellingAll] = useState(false);
  const [checkingAll, setCheckingAll] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await api.get<Job[]>("/jobs?limit=100");
      setJobs(data);
      setError(null);
    } catch (err) {
      if (!silent) setError(errorMessage(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(true), 2500);
    return () => window.clearInterval(timer);
  }, [load]);

  const counts = useMemo(
    () => ({
      all: jobs.length,
      active: jobs.filter(isActive).length,
      failed: jobs.filter((job) => job.status === "failed").length,
      done: jobs.filter((job) => job.status === "succeeded" || job.status === "cancelled").length,
    }),
    [jobs],
  );

  const filtered = useMemo(() => {
    if (filter === "all") return jobs;
    if (filter === "active") return jobs.filter(isActive);
    if (filter === "failed") return jobs.filter((job) => job.status === "failed");
    return jobs.filter((job) => job.status === "succeeded" || job.status === "cancelled");
  }, [jobs, filter]);

  const checkAll = async () => {
    setCheckingAll(true);
    try {
      const result = await api.post<{ created: number; jobs: Job[] }>("/check-all");
      toast.push(
        result.created > 0 ? `Проверки поставлены в очередь: ${result.created}` : "Все доступные проверки уже в очереди",
        result.created > 0 ? "success" : "info",
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCheckingAll(false);
    }
  };

  const retry = async (job: Job) => {
    setRetrying((current) => ({ ...current, [job.id]: true }));
    try {
      await api.post(`/jobs/${job.id}/retry`);
      toast.push("Задача возвращена в очередь");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setRetrying((current) => ({ ...current, [job.id]: false }));
    }
  };

  const cancel = async (job: Job) => {
    setCancelling((current) => ({ ...current, [job.id]: true }));
    try {
      await api.post(`/jobs/${job.id}/cancel`);
      toast.push(job.status === "running" ? "Останавливаем задачу…" : "Задача отменена");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCancelling((current) => ({ ...current, [job.id]: false }));
    }
  };

  const cancelAll = async () => {
    if (!window.confirm("Отменить все задачи в очереди и остановить выполняющуюся?")) return;
    setCancellingAll(true);
    try {
      const result = await api.post<{ cancelled: number; jobs: Job[] }>("/jobs/cancel-all");
      toast.push(
        result.cancelled > 0 ? `Отменяем задач: ${result.cancelled}` : "Активных задач нет",
        result.cancelled > 0 ? "info" : "success",
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCancellingAll(false);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Очередь</span>
          <h1>Задачи</h1>
          <p>Проверки источников и скачивание raw. Задачи выполняются по одной в фоне; после перезапуска прерванные можно повторить.</p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={() => void load()} disabled={loading}>
            <Icon name="refresh" size={16} />
            Обновить
          </button>
          {counts.active > 0 ? (
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void cancelAll()}
              disabled={cancellingAll}
            >
              <Icon name="x" size={16} />
              {cancellingAll ? "Отменяем…" : "Отменить все"}
            </button>
          ) : null}
          <button type="button" className="btn btn-primary" onClick={checkAll} disabled={checkingAll}>
            <Icon name="refresh" size={16} />
            {checkingAll ? "Ставим в очередь…" : "Проверить все"}
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      <div className="filter-tabs" role="tablist" aria-label="Фильтр задач">
        {FILTERS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            aria-selected={filter === item.value}
            className={`filter-tab ${filter === item.value ? "is-active" : ""}`}
            onClick={() => setFilter(item.value)}
          >
            {item.label}
            <span>{counts[item.value]}</span>
          </button>
        ))}
      </div>

      {loading && jobs.length === 0 ? (
        <LoadingBlock label="Загружаем журнал задач…" />
      ) : filtered.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="jobs"
            title={jobs.length === 0 ? "Задач пока нет" : "В этом фильтре задач нет"}
            text={
              jobs.length === 0
                ? "Запустите проверку всех тайтлов или скачивание raw у главы — задачи появятся здесь."
                : "Переключите фильтр, чтобы увидеть остальные задачи."
            }
            action={
              jobs.length === 0 ? (
                <button type="button" className="btn btn-primary" onClick={checkAll} disabled={checkingAll}>
                  <Icon name="refresh" size={16} />
                  Проверить все источники
                </button>
              ) : undefined
            }
          />
        </div>
      ) : (
        <div className="card jobs-card">
          {filtered.map((job) => {
            const active = isActive(job);
            return (
              <div key={job.id} className={`job-row job-row-${job.status}`}>
                <div className={`job-row-icon icon-${job.status}`}>
                  <Icon
                    name={
                      job.status === "failed"
                        ? "alert"
                        : job.status === "cancelled"
                          ? "x"
                          : job.status === "succeeded"
                            ? "check"
                            : job.type === "download_chapter"
                              ? "download"
                              : "refresh"
                    }
                    size={19}
                  />
                </div>
                <div className="job-row-main">
                  <div className="job-row-title">
                    <strong>{JOB_TYPE_NAMES[job.type] || job.type}</strong>
                    <span className={`job-status-chip job-chip-${job.status}`}>{JOB_STATUS_NAMES[job.status] || job.status}</span>
                  </div>
                  <div className="job-row-target">
                    {job.series_id ? (
                      <Link to={`/series/${job.series_id}${job.chapter_id ? `?chapter=${job.chapter_id}` : ""}`} className="text-link">
                        {job.series_title || `Тайтл #${job.series_id}`}
                      </Link>
                    ) : (
                      <span className="muted">{job.series_title || "Тайтл удалён"}</span>
                    )}
                    {job.chapter_label ? <span> · {job.chapter_label}</span> : null}
                  </div>

                  {active ? (
                    <div className="job-row-progress">
                      <ProgressBar value={job.progress} compact tone="accent" />
                      <span>
                        {job.status === "running"
                          ? `${Math.round(job.progress)}%`
                          : job.status === "cancelling"
                            ? "отмена…"
                            : "ожидает"}
                      </span>
                    </div>
                  ) : null}

                  {job.error || job.message ? (
                    <div className={`job-row-msg ${job.error ? "is-error" : ""}`} title={job.error || job.message || ""}>
                      {truncate(job.error || job.message || "", 260)}
                    </div>
                  ) : null}

                  <div className="job-row-meta">
                    <span>#{job.id}</span>
                    <span>создана {fmtDateTime(job.created_at)}</span>
                    {job.started_at ? <span>запущена {relativeTime(job.started_at)}</span> : null}
                    {job.finished_at ? <span>завершена {fmtDateTime(job.finished_at)}</span> : null}
                    <span>попыток: {job.attempts}</span>
                  </div>
                </div>
                <div className="job-row-side">
                  {isCancellable(job) ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      onClick={() => void cancel(job)}
                      disabled={Boolean(cancelling[job.id])}
                    >
                      <Icon name="x" size={14} />
                      {cancelling[job.id] ? "Отменяем…" : "Отменить"}
                    </button>
                  ) : null}
                  {job.status === "cancelling" ? (
                    <button type="button" className="btn btn-sm" disabled>
                      Отменяем…
                    </button>
                  ) : null}
                  {job.status === "failed" || job.status === "cancelled" ? (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => retry(job)}
                      disabled={Boolean(retrying[job.id])}
                    >
                      <Icon name="retry" size={14} />
                      {retrying[job.id] ? "Возвращаем…" : "Повторить"}
                    </button>
                  ) : null}
                  {job.series_id ? (
                    <Link to={`/series/${job.series_id}`} className="btn btn-sm btn-ghost">
                      К тайтлу
                      <Icon name="chevronRight" size={14} />
                    </Link>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
