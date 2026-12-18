import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import {
  EmptyState,
  ErrorBanner,
  LoadingBlock,
  Modal,
  ProgressBar,
  useToast,
} from "../components/ui";
import { chapterNumberBadge, formatBytes } from "../format";
import type {
  LibraryStageDeletePreview,
  UpscaleChapterInfo,
  UpscaleChaptersResponse,
  UpscaleDeleteResponse,
  UpscaleJob,
  UpscaleSystemInfo,
  UpscaleVolumeInfo,
  UpscaleVolumesResponse,
} from "../types";

const JOB_STATUS_LABELS: Record<string, string> = {
  queued: "В очереди",
  running: "Выполняется",
  cancelling: "Останавливается…",
  done: "Готово",
  error: "Ошибка",
  cancelled: "Остановлено",
};

const STAGE_LABELS: Record<string, string> = {
  raw: "raw",
  retouch: "ретушь",
};

function jobStatusTone(job: UpscaleJob | null | undefined): string {
  if (!job) return "chip-muted";
  if (job.status === "done") return "chip-green";
  if (job.status === "error") return "chip-red";
  if (job.status === "cancelled") return "chip-muted";
  if (job.status === "cancelling") return "chip-red";
  return "chip-blue";
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return minutes > 0 ? `${minutes} мин ${rest} с` : `${rest} с`;
}

interface DeleteDialogState {
  targetType: "chapter" | "volume";
  id: number;
  title: string;
  preview: LibraryStageDeletePreview | null;
  loading: boolean;
}

function stageDetailsText(state: UpscaleChapterInfo["stage_state"]): string {
  const details = state?.details;
  if (!details) return "";
  const parts: string[] = [];
  if (details.input_stage) {
    parts.push(`${STAGE_LABELS[String(details.input_stage)] || String(details.input_stage)} · ${details.total_pages ?? "?"} стр.`);
  }
  if (details.preset) parts.push(`профиль ${String(details.preset)} ${String(details.scale ?? "2")}× ${String(details.format ?? "png").toUpperCase()}`);
  if (details.duration_sec !== undefined) parts.push(`время ${String(details.duration_sec)} с`);
  if (details.error) parts.push(`ошибка: ${String(details.error)}`);
  return parts.join(" · ");
}

export function UpscalePage() {
  const toast = useToast();
  const [searchParams] = useSearchParams();
  const focusChapterId = Number(searchParams.get("chapter")) || null;
  const focusVolumeId = Number(searchParams.get("volume")) || null;

  const [system, setSystem] = useState<UpscaleSystemInfo | null>(null);
  const [chapters, setChapters] = useState<UpscaleChapterInfo[]>([]);
  const [volumes, setVolumes] = useState<UpscaleVolumeInfo[]>([]);
  const [viewMode, setViewMode] = useState<"chapters" | "volumes">(focusVolumeId ? "volumes" : "chapters");
  const [libraryRoot, setLibraryRoot] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"all" | "raw" | "retouch" | "upscaled" | "needs">("all");
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set());
  const [job, setJob] = useState<UpscaleJob | null>(null);
  const jobRef = useRef<UpscaleJob | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [deleteDialog, setDeleteDialog] = useState<DeleteDialogState | null>(null);
  const [bulkQueue, setBulkQueue] = useState<number[]>([]);
  const bulkQueueRef = useRef<number[]>([]);
  const chaptersRef = useRef<UpscaleChapterInfo[]>([]);
  const bulkStartingRef = useRef(false);
  const focusChapterScrolledRef = useRef<number | null>(null);
  const focusVolumeScrolledRef = useRef<number | null>(null);

  const loadChapters = useCallback(
    async (silent = false) => {
      try {
        const [response, volumeResponse] = await Promise.all([
          api.get<UpscaleChaptersResponse>("/upscale/chapters"),
          api.get<UpscaleVolumesResponse>("/upscale/volumes").catch(() => ({ library_root: "", volumes: [] })),
        ]);
        setChapters(response.chapters);
        setVolumes(volumeResponse.volumes || []);
        setLibraryRoot(response.library_root || volumeResponse.library_root);
      } catch (err) {
        if (!silent) toast.push(errorMessage(err), "error");
      }
    },
    [toast],
  );

  const loadSystem = useCallback(async () => {
    try {
      const info = await api.get<UpscaleSystemInfo>("/upscale/system");
      setSystem(info);
    } catch (err) {
      setSystem(null);
      toast.push(errorMessage(err), "error");
    }
  }, [toast]);

  const loadAll = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      } else {
        setRefreshing(true);
      }
      try {
        const [info, chapterResponse, volumeResponse, current] = await Promise.all([
          api.get<UpscaleSystemInfo>("/upscale/system"),
          api.get<UpscaleChaptersResponse>("/upscale/chapters"),
          api.get<UpscaleVolumesResponse>("/upscale/volumes").catch(() => ({ library_root: "", volumes: [] })),
          api.get<{ job: UpscaleJob | null }>("/upscale/jobs/current"),
        ]);
        setSystem(info);
        setChapters(chapterResponse.chapters);
        setVolumes(volumeResponse.volumes || []);
        setLibraryRoot(chapterResponse.library_root || volumeResponse.library_root);
        jobRef.current = current.job;
        setJob(current.job);
        setError(null);
      } catch (err) {
        if (!silent) setError(errorMessage(err));
        else toast.push(errorMessage(err), "error");
      } finally {
        if (!silent) setLoading(false);
        setRefreshing(false);
      }
    },
    [toast],
  );

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    chaptersRef.current = chapters;
  }, [chapters]);

  const startChapterById = useCallback(
    async (chapterId: number) => {
      setBusyKey(`${chapterId}:start`);
      try {
        const next = await api.post<UpscaleJob>(`/upscale/chapters/${chapterId}/start`);
        jobRef.current = next;
        setJob(next);
        await loadChapters(true);
        return true;
      } catch (err) {
        toast.push(errorMessage(err), "error");
        return false;
      } finally {
        setBusyKey(null);
      }
    },
    [loadChapters, toast],
  );

  const launchNextBulk = useCallback(async () => {
    if (bulkStartingRef.current) return;
    const nextId = bulkQueueRef.current.shift();
    if (bulkQueueRef.current.length === 0) setBulkQueue([]);
    else setBulkQueue([...bulkQueueRef.current]);
    if (nextId === undefined) {
      toast.push("Массовый апскейл неапскейленных глав завершён");
      return;
    }
    const target = chaptersRef.current.find((item) => item.chapter_id === nextId);
    if (target && (target.upscale.present || !target.can_upscale)) {
      // Главу уже обработали (или у неё нет источника) — пропускаем.
      void launchNextBulk();
      return;
    }
    bulkStartingRef.current = true;
    try {
      const ok = await startChapterById(nextId);
      if (!ok) {
        bulkQueueRef.current = [];
        setBulkQueue([]);
      }
    } finally {
      bulkStartingRef.current = false;
    }
  }, [startChapterById, toast]);

  const startBulkMissing = useCallback(() => {
    const ids = chaptersRef.current
      .filter((item) => item.can_upscale && item.needs_upscale && !item.upscale.present)
      .map((item) => item.chapter_id);
    if (ids.length === 0) {
      toast.push("Все главы с исходниками уже апскейлены", "info");
      return;
    }
    bulkQueueRef.current = ids;
    setBulkQueue(ids);
    void launchNextBulk();
  }, [launchNextBulk, toast]);

  // Опрос текущей задачи: прогресс, завершение и обновление списка глав.
  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const response = await api.get<{ job: UpscaleJob | null }>("/upscale/jobs/current");
        if (cancelled) return;
        const next = response.job;
        const previous = jobRef.current;
        if (previous && previous.id === next?.id && previous.active && next && !next.active) {
          if (next.status === "done") {
            toast.push(`Апскейл завершён: ${next.series_title} · ${next.chapter_label} (${next.total} стр.)`);
          } else if (next.status === "error") {
            toast.push(`Ошибка апскейла: ${next.error || "см. лог"}`, "error");
          } else if (next.status === "cancelled") {
            toast.push("Апскейл остановлен", "info");
          }
          void loadChapters(true);
          if (next.status === "done" && bulkQueueRef.current.length > 0) {
            void launchNextBulk();
          } else if (next.status !== "done" && bulkQueueRef.current.length > 0) {
            bulkQueueRef.current = [];
            setBulkQueue([]);
          }
        }
        jobRef.current = next;
        setJob(next);
      } catch {
        // Опрос прогресса не должен мешать работе страницы.
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [launchNextBulk, loadChapters, toast]);

  const filteredChapters = useMemo(() => {
    const term = query.trim().toLowerCase();
    return chapters.filter((chapter) => {
      if (sourceFilter === "raw" && chapter.retouch_applied) return false;
      if (sourceFilter === "retouch" && !chapter.retouch_applied) return false;
      if (sourceFilter === "upscaled" && !chapter.upscale.present) return false;
      if (sourceFilter === "needs" && !(chapter.needs_upscale && !chapter.upscale.present)) return false;
      if (!term) return true;
      return (
        chapter.series_title.toLowerCase().includes(term) ||
        chapter.label.toLowerCase().includes(term) ||
        String(chapter.number ?? "").includes(term) ||
        (chapter.chapter_uid || "").toLowerCase().includes(term)
      );
    });
  }, [chapters, query, sourceFilter]);

  const groupedChapters = useMemo(() => {
    const map = new Map<string, UpscaleChapterInfo[]>();
    for (const chapter of filteredChapters) {
      const key = chapter.series_title || "Без проекта";
      const list = map.get(key) || [];
      list.push(chapter);
      map.set(key, list);
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0], "ru"));
  }, [filteredChapters]);

  const groupedVolumes = useMemo(() => {
    const term = query.trim().toLowerCase();
    const filtered = volumes.filter((volume) => {
      if (!term) return true;
      return (
        volume.series_title.toLowerCase().includes(term) ||
        volume.label.toLowerCase().includes(term)
      );
    });
    const map = new Map<string, UpscaleVolumeInfo[]>();
    for (const volume of filtered) {
      const key = volume.series_title || "Без проекта";
      const list = map.get(key) || [];
      list.push(volume);
      map.set(key, list);
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0], "ru"));
  }, [volumes, query]);

  const toggleGroup = useCallback((title: string) => {
    setExpandedGroups((current) => {
      const next = new Set(current);
      if (next.has(title)) next.delete(title);
      else next.add(title);
      return next;
    });
  }, []);

  const currentGroupTitles = useMemo(
    () =>
      viewMode === "chapters"
        ? groupedChapters.map(([title]) => title)
        : groupedVolumes.map(([title]) => title),
    [viewMode, groupedChapters, groupedVolumes],
  );

  const allGroupsExpanded = useMemo(
    () => currentGroupTitles.length > 0 && currentGroupTitles.every((title) => expandedGroups.has(title)),
    [currentGroupTitles, expandedGroups],
  );

  const toggleAllGroups = useCallback(() => {
    setExpandedGroups((current) => {
      const next = new Set(current);
      if (allGroupsExpanded) {
        for (const title of currentGroupTitles) next.delete(title);
      } else {
        for (const title of currentGroupTitles) next.add(title);
      }
      return next;
    });
  }, [allGroupsExpanded, currentGroupTitles]);

  const focusChapterGroup = useMemo(() => {
    if (viewMode !== "chapters" || focusChapterId === null) return null;
    const match = chapters.find((chapter) => chapter.chapter_id === focusChapterId);
    return match ? match.series_title || "Без проекта" : null;
  }, [chapters, focusChapterId, viewMode]);

  const focusVolumeGroup = useMemo(() => {
    if (viewMode !== "volumes" || focusVolumeId === null) return null;
    const match = volumes.find((volume) => volume.volume_id === focusVolumeId);
    return match ? match.series_title || "Без проекта" : null;
  }, [volumes, focusVolumeId, viewMode]);

  // Раскрываем группу найденной по ссылке главы/тома.
  useEffect(() => {
    const group = focusChapterGroup || focusVolumeGroup;
    if (!group) return;
    setExpandedGroups((current) => {
      if (current.has(group)) return current;
      const next = new Set(current);
      next.add(group);
      return next;
    });
  }, [focusChapterGroup, focusVolumeGroup]);

  // При поиске/фильтре раскрываем подходящие тайтлы, чтобы не искать вручную.
  useEffect(() => {
    if (!query.trim() && sourceFilter === "all") return;
    const titles = groupedChapters.map(([title]) => title);
    setExpandedGroups((current) => {
      const next = new Set(current);
      let changed = false;
      for (const title of titles) {
        if (!next.has(title)) {
          next.add(title);
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [query, sourceFilter, groupedChapters]);

  useEffect(() => {
    if (viewMode !== "volumes" || !query.trim()) return;
    const titles = groupedVolumes.map(([title]) => title);
    setExpandedGroups((current) => {
      const next = new Set(current);
      let changed = false;
      for (const title of titles) {
        if (!next.has(title)) {
          next.add(title);
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [viewMode, query, groupedVolumes]);

  useEffect(() => {
    focusChapterScrolledRef.current = null;
    focusVolumeScrolledRef.current = null;
  }, [focusChapterId, focusVolumeId]);

  // Прокручиваем к главе/тому, открытому по ссылке «из трекера/библиотеки».
  useEffect(() => {
    if (viewMode !== "chapters" || focusChapterId === null) return;
    if (focusChapterScrolledRef.current === focusChapterId) return;
    const element = document.getElementById(`upscale-chapter-${focusChapterId}`);
    if (!element) return;
    const timer = window.setTimeout(() => {
      element.scrollIntoView({ behavior: "smooth", block: "center" });
      focusChapterScrolledRef.current = focusChapterId;
    }, 120);
    return () => window.clearTimeout(timer);
  }, [viewMode, focusChapterId, chapters, expandedGroups]);

  useEffect(() => {
    if (viewMode !== "volumes" || focusVolumeId === null) return;
    if (focusVolumeScrolledRef.current === focusVolumeId) return;
    const element = document.getElementById(`upscale-volume-${focusVolumeId}`);
    if (!element) return;
    const timer = window.setTimeout(() => {
      element.scrollIntoView({ behavior: "smooth", block: "center" });
      focusVolumeScrolledRef.current = focusVolumeId;
    }, 120);
    return () => window.clearTimeout(timer);
  }, [viewMode, focusVolumeId, volumes, expandedGroups]);

  const counts = useMemo(
    () => ({
      all: chapters.length,
      raw: chapters.filter((chapter) => !chapter.retouch_applied).length,
      retouch: chapters.filter((chapter) => chapter.retouch_applied).length,
      upscaled: chapters.filter((chapter) => chapter.upscale.present).length,
      needs: chapters.filter((chapter) => chapter.needs_upscale && !chapter.upscale.present && chapter.can_upscale).length,
    }),
    [chapters],
  );

  const startChapter = async (chapter: UpscaleChapterInfo) => {
    setBusyKey(`${chapter.chapter_id}:start`);
    try {
      const next = await api.post<UpscaleJob>(`/upscale/chapters/${chapter.chapter_id}/start`);
      jobRef.current = next;
      setJob(next);
      toast.push(`Апскейл запущен: ${chapter.series_title} · ${chapter.label}`, "info");
      await loadChapters(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusyKey(null);
    }
  };

  const startVolume = async (volume: UpscaleVolumeInfo) => {
    setBusyKey(`volume:${volume.volume_id}:start`);
    try {
      const next = await api.post<UpscaleJob>(`/upscale/volumes/${volume.volume_id}/start`);
      jobRef.current = next;
      setJob(next);
      toast.push(`Апскейл запущен: ${volume.series_title} · ${volume.label}`, "info");
      await loadChapters(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusyKey(null);
    }
  };

  const cancelJob = async (jobId: string) => {
    setBusyKey(`job:${jobId}:cancel`);
    try {
      const next = await api.post<UpscaleJob>(`/upscale/jobs/${jobId}/cancel`);
      jobRef.current = next;
      setJob(next);
      toast.push("Останавливаем апскейл…", "info");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusyKey(null);
    }
  };

  const openFolder = async (chapterId: number) => {
    setBusyKey(`${chapterId}:open`);
    try {
      await api.post<{ ok: boolean; path: string }>(`/upscale/chapters/${chapterId}/open-folder`);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusyKey(null);
    }
  };

  const openVolumeFolder = async (volumeId: number) => {
    setBusyKey(`volume:${volumeId}:open`);
    try {
      await api.post<{ ok: boolean; path: string }>(`/upscale/volumes/${volumeId}/open-folder`);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusyKey(null);
    }
  };

  const requestDelete = async (chapter: UpscaleChapterInfo) => {
    const targetId = chapter.chapter_id;
    setDeleteDialog({ targetType: "chapter", id: targetId, title: `${chapter.series_title} · ${chapter.label}`, preview: null, loading: true });
    try {
      const response = await api.post<UpscaleDeleteResponse>(`/upscale/chapters/${targetId}/delete`, {
        confirm: false,
        dry_run: true,
      });
      setDeleteDialog((current) =>
        current && current.targetType === "chapter" && current.id === targetId
          ? { ...current, preview: response.preview || null, loading: false }
          : current,
      );
    } catch (err) {
      setDeleteDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const requestDeleteVolume = async (volume: UpscaleVolumeInfo) => {
    const targetId = volume.volume_id;
    setDeleteDialog({ targetType: "volume", id: targetId, title: `${volume.series_title} · ${volume.label}`, preview: null, loading: true });
    try {
      const response = await api.post<UpscaleDeleteResponse>(`/upscale/volumes/${targetId}/delete`, {
        confirm: false,
        dry_run: true,
      });
      setDeleteDialog((current) =>
        current && current.targetType === "volume" && current.id === targetId
          ? { ...current, preview: response.preview || null, loading: false }
          : current,
      );
    } catch (err) {
      setDeleteDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmDelete = async () => {
    if (!deleteDialog) return;
    const { targetType, id } = deleteDialog;
    const url = targetType === "volume" ? `/upscale/volumes/${id}/delete` : `/upscale/chapters/${id}/delete`;
    setDeleteDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<UpscaleDeleteResponse>(url, {
        confirm: true,
      });
      const freed = response.result?.freed_bytes ?? 0;
      const files = response.result?.files ?? 0;
      toast.push(`Апскейл удалён: ${files} файлов, освобождено ${formatBytes(freed)}`);
      setDeleteDialog(null);
      await loadChapters(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setDeleteDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  if (loading && !system && chapters.length === 0) {
    return (
      <div className="page upscale-page">
        <LoadingBlock label="Проверяем бэкенд MangaJaNai и главы библиотеки…" />
      </div>
    );
  }

  if (error && !system && chapters.length === 0) {
    return (
      <div className="page upscale-page">
        <ErrorBanner message={error} onRetry={() => void loadAll()} />
      </div>
    );
  }

  const activeJob = job?.active ? job : null;
  const profileFlags = system?.profile_args?.length
    ? system.profile_args.join(" ")
    : "--no-config --preset manga --format png --scale 2 --filename %filename% --overwrite --progress lines --control stdin";

  return (
    <div className="page upscale-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Пайплайн</span>
          <h1>Апскейл</h1>
          <p>
            Увеличение страниц глав в 2× (PNG) нейросетью MangaJaNai. Результат атомарно заменяет файлы в
            <code>&lt;глава&gt;\raw</code>; факт апскейла, настройки и ошибки хранятся в метаданных и логах.
          </p>
          {libraryRoot ? (
            <div className="library-root-line" title={libraryRoot}>
              <Icon name="folder" size={15} />
              <span className="library-root-path">{libraryRoot}</span>
            </div>
          ) : null}
        </div>
        <div className="head-actions">
          <button
            type="button"
            className="btn"
            onClick={() => void loadAll(true)}
            disabled={loading || refreshing}
          >
            <Icon name="refresh" size={16} />
            {refreshing ? "Обновляем…" : "Обновить"}
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void loadAll()} /> : null}

      <section className="card upscale-system-card">
        <div className="upscale-system-head">
          <span className="stat-icon">
            <Icon name="upscale" size={20} />
          </span>
          <div className="upscale-system-title">
            <span className="eyebrow">GPU-бэкенд</span>
            <h2>MangaJaNai Converter</h2>
          </div>
          <span className={`status-chip ${system?.available ? "chip-green" : "chip-red"}`}>
            {system?.available ? `Готов${system.version ? ` · v${system.version}` : ""}` : "Не найден"}
          </span>
        </div>
        <div className="upscale-system-grid">
          <div>
            <span className="upscale-kv-label">Исполняемый файл</span>
            <code className="upscale-kv-value">{system?.exe || "не найден"}</code>
          </div>
          <div>
            <span className="upscale-kv-label">GPU</span>
            <span className="upscale-kv-value">
              {system?.device || (system?.devices?.length ? `${system.devices.length} устройств(а)` : "—")}
            </span>
          </div>
          <div>
            <span className="upscale-kv-label">Профиль</span>
            <span className="upscale-kv-value">{system?.profile?.label || "MangaJaNai · preset manga · 2× PNG"}</span>
          </div>
        </div>
        <div className="upscale-profile-flags" title="Аргументы запуска профиля по умолчанию">
          <code>{profileFlags}</code>
        </div>
        {system?.warning ? (
          <div className="upscale-system-warning">
            <Icon name="alert" size={16} />
            <span>{system.warning}</span>
          </div>
        ) : null}
        {system?.error ? (
          <div className="upscale-system-error">
            <Icon name="alert" size={16} />
            <span>{system.error}</span>
          </div>
        ) : null}
      </section>

      {job ? (
        <section className={`card progress-panel upscale-job-panel job-${job.status}`}>
          <div className="progress-panel-head">
            <div>
              <span className="eyebrow">Задача апскейла · {job.id}</span>
              <strong>
                {job.series_title} · {job.chapter_label}
              </strong>
            </div>
            <span className={`status-chip ${jobStatusTone(job)}`}>
              {JOB_STATUS_LABELS[job.status] || job.status}
            </span>
          </div>
          <ProgressBar
            value={job.progress_percent}
            tone={job.status === "done" ? "green" : job.status === "error" ? "accent" : "blue"}
          />
          <div className="progress-row-label">
            <span>
              {job.completed} из {job.total} страниц
              {job.current_file ? ` · ${job.current_file}` : ""}
            </span>
            <strong>{job.progress_percent}%</strong>
          </div>
          <div className="progress-pills">
            <span className="pill pill-blue">
              Вход: {STAGE_LABELS[job.input_stage] || job.input_stage} · {job.total} стр.
            </span>
            <span className="pill">
              {job.profile?.label || "MangaJaNai · manga · 2× PNG"}
            </span>
            <span className="pill">Прошло: {formatDuration(job.elapsed_sec)}</span>
            {job.eta_sec !== null ? <span className="pill">Осталось: ~{formatDuration(job.eta_sec)}</span> : null}
          </div>
          <div className="upscale-job-paths">
            <span title={job.input_dir}>Вход: {job.input_dir}</span>
            <span title={job.output_dir}>Выход: {job.output_dir}</span>
            {job.log_file ? <span title={job.log_file}>Лог: {job.log_file}</span> : null}
          </div>
          {job.error ? (
            <div className="upscale-job-error">
              <Icon name="alert" size={16} />
              <span>{job.error}</span>
            </div>
          ) : null}
          <div className="upscale-job-actions">
            {job.active ? (
              <button
                type="button"
                className="btn btn-danger"
                disabled={job.status === "cancelling" || busyKey === `job:${job.id}:cancel`}
                onClick={() => void cancelJob(job.id)}
              >
                <Icon name="x" size={16} />
                {job.status === "cancelling" ? "Останавливаем…" : "Остановить"}
              </button>
            ) : null}
            {job.status === "done" ? (
              <button
                type="button"
                className="btn"
                onClick={() =>
                  job.target_type === "volume" && job.volume_id != null
                    ? void openVolumeFolder(job.volume_id)
                    : void openFolder(job.chapter_id)
                }
              >
                <Icon name="folder" size={16} />
                Открыть папку
              </button>
            ) : null}
          </div>
        </section>
      ) : null}

      <div className="filter-tabs upscale-filter-tabs" role="tablist" aria-label="Что апскейлить" style={{ marginBottom: 12 }}>
        <button
          type="button"
          role="tab"
          aria-selected={viewMode === "chapters"}
          className={`filter-tab ${viewMode === "chapters" ? "is-active" : ""}`}
          onClick={() => setViewMode("chapters")}
        >
          Главы <span>{chapters.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={viewMode === "volumes"}
          className={`filter-tab ${viewMode === "volumes" ? "is-active" : ""}`}
          onClick={() => setViewMode("volumes")}
        >
          Тома <span>{volumes.length}</span>
        </button>
      </div>

      {viewMode === "chapters" ? (
      <>
      <div className="toolbar upscale-toolbar">
        <label className="search-box">
          <Icon name="search" size={17} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Поиск по тайтлу или главе…"
            aria-label="Поиск глав для апскейла"
          />
          {query ? (
            <button type="button" className="icon-btn" onClick={() => setQuery("")} aria-label="Очистить поиск">
              <Icon name="x" size={14} />
            </button>
          ) : null}
        </label>
        <div className="filter-tabs upscale-filter-tabs" role="tablist" aria-label="Фильтр глав">
          {(
            [
              ["all", "Все", counts.all],
              ["needs", "Неапскейлено", counts.needs],
              ["retouch", "С ретушью", counts.retouch],
              ["raw", "Без ретуши", counts.raw],
              ["upscaled", "Апскейл выполнен", counts.upscaled],
            ] as Array<["all" | "raw" | "retouch" | "upscaled" | "needs", string, number]>
          ).map(([value, label, count]) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={sourceFilter === value}
              className={`filter-tab ${sourceFilter === value ? "is-active" : ""}`}
              onClick={() => setSourceFilter(value)}
            >
              {label}
              <span>{count}</span>
            </button>
          ))}
        </div>
        <button
          type="button"
          className="btn btn-sm"
          disabled={currentGroupTitles.length === 0}
          onClick={toggleAllGroups}
          title={allGroupsExpanded ? "Свернуть все тайтлы" : "Развернуть все тайтлы"}
        >
          <Icon name="folder" size={15} />
          {allGroupsExpanded ? "Свернуть тайтлы" : "Развернуть тайтлы"}
        </button>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={counts.needs === 0 || Boolean(activeJob) || bulkQueue.length > 0 || busyKey !== null}
          onClick={() => void startBulkMissing()}
          title="По очереди апскейлить все главы, у которых ещё нет результата апскейла"
        >
          <Icon name="upscale" size={15} />
          {bulkQueue.length > 0 ? `В очереди: ${bulkQueue.length}` : `Апскейлить неапскейленное (${counts.needs})`}
        </button>
        <span className="toolbar-count">Показано {filteredChapters.length} из {chapters.length} глав</span>
      </div>

      {filteredChapters.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="upscale"
            title={chapters.length === 0 ? "Нет глав с исходными страницами" : "Главы не найдены"}
            text={
              chapters.length === 0
                ? "Скачайте raw или выполните чистку сканов — после этого глава появится в списке для апскейла."
                : "Измените поиск или фильтр по источнику."
            }
            action={
              chapters.length > 0 ? (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setQuery("");
                    setSourceFilter("all");
                  }}
                >
                  Сбросить фильтры
                </button>
              ) : undefined
            }
          />
        </div>
      ) : (
        <div className="upscale-chapter-list">
          {groupedChapters.map(([projectTitle, projectChapters]) => {
            const isExpanded = expandedGroups.has(projectTitle);
            return (
            <section key={projectTitle} className="upscale-project-group">
              <button
                type="button"
                className={`upscale-project-title ${isExpanded ? "is-expanded" : ""}`}
                aria-expanded={isExpanded}
                onClick={() => toggleGroup(projectTitle)}
                title={isExpanded ? "Свернуть тайтл" : "Развернуть тайтл"}
              >
                <span className="upscale-project-chevron">
                  <Icon name="chevronRight" size={14} />
                </span>
                <span className="upscale-project-name">{projectTitle}</span>
                <span className="upscale-project-count">{projectChapters.length}</span>
              </button>
              {isExpanded ? projectChapters.map((chapter) => {
            const chapterJob = activeJob && activeJob.chapter_id === chapter.chapter_id ? activeJob : null;
            const anyActive = Boolean(activeJob);
            const sourceLabel =
              chapter.retouch_applied
                ? `raw · ${chapter.input_pages} стр. · ретушь ✓`
                : chapter.input_stage === "raw"
                  ? `raw · ${chapter.input_pages} стр.`
                  : chapter.input_stage === "translation"
                    ? `исходники · ${chapter.input_pages} стр.`
                    : "нет источника";
            const formatRes = (res?: number[] | null) => (res && res.length >= 2 ? `${res[0]}×${res[1]}` : null);
            const beforeRes = formatRes(chapter.input_resolution);
            const afterRes = formatRes(chapter.upscale_resolution);
            const isFocused = focusChapterId !== null && focusChapterId === chapter.chapter_id;
            const detailsText = stageDetailsText(chapter.stage_state);
            const stateValue = chapter.stage_state?.state || "";
            return (
              <article
                key={chapter.chapter_id}
                id={`upscale-chapter-${chapter.chapter_id}`}
                className={`card upscale-chapter-card ${chapterJob ? "is-active" : ""} ${isFocused ? "is-focused" : ""}`}
              >
                <div className="upscale-chapter-main">
                  <span
                    className={`chapter-badge ${
                      chapter.kind === "special" || chapter.number === null ? "is-special" : ""
                    }`}
                  >
                    {chapterNumberBadge(chapter.number)}
                  </span>
                  <div className="upscale-chapter-info">
                    <strong>
                      {chapter.series_title} · {chapter.label}
                    </strong>
                    <div className="upscale-chapter-chips">
                      <span className={`status-chip ${chapter.retouch_applied ? "chip-green" : chapter.input_stage === "raw" || chapter.input_stage === "translation" ? "chip-blue" : "chip-muted"}`}>
                        Вход: {sourceLabel}{beforeRes ? ` · ${beforeRes}` : ""}
                      </span>
                      <span className={`status-chip ${chapter.upscale.present ? "chip-green" : "chip-muted"}`}>
                        {chapter.upscale.present
                          ? `Апскейл выполнен · ${afterRes || `${chapter.upscale.files} стр.`}`
                          : "Апскейл: нет"}
                      </span>
                      {beforeRes && afterRes && (beforeRes !== afterRes) ? (
                        <span className="status-chip chip-muted" title="Разрешение первой страницы">
                          {beforeRes} → {afterRes}
                        </span>
                      ) : null}
                      {chapter.stale ? <span className="status-chip chip-red">устарел</span> : null}
                      {stateValue === "running" || stateValue === "queued" ? (
                        <span className="status-chip chip-blue">выполняется</span>
                      ) : null}
                      {stateValue === "failed" ? <span className="status-chip chip-red">ошибка</span> : null}
                      {stateValue === "cancelled" ? <span className="status-chip chip-muted">остановлен</span> : null}
                    </div>
                    <div className="upscale-chapter-paths">
                      {chapter.input_dir ? (
                        <span title={chapter.input_dir}>Вход: {chapter.input_dir}</span>
                      ) : (
                        <span>Вход: исходные страницы ещё не готовы</span>
                      )}
                      {chapter.upscale.path ? (
                        <span title={chapter.upscale.path}>Выход: {chapter.upscale.path}</span>
                      ) : null}
                    </div>
                    {detailsText && stateValue !== "running" ? (
                      <div className="upscale-chapter-state">{detailsText}</div>
                    ) : null}
                    {chapterJob ? (
                      <div className="upscale-chapter-progress">
                        <ProgressBar value={chapterJob.progress_percent} tone="blue" compact />
                        <small>
                          {chapterJob.completed} / {chapterJob.total} стр.
                          {chapterJob.current_file ? ` · ${chapterJob.current_file}` : ""} · {chapterJob.progress_percent}%
                        </small>
                      </div>
                    ) : null}
                  </div>
                </div>
                <div className="upscale-chapter-actions">
                  {chapterJob ? (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={chapterJob.status === "cancelling" || busyKey === `job:${chapterJob.id}:cancel`}
                      onClick={() => void cancelJob(chapterJob.id)}
                    >
                      <Icon name="x" size={15} />
                      {chapterJob.status === "cancelling" ? "Останавливаем…" : "Остановить"}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={!chapter.can_upscale || anyActive || busyKey === `${chapter.chapter_id}:start`}
                      title={
                        !chapter.can_upscale
                          ? "Нет исходных страниц raw или готовой ретуши"
                          : anyActive
                            ? "Уже выполняется другая задача апскейла"
                            : "Увеличить страницы главы в 2× (PNG)"
                      }
                      onClick={() => void startChapter(chapter)}
                    >
                      <Icon name="upscale" size={15} />
                      {chapter.upscale.present ? "Апскейлить ещё раз" : "Апскейлить главу"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!chapter.folder_path || busyKey === `${chapter.chapter_id}:open`}
                    onClick={() => void openFolder(chapter.chapter_id)}
                  >
                    <Icon name="folder" size={15} />
                    Открыть папку
                  </button>
                </div>
              </article>
            );
          }) : null}
            </section>
          );
          })}
        </div>
      )}
      </>
      ) : (
        <div className="upscale-chapter-list">
          {volumes.length === 0 ? (
            <div className="card">
              <EmptyState
                icon="upscale"
                title="Нет томов с исходными страницами"
                text="Импортируйте целый том в одну из серий в разделе «Тома» — он появится здесь для апскейла одним запуском."
              />
            </div>
          ) : (
            <>
            <div className="toolbar upscale-toolbar">
              <button
                type="button"
                className="btn btn-sm"
                disabled={currentGroupTitles.length === 0}
                onClick={toggleAllGroups}
                title={allGroupsExpanded ? "Свернуть все тайтлы" : "Развернуть все тайтлы"}
              >
                <Icon name="folder" size={15} />
                {allGroupsExpanded ? "Свернуть тайтлы" : "Развернуть тайтлы"}
              </button>
              <span className="toolbar-count">
                Показано {groupedVolumes.reduce((sum, [, list]) => sum + list.length, 0)} из {volumes.length} томов
              </span>
            </div>
            {groupedVolumes.map(([projectTitle, projectVolumes]) => {
              const isExpanded = expandedGroups.has(projectTitle);
              return (
              <section key={projectTitle} className="upscale-project-group">
                <button
                  type="button"
                  className={`upscale-project-title ${isExpanded ? "is-expanded" : ""}`}
                  aria-expanded={isExpanded}
                  onClick={() => toggleGroup(projectTitle)}
                  title={isExpanded ? "Свернуть тайтл" : "Развернуть тайтл"}
                >
                  <span className="upscale-project-chevron">
                    <Icon name="chevronRight" size={14} />
                  </span>
                  <span className="upscale-project-name">{projectTitle}</span>
                  <span className="upscale-project-count">{projectVolumes.length}</span>
                </button>
                {isExpanded ? projectVolumes.map((volume) => {
                const volumeJob =
                  activeJob &&
                  activeJob.target_type === "volume" &&
                  activeJob.volume_id === volume.volume_id
                    ? activeJob
                    : null;
                const anyActive = Boolean(activeJob);
                const isFocused = focusVolumeId !== null && focusVolumeId === volume.volume_id;
                const sourceLabel =
                  volume.retouch_applied
                    ? `raw · ${volume.input_pages} стр. · ретушь ✓`
                    : volume.input_stage === "raw"
                      ? `raw · ${volume.input_pages} стр.`
                      : volume.input_stage === "translation"
                        ? `исходники · ${volume.input_pages} стр.`
                        : "нет источника";
                const formatRes = (res?: number[] | null) => (res && res.length >= 2 ? `${res[0]}×${res[1]}` : null);
                const beforeRes = formatRes(volume.input_resolution);
                const afterRes = formatRes(volume.upscale_resolution);
                return (
                  <article
                    key={volume.volume_id}
                    id={`upscale-volume-${volume.volume_id}`}
                    className={`card upscale-chapter-card ${volumeJob ? "is-active" : ""} ${isFocused ? "is-focused" : ""}`}
                  >
                    <div className="upscale-chapter-main">
                      <span className="chapter-badge">{volume.number ?? "Т"}</span>
                      <div className="upscale-chapter-info">
                        <strong>
                          {volume.series_title} · {volume.label}
                        </strong>
                        <div className="upscale-chapter-chips">
                          <span className={`status-chip ${volume.retouch_applied ? "chip-green" : volume.input_stage === "raw" || volume.input_stage === "translation" ? "chip-blue" : "chip-muted"}`}>
                            Вход: {sourceLabel}{beforeRes ? ` · ${beforeRes}` : ""}
                          </span>
                          <span className={`status-chip ${volume.upscale.present ? "chip-green" : "chip-muted"}`}>
                            {volume.upscale.present
                              ? `Апскейл выполнен · ${afterRes || `${volume.upscale.files} стр.`}`
                              : "Апскейл: нет"}
                          </span>
                          {beforeRes && afterRes ? (
                            <span className="status-chip chip-muted">{beforeRes} → {afterRes}</span>
                          ) : null}
                        </div>
                        {volumeJob ? (
                          <div className="upscale-chapter-progress">
                            <ProgressBar value={volumeJob.progress_percent} tone="blue" compact />
                            <small>
                              {volumeJob.completed} / {volumeJob.total} стр. · {volumeJob.progress_percent}%
                            </small>
                          </div>
                        ) : null}
                      </div>
                    </div>
                    <div className="upscale-chapter-actions">
                      {volumeJob ? (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={volumeJob.status === "cancelling"}
                          onClick={() => void cancelJob(volumeJob.id)}
                        >
                          <Icon name="x" size={15} /> Остановить
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={!volume.can_upscale || anyActive || busyKey === `volume:${volume.volume_id}:start`}
                          onClick={() => void startVolume(volume)}
                        >
                          <Icon name="upscale" size={15} /> {volume.upscale.present ? "Апскейлить ещё раз" : "Апскейлить том"}
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={!volume.folder_path || busyKey === `volume:${volume.volume_id}:open`}
                        onClick={() => void openVolumeFolder(volume.volume_id)}
                      >
                        <Icon name="folder" size={15} /> Открыть папку
                      </button>
                    </div>
                  </article>
                );
              }) : null}
              </section>
              );
            })}
            </>
          )}
        </div>
      )}

      <Modal
        open={deleteDialog !== null}
        title={deleteDialog?.targetType === "volume" ? "Удалить апскейл тома" : "Удалить апскейл главы"}
        subtitle={deleteDialog ? deleteDialog.title : undefined}
        onClose={deleteDialog?.loading ? () => undefined : () => setDeleteDialog(null)}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => setDeleteDialog(null)}
              disabled={deleteDialog?.loading}
            >
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmDelete()}
              disabled={Boolean(deleteDialog?.loading) || !deleteDialog?.preview}
            >
              {deleteDialog?.loading ? "Удаляем…" : "Удалить безвозвратно"}
            </button>
          </>
        }
      >
        {deleteDialog?.loading && !deleteDialog.preview ? (
          <LoadingBlock label="Проверяем объём этапа upscale…" />
        ) : deleteDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Файлов</span>
                <strong>{deleteDialog.preview.files}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(deleteDialog.preview.bytes)}</strong>
              </div>
              <div>
                <span>Статус</span>
                <strong>{deleteDialog.preview.removed ? "будет удалено" : "этап отсутствует"}</strong>
              </div>
            </div>
            {deleteDialog.preview.path ? (
              <div className="library-delete-path">{deleteDialog.preview.path}</div>
            ) : null}
            {deleteDialog.preview.warnings.length > 0 ? (
              <ul className="library-warning-list">
                {deleteDialog.preview.warnings.map((warning, index) => (
                  <li key={index}>
                    <Icon name="alert" size={15} />
                    <span>{warning}</span>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
