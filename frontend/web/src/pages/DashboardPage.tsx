import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { ImportModal } from "../components/ImportModal";
import { ErrorBanner, LoadingBlock, PlatformBadge, ProgressBar, useToast } from "../components/ui";
import {
  JOB_TYPE_NAMES,
  chapterNumberBadge,
  daysUntil,
  fmtDate,
  fmtDateShort,
  nextReleaseSourceLabel,
  truncate,
} from "../format";
import type { ChapterTask, DashboardData, ImportResult, Job } from "../types";

function taskHeading(task: ChapterTask) {
  return (
    <div className="queue-info">
      <div className="queue-title-line">
        <span className="chapter-badge">{chapterNumberBadge(task.number)}</span>
        <Link to={`/series/${task.series_id}?chapter=${task.id}`} className="queue-title">
          {task.series_title}
        </Link>
      </div>
      <span className="queue-sub">{task.label}</span>
    </div>
  );
}

function JobRow({ job, onRetry, retrying }: { job: Job; onRetry: (job: Job) => void; retrying: boolean }) {
  return (
    <div className="job-line">
      <div className="job-line-main">
        <div className="job-line-title">
          <strong>{JOB_TYPE_NAMES[job.type] || job.type}</strong>
          <span>{job.series_title || "Тайтл удалён"}</span>
          {job.chapter_label ? <span className="muted">· {job.chapter_label}</span> : null}
        </div>
        <div className="job-line-status">
          <span className={`status-dot job-${job.status}`} />
          <span>{job.error || job.message || "—"}</span>
        </div>
        {job.status === "running" || (job.status === "queued" && job.progress > 0) ? (
          <ProgressBar value={job.status === "running" ? job.progress : 0} compact tone="accent" />
        ) : null}
      </div>
      {job.status === "failed" ? (
        <button type="button" className="btn btn-sm" onClick={() => onRetry(job)} disabled={retrying}>
          <Icon name="retry" size={14} />
          Повторить
        </button>
      ) : null}
    </div>
  );
}

export function DashboardPage() {
  const toast = useToast();
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [checkingAll, setCheckingAll] = useState(false);
  const [pendingChapters, setPendingChapters] = useState<Record<number, boolean>>({});
  const [retryingJobs, setRetryingJobs] = useState<Record<number, boolean>>({});
  const [dismissing, setDismissing] = useState<Record<string, boolean>>({});
  const firstLoad = useRef(true);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const next = await api.get<DashboardData>("/dashboard");
      setData(next);
      setError(null);
    } catch (err) {
      if (!silent) setError(errorMessage(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (firstLoad.current) {
      firstLoad.current = false;
      void load();
    }
  }, [load]);

  const activeCount = data?.active_jobs.length ?? 0;
  const activeKey = data?.active_jobs.map((job) => `${job.id}:${job.status}`).join(",") || "";

  useEffect(() => {
    if (activeCount === 0) return;
    const timer = window.setInterval(() => void load(true), 2000);
    return () => window.clearInterval(timer);
  }, [activeCount, activeKey, load]);

  const checkAll = async () => {
    setCheckingAll(true);
    try {
      const result = await api.post<{ created: number; jobs: Job[] }>("/check-all");
      toast.push(
        result.created > 0
          ? `Проверки поставлены в очередь: ${result.created}`
          : "Все доступные проверки уже в очереди",
        result.created > 0 ? "success" : "info",
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCheckingAll(false);
    }
  };

  const markChapter = async (task: ChapterTask, field: "translated" | "published") => {
    setPendingChapters((current) => ({ ...current, [task.id]: true }));
    try {
      await api.patch(`/chapters/${task.id}`, { [field]: true });
      toast.push(
        field === "translated"
          ? `«${task.series_title}» ${task.label}: отмечено «Переведена»`
          : `«${task.series_title}» ${task.label}: отмечено «Выложена»`,
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setPendingChapters((current) => ({ ...current, [task.id]: false }));
    }
  };

  const retryJob = async (job: Job) => {
    setRetryingJobs((current) => ({ ...current, [job.id]: true }));
    try {
      await api.post(`/jobs/${job.id}/retry`);
      toast.push("Задача снова в очереди");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setRetryingJobs((current) => ({ ...current, [job.id]: false }));
    }
  };

  const dismissProblem = async (series: DashboardData["problems"][number]) => {
    const key = `problem:${series.id}`;
    setDismissing((current) => ({ ...current, [key]: true }));
    try {
      await api.delete(`/series/${series.id}/check-error`);
      toast.push("Сообщение об ошибке скрыто");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDismissing((current) => ({ ...current, [key]: false }));
    }
  };

  const dismissFailedJob = async (job: Job) => {
    const key = `job:${job.id}`;
    setDismissing((current) => ({ ...current, [key]: true }));
    try {
      await api.delete(`/jobs/${job.id}`);
      toast.push("Сообщение о задаче удалено");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDismissing((current) => ({ ...current, [key]: false }));
    }
  };

  const onImported = (result: ImportResult) => {
    void result;
    void load();
  };

  if (loading && !data) {
    return (
      <div className="page">
        <LoadingBlock label="Собираем сводку по тайтлам…" />
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="page">
        <ErrorBanner message={error} onRetry={() => void load()} />
      </div>
    );
  }

  const dashboard = data;
  if (!dashboard) return null;

  const hasSeries = dashboard.stats.series > 0;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Главная</span>
          <h1>Обзор</h1>
          <p>Что вышло на официальных сайтах, что ждёт перевода и что пора выкладывать.</p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={() => setImportOpen(true)}>
            <Icon name="import" size={16} />
            Импорт «Онгоинги.txt»
          </button>
          <button type="button" className="btn btn-primary" onClick={checkAll} disabled={checkingAll || !hasSeries}>
            <Icon name={checkingAll ? "clock" : "refresh"} size={16} />
            {checkingAll ? "Ставим в очередь…" : "Проверить все"}
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      {!hasSeries ? (
        <section className="card onboarding">
          <div className="onboarding-art" aria-hidden="true">
            漫
          </div>
          <span className="eyebrow">Первый запуск</span>
          <h2>Начните с импорта «Онгоинги.txt»</h2>
          <p>
            В корне проекта уже лежит список текущих тайтлов. Импорт создаст карточки, поставит проверки официальных
            источников в очередь и подтянет главы с датами выхода. Файл при этом не изменится.
          </p>
          <div className="onboarding-actions">
            <button type="button" className="btn btn-primary btn-lg" onClick={() => setImportOpen(true)}>
              <Icon name="import" size={18} />
              Импортировать тайтлы
            </button>
            <Link to="/series?new=1" className="btn btn-lg">
              <Icon name="plus" size={17} />
              Добавить вручную
            </Link>
          </div>
          <div className="onboarding-steps">
            <div>
              <span>01</span>
              <strong>Импорт или ручное добавление</strong>
              <p>8 онгоингов с YanMaga, ComicWalker, NicoNico Manga и Magazine Pocket.</p>
            </div>
            <div>
              <span>02</span>
              <strong>Автомониторинг</strong>
              <p>Вышедшие главы, даты анонсов и оценка следующего выхода появляются сами.</p>
            </div>
            <div>
              <span>03</span>
              <strong>Четыре отметки и raw</strong>
              <p>Вышла → скачено → переведена → выложена. Галочка этапа отмечает и предыдущие.</p>
            </div>
          </div>
        </section>
      ) : (
        <>
          <section className="stats-grid" aria-label="Сводка">
            <div className="stat-card stat-ink">
              <div className="stat-top">
                <span className="stat-icon">
                  <Icon name="book" size={19} />
                </span>
                <span className="stat-label">Вышло глав</span>
              </div>
              <strong className="stat-value">{dashboard.stats.released}</strong>
              <span className="stat-note">
                {dashboard.stats.series} {dashboard.stats.series === 1 ? "тайтл" : "тайтлов"} · скачано {dashboard.stats.downloaded ?? 0} · отслеживается {dashboard.stats.tracked}
              </span>
            </div>
            <div className="stat-card stat-accent">
              <div className="stat-top">
                <span className="stat-icon">
                  <Icon name="clock" size={19} />
                </span>
                <span className="stat-label">Ждут перевода</span>
              </div>
              <strong className="stat-value">{dashboard.stats.awaiting_translation}</strong>
              <span className="stat-note">вышли, но ещё не отмечены переведёнными</span>
            </div>
            <div className="stat-card stat-blue">
              <div className="stat-top">
                <span className="stat-icon">
                  <Icon name="spark" size={19} />
                </span>
                <span className="stat-label">Ждут выкладки</span>
              </div>
              <strong className="stat-value">{dashboard.stats.awaiting_publish}</strong>
              <span className="stat-note">переведены, но ещё не выложены</span>
            </div>
            <div className="stat-card stat-green">
              <div className="stat-top">
                <span className="stat-icon">
                  <Icon name="check" size={19} />
                </span>
                <span className="stat-label">Выложено</span>
              </div>
              <strong className="stat-value">{dashboard.stats.published}</strong>
              <span className="stat-note">
                переведено всего: {dashboard.stats.translated}
                {dashboard.stats.translated > 0
                  ? ` · ${Math.round((dashboard.stats.published / dashboard.stats.translated) * 100)}% выложено`
                  : ""}
              </span>
            </div>
          </section>

          {dashboard.active_jobs.length > 0 ? (
            <section className="card active-jobs-card">
              <div className="card-head">
                <div>
                  <h2>Сейчас в работе</h2>
                  <p>Проверки и скачивания выполняются в фоне. Можно продолжать отмечать главы.</p>
                </div>
                <Link to="/jobs" className="text-link">
                  Все задачи <Icon name="chevronRight" size={15} />
                </Link>
              </div>
              <div className="jobs-list">
                {dashboard.active_jobs.map((job) => (
                  <JobRow key={job.id} job={job} onRetry={retryJob} retrying={Boolean(retryingJobs[job.id])} />
                ))}
              </div>
            </section>
          ) : null}

          {dashboard.problems.length > 0 || dashboard.failed_jobs.length > 0 ? (
            <section className="card problem-card">
              <div className="problem-head">
                <span className="problem-icon">
                  <Icon name="alert" size={20} />
                </span>
                <div>
                  <h2>Требует внимания</h2>
                  <p>Мониторинг или скачивание завершились с ошибкой — данные при этом сохранены.</p>
                </div>
              </div>
              <div className="problem-list">
                {dashboard.problems.map((series) => (
                  <div key={`problem-${series.id}`} className="problem-line">
                    <div>
                      <strong>{series.title_ru || series.title_original}</strong>
                      <span className="problem-text">{truncate(series.last_check_error || "Ошибка проверки источника", 220)}</span>
                    </div>
                    <div className="problem-actions">
                      <Link to={`/series/${series.id}`} className="btn btn-sm">
                        Открыть тайтл
                      </Link>
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        onClick={() => dismissProblem(series)}
                        disabled={Boolean(dismissing[`problem:${series.id}`])}
                        title="Удалить только это сообщение"
                      >
                        <Icon name="x" size={14} />
                        Удалить
                      </button>
                    </div>
                  </div>
                ))}
                {dashboard.failed_jobs.map((job) => (
                  <div key={`failed-${job.id}`} className="problem-line">
                    <div>
                      <strong>
                        {JOB_TYPE_NAMES[job.type] || job.type}
                        {job.series_title ? ` · ${job.series_title}` : ""}
                        {job.chapter_label ? ` · ${job.chapter_label}` : ""}
                      </strong>
                      <span className="problem-text">{truncate(job.error || "Задача завершилась с ошибкой", 220)}</span>
                    </div>
                    <div className="problem-actions">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => retryJob(job)}
                        disabled={Boolean(retryingJobs[job.id]) || job.chapter_id === null && job.type === "download_chapter"}
                      >
                        <Icon name="retry" size={14} />
                        Повторить
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        onClick={() => dismissFailedJob(job)}
                        disabled={Boolean(dismissing[`job:${job.id}`])}
                        title="Удалить только это сообщение"
                      >
                        <Icon name="x" size={14} />
                        Удалить
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          <div className="dash-grid">
            <section className="card queue-card">
              <div className="card-head">
                <div>
                  <h2>
                    Ждут перевода
                    <span className="count-chip count-accent">{dashboard.stats.awaiting_translation}</span>
                  </h2>
                  <p>Вышли на сайте — отметьте, когда перевод готов.</p>
                </div>
              </div>
              {dashboard.awaiting_translation.length === 0 ? (
                <div className="card-empty">
                  <Icon name="check" size={20} />
                  <span>Все вышедшие главы уже отмечены переведёнными.</span>
                </div>
              ) : (
                <div className="queue-list">
                  {dashboard.awaiting_translation.slice(0, 8).map((task) => (
                    <div key={task.id} className="queue-item">
                      {taskHeading(task)}
                      <div className="queue-side">
                        <span className="queue-date" title={task.released_at ? fmtDate(task.released_at) : ""}>
                          {task.released_at ? fmtDateShort(task.released_at) : "без даты"}
                        </span>
                        <button
                          type="button"
                          className="btn btn-sm btn-soft-accent"
                          onClick={() => markChapter(task, "translated")}
                          disabled={Boolean(pendingChapters[task.id])}
                        >
                          <Icon name="check" size={14} />
                          Переведена
                        </button>
                      </div>
                    </div>
                  ))}
                  {dashboard.awaiting_translation.length > 8 ? (
                    <div className="queue-more">
                      Ещё {dashboard.awaiting_translation.length - 8} — откройте тайтл, чтобы отметить все.
                    </div>
                  ) : null}
                </div>
              )}
            </section>

            <section className="card queue-card">
              <div className="card-head">
                <div>
                  <h2>
                    Ждут выкладки
                    <span className="count-chip count-blue">{dashboard.stats.awaiting_publish}</span>
                  </h2>
                  <p>Перевод готов — осталось выложить на ресурсы.</p>
                </div>
              </div>
              {dashboard.awaiting_publish.length === 0 ? (
                <div className="card-empty">
                  <Icon name="check" size={20} />
                  <span>Нет переведённых глав, ожидающих выкладки.</span>
                </div>
              ) : (
                <div className="queue-list">
                  {dashboard.awaiting_publish.slice(0, 8).map((task) => (
                    <div key={task.id} className="queue-item">
                      {taskHeading(task)}
                      <div className="queue-side">
                        <span className="queue-date" title={task.translated_at ? fmtDate(task.translated_at) : ""}>
                          переведена {task.translated_at ? fmtDateShort(task.translated_at) : ""}
                        </span>
                        <button
                          type="button"
                          className="btn btn-sm btn-soft-green"
                          onClick={() => markChapter(task, "published")}
                          disabled={Boolean(pendingChapters[task.id])}
                        >
                          <Icon name="check" size={14} />
                          Выложена
                        </button>
                      </div>
                    </div>
                  ))}
                  {dashboard.awaiting_publish.length > 8 ? (
                    <div className="queue-more">
                      Ещё {dashboard.awaiting_publish.length - 8} — откройте тайтл, чтобы отметить все.
                    </div>
                  ) : null}
                </div>
              )}
            </section>
          </div>

          <div className="dash-grid dash-grid-bottom">
            <section className="card upcoming-card">
              <div className="card-head">
                <div>
                  <h2>Когда ждать следующую</h2>
                  <p>Анонсы сайтов и оценка по интервалам прошлых выходов. Для завершённых тайтлов прогноз не строится.</p>
                </div>
                <span className="legend-note">прогноз — не гарантия даты</span>
              </div>
              {dashboard.upcoming.length === 0 ? (
                <div className="card-empty card-empty-column">
                  <Icon name="calendar" size={22} />
                  <span>Дат пока нет. Проверьте источники или укажите дату следующей главы в карточке тайтла вручную.</span>
                </div>
              ) : (
                <div className="upcoming-list">
                  {dashboard.upcoming.map(({ series, next_release }) => {
                    const wait = daysUntil(next_release.date);
                    return (
                      <Link key={series.id} to={`/series/${series.id}`} className="upcoming-row">
                        <div className={`date-tile ${wait.days <= 1 ? "is-soon" : ""}`}>
                          <strong>{fmtDateShort(next_release.date).replace(".", "")}</strong>
                          <span>{wait.days === 0 ? "сегодня" : wait.days === 1 ? "завтра" : wait.label.replace("через ", "")}</span>
                        </div>
                        <div className="upcoming-info">
                          <div className="upcoming-title-line">
                            <strong>{series.title_ru || series.title_original}</strong>
                            <PlatformBadge platform={series.platform} name={series.platform_name} />
                          </div>
                          <span className="upcoming-sub" lang={!series.title_ru ? "ja" : undefined}>
                            {series.title_ru ? series.title_original : series.update_schedule || "Онгоинг"}
                          </span>
                          <div className="upcoming-meta">
                            <span className={`source-chip source-${next_release.source}`}>
                              {nextReleaseSourceLabel(next_release.source)}
                            </span>
                            {next_release.source === "forecast" && next_release.range_start && next_release.range_end ? (
                              <span className="muted">
                                окно {fmtDateShort(next_release.range_start)} — {fmtDateShort(next_release.range_end)}
                              </span>
                            ) : null}
                            {next_release.note ? <span className="muted clamp-1">{next_release.note}</span> : null}
                          </div>
                        </div>
                        <Icon name="chevronRight" size={17} className="row-chevron" />
                      </Link>
                    );
                  })}
                </div>
              )}
            </section>

            <section className="card recent-card">
              <div className="card-head">
                <div>
                  <h2>Недавно вышли</h2>
                  <p>Последние вышедшие главы по дате публикации.</p>
                </div>
              </div>
              {dashboard.recent_releases.length === 0 ? (
                <div className="card-empty">
                  <span>Глав пока нет — запустите проверку источников.</span>
                </div>
              ) : (
                <div className="recent-list">
                  {dashboard.recent_releases.map((task) => (
                    <Link key={task.id} to={`/series/${task.series_id}?chapter=${task.id}`} className="recent-row">
                      <span className="recent-date">{task.released_at ? fmtDateShort(task.released_at) : "—"}</span>
                      <div className="recent-info">
                        <strong>{task.series_title}</strong>
                        <span>
                          <span className="chapter-badge chapter-badge-small">{chapterNumberBadge(task.number)}</span>
                          {task.label}
                        </span>
                      </div>
                      <div className="recent-status" aria-label="Статусы главы">
                        <span className={`mini-dot ${task.downloaded ? "on-amber" : ""}`} title="Скачено" />
                        <span className={`mini-dot ${task.translated ? "on-blue" : ""}`} title="Переведена" />
                        <span className={`mini-dot ${task.published ? "on-green" : ""}`} title="Выложена" />
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}

      <ImportModal open={importOpen} onClose={() => setImportOpen(false)} onImported={onImported} />
    </div>
  );
}
