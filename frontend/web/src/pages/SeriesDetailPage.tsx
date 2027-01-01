import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { ChapterFormModal } from "../components/ChapterFormModal";
import { Icon } from "../components/Icon";
import { SeriesFormModal } from "../components/SeriesFormModal";
import { SeriesMetaModal } from "../components/SeriesMetaModal";
import {
  ConfirmDialog,
  EmptyState,
  ErrorBanner,
  LoadingBlock,
  Modal,
  PlatformBadge,
  ProgressBar,
  useToast,
} from "../components/ui";
import {
  ACCESS_NAMES,
  JOB_STATUS_NAMES,
  SERIES_STATUS_NAMES,
  chapterNumberBadge,
  daysUntil,
  fmtDate,
  fmtDateShort,
  fmtDateTime,
  libSiteLabel,
  nextReleaseSourceLabel,
  relativeTime,
  truncate,
} from "../format";
import type { Chapter, Job, LibraryVolumeInfo, SeriesDetail } from "../types";
import { SeriesCover } from "./SeriesListPage";

const ACTIVE_JOB = (job: Job) => job.status === "queued" || job.status === "running";

type MilestoneField = "released" | "downloaded" | "translated" | "published";

const MILESTONE_TITLES: Record<MilestoneField, string> = {
  released: "Вышла",
  downloaded: "Скачено",
  translated: "Переведена",
  published: "Выложена",
};

function milestoneDate(chapter: Chapter, field: MilestoneField): string | null {
  if (field === "released") return chapter.released_at;
  if (field === "downloaded") return chapter.downloaded_at;
  if (field === "translated") return chapter.translated_at;
  return chapter.published_at;
}

function MilestoneButton({
  field,
  chapter,
  pending,
  onToggle,
}: {
  field: MilestoneField;
  chapter: Chapter;
  pending: boolean;
  onToggle: (chapter: Chapter, field: MilestoneField) => void;
}) {
  const done = Boolean(chapter[field]);
  const dateValue = milestoneDate(chapter, field);
  const title = MILESTONE_TITLES[field];
  const hint =
    field === "released"
      ? "Глава вышла на официальном сайте"
      : field === "downloaded"
        ? "Сырые страницы главы скачаны"
        : field === "translated"
          ? "Перевод готов"
          : chapter.published_note
            ? `Выложена: ${chapter.published_note}`
            : "Глава выложена на ресурсы";
  return (
    <button
      type="button"
      className={`milestone m-${field} ${done ? "is-done" : ""} ${pending ? "is-pending" : ""}`}
      aria-pressed={done}
      title={hint}
      disabled={pending}
      onClick={() => onToggle(chapter, field)}
    >
      <span className="milestone-box">{done ? <Icon name="check" size={13} /> : null}</span>
      <span className="milestone-text">
        <strong>{title}</strong>
        <small>{done ? (dateValue ? fmtDateShort(dateValue) : "отмечено") : "отметить"}</small>
      </span>
    </button>
  );
}

export function SeriesDetailPage() {
  const { id } = useParams();
  const seriesId = Number(id);
  const navigate = useNavigate();
  const toast = useToast();
  const [searchParams] = useSearchParams();
  const highlightId = Number(searchParams.get("chapter")) || null;

  const [series, setSeries] = useState<SeriesDetail | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editOpen, setEditOpen] = useState(false);
  const [chapterModalOpen, setChapterModalOpen] = useState(false);
  const [editingChapter, setEditingChapter] = useState<Chapter | null>(null);
  const [deleteSeriesOpen, setDeleteSeriesOpen] = useState(false);
  const [deletingSeries, setDeletingSeries] = useState(false);
  const [deletingChapter, setDeletingChapter] = useState<Chapter | null>(null);
  const [deletingChapterBusy, setDeletingChapterBusy] = useState(false);
  const [redownloadChapter, setRedownloadChapter] = useState<Chapter | null>(null);
  const [pending, setPending] = useState<Record<string, boolean>>({});
  const [checkRequesting, setCheckRequesting] = useState(false);
  const [highlight, setHighlight] = useState<number | null>(null);
  const [attachChapter, setAttachChapter] = useState<Chapter | null>(null);
  const [attachPath, setAttachPath] = useState("");
  const [attaching, setAttaching] = useState(false);
  const [volumes, setVolumes] = useState<LibraryVolumeInfo[]>([]);
  const [metaOpen, setMetaOpen] = useState(false);
  const [volumeModalOpen, setVolumeModalOpen] = useState(false);
  const [volumePath, setVolumePath] = useState("");
  const [volumeNumber, setVolumeNumber] = useState("");
  const [volumeLabel, setVolumeLabel] = useState("");
  const [volumeImporting, setVolumeImporting] = useState(false);
  const [deletingVolume, setDeletingVolume] = useState<LibraryVolumeInfo | null>(null);
  const [deletingVolumeBusy, setDeletingVolumeBusy] = useState(false);
  const [ensuringChapter, setEnsuringChapter] = useState<number | null>(null);
  const [coverUploading, setCoverUploading] = useState(false);

  const load = useCallback(
    async (silent = false) => {
      if (!Number.isFinite(seriesId)) {
        setError("Некорректная ссылка на тайтл");
        setLoading(false);
        return;
      }
      if (!silent) setLoading(true);
      try {
        const [detail, allJobs, volumeResponse] = await Promise.all([
          api.get<SeriesDetail>(`/series/${seriesId}`),
          api.get<Job[]>("/jobs?limit=80"),
          api
            .get<{ volumes: LibraryVolumeInfo[] }>(`/volumes?series_id=${seriesId}`)
            .catch(() => ({ volumes: [] })),
        ]);
        setSeries(detail);
        setJobs(allJobs.filter((job) => job.series_id === seriesId));
        setVolumes(volumeResponse.volumes || []);
        setError(null);
      } catch (err) {
        if (!silent) setError(errorMessage(err));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [seriesId],
  );

  const openTranslation = async (chapter: Chapter) => {
    if (ensuringChapter !== null) return;
    // Открываем вкладку сразу по клику (до запроса), чтобы браузер не заблокировал popup.
    const tab = window.open("", "_blank");
    if (tab) tab.opener = null;
    setEnsuringChapter(chapter.id);
    try {
      const res = await api.post<{ translator_title_id: number; translator_chapter_id: number }>(
        `/chapters/${chapter.id}/ensure-translation`,
      );
      const url = `/translator-ui/?title=${res.translator_title_id}&chapter=${res.translator_chapter_id}`;
      if (tab && !tab.closed) {
        tab.location.href = url;
      } else {
        window.open(url, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      if (tab && !tab.closed) tab.close();
      toast.push(errorMessage(err), "error");
    } finally {
      setEnsuringChapter(null);
    }
  };

  const uploadCoverFile = async (file: File) => {
    if (!series || coverUploading) return;
    setCoverUploading(true);
    try {
      const data = new FormData();
      data.append("file", file);
      const updated = await api.upload<SeriesDetail>(`/series/${series.id}/cover`, data);
      setSeries((current) => (current ? { ...current, ...updated } : updated));
      toast.push("Обложка сохранена в папке тайтла");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCoverUploading(false);
    }
  };

  const downloadAllRaw = async () => {
    if (!series || pending["download-all-raw"]) return;
    setPending((current) => ({ ...current, "download-all-raw": true }));
    try {
      const res = await api.post<{ created: number; skipped: number }>(
        `/series/${series.id}/download-all-raw`,
      );
      toast.push(
        res.created > 0
          ? `Запущено скачивание raw: ${res.created}${res.skipped > 0 ? ` (пропущено ${res.skipped})` : ""}`
          : "Нет доступных глав для скачивания raw",
        res.created > 0 ? "success" : "info",
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setPending((current) => {
        const copy = { ...current };
        delete copy["download-all-raw"];
        return copy;
      });
    }
  };

  const toggleArchived = async () => {
    if (!series || pending.archive) return;
    const next = !series.archived;
    setPending((current) => ({ ...current, archive: true }));
    try {
      const updated = await api.patch<SeriesDetail>(`/series/${series.id}`, { archived: next });
      setSeries((current) => (current ? { ...current, ...updated } : updated));
      toast.push(next ? "Тайтл перенесён в архив" : "Тайтл возвращён из архива");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setPending((current) => {
        const copy = { ...current };
        delete copy.archive;
        return copy;
      });
    }
  };

  const importVolume = async (event: FormEvent) => {
    event.preventDefault();
    if (!volumePath.trim() || volumeImporting) return;
    setVolumeImporting(true);
    try {
      await api.post("/volumes/import", {
        series_id: seriesId,
        path: volumePath.trim(),
        number: volumeNumber.trim() || null,
        label: volumeLabel.trim() || null,
      });
      toast.push("Том импортирован в библиотеку серии");
      setVolumeModalOpen(false);
      setVolumePath("");
      setVolumeNumber("");
      setVolumeLabel("");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setVolumeImporting(false);
    }
  };

  useEffect(() => {
    setSeries(null);
    setJobs([]);
    void load();
  }, [load]);

  const activeJobs = useMemo(() => jobs.filter(ACTIVE_JOB), [jobs]);
  const hasActive = activeJobs.length > 0;

  useEffect(() => {
    if (!hasActive) return;
    const timer = window.setInterval(() => void load(true), 1500);
    return () => window.clearInterval(timer);
  }, [hasActive, load]);

  useEffect(() => {
    if (!series || !highlightId) return;
    const element = document.getElementById(`chapter-row-${highlightId}`);
    if (!element) return;
    element.scrollIntoView({ behavior: "smooth", block: "center" });
    setHighlight(highlightId);
    const timer = window.setTimeout(() => setHighlight(null), 2800);
    return () => window.clearTimeout(timer);
  }, [series?.id, highlightId]);

  const activeByChapter = useMemo(() => {
    const map = new Map<number, Job>();
    for (const job of [...activeJobs].reverse()) {
      if (job.chapter_id !== null) map.set(job.chapter_id, job);
    }
    return map;
  }, [activeJobs]);

  const failedByChapter = useMemo(() => {
    const map = new Map<number, Job>();
    for (const job of jobs) {
      if (job.type === "download_chapter" && job.status === "failed" && job.chapter_id !== null && !map.has(job.chapter_id)) {
        map.set(job.chapter_id, job);
      }
    }
    return map;
  }, [jobs]);

  const checkJob = activeJobs.find((job) => job.type === "check_series");

  const setBusy = (key: string, value: boolean) => {
    setPending((current) => ({ ...current, [key]: value }));
  };

  const checkSource = async () => {
    setCheckRequesting(true);
    try {
      await api.post(`/series/${seriesId}/check`);
      toast.push("Проверка источника поставлена в очередь");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setCheckRequesting(false);
    }
  };

  const toggleMilestone = async (chapter: Chapter, field: MilestoneField) => {
    const key = `${chapter.id}:${field}`;
    const nextValue = !chapter[field];
    setBusy(key, true);
    try {
      const updated = await api.patch<Chapter>(`/chapters/${chapter.id}`, { [field]: nextValue });
      setSeries((current) =>
        current ? { ...current, chapters: current.chapters.map((item) => (item.id === updated.id ? updated : item)) } : current,
      );
      const title = MILESTONE_TITLES[field];
      toast.push(
        nextValue ? `${chapter.label}: отмечено «${title}»` : `${chapter.label}: отметка «${title}» снята`,
        nextValue ? "success" : "info",
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(key, false);
    }
  };

  const startDownload = async (chapter: Chapter, overwrite = false) => {
    setBusy(`download:${chapter.id}`, true);
    try {
      await api.post(`/chapters/${chapter.id}/download`, { overwrite });
      toast.push(
        overwrite
          ? `«${chapter.label}»: перекачивание поставлено в очередь`
          : `«${chapter.label}»: скачивание в очереди, затем сразу в перевод`,
      );
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(`download:${chapter.id}`, false);
    }
  };

  const confirmRedownload = async () => {
    if (!redownloadChapter) return;
    const target = redownloadChapter;
    await startDownload(target, true);
    setRedownloadChapter(null);
  };

  const retryDownload = async (chapter: Chapter) => {
    const failedJob = failedByChapter.get(chapter.id);
    if (!failedJob) {
      await startDownload(chapter);
      return;
    }
    setBusy(`retry:${chapter.id}`, true);
    try {
      await api.post(`/jobs/${failedJob.id}/retry`);
      toast.push(`«${chapter.label}»: повторное скачивание в очереди`);
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(`retry:${chapter.id}`, false);
    }
  };

  const copyRawPath = async (chapter: Chapter) => {
    if (!chapter.raw_path) return;
    try {
      await navigator.clipboard.writeText(chapter.raw_path);
      toast.push("Путь к папке скопирован в буфер обмена", "info");
    } catch {
      toast.push(chapter.raw_path, "info");
    }
  };

  const openChapterFolder = async (chapter: Chapter) => {
    setBusy(`open:${chapter.id}`, true);
    try {
      await api.post(`/chapters/${chapter.id}/open-folder`);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(`open:${chapter.id}`, false);
    }
  };

  const confirmDeleteSeries = async () => {
    setDeletingSeries(true);
    try {
      await api.delete(`/series/${seriesId}`);
      toast.push("Тайтл удалён из трекера");
      navigate("/series");
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setDeletingSeries(false);
    }
  };

  const confirmDeleteVolume = async () => {
    if (!deletingVolume) return;
    setDeletingVolumeBusy(true);
    try {
      await api.delete(`/volumes/${deletingVolume.volume_id}`);
      toast.push(`Том «${deletingVolume.label}» удалён`);
      setDeletingVolume(null);
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDeletingVolumeBusy(false);
    }
  };

  const confirmDeleteChapter = async () => {
    if (!deletingChapter) return;
    setDeletingChapterBusy(true);
    try {
      await api.delete(`/chapters/${deletingChapter.id}`);
      toast.push("Глава удалена");
      setDeletingChapter(null);
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDeletingChapterBusy(false);
    }
  };

  const submitAttachRaw = async (event: FormEvent) => {
    event.preventDefault();
    if (!attachChapter || !attachPath.trim()) return;
    setAttaching(true);
    try {
      await api.post<Chapter>(`/chapters/${attachChapter.id}/attach-raw`, {
        path: attachPath.trim(),
      });
      toast.push("Папка привязана и глава подключена к переводу");
      setAttachChapter(null);
      setAttachPath("");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setAttaching(false);
    }
  };

  if (loading && !series) {
    return (
      <div className="page">
        <LoadingBlock label="Открываем карточку тайтла…" />
      </div>
    );
  }

  if ((error && !series) || (!loading && !series)) {
    return (
      <div className="page">
        <Link to="/series" className="back-link">
          <Icon name="chevronLeft" size={16} /> Все тайтлы
        </Link>
        <ErrorBanner message={error || "Тайтл не найден"} onRetry={() => void load()} />
      </div>
    );
  }

  if (!series) return null;

  const title = series.title_ru || series.title_original;
  const next = series.next_release;
  const chapters = series.chapters;
  const downloadedPercent = series.chapters_released > 0 ? (series.chapters_downloaded / series.chapters_released) * 100 : 0;
  const translatedPercent = series.chapters_released > 0 ? (series.chapters_translated / series.chapters_released) * 100 : 0;
  const publishedPercent = series.chapters_translated > 0 ? (series.chapters_published / series.chapters_translated) * 100 : 0;
  const downloadSupported = series.platform !== "other";
  const nextWait = next ? daysUntil(next.date) : null;
  const checkInProgress = Boolean(checkJob) || checkRequesting;

  const toggleAutoDownload = async () => {
    if (!series || pending["auto-download"]) return;
    const next = !series.auto_download_new;
    setPending((prev) => ({ ...prev, "auto-download": true }));
    try {
      const updated = await api.patch<SeriesDetail>(`/series/${series.id}`, {
        auto_download_new: next,
      });
      setSeries((prev) => (prev ? { ...prev, ...updated } : updated));
      toast.push(next ? "Автоскачивание новых бесплатных глав включено" : "Автоскачивание выключено");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setPending((prev) => {
        const copy = { ...prev };
        delete copy["auto-download"];
        return copy;
      });
    }
  };

  return (
    <div className="page">
      <Link to="/series" className="back-link">
        <Icon name="chevronLeft" size={16} /> Все тайтлы
      </Link>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      <section className="series-hero">
        <SeriesCover series={series} size="lg" />
        <div className="series-hero-main">
          <div className="series-hero-badges">
            <PlatformBadge platform={series.platform} name={series.platform_name} />
            <span className="status-chip chip-muted">{SERIES_STATUS_NAMES[series.status] || series.status}</span>
            {series.archived ? <span className="status-chip chip-muted">В архиве</span> : null}
            {!series.is_tracked ? <span className="status-chip chip-muted">Не отслеживается</span> : null}
            {series.last_check_status === "error" ? (
              <span className="status-chip chip-red">
                <Icon name="alert" size={12} /> Ошибка проверки
              </span>
            ) : null}
          </div>
          <h1>{title}</h1>
          {series.title_ru ? (
            <p className="series-hero-original" lang="ja">
              {series.title_original}
            </p>
          ) : null}
          <div className="series-hero-links">
            <a href={series.source_url} target="_blank" rel="noreferrer" className="text-link">
              Официальный источник <Icon name="external" size={14} />
            </a>
            {series.alternate_source_url ? (
              <>
                <span className="meta-dot">·</span>
                <a
                  href={series.alternate_source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-link"
                  title={series.alternate_platform_name || undefined}
                >
                  Дополнительный источник
                  {series.alternate_platform_name ? ` (${series.alternate_platform_name})` : ""}{" "}
                  <Icon name="external" size={14} />
                </a>
              </>
            ) : null}
            <span className="meta-dot">·</span>
            <span className="meta-text">
              {series.last_checked_at ? `Проверен ${relativeTime(series.last_checked_at)}` : "Ещё не проверялся"}
            </span>
            {series.lib_url ? (
              <>
                <span className="meta-dot">·</span>
                <a
                  href={series.lib_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-link outside-link"
                  title={`Открыть на ${libSiteLabel(series.lib_url)}`}
                >
                  {libSiteLabel(series.lib_url)} <Icon name="external" size={14} />
                </a>
              </>
            ) : null}
            {series.shikimori_url ? (
              <>
                <span className="meta-dot">·</span>
                <a
                  href={series.shikimori_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-link outside-link"
                  title="Открыть на Shikimori"
                >
                  Shikimori <Icon name="external" size={14} />
                </a>
              </>
            ) : null}
            {series.update_schedule ? (
              <>
                <span className="meta-dot">·</span>
                <span className="meta-text">График: {series.update_schedule}</span>
              </>
            ) : null}
          </div>
          {series.description ? <p className="series-hero-description">{series.description}</p> : null}
          {series.notes ? (
            <div className="series-notes">
              <Icon name="edit" size={14} />
              <span>{series.notes}</span>
            </div>
          ) : null}
          <div className="series-hero-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={checkSource}
              disabled={checkInProgress || series.platform === "other" || !series.is_tracked}
              title={
                series.platform === "other"
                  ? "Мониторинг этой площадки не поддерживается"
                  : !series.is_tracked
                    ? "Тайтл снят с отслеживания"
                    : "Проверить официальный источник"
              }
            >
              <Icon name={checkJob ? "clock" : "refresh"} size={16} />
              {checkJob
                ? checkJob.status === "running"
                  ? "Проверяем…"
                  : "Проверка в очереди"
                : "Проверить источник"}
            </button>
            <button type="button" className="btn" onClick={() => setMetaOpen(true)}>
              <Icon name="book" size={15} />
              Справочник тайтла
            </button>
            <button type="button" className="btn" onClick={() => setEditOpen(true)}>
              <Icon name="edit" size={15} />
              Редактировать
            </button>
            <label className="btn" style={{ cursor: "pointer", gap: 7 }}>
              <Icon name="upload" size={15} />
              {coverUploading ? "Загружаем обложку…" : "Обложка с ПК"}
              <input
                type="file"
                accept="image/*"
                hidden
                disabled={coverUploading}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.currentTarget.value = "";
                  if (file) void uploadCoverFile(file);
                }}
              />
            </label>
            <button
              type="button"
              className="btn"
              onClick={() => void toggleArchived()}
              disabled={Boolean(pending.archive)}
              title={series.archived ? "Вернуть тайтл из архива" : "Перенести тайтл в архив"}
            >
              <Icon name="archive" size={15} />
              {series.archived ? "Из архива" : "В архив"}
            </button>
            <label className="btn" style={{ cursor: "pointer", gap: 8 }}>
              <input
                type="checkbox"
                checked={Boolean(series.auto_download_new)}
                onChange={() => void toggleAutoDownload()}
                disabled={Boolean(pending["auto-download"])}
              />
              <span>Качать новые бесплатные главы</span>
            </label>
            <button
              type="button"
              className="btn btn-ghost-danger"
              onClick={() => setDeleteSeriesOpen(true)}
              title="Удалить тайтл"
            >
              <Icon name="trash" size={15} />
            </button>
          </div>
        </div>
      </section>

      <section className="detail-overview">
        <div className={`card next-release-panel ${next ? `next-${next.source}` : "next-none"}`}>
          <div className="next-release-main">
            <span className="eyebrow">
              <Icon name="calendar" size={14} /> Следующая глава
            </span>
            {next ? (
              <>
                <div className="next-release-date-line">
                  <strong>{fmtDate(next.date)}</strong>
                  <span className={`source-chip source-${next.source}`}>{nextReleaseSourceLabel(next.source)}</span>
                  {nextWait && nextWait.days >= 0 ? <span className="next-wait">{nextWait.label}</span> : null}
                </div>
                {next.source === "forecast" && next.range_start && next.range_end ? (
                  <p className="next-release-note">
                    Оценка по {next.intervals_used ?? "—"} последним интервалам, обычно раз в {next.interval_days ?? "—"}{" "}
                    {(next.interval_days ?? 0) % 10 === 1 && (next.interval_days ?? 0) % 100 !== 11 ? "день" : "дней"}. Ожидаемое
                    окно: {fmtDateShort(next.range_start)} — {fmtDateShort(next.range_end)}. Это прогноз, а не анонс.
                  </p>
                ) : null}
                {next.note ? <p className="next-release-note">{next.note}</p> : null}
                {next.source !== "announced" && series.next_release_announcement ? (
                  <p className="next-release-note muted">На сайте: {series.next_release_announcement}</p>
                ) : null}
              </>
            ) : series.status === "completed" ? (
              <p className="next-release-empty">
                Тайтл завершён — следующая глава не ожидается, прогноз не строится.
              </p>
            ) : (
              <p className="next-release-empty">
                Дата пока неизвестна. Укажите её вручную в редактировании тайтла или запустите проверку — если сайт
                публикует анонс, он появится здесь автоматически.
              </p>
            )}
          </div>
          <div className="next-release-side">
            {series.update_schedule ? (
              <div>
                <span>График выхода</span>
                <strong>{series.update_schedule}</strong>
              </div>
            ) : null}
            <div>
              <span>Проверка</span>
              <strong>{series.check_interval_minutes ? `каждые ${series.check_interval_minutes} мин` : "по общим настройкам"}</strong>
            </div>
            {series.last_check_status === "error" && series.last_check_error ? (
              <div className="next-error">
                <span>Последняя ошибка</span>
                <strong title={series.last_check_error}>{truncate(series.last_check_error, 90)}</strong>
              </div>
            ) : null}
          </div>
        </div>

        <div className="card progress-panel">
          <div className="progress-panel-head">
            <div>
              <span className="eyebrow">Прогресс</span>
              <strong>
                {series.chapters_published} из {series.chapters_released} глав выложено
              </strong>
            </div>
            <span className="muted">{chapters.length} в списке</span>
          </div>
          <div className="progress-row">
            <div className="progress-row-label">
              <span>Скачано</span>
              <strong>
                {series.chapters_downloaded} / {series.chapters_released}
              </strong>
            </div>
            <ProgressBar value={downloadedPercent} tone="accent" />
          </div>
          <div className="progress-row">
            <div className="progress-row-label">
              <span>Переведено</span>
              <strong>
                {series.chapters_translated} / {series.chapters_released}
              </strong>
            </div>
            <ProgressBar value={translatedPercent} tone="blue" />
          </div>
          <div className="progress-row">
            <div className="progress-row-label">
              <span>Выложено</span>
              <strong>
                {series.chapters_published} / {series.chapters_translated}
              </strong>
            </div>
            <ProgressBar value={publishedPercent} tone="green" />
          </div>
          <div className="progress-pills">
            <span className="pill pill-accent">Ждут перевода: {series.chapters_awaiting_translation}</span>
            <span className="pill pill-blue">Ждут выкладки: {series.chapters_awaiting_publish}</span>
          </div>
        </div>
      </section>

      <section className="card chapters-card" style={{ marginBottom: 18 }}>
        <div className="card-head chapters-head">
          <div>
            <h2>
              Тома
              <span className="count-chip count-ink">{volumes.length}</span>
            </h2>
            <p>
              Целый том можно импортировать в серию, один раз сделать апскейл и чистку водяных знаков,
              а затем разбить на главы с нужными номерами.
            </p>
          </div>
          <div className="head-actions">
            <button type="button" className="btn btn-primary" onClick={() => setVolumeModalOpen(true)}>
              <Icon name="import" size={16} />
              Импортировать том
            </button>
          </div>
        </div>
        {volumes.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            Томов пока нет. Импортируйте папку с целым томом — она попадёт в{" "}
            <code>series/{series.title_ru || series.title_original}/volumes</code>.
          </p>
        ) : (
          <div className="volume-card-grid">
            {volumes.map((vol) => (
              <article key={vol.volume_id} className="volume-card">
                <div>
                  <strong>{vol.label}</strong>
                  <div className="volume-card-meta">
                    <span>{vol.pages_count} стр.</span>
                    {vol.stages.retouch?.present ? <span className="status-chip chip-green">ретушь ✓</span> : null}
                    {vol.stages.upscale?.present ? <span className="status-chip chip-green">апскейл ✓</span> : null}
                    {vol.split_completed_at ? <span className="status-chip chip-green">разбит</span> : null}
                  </div>
                </div>
                <div className="volume-card-actions">
                  <Link to={`/volumes/${vol.volume_id}`} className="btn btn-sm btn-primary">
                    <Icon name="book" size={14} /> Разбить на главы
                  </Link>
                  {vol.clean_project_id ? (
                    <Link to={`/clean?project=${vol.clean_project_id}`} className="btn btn-sm">
                      <Icon name="brush" size={14} /> Чистка
                    </Link>
                  ) : null}
                  <Link to={`/upscale?volume=${vol.volume_id}`} className="btn btn-sm">
                    <Icon name="upscale" size={14} /> Апскейл
                  </Link>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost-danger"
                    onClick={() => setDeletingVolume(vol)}
                    title="Удалить том из библиотеки и его папку"
                  >
                    <Icon name="trash" size={14} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="card chapters-card">
        <div className="card-head chapters-head">
          <div>
            <h2>
              Главы
              <span className="count-chip count-ink">{chapters.length}</span>
            </h2>
            <p>
              Отмечайте этапы прямо в таблице: галочка этапа автоматически отмечает предыдущие. Значок у номера ведёт на
              официальную страницу главы.
            </p>
          </div>
          <div className="head-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void downloadAllRaw()}
              disabled={
                !downloadSupported ||
                Boolean(pending["download-all-raw"]) ||
                chapters.filter(
                  (chapter) =>
                    chapter.raw_status !== "ready" &&
                    chapter.raw_status !== "queued" &&
                    chapter.raw_status !== "downloading" &&
                    chapter.access_status !== "locked" &&
                    chapter.access_status !== "expired",
                ).length === 0
              }
              title={
                !downloadSupported
                  ? "Скачивание raw для этой площадки не поддерживается"
                  : "Поставить в очередь скачивание raw всех доступных глав"
              }
            >
              <Icon name="download" size={16} />
              {pending["download-all-raw"] ? "Ставим в очередь…" : "Скачать все raw"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setEditingChapter(null);
                setChapterModalOpen(true);
              }}
            >
              <Icon name="plus" size={16} />
              Добавить главу
            </button>
          </div>
        </div>

        {chapters.length === 0 ? (
          <EmptyState
            icon="book"
            title="Глав пока нет"
            text={
              series.platform === "other"
                ? "Добавьте главы вручную — для этой площадки автоматический список недоступен."
                : "Запустите проверку источника: вышедшие главы появятся здесь автоматически. Можно добавить главу и вручную."
            }
            action={
              <div className="inline-actions">
                {series.platform !== "other" ? (
                  <button type="button" className="btn btn-primary" onClick={checkSource} disabled={checkInProgress}>
                    <Icon name="refresh" size={16} />
                    Проверить источник
                  </button>
                ) : null}
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setEditingChapter(null);
                    setChapterModalOpen(true);
                  }}
                >
                  <Icon name="plus" size={16} />
                  Добавить главу
                </button>
              </div>
            }
          />
        ) : (
          <div className="table-wrap">
            <table className="chapters-table">
              <thead>
                <tr>
                  <th>Глава</th>
                  <th>Вышла</th>
                  <th>Скачено</th>
                  <th>Переведена</th>
                  <th>Выложена</th>
                  <th>Raw</th>
                  <th aria-label="Действия" />
                </tr>
              </thead>
              <tbody>
                {chapters.map((chapter) => {
                  const activeJob = activeByChapter.get(chapter.id);
                  return (
                    <tr
                      key={chapter.id}
                      id={`chapter-row-${chapter.id}`}
                      className={highlight === chapter.id ? "is-highlighted" : ""}
                    >
                      <td className="col-chapter">
                        <div className="chapter-main">
                          <span className={`chapter-badge ${chapter.kind === "special" ? "is-special" : ""}`}>
                            {chapterNumberBadge(chapter.number)}
                          </span>
                          <div className="chapter-info">
                            <div className="chapter-label-line">
                              <strong>{chapter.label}</strong>
                              {chapter.official_url ? (
                                <a
                                  href={chapter.official_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="chapter-link"
                                  title="Открыть главу на официальном сайте"
                                >
                                  <Icon name="external" size={14} />
                                </a>
                              ) : null}
                              {chapter.fallback_url && chapter.fallback_url !== chapter.official_url ? (
                                <a
                                  href={chapter.fallback_url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="chapter-link"
                                  title="Открыть главу на дополнительном источнике"
                                >
                                  <Icon name="book" size={14} />
                                </a>
                              ) : null}
                            </div>
                            {chapter.title && !chapter.label.includes(chapter.title) ? (
                              <span className="chapter-sub">{chapter.title}</span>
                            ) : null}
                            {chapter.access_status === "locked" || chapter.access_status === "expired" ? (
                              <span
                                className={`access-tag access-${chapter.access_status}`}
                                title={`${ACCESS_NAMES[chapter.access_status] || chapter.access_status}. Скачать можно только главу, доступную для чтения в вашей сессии на сайте.`}
                              >
                                <Icon name="lock" size={11} />
                                {chapter.access_status === "locked" ? "платно / по билету" : "срок чтения истёк"}
                              </span>
                            ) : null}
                            {chapter.published_note ? (
                              <span className="chapter-note" title={chapter.published_note}>
                                {truncate(chapter.published_note, 80)}
                              </span>
                            ) : null}
                          </div>
                        </div>
                      </td>
                      <td>
                        <MilestoneButton
                          field="released"
                          chapter={chapter}
                          pending={Boolean(pending[`${chapter.id}:released`])}
                          onToggle={toggleMilestone}
                        />
                      </td>
                      <td>
                        <MilestoneButton
                          field="downloaded"
                          chapter={chapter}
                          pending={Boolean(pending[`${chapter.id}:downloaded`])}
                          onToggle={toggleMilestone}
                        />
                      </td>
                      <td>
                        <MilestoneButton
                          field="translated"
                          chapter={chapter}
                          pending={Boolean(pending[`${chapter.id}:translated`])}
                          onToggle={toggleMilestone}
                        />
                      </td>
                      <td>
                        <MilestoneButton
                          field="published"
                          chapter={chapter}
                          pending={Boolean(pending[`${chapter.id}:published`])}
                          onToggle={toggleMilestone}
                        />
                      </td>
                      <td className="col-raw">
                        {activeJob ? (
                          <div className="raw-active">
                            <div className="raw-active-head">
                              <span className="raw-status raw-running">
                                <span className="spinner spinner-sm" /> {JOB_STATUS_NAMES[activeJob.status] || activeJob.status}
                              </span>
                              {activeJob.status === "running" ? <b>{Math.round(activeJob.progress)}%</b> : null}
                            </div>
                            <ProgressBar value={activeJob.progress} tone="accent" compact />
                            <span className="raw-msg" title={activeJob.message || ""}>
                              {activeJob.message || "Задача в очереди"}
                            </span>
                          </div>
                        ) : chapter.raw_status === "ready" ? (
                          <div className="raw-ready">
                            <span className="raw-status raw-ok">
                              <Icon name="check" size={14} />{" "}
                              {/[\\/]upscale$/i.test(chapter.raw_path || "")
                                ? "Апскейл готов"
                                : /[\\/]retouch$/i.test(chapter.raw_path || "")
                                  ? "Ретушь готова"
                                  : "Raw готов"}
                              {chapter.raw_pages ? ` · ${chapter.raw_pages} стр.` : ""}
                            </span>
                            <span className="raw-msg" title={chapter.raw_path || ""}>
                              {chapter.raw_source === "manual" ? "папка привязана" : "скачано"}
                              {chapter.raw_downloaded_at ? ` ${fmtDateShort(chapter.raw_downloaded_at.slice(0, 10))}` : ""}
                            </span>
                            <div className="raw-actions">
                              <button
                                type="button"
                                className="btn btn-xs btn-ghost"
                                onClick={() => void openChapterFolder(chapter)}
                                disabled={Boolean(pending[`open:${chapter.id}`])}
                                title="Открыть папку главы в проводнике"
                              >
                                <Icon name="folder" size={13} /> Открыть папку
                              </button>
                              <button
                                type="button"
                                className="btn btn-xs btn-ghost"
                                onClick={() => setRedownloadChapter(chapter)}
                                disabled={Boolean(pending[`download:${chapter.id}`])}
                                title="Скачать raw заново в ту же папку главы"
                              >
                                <Icon name="retry" size={13} /> Перекачать
                              </button>
                              <button
                                type="button"
                                className="btn btn-xs btn-ghost"
                                onClick={() => copyRawPath(chapter)}
                                title={chapter.raw_path || "Путь к папке"}
                              >
                                <Icon name="copy" size={13} /> Путь
                              </button>
                              <a
                                className="btn btn-xs btn-ghost"
                                href="/clean"
                                title="Открыть студию ретуши сканов (шаг до перевода)"
                              >
                                <Icon name="brush" size={13} /> Ретушь
                              </a>
                              <Link
                                className="btn btn-xs btn-ghost"
                                to={`/stitch?folder=${encodeURIComponent(chapter.raw_path || "")}`}
                                title="Склеить разворот из двух страниц (шаг после перевода)"
                              >
                                <Icon name="stitch" size={13} /> Склейка
                              </Link>
                            </div>
                          </div>
                        ) : chapter.raw_status === "failed" ? (
                          <div className="raw-failed">
                            <span className="raw-status raw-error" title={chapter.raw_error || ""}>
                              <Icon name="alert" size={14} /> Ошибка скачивания
                            </span>
                            <span className="raw-msg error-text" title={chapter.raw_error || ""}>
                              {truncate(chapter.raw_error || "Не удалось скачать raw", 70)}
                            </span>
                            <div className="raw-actions">
                              <button
                                type="button"
                                className="btn btn-xs"
                                onClick={() => retryDownload(chapter)}
                                disabled={Boolean(pending[`retry:${chapter.id}`] || pending[`download:${chapter.id}`])}
                              >
                                <Icon name="retry" size={13} /> Повторить
                              </button>
                              <button
                                type="button"
                                className="btn btn-xs btn-ghost"
                                onClick={() => {
                                  setAttachChapter(chapter);
                                  setAttachPath(chapter.raw_path || "");
                                }}
                              >
                                <Icon name="folder" size={13} /> Привязать папку
                              </button>
                            </div>
                          </div>
                        ) : chapter.raw_status === "queued" || chapter.raw_status === "downloading" ? (
                          <div className="raw-active">
                            <span className="raw-status raw-running">
                              <span className="spinner spinner-sm" /> Подготовка…
                            </span>
                            <ProgressBar value={0} tone="accent" compact />
                          </div>
                        ) : (
                          <div className="raw-none">
                            <button
                              type="button"
                              className="btn btn-sm btn-soft-accent"
                              onClick={() => startDownload(chapter)}
                              disabled={!downloadSupported || Boolean(pending[`download:${chapter.id}`])}
                              title={
                                !downloadSupported
                                  ? "Скачивание с этой площадки пока не поддерживается"
                                  : chapter.access_status === "locked"
                                    ? "На сайте глава отмечена как платная или по билету. Скачается, только если она открыта в вашем аккаунте."
                                    : "Скачать страницы главы в папку raw"
                              }
                            >
                              <Icon name="download" size={14} />
                              {pending[`download:${chapter.id}`] ? "Ставим в очередь…" : "Скачать raw"}
                            </button>
                            {chapter.access_status === "locked" ? (
                              <span className="raw-msg" title="Скачивание возможно, только если глава доступна для чтения в вашем аккаунте">
                                на сайте платно / по билету
                              </span>
                            ) : null}
                            <button
                              type="button"
                              className="btn btn-xs btn-ghost raw-attach-link"
                              onClick={() => {
                                setAttachChapter(chapter);
                                setAttachPath("");
                              }}
                              title="Указать уже скачанную папку вручную"
                            >
                              <Icon name="folder" size={13} /> привязать папку
                            </button>
                          </div>
                        )}
                      </td>
                      <td className="col-actions">
                        <div className="row-actions">
                          <button
                            type="button"
                            className="btn btn-sm btn-soft-accent"
                            title="Открыть главу в переводе"
                            disabled={ensuringChapter === chapter.id || chapter.raw_status !== "ready"}
                            onClick={() => void openTranslation(chapter)}
                          >
                            <Icon name="translate" size={15} /> Перевод
                          </button>
                          {chapter.clean_project_id ? (
                            <Link
                              to={`/clean?project=${chapter.clean_project_id}`}
                              className="icon-btn icon-btn-sm"
                              title="Чистка сканов главы"
                            >
                              <Icon name="brush" size={15} />
                            </Link>
                          ) : null}
                          <Link
                            to={`/upscale?chapter=${chapter.id}`}
                            className="icon-btn icon-btn-sm"
                            title="Апскейл главы"
                          >
                            <Icon name="upscale" size={15} />
                          </Link>
                          <button
                            type="button"
                            className="icon-btn icon-btn-sm"
                            title="Редактировать главу"
                            onClick={() => {
                              setEditingChapter(chapter);
                              setChapterModalOpen(true);
                            }}
                          >
                            <Icon name="edit" size={15} />
                          </button>
                          <button
                            type="button"
                            className="icon-btn icon-btn-sm icon-btn-danger"
                            title="Удалить главу"
                            onClick={() => setDeletingChapter(chapter)}
                          >
                            <Icon name="trash" size={15} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="checks-history">
          <div className="checks-history-head">
            <h3>
              <Icon name="history" size={15} /> Журнал проверок
            </h3>
            <span className="muted">Последние {Math.min(series.checks.length, 6)}</span>
          </div>
          {series.checks.length === 0 ? (
            <p className="muted checks-empty">Проверок ещё не было.</p>
          ) : (
            <div className="check-runs">
              {series.checks.slice(0, 6).map((run) => (
                <div key={run.id} className={`check-run ${run.ok ? "is-ok" : "is-error"}`}>
                  <span className={`status-dot ${run.ok ? "job-succeeded" : "job-failed"}`} />
                  <span className="check-run-time" title={fmtDateTime(run.checked_at)}>
                    {fmtDateTime(run.checked_at)}
                  </span>
                  <span className="check-run-msg" title={run.message || ""}>
                    {run.message || (run.ok ? "Успешно" : "Ошибка")}
                  </span>
                  <span className="check-run-duration">{run.duration_ms !== null ? `${(run.duration_ms / 1000).toFixed(1)} с` : ""}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      <SeriesMetaModal
        open={metaOpen}
        seriesId={series.id}
        seriesTitle={title}
        onClose={() => setMetaOpen(false)}
      />

      <Modal
        open={volumeModalOpen}
        title="Импортировать том"
        subtitle={`Папка с изображениями тома будет скопирована в библиотеку серии «${title}»`}
        onClose={() => (volumeImporting ? undefined : setVolumeModalOpen(false))}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => setVolumeModalOpen(false)}
              disabled={volumeImporting}
            >
              Отмена
            </button>
            <button
              type="submit"
              form="import-volume-form"
              className="btn btn-primary"
              disabled={volumeImporting || !volumePath.trim()}
            >
              {volumeImporting ? "Импортируем…" : "Импортировать"}
            </button>
          </>
        }
      >
        <form id="import-volume-form" onSubmit={(e) => void importVolume(e)} className="form-grid">
          <label className="field span-2">
            <span>Папка с изображениями тома</span>
            <input
              value={volumePath}
              onChange={(event) => setVolumePath(event.target.value)}
              placeholder="D:\Manga\Series\Vol. 01"
              autoFocus
            />
            <small>Если в папке есть подпапки, изображения соберутся по порядку путей. Страницы копируются, оригинал не меняется.</small>
          </label>
          <label className="field">
            <span>Номер тома</span>
            <input
              value={volumeNumber}
              onChange={(event) => setVolumeNumber(event.target.value)}
              placeholder="1"
            />
          </label>
          <label className="field">
            <span>Название тома (необязательно)</span>
            <input
              value={volumeLabel}
              onChange={(event) => setVolumeLabel(event.target.value)}
              placeholder="Том 1"
            />
          </label>
        </form>
      </Modal>

      <SeriesFormModal
        open={editOpen}
        initial={series}
        onClose={() => setEditOpen(false)}
        onSaved={() => {
          setEditOpen(false);
          void load(true);
        }}
      />

      <ChapterFormModal
        open={chapterModalOpen}
        seriesId={series.id}
        initial={editingChapter}
        onClose={() => {
          setChapterModalOpen(false);
          setEditingChapter(null);
        }}
        onSaved={() => {
          setChapterModalOpen(false);
          setEditingChapter(null);
          void load(true);
        }}
      />

      <ConfirmDialog
        open={deleteSeriesOpen}
        title="Удалить тайтл?"
        message={
          <>
            Тайтл <strong>«{title}»</strong> и все его главы ({chapters.length}) будут удалены из трекера. Скачанные файлы
            в папке raw останутся на диске. Действие нельзя отменить.
          </>
        }
        confirmLabel="Удалить тайтл"
        busy={deletingSeries}
        onConfirm={confirmDeleteSeries}
        onClose={() => setDeleteSeriesOpen(false)}
      />

      <ConfirmDialog
        open={Boolean(deletingVolume)}
        title="Удалить том?"
        message={
          <>
            Том <strong>«{deletingVolume?.label || ""}»</strong> будет удалён из библиотеки вместе с папкой тома.
            Уже созданные главы останутся на месте.
          </>
        }
        confirmLabel="Удалить том"
        busy={deletingVolumeBusy}
        onConfirm={() => void confirmDeleteVolume()}
        onClose={() => setDeletingVolume(null)}
      />

      <ConfirmDialog
        open={Boolean(deletingChapter)}
        title="Удалить главу?"
        message={
          <>
            Глава <strong>«{deletingChapter?.label || ""}»</strong> будет удалена из трекера. Файлы raw на диске не
            удаляются. Если глава снова появится на сайте, мониторинг создаст её заново.
          </>
        }
        confirmLabel="Удалить главу"
        busy={deletingChapterBusy}
        onConfirm={confirmDeleteChapter}
        onClose={() => setDeletingChapter(null)}
      />

      <ConfirmDialog
        open={Boolean(redownloadChapter)}
        title="Перекачать главу?"
        message={
          <>
            Страницы raw главы <strong>«{redownloadChapter?.label || ""}»</strong> будут скачаны заново и заменят
            текущее содержимое папки raw. Отметки ретуши и апскейла для этой главы сбросятся, папка главы останется
            прежней (дубль не создаётся).
          </>
        }
        confirmLabel="Перекачать"
        busyLabel="Ставим в очередь…"
        busy={Boolean(redownloadChapter && pending[`download:${redownloadChapter.id}`])}
        onConfirm={() => void confirmRedownload()}
        onClose={() => setRedownloadChapter(null)}
      />

      <Modal
        open={Boolean(attachChapter)}
        title="Привязать папку с raw"
        subtitle={
          attachChapter
            ? `Глава «${attachChapter.label}». Папка копируется в библиотеку проекта (raw) и глава сразу подключается к переводу, исходную можно удалить вручную.`
            : undefined
        }
        onClose={() => setAttachChapter(null)}
        size="md"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setAttachChapter(null)} disabled={attaching}>
              Отмена
            </button>
            <button type="submit" form="attach-raw-form" className="btn btn-primary" disabled={attaching || !attachPath.trim()}>
              {attaching ? "Проверяем…" : "Привязать"}
            </button>
          </>
        }
      >
        <form id="attach-raw-form" onSubmit={submitAttachRaw} className="form-grid">
          <label className="field span-2">
            <span>Путь к папке с изображениями</span>
            <input
              value={attachPath}
              onChange={(event) => setAttachPath(event.target.value)}
              placeholder="D:\Manga\Series\ch12\raw"
              autoFocus
            />
            <small>
              Папка копируется в каноническое место библиотеки (raw главы), глава сразу подключается к переводу,
              исходную можно удалить вручную. Поддерживаются jpg, jpeg, png, webp, gif, avif, bmp, tif.
            </small>
          </label>
        </form>
      </Modal>
    </div>
  );
}
