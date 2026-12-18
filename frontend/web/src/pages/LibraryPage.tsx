import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, ErrorBanner, LoadingBlock, Modal, useToast } from "../components/ui";
import { chapterNumberBadge, fmtDateTime, formatBytes } from "../format";
import type {
  LibraryCacheCleanPreview,
  LibraryChapterInfo,
  LibraryGarbageItem,
  LibraryGarbageReport,
  LibrarySeriesStageDeletePreview,
  LibraryStageDeletePreview,
  LibraryStageInfo,
  LibraryTrashOverview,
  LibraryTree,
} from "../types";

// Канонические этапы главы на одном уровне с raw: clean и translated.
// Склейка разворотов — замена страниц в рабочем комплекте.
const MAIN_STAGES = ["raw", "translation_clean", "translation_translated"] as const;
const ALL_STAGES = [
  "raw",
  "translation_clean",
  "translation_translated",
  "final",
] as const;

const STAGE_NAMES: Record<string, string> = {
  raw: "raw",
  retouch: "Ретушь",
  upscale: "Апскейл",
  translation_clean: "clean",
  translation_translated: "translated",
  final: "final",
};

const STAGE_TITLES: Record<string, string> = {
  raw: "Рабочие исходники (raw)",
  translation_clean: "Клин текста (clean)",
  translation_translated: "Запечённые страницы (translated)",
  final: "Готовые развороты (final, legacy)",
};

const GARBAGE_TYPE_NAMES: Record<string, string> = {
  tmp: "Временные файлы",
  orphan_series: "Папка без серии",
  orphan_chapter: "Папка без главы",
  unexpected_file: "Посторонний файл",
  empty_dir: "Пустая папка",
};

const GARBAGE_TYPE_TONES: Record<string, string> = {
  tmp: "chip-muted",
  orphan_series: "chip-red",
  orphan_chapter: "chip-red",
  unexpected_file: "chip-green",
  empty_dir: "chip-muted",
};

type LibraryTab = "stages" | "garbage";
type ViewFilter = "all" | "files" | "issues";

interface StageDeleteDialog {
  chapterId: number;
  chapterTitle: string;
  stage: string;
  preview: LibraryStageDeletePreview | null;
  loading: boolean;
  confirmLegacy: boolean;
}

interface SeriesStageDeleteDialog {
  seriesId: number;
  seriesTitle: string;
  stage: "raw" | "clean";
  preview: LibrarySeriesStageDeletePreview | null;
  loading: boolean;
}

interface CacheDialog {
  title: string;
  target: "thumbs" | "tmp";
  chapterId: number | null;
  preview: LibraryCacheCleanPreview | null;
  loading: boolean;
}

interface TrashDialog {
  preview: LibraryTrashOverview | null;
  loading: boolean;
}

interface GarbagePreview {
  items: Array<LibraryGarbageItem & { deleted?: boolean; trashed_path?: string | null }>;
  total_items: number;
  total_bytes: number;
  freed_bytes: number;
  trashed_bytes?: number;
  to_trash?: boolean;
}

interface GarbageDialog {
  preview: GarbagePreview | null;
  loading: boolean;
}

function stageStatusText(info: LibraryStageInfo | undefined): string {
  if (!info) return "нет";
  if (info.status === "stale") return "устарел";
  if (info.status === "upstream_missing") return "нет источника";
  if (info.status === "running") return "выполняется";
  if (info.status === "queued") return "в очереди";
  if (info.status === "failed") return "ошибка";
  if (info.present) return "готово";
  if (info.exists) return "есть";
  if (info.status && ["downloading", "pending"].includes(info.status)) {
    return info.status;
  }
  return "нет";
}

function stageStatusClass(info: LibraryStageInfo | undefined): string {
  if (!info) return "is-empty";
  if (info.status === "stale") return "is-stale";
  if (info.status === "upstream_missing") return "is-missing";
  if (info.status === "failed") return "is-missing";
  if (info.status === "running" || info.status === "queued") return "is-present";
  if (info.present || info.exists) return "is-present";
  return "is-empty";
}

function chipClass(info: LibraryStageInfo | undefined): string {
  if (!info) return "is-empty";
  if (info.status === "stale") return "is-stale";
  if (info.status === "upstream_missing") return "is-missing";
  if (info.present) return "is-present";
  return "is-empty";
}

function chipMeta(info: LibraryStageInfo | undefined): string {
  if (!info) return "—";
  if (!info.present) {
    if (info.status === "stale") return "устарел";
    if (info.status === "upstream_missing") return "нет источника";
    return "—";
  }
  if (info.status === "stale") return `${info.files} ф · устарел`;
  if (info.status === "upstream_missing") return `${info.files} ф · нет источника`;
  return `${info.files} ф · ${formatBytes(info.bytes)}`;
}

function StageChip({
  stage,
  info,
}: {
  stage: string;
  info: LibraryStageInfo | undefined;
}) {
  const title = `${STAGE_TITLES[stage] || stage}: ${stageStatusText(info)}, файлов ${info?.files ?? 0}, ${formatBytes(
    info?.bytes ?? 0,
  )}${info?.path ? `\n${info.path}` : ""}`;
  return (
    <span className={`stage-chip ${chipClass(info)}`} title={title}>
      <span className="stage-chip-name">{STAGE_NAMES[stage] || stage}</span>
      <span className="stage-chip-meta">{chipMeta(info)}</span>
    </span>
  );
}

function ChapterRow({
  chapter,
  onOpen,
}: {
  chapter: LibraryChapterInfo;
  onOpen: (chapterId: number) => void;
}) {
  const hasIssue = chapter.stale_stages.length > 0 || chapter.upstream_missing_stages.length > 0;
  return (
    <div
      className={`library-chapter-row ${hasIssue ? "has-issue" : ""}`}
      role="button"
      tabIndex={0}
      onClick={() => onOpen(chapter.chapter_id)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen(chapter.chapter_id);
        }
      }}
    >
      <div className="library-chapter-main">
        <span className={`chapter-badge ${chapter.kind === "special" || chapter.number === null ? "is-special" : ""}`}>
          {chapterNumberBadge(chapter.number)}
        </span>
        <div className="library-chapter-info">
          <strong>{chapter.label}</strong>
          <span title={chapter.folder_path || chapter.prospective_folder_path || undefined}>
            {chapter.folder_exists
              ? chapter.uid || chapter.folder_path
              : "папка ещё не создана — появится при первом артефакте"}
          </span>
          {chapter.statuses ? (
            <span className="library-status-line">
              {chapter.statuses.source_received ? "исходники ✓" : "нет исходников"}
              {chapter.statuses.cleaned ? " · чистка ✓" : ""}
              {chapter.statuses.upscaled ? " · апскейл ✓" : ""}
              {chapter.statuses.in_translation ? " · в переводе ✓" : ""}
              {chapter.statuses.translated ? " · перевод готов ✓" : ""}
              {chapter.layout === "legacy" ? " · старая раскладка" : ""}
            </span>
          ) : null}
        </div>
      </div>

      <div className="library-stage-chips">
        {MAIN_STAGES.map((stage) => (
          <StageChip key={stage} stage={stage} info={chapter.stages[stage]} />
        ))}
      </div>

      <div className="library-chapter-size">
        <strong>{formatBytes(chapter.total_bytes)}</strong>
        <small>{chapter.total_files} файлов</small>
        {chapter.cache?.files > 0 ? (
          <small className="library-cache-note">кэш {formatBytes(chapter.cache.bytes)}</small>
        ) : null}
      </div>

      <button
        type="button"
        className="btn btn-sm btn-ghost library-open-btn"
        onClick={(event) => {
          event.stopPropagation();
          onOpen(chapter.chapter_id);
        }}
      >
        <Icon name="eye" size={15} />
        Этапы
      </button>
    </div>
  );
}

export function LibraryPage() {
  const toast = useToast();
  const [tree, setTree] = useState<LibraryTree | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<LibraryTab>("stages");
  const [query, setQuery] = useState("");
  const [seriesFilter, setSeriesFilter] = useState("all");
  const [viewFilter, setViewFilter] = useState<ViewFilter>("all");
  const [collapsed, setCollapsed] = useState<Record<number, boolean>>({});

  const [garbage, setGarbage] = useState<LibraryGarbageReport | null>(null);
  const [garbageLoading, setGarbageLoading] = useState(false);
  const [selectedGarbage, setSelectedGarbage] = useState<Record<string, boolean>>({});
  const [garbageDialog, setGarbageDialog] = useState<GarbageDialog | null>(null);

  const [selectedChapterId, setSelectedChapterId] = useState<number | null>(null);
  const [chapterInfo, setChapterInfo] = useState<LibraryChapterInfo | null>(null);
  const [chapterLoading, setChapterLoading] = useState(false);

  const [stageDialog, setStageDialog] = useState<StageDeleteDialog | null>(null);
  const [seriesStageDialog, setSeriesStageDialog] = useState<SeriesStageDeleteDialog | null>(null);
  const [cacheDialog, setCacheDialog] = useState<CacheDialog | null>(null);
  const [trashDialog, setTrashDialog] = useState<TrashDialog | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    else setRefreshing(true);
    try {
      const data = await api.get<LibraryTree>("/library");
      setTree(data);
      setError(null);
    } catch (err) {
      if (!silent) setError(errorMessage(err));
      else toast.push(errorMessage(err), "error");
    } finally {
      if (!silent) setLoading(false);
      setRefreshing(false);
    }
  }, [toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const loadGarbage = useCallback(async () => {
    setGarbageLoading(true);
    try {
      const data = await api.get<LibraryGarbageReport>("/library/garbage");
      setGarbage(data);
      setSelectedGarbage({});
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setGarbageLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    if (tab === "garbage" && garbage === null && !garbageLoading) {
      void loadGarbage();
    }
  }, [tab, garbage, garbageLoading, loadGarbage]);

  const refreshChapter = useCallback(async (chapterId: number, showLoader = false) => {
    if (showLoader) {
      setChapterInfo(null);
      setChapterLoading(true);
    }
    try {
      const info = await api.get<LibraryChapterInfo>(`/library/chapters/${chapterId}`);
      setChapterInfo(info);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      if (showLoader) setChapterLoading(false);
    }
  }, [toast]);

  const openChapter = useCallback(
    (chapterId: number) => {
      setSelectedChapterId(chapterId);
      void refreshChapter(chapterId, true);
    },
    [refreshChapter],
  );

  const closeChapter = () => {
    setSelectedChapterId(null);
    setChapterInfo(null);
    setChapterLoading(false);
  };

  const allChapters = useMemo(() => {
    if (!tree) return [];
    return tree.series.flatMap((series) => series.chapters);
  }, [tree]);

  const counts = useMemo(
    () => ({
      all: allChapters.length,
      files: allChapters.filter((ch) => ch.total_files > 0 || ch.folder_exists).length,
      issues: allChapters.filter((ch) => ch.stale_stages.length > 0 || ch.upstream_missing_stages.length > 0).length,
    }),
    [allChapters],
  );

  const filteredSeries = useMemo(() => {
    if (!tree) return [];
    const term = query.trim().toLowerCase();
    return tree.series
      .filter((series) => seriesFilter === "all" || String(series.series_id) === seriesFilter)
      .map((series) => {
        const seriesMatches =
          !term ||
          series.name.toLowerCase().includes(term) ||
          series.title_original.toLowerCase().includes(term) ||
          (series.title_ru || "").toLowerCase().includes(term);
        const chapters = series.chapters.filter((chapter) => {
          if (viewFilter === "files" && chapter.total_files === 0 && !chapter.folder_exists) return false;
          if (
            viewFilter === "issues" &&
            chapter.stale_stages.length === 0 &&
            chapter.upstream_missing_stages.length === 0
          ) {
            return false;
          }
          if (seriesMatches) return true;
          return (
            chapter.label.toLowerCase().includes(term) ||
            (chapter.title || "").toLowerCase().includes(term) ||
            String(chapter.number ?? "").includes(term)
          );
        });
        return { ...series, chapters };
      })
      .filter((series) => series.chapters.length > 0 || (!term && viewFilter === "all"));
  }, [tree, query, seriesFilter, viewFilter]);

  const shownChapterCount = useMemo(
    () => filteredSeries.reduce((sum, series) => sum + series.chapters.length, 0),
    [filteredSeries],
  );

  const collapseAll = () => {
    if (!tree) return;
    setCollapsed(Object.fromEntries(tree.series.map((series) => [series.series_id, true])));
  };

  const expandAll = () => setCollapsed({});

  const openFolder = async (folder: string) => {
    try {
      await api.post("/stitch/open-folder", { path: folder });
    } catch (err) {
      toast.push(errorMessage(err), "error");
    }
  };

  const requestStageDelete = async (chapter: LibraryChapterInfo, stage: string) => {
    setStageDialog({
      chapterId: chapter.chapter_id,
      chapterTitle: `${chapter.series_title || "Глава"} · ${chapter.label}`,
      stage,
      preview: null,
      loading: true,
      confirmLegacy: false,
    });
    try {
      const response = await api.post<{ preview: LibraryStageDeletePreview }>(
        `/library/chapters/${chapter.chapter_id}/stages/${stage}/delete`,
        { confirm: false, dry_run: true },
      );
      setStageDialog((current) =>
        current && current.chapterId === chapter.chapter_id && current.stage === stage
          ? { ...current, preview: response.preview, loading: false }
          : current,
      );
    } catch (err) {
      setStageDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmStageDelete = async () => {
    if (!stageDialog?.preview) return;
    if (stageDialog.preview.requires_legacy_confirmation && !stageDialog.confirmLegacy) return;
    const { chapterId, stage, confirmLegacy } = stageDialog;
    const toTrash = Boolean(stageDialog.preview.to_trash);
    setStageDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<{
        result: {
          files: number;
          freed_bytes: number;
          removed: boolean;
          trashed_path?: string | null;
        };
      }>(`/library/chapters/${chapterId}/stages/${stage}/delete`, {
        confirm: true,
        confirm_legacy: confirmLegacy,
      });
      const freed = response.result?.freed_bytes ?? 0;
      const files = response.result?.files ?? 0;
      const movedToTrash = Boolean(response.result?.trashed_path) || toTrash;
      toast.push(
        movedToTrash
          ? `Этап перемещён в корзину: ${files} файлов (${formatBytes(freed)})`
          : `Этап удалён: ${files} файлов, освобождено ${formatBytes(freed)}`,
        "success",
      );
      setStageDialog(null);
      await load(true);
      if (selectedChapterId === chapterId) await refreshChapter(chapterId);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setStageDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  const requestSeriesStageDelete = async (
    seriesId: number,
    seriesTitle: string,
    stage: "raw" | "clean",
  ) => {
    setSeriesStageDialog({
      seriesId,
      seriesTitle,
      stage,
      preview: null,
      loading: true,
    });
    try {
      const response = await api.post<{ preview: LibrarySeriesStageDeletePreview }>(
        `/library/series/${seriesId}/stages/${stage}/delete`,
        { confirm: false, dry_run: true },
      );
      setSeriesStageDialog((current) =>
        current && current.seriesId === seriesId && current.stage === stage
          ? { ...current, preview: response.preview, loading: false }
          : current,
      );
    } catch (err) {
      setSeriesStageDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmSeriesStageDelete = async () => {
    if (!seriesStageDialog?.preview) return;
    const { seriesId, seriesTitle, stage } = seriesStageDialog;
    const toTrash = Boolean(seriesStageDialog.preview.to_trash);
    setSeriesStageDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<{
        result: {
          files: number;
          freed_bytes: number;
          removed: boolean;
          chapters_affected: number;
          trashed_path?: string | null;
        };
      }>(`/library/series/${seriesId}/stages/${stage}/delete`, { confirm: true });
      const freed = response.result?.freed_bytes ?? 0;
      const files = response.result?.files ?? 0;
      const chapters = response.result?.chapters_affected ?? 0;
      const movedToTrash = Boolean(response.result?.trashed_path) || toTrash;
      toast.push(
        movedToTrash
          ? `${seriesTitle}: этап ${stage} перемещён в корзину у ${chapters} глав (${files} файлов, ${formatBytes(freed)})`
          : `${seriesTitle}: этап ${stage} удалён у ${chapters} глав (${files} файлов, освобождено ${formatBytes(freed)})`,
        "success",
      );
      setSeriesStageDialog(null);
      await load(true);
      if (selectedChapterId !== null) await refreshChapter(selectedChapterId);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setSeriesStageDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  const requestCacheClean = async (
    target: "thumbs" | "tmp",
    chapterId: number | null,
    title: string,
  ) => {
    setCacheDialog({ title, target, chapterId, preview: null, loading: true });
    try {
      const response = await api.post<{ preview: LibraryCacheCleanPreview }>("/library/cache/clean", {
        target,
        chapter_id: chapterId,
        confirm: false,
      });
      setCacheDialog({ title, target, chapterId, preview: response.preview, loading: false });
    } catch (err) {
      setCacheDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmCacheClean = async () => {
    if (!cacheDialog?.preview) return;
    const { target, chapterId } = cacheDialog;
    setCacheDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<{ result: LibraryCacheCleanPreview }>("/library/cache/clean", {
        target,
        chapter_id: chapterId,
        confirm: true,
      });
      const freed = response.result?.freed_bytes ?? 0;
      toast.push(`Кэш очищен: освобождено ${formatBytes(freed)}`, "success");
      setCacheDialog(null);
      await load(true);
      if (chapterId !== null && selectedChapterId === chapterId) await refreshChapter(chapterId);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setCacheDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  const requestTrashEmpty = async () => {
    setTrashDialog({ preview: null, loading: true });
    try {
      const response = await api.post<{ preview: LibraryTrashOverview }>("/library/trash/clean", {
        confirm: false,
      });
      setTrashDialog({ preview: response.preview, loading: false });
    } catch (err) {
      setTrashDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmTrashEmpty = async () => {
    if (!trashDialog?.preview) return;
    setTrashDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<{
        result: { files: number; freed_bytes: number; removed: boolean };
      }>("/library/trash/clean", { confirm: true });
      const freed = response.result?.freed_bytes ?? 0;
      const files = response.result?.files ?? 0;
      toast.push(`Корзина очищена: ${files} файлов, освобождено ${formatBytes(freed)}`, "success");
      setTrashDialog(null);
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setTrashDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  const selectedGarbagePaths = useMemo(
    () => Object.entries(selectedGarbage).filter(([, checked]) => checked).map(([path]) => path),
    [selectedGarbage],
  );

  const toggleGarbageItem = (path: string) => {
    setSelectedGarbage((current) => ({ ...current, [path]: !current[path] }));
  };

  const toggleAllGarbage = () => {
    if (!garbage) return;
    const allSelected = garbage.items.length > 0 && garbage.items.every((item) => selectedGarbage[item.path]);
    if (allSelected) {
      setSelectedGarbage({});
    } else {
      setSelectedGarbage(Object.fromEntries(garbage.items.map((item) => [item.path, true])));
    }
  };

  const requestGarbageClean = async () => {
    if (selectedGarbagePaths.length === 0) return;
    setGarbageDialog({ preview: null, loading: true });
    try {
      const response = await api.post<GarbagePreview>("/library/garbage/clean", {
        paths: selectedGarbagePaths,
        confirm: false,
      });
      setGarbageDialog({ preview: response, loading: false });
    } catch (err) {
      setGarbageDialog(null);
      toast.push(errorMessage(err), "error");
    }
  };

  const confirmGarbageClean = async () => {
    if (selectedGarbagePaths.length === 0) return;
    setGarbageDialog((current) => (current ? { ...current, loading: true } : current));
    try {
      const response = await api.post<GarbagePreview>("/library/garbage/clean", {
        paths: selectedGarbagePaths,
        confirm: true,
      });
      const trashed = response.to_trash || response.trashed_bytes;
      toast.push(
        trashed
          ? `Элементов перемещено в корзину: ${response.total_items} (${formatBytes(response.trashed_bytes ?? response.total_bytes)})`
          : `Удалено элементов: ${response.total_items}, освобождено ${formatBytes(response.freed_bytes)}`,
        "success",
      );
      setGarbageDialog(null);
      await loadGarbage();
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setGarbageDialog((current) => (current ? { ...current, loading: false } : current));
    }
  };

  if (loading && !tree) {
    return (
      <div className="page">
        <LoadingBlock label="Сканируем библиотеку…" />
      </div>
    );
  }

  if (error && !tree) {
    return (
      <div className="page">
        <ErrorBanner message={error} onRetry={() => void load()} />
      </div>
    );
  }

  const library = tree;
  if (!library) return null;
  const disk = library.disk;
  const cache = library.cache;
  const trash = cache.trash ?? {
    path: `${library.library_root}\\.trash`,
    exists: false,
    files: 0,
    bytes: 0,
    entries: 0,
    items: [],
  };
  const allGarbageSelected =
    Boolean(garbage?.items.length) && garbage!.items.every((item) => selectedGarbage[item.path]);

  return (
    <div className="page library-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Хранилище и пайплайн</span>
          <h1>Библиотека / Этапы</h1>
          <p>
            Реальная структура главы на HDD: исходники raw, чистка сканов, апскейл и перевод (clean/translated).
            Развороты — это заменённые страницы рабочего комплекта, а не отдельный этап. Размеры считаются по файлам
            на диске, кэши и временные файлы можно чистить отдельно.
          </p>
          <div className="library-root-line" title={library.library_root}>
            <Icon name="folder" size={15} />
            <span className="library-root-path">{library.library_root}</span>
          </div>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={() => void load(true)} disabled={loading || refreshing}>
            <Icon name="refresh" size={16} />
            {refreshing ? "Обновляем…" : "Обновить"}
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      <section className="stats-grid" aria-label="Сводка библиотеки">
        <div className="stat-card stat-ink">
          <div className="stat-top">
            <span className="stat-icon">
              <Icon name="folder" size={19} />
            </span>
            <span className="stat-label">Объём библиотеки</span>
          </div>
          <strong className="stat-value">{formatBytes(library.total_bytes)}</strong>
          <span className="stat-note">
            {library.series_count} серий · {library.chapters_count} глав · {library.total_files} файлов
          </span>
        </div>
        <div className="stat-card stat-green">
          <div className="stat-top">
            <span className="stat-icon">
              <Icon name="book" size={19} />
            </span>
            <span className="stat-label">Свободно на томе</span>
          </div>
          <strong className="stat-value">{disk ? formatBytes(disk.free_bytes) : "—"}</strong>
          <span className="stat-note">
            {disk
              ? `из ${formatBytes(disk.total_bytes)} · занято ${formatBytes(disk.used_bytes)}`
              : "Не удалось получить данные о томе"}
          </span>
        </div>
        <div className="stat-card stat-blue">
          <div className="stat-top">
            <span className="stat-icon">
              <Icon name="spark" size={19} />
            </span>
            <span className="stat-label">Кэш миниатюр</span>
          </div>
          <strong className="stat-value">{formatBytes(cache.thumbnails.bytes)}</strong>
          <span className="stat-note">{cache.thumbnails.files} файлов на SSD · безопасно очищается</span>
        </div>
        <div className="stat-card stat-accent">
          <div className="stat-top">
            <span className="stat-icon">
              <Icon name="clock" size={19} />
            </span>
            <span className="stat-label">Временные файлы .tmp</span>
          </div>
          <strong className="stat-value">{formatBytes(cache.tmp.bytes)}</strong>
          <span className="stat-note">{cache.tmp.files} файлов · очищаются при старте и вручную</span>
        </div>
      </section>

      <div className="filter-tabs" role="tablist" aria-label="Разделы библиотеки">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "stages"}
          className={`filter-tab ${tab === "stages" ? "is-active" : ""}`}
          onClick={() => setTab("stages")}
        >
          Этапы глав
          <span>{library.chapters_count}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "garbage"}
          className={`filter-tab ${tab === "garbage" ? "is-active" : ""}`}
          onClick={() => setTab("garbage")}
        >
          Мусор и кэш
          {garbage ? <span>{garbage.total_items}</span> : null}
        </button>
      </div>

      {tab === "stages" ? (
        <>
          <div className="toolbar library-toolbar">
            <label className="search-box">
              <Icon name="search" size={17} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Поиск по тайтлу или главе…"
                aria-label="Поиск по библиотеке"
              />
              {query ? (
                <button type="button" className="icon-btn" onClick={() => setQuery("")} aria-label="Очистить поиск">
                  <Icon name="x" size={14} />
                </button>
              ) : null}
            </label>
            <select
              value={seriesFilter}
              onChange={(event) => setSeriesFilter(event.target.value)}
              aria-label="Фильтр по серии"
            >
              <option value="all">Все серии</option>
              {library.series.map((series) => (
                <option key={series.series_id} value={String(series.series_id)}>
                  {series.name}
                </option>
              ))}
            </select>
            <div className="library-view-tabs" role="group" aria-label="Фильтр глав">
              {(
                [
                  ["all", "Все", counts.all],
                  ["files", "С файлами", counts.files],
                  ["issues", "С проблемами", counts.issues],
                ] as Array<[ViewFilter, string, number]>
              ).map(([value, label, count]) => (
                <button
                  key={value}
                  type="button"
                  className={`library-view-tab ${viewFilter === value ? "is-active" : ""}`}
                  onClick={() => setViewFilter(value)}
                >
                  {label}
                  <span>{count}</span>
                </button>
              ))}
            </div>
            <div className="library-toolbar-actions">
              <button type="button" className="btn btn-sm" onClick={collapseAll}>
                Свернуть всё
              </button>
              <button type="button" className="btn btn-sm" onClick={expandAll}>
                Развернуть всё
              </button>
              <span className="toolbar-count">
                Показано {shownChapterCount} из {counts.all} глав
              </span>
            </div>
          </div>

          {filteredSeries.length === 0 ? (
            <div className="card">
              <EmptyState
                icon="folder"
                title="Главы не найдены"
                text="Измените поиск или фильтр. Папки глав создаются лениво — при появлении первого файла этапа."
                action={
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setQuery("");
                      setSeriesFilter("all");
                      setViewFilter("all");
                    }}
                  >
                    Сбросить фильтры
                  </button>
                }
              />
            </div>
          ) : (
            <div className="library-series-list">
              {filteredSeries.map((series) => {
                const isCollapsed = Boolean(collapsed[series.series_id]);
                const hasRaw = series.chapters.some((chapter) => Boolean(chapter.stages.raw?.present));
                const hasClean = series.chapters.some((chapter) =>
                  Boolean(chapter.stages.translation_clean?.present || chapter.stages.translation_clean?.exists),
                );
                return (
                  <section key={series.series_id} className="card library-series-card">
                    <div className="library-series-head">
                      <button
                        type="button"
                        className="library-series-toggle"
                        aria-expanded={!isCollapsed}
                        onClick={() =>
                          setCollapsed((current) => ({
                            ...current,
                            [series.series_id]: !current[series.series_id],
                          }))
                        }
                      >
                        <span className={`library-chevron ${isCollapsed ? "" : "is-open"}`}>
                          <Icon name="chevronRight" size={16} />
                        </span>
                        <span className="library-series-title">
                          <strong>{series.name}</strong>
                          <small>
                            {series.title_original && series.title_original !== series.name
                              ? `${series.title_original} · `
                              : ""}
                            {series.folder_exists ? series.uid : "папка серии ещё не создана"}
                          </small>
                        </span>
                      </button>
                      <div className="library-series-meta">
                        <span className="pill pill-blue">{series.chapters.length} глав</span>
                        <span className="pill pill-accent">{formatBytes(series.total_bytes)}</span>
                        {series.cache_bytes > 0 ? (
                          <span className="pill" title="Кэш миниатюр на SSD">
                            кэш {formatBytes(series.cache_bytes)}
                          </span>
                        ) : null}
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost-danger"
                          disabled={!hasRaw || seriesStageDialog?.loading}
                          title={hasRaw ? "Удалить папки raw у всех глав тайтла" : "У тайтла нет папок raw"}
                          onClick={() =>
                            void requestSeriesStageDelete(series.series_id, series.name, "raw")
                          }
                        >
                          <Icon name="trash" size={14} />
                          Удалить raw
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost-danger"
                          disabled={!hasClean || seriesStageDialog?.loading}
                          title={hasClean ? "Удалить папки clean у всех глав тайтла" : "У тайтла нет папок clean"}
                          onClick={() =>
                            void requestSeriesStageDelete(series.series_id, series.name, "clean")
                          }
                        >
                          <Icon name="trash" size={14} />
                          Удалить clean
                        </button>
                        <Link
                          to={`/series/${series.series_id}`}
                          className="btn btn-sm btn-ghost"
                          onClick={(event) => event.stopPropagation()}
                        >
                          Карточка
                        </Link>
                      </div>
                    </div>
                    {!isCollapsed ? (
                      <div className="library-chapter-list">
                        {series.chapters.length === 0 ? (
                          <div className="library-empty-note">Нет глав, подходящих под фильтр.</div>
                        ) : (
                          series.chapters.map((chapter) => (
                            <ChapterRow key={chapter.chapter_id} chapter={chapter} onOpen={openChapter} />
                          ))
                        )}
                      </div>
                    ) : null}
                  </section>
                );
              })}
            </div>
          )}
        </>
      ) : (
        <>
          <div className="cache-grid">
            <section className="card library-cache-card">
              <div className="card-head">
                <div>
                  <h2>Кэш миниатюр</h2>
                  <p>Хранится на SSD и регенерируется при следующем открытии страниц.</p>
                </div>
              </div>
              <div className="library-cache-path">{cache.thumbnails.path}</div>
              <div className="library-cache-stats">
                <span className="pill pill-blue">{cache.thumbnails.files} файлов</span>
                <span className="pill pill-accent">{formatBytes(cache.thumbnails.bytes)}</span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={cache.thumbnails.files === 0}
                onClick={() => void requestCacheClean("thumbs", null, "Очистить весь кэш миниатюр")}
              >
                <Icon name="spark" size={15} />
                Очистить кэш миниатюр
              </button>
            </section>
            <section className="card library-cache-card">
              <div className="card-head">
                <div>
                  <h2>Временные файлы .tmp</h2>
                  <p>Незавершённые загрузки и временные папки на HDD. Также чистятся при старте приложения.</p>
                </div>
              </div>
              <div className="library-cache-path">{cache.tmp.path}</div>
              <div className="library-cache-stats">
                <span className="pill pill-blue">{cache.tmp.files} файлов</span>
                <span className="pill pill-accent">{formatBytes(cache.tmp.bytes)}</span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={cache.tmp.files === 0}
                onClick={() => void requestCacheClean("tmp", null, "Очистить временные файлы .tmp")}
              >
                <Icon name="trash" size={15} />
                Очистить .tmp
              </button>
            </section>
            <section className="card library-cache-card">
              <div className="card-head">
                <div>
                  <h2>Корзина библиотеки</h2>
                  <p>
                    Сюда попадают этапы и мусор при включённой настройке «Сначала в корзину». Очистка корзины удаляет
                    файлы с диска безвозвратно.
                  </p>
                </div>
              </div>
              <div className="library-cache-path">{trash.path}</div>
              <div className="library-cache-stats">
                <span className="pill pill-blue">{trash.entries} объектов</span>
                <span className="pill pill-blue">{trash.files} файлов</span>
                <span className="pill pill-accent">{formatBytes(trash.bytes)}</span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                disabled={trash.files === 0 && trash.entries === 0}
                onClick={() => void requestTrashEmpty()}
              >
                <Icon name="trash" size={15} />
                Очистить корзину
              </button>
            </section>
          </div>

          <section className="card garbage-card">
            <div className="card-head garbage-head">
              <div>
                <h2>Мусор в библиотеке</h2>
                <p>
                  Пустые папки, посторонние файлы в этапах, осиротевшие папки серий и глав без записей в БД, а также
                  незавершённые временные файлы. Удаление — только вручную; при настройке «Сначала в корзину» элементы
                  перемещаются в .trash.
                </p>
              </div>
              <div className="head-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void loadGarbage()}
                  disabled={garbageLoading}
                >
                  <Icon name="search" size={16} />
                  {garbageLoading ? "Ищем…" : "Найти мусор"}
                </button>
              </div>
            </div>

            {garbageLoading && garbage === null ? (
              <LoadingBlock label="Ищем мусор в библиотеке…" />
            ) : garbage === null ? (
              <div className="library-empty-note garbage-empty-note">
                Нажмите «Найти мусор», чтобы просканировать библиотеку.
              </div>
            ) : garbage.items.length === 0 ? (
              <EmptyState
                icon="check"
                title="Мусор не найден"
                text="В библиотеке нет пустых папок, осиротевших каталогов и посторонних файлов."
              />
            ) : (
              <>
                <div className="garbage-summary">
                  <span>
                    Найдено: <strong>{garbage.total_items}</strong> · общий объём{" "}
                    <strong>{formatBytes(garbage.total_bytes)}</strong>
                  </span>
                  <button type="button" className="btn btn-sm" onClick={toggleAllGarbage}>
                    {allGarbageSelected ? "Снять выбор" : "Выбрать всё"}
                  </button>
                </div>
                <div className="garbage-list">
                  {garbage.items.map((item) => {
                    const checked = Boolean(selectedGarbage[item.path]);
                    return (
                      <label key={item.path} className={`garbage-item ${checked ? "is-selected" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleGarbageItem(item.path)}
                        />
                        <span className={`status-chip ${GARBAGE_TYPE_TONES[item.type] || "chip-muted"}`}>
                          {GARBAGE_TYPE_NAMES[item.type] || item.type}
                        </span>
                        <span className="garbage-item-main">
                          <strong>{item.path}</strong>
                          <small>{item.reason}</small>
                        </span>
                        <span className="garbage-item-size">
                          <strong>{formatBytes(item.size_bytes)}</strong>
                          <small>{item.files} файлов</small>
                        </span>
                      </label>
                    );
                  })}
                </div>
                <div className="garbage-actions">
                  <span className="muted">Выбрано: {selectedGarbagePaths.length}</span>
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={selectedGarbagePaths.length === 0 || garbageDialog?.loading}
                    onClick={() => void requestGarbageClean()}
                  >
                    <Icon name="trash" size={16} />
                    Удалить выбранное
                  </button>
                </div>
              </>
            )}
          </section>
        </>
      )}

      {/* Модальное окно главы */}
      <Modal
        open={
          selectedChapterId !== null &&
          stageDialog === null &&
          seriesStageDialog === null &&
          cacheDialog === null &&
          garbageDialog === null &&
          trashDialog === null
        }
        title={chapterInfo ? `${chapterInfo.series_title || "Глава"} · ${chapterInfo.label}` : "Глава"}
        subtitle={
          chapterInfo?.folder_path || "Папка главы ещё не создана — этапы появятся после первого артефакта."
        }
        onClose={closeChapter}
        size="lg"
        footer={
          <>
            {chapterInfo?.folder_exists && chapterInfo.folder_path ? (
              <button
                type="button"
                className="btn"
                onClick={() => void openFolder(chapterInfo.folder_path as string)}
              >
                <Icon name="folder" size={16} />
                Открыть папку
              </button>
            ) : null}
            {chapterInfo?.clean_project_id && chapterInfo.stages.raw?.present ? (
              <Link
                className="btn"
                to={`/clean?project=${encodeURIComponent(chapterInfo.clean_project_id)}`}
                onClick={closeChapter}
              >
                <Icon name="brush" size={16} />
                Чистка сканов
              </Link>
            ) : null}
            {chapterInfo && chapterInfo.stages.raw?.present ? (
              <Link
                className="btn"
                to={`/upscale?chapter=${chapterInfo.chapter_id}`}
                onClick={closeChapter}
              >
                <Icon name="upscale" size={16} />
                Апскейл
              </Link>
            ) : null}
            {chapterInfo?.stages.translation_translated?.present ? (
              <Link
                className="btn"
                to={`/review?chapter=${chapterInfo.chapter_id}`}
                onClick={closeChapter}
              >
                <Icon name="eye" size={16} />
                Просмотр
              </Link>
            ) : null}
            {chapterInfo?.translator_title_id && chapterInfo?.translator_chapter_id ? (
              <Link
                className="btn btn-primary"
                to={`/translation?title=${chapterInfo.translator_title_id}&chapter=${chapterInfo.translator_chapter_id}`}
                onClick={closeChapter}
              >
                <Icon name="translate" size={16} />
                Открыть в переводе
              </Link>
            ) : null}
            <button type="button" className="btn" onClick={closeChapter}>
              Закрыть
            </button>
          </>
        }
      >
        {chapterLoading && !chapterInfo ? (
          <LoadingBlock label="Загружаем этапы главы…" />
        ) : chapterInfo ? (
          <div className="library-chapter-modal">
            <div className="library-chapter-summary">
              <div>
                <span className="library-summary-label">Объём этапов</span>
                <strong>{formatBytes(chapterInfo.total_bytes)}</strong>
                <small>{chapterInfo.total_files} файлов</small>
              </div>
              <div>
                <span className="library-summary-label">UID главы</span>
                <code>{chapterInfo.uid || "не назначен"}</code>
              </div>
              <div>
                <span className="library-summary-label">Кэш миниатюр главы</span>
                <strong>{formatBytes(chapterInfo.cache?.bytes ?? 0)}</strong>
                <small>{chapterInfo.cache?.files ?? 0} файлов на SSD</small>
              </div>
            </div>

            {chapterInfo.cache?.files > 0 ? (
              <div className="library-inline-action">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    void requestCacheClean(
                      "thumbs",
                      chapterInfo.chapter_id,
                      `Очистить кэш миниатюр: ${chapterInfo.series_title || ""} · ${chapterInfo.label}`,
                    )
                  }
                >
                  <Icon name="spark" size={15} />
                  Очистить кэш миниатюр главы
                </button>
              </div>
            ) : null}

            <div className="stage-detail-list">
              {ALL_STAGES.filter((stage) => {
                if (stage !== "final") return true;
                const info = chapterInfo.stages[stage];
                return Boolean(info?.present || info?.exists);
              }).map((stage) => {
                const info = chapterInfo.stages[stage];
                const stateInfo = chapterInfo.stage_states?.[stage];
                const canDelete = Boolean(info?.present || info?.exists);
                const statusClass = stageStatusClass(info);
                const statusText = stageStatusText(info);
                return (
                  <div
                    key={stage}
                    className={`stage-detail-row ${
                      info?.present || info?.exists ? "is-present" : "is-empty"
                    }`}
                  >
                    <div className="stage-detail-main">
                      <div className="stage-detail-head">
                        <span className={`stage-detail-dot ${statusClass}`} />
                        <strong>{STAGE_TITLES[stage]}</strong>
                        <span
                          className={`status-chip ${
                            statusClass === "is-stale" || statusClass === "is-missing"
                              ? "chip-red"
                              : info?.present || info?.exists
                                ? "chip-green"
                                : "chip-muted"
                          }`}
                        >
                          {statusText}
                        </span>
                        {info?.status === "upstream_missing" ? (
                          <span className="hint-chip" title="Нет исходного этапа, из которого получен этот результат">
                            нет источника
                          </span>
                        ) : null}
                      </div>
                      <div className="stage-detail-metrics">
                        <span>
                          {info?.files ?? 0} файлов · {formatBytes(info?.bytes ?? 0)}
                        </span>
                        {stateInfo ? (
                          <span>
                            состояние: {stateInfo.state}
                            {stateInfo.updated_at ? ` · ${fmtDateTime(stateInfo.updated_at)}` : ""}
                          </span>
                        ) : null}
                      </div>
                      <div className="stage-detail-path">{info?.path || "папка ещё не создана"}</div>
                      {stage === "raw" ? (
                        <div className="stage-detail-details">
                          ретушь (удаление водяных знаков): {chapterInfo.statuses?.cleaned ? "выполнена ✓" : "не выполнялась"}
                          {" · "}
                          апскейл: {chapterInfo.statuses?.upscaled ? "выполнен ✓" : "не выполнялся"}
                        </div>
                      ) : null}
                      {stateInfo?.details ? (
                        <div className="stage-detail-details">
                          {Object.entries(stateInfo.details)
                            .map(([key, value]) => `${key}: ${String(value)}`)
                            .join(" · ")}
                        </div>
                      ) : null}
                    </div>
                    {canDelete ? (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost-danger"
                        onClick={() => void requestStageDelete(chapterInfo, stage)}
                      >
                        <Icon name="trash" size={15} />
                        Удалить этап
                      </button>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}
      </Modal>

      {/* Подтверждение массового удаления этапа у тайтла */}
      <Modal
        open={seriesStageDialog !== null}
        title={
          seriesStageDialog
            ? `Удалить ${seriesStageDialog.stage} у тайтла`
            : "Удалить этап у тайтла"
        }
        subtitle={seriesStageDialog?.seriesTitle}
        onClose={seriesStageDialog?.loading ? () => undefined : () => setSeriesStageDialog(null)}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => setSeriesStageDialog(null)}
              disabled={seriesStageDialog?.loading}
            >
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmSeriesStageDelete()}
              disabled={
                Boolean(seriesStageDialog?.loading) ||
                !seriesStageDialog?.preview ||
                (!seriesStageDialog.preview.removed &&
                  !seriesStageDialog.preview.present &&
                  seriesStageDialog.preview.files === 0)
              }
            >
              {seriesStageDialog?.loading
                ? seriesStageDialog.preview?.to_trash
                  ? "Перемещаем…"
                  : "Удаляем…"
                : seriesStageDialog?.preview?.to_trash
                  ? "Переместить в корзину"
                  : "Удалить безвозвратно"}
            </button>
          </>
        }
      >
        {seriesStageDialog?.loading && !seriesStageDialog.preview ? (
          <LoadingBlock label="Проверяем объём этапов тайтла…" />
        ) : seriesStageDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Глав</span>
                <strong>
                  {seriesStageDialog.preview.chapters_affected} из {seriesStageDialog.preview.chapters_total}
                </strong>
              </div>
              <div>
                <span>Файлов</span>
                <strong>{seriesStageDialog.preview.files}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(seriesStageDialog.preview.bytes)}</strong>
              </div>
            </div>
            {seriesStageDialog.preview.warnings.length > 0 ? (
              <ul className="library-warning-list">
                {seriesStageDialog.preview.warnings.map((warning, index) => (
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

      {/* Подтверждение удаления этапа */}
      <Modal
        open={stageDialog !== null}
        title={stageDialog ? `Удалить этап: ${STAGE_TITLES[stageDialog.stage] || stageDialog.stage}` : "Удалить этап"}
        subtitle={stageDialog?.chapterTitle}
        onClose={stageDialog?.loading ? () => undefined : () => setStageDialog(null)}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => setStageDialog(null)}
              disabled={stageDialog?.loading}
            >
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmStageDelete()}
              disabled={
                Boolean(stageDialog?.loading) ||
                !stageDialog?.preview ||
                (Boolean(stageDialog.preview.requires_legacy_confirmation) && !stageDialog.confirmLegacy) ||
                (!stageDialog.preview.removed &&
                  !stageDialog.preview.present &&
                  stageDialog.preview.files === 0)
              }
            >
              {stageDialog?.loading
                ? stageDialog.preview?.to_trash
                  ? "Перемещаем…"
                  : "Удаляем…"
                : stageDialog?.preview?.requires_legacy_confirmation
                  ? "Удалить legacy-этап"
                  : stageDialog?.preview?.to_trash
                    ? "Переместить в корзину"
                    : "Удалить безвозвратно"}
            </button>
          </>
        }
      >
        {stageDialog?.loading && !stageDialog.preview ? (
          <LoadingBlock label="Проверяем объём этапа…" />
        ) : stageDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Файлов</span>
                <strong>{stageDialog.preview.files}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(stageDialog.preview.bytes)}</strong>
              </div>
              <div>
                <span>Статус</span>
                <strong>
                  {!stageDialog.preview.removed
                    ? "этап отсутствует"
                    : stageDialog.preview.to_trash
                      ? "в корзину"
                      : "будет удалено"}
                </strong>
              </div>
            </div>
            {stageDialog.preview.path ? (
              <div className="library-delete-path">{stageDialog.preview.path}</div>
            ) : null}
            {stageDialog.preview.requires_legacy_confirmation ? (
              <label className="checkbox-field library-legacy-confirm">
                <input
                  type="checkbox"
                  checked={stageDialog.confirmLegacy}
                  onChange={(event) =>
                    setStageDialog((current) =>
                      current ? { ...current, confirmLegacy: event.target.checked } : current,
                    )
                  }
                />
                <span>
                  <strong>Подтверждаю удаление legacy-главы</strong>
                  <small>
                    Исходные страницы этой главы есть только в translation (нет raw/retouch/upscale). При удалении
                    этапа они будут удалены или перемещены в корзину; после очистки корзины восстановить их не получится.
                  </small>
                </span>
              </label>
            ) : null}
            {stageDialog.preview.warnings.length > 0 ? (
              <ul className="library-warning-list">
                {stageDialog.preview.warnings.map((warning, index) => (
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

      {/* Подтверждение очистки кэша */}
      <Modal
        open={cacheDialog !== null}
        title={cacheDialog?.title || "Очистить кэш"}
        onClose={cacheDialog?.loading ? () => undefined : () => setCacheDialog(null)}
        size="sm"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setCacheDialog(null)} disabled={cacheDialog?.loading}>
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmCacheClean()}
              disabled={Boolean(cacheDialog?.loading) || !cacheDialog?.preview}
            >
              {cacheDialog?.loading ? "Очищаем…" : "Очистить"}
            </button>
          </>
        }
      >
        {cacheDialog?.loading && !cacheDialog.preview ? (
          <LoadingBlock label="Считаем объём кэша…" />
        ) : cacheDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Файлов</span>
                <strong>{cacheDialog.preview.files}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(cacheDialog.preview.bytes)}</strong>
              </div>
            </div>
            {cacheDialog.preview.path ? (
              <div className="library-delete-path">{cacheDialog.preview.path}</div>
            ) : null}
            <p className="modal-note">{cacheDialog.preview.message}</p>
          </div>
        ) : null}
      </Modal>

      {/* Подтверждение удаления мусора */}
      <Modal
        open={garbageDialog !== null}
        title="Удалить найденный мусор"
        subtitle={`Выбрано элементов: ${selectedGarbagePaths.length}`}
        onClose={garbageDialog?.loading ? () => undefined : () => setGarbageDialog(null)}
        size="md"
        footer={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => setGarbageDialog(null)}
              disabled={garbageDialog?.loading}
            >
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmGarbageClean()}
              disabled={Boolean(garbageDialog?.loading) || !garbageDialog?.preview}
            >
              {garbageDialog?.loading
                ? garbageDialog?.preview?.to_trash
                  ? "Перемещаем…"
                  : "Удаляем…"
                : garbageDialog?.preview?.to_trash
                  ? "Переместить в корзину"
                  : "Удалить безвозвратно"}
            </button>
          </>
        }
      >
        {garbageDialog?.loading && !garbageDialog.preview ? (
          <LoadingBlock label="Проверяем выбранные элементы…" />
        ) : garbageDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Элементов</span>
                <strong>{garbageDialog.preview.total_items}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(garbageDialog.preview.total_bytes)}</strong>
              </div>
            </div>
            <ul className="library-warning-list">
              <li>
                <Icon name="alert" size={15} />
                <span>
                  {garbageDialog.preview.to_trash
                    ? "Элементы будут перемещены в корзину библиотеки (.trash), а не удалены с диска безвозвратно. Если сомневаетесь, снимите галочки с папок серий и глав."
                    : "Элементы будут удалены с диска безвозвратно. Если сомневаетесь, снимите галочки с папок серий и глав."}
                </span>
              </li>
            </ul>
            <div className="library-garbage-preview-list">
              {garbageDialog.preview.items.map((item) => (
                <div key={item.path} className="library-garbage-preview-item">
                  <span className={`status-chip ${GARBAGE_TYPE_TONES[item.type] || "chip-muted"}`}>
                    {GARBAGE_TYPE_NAMES[item.type] || item.type}
                  </span>
                  <span title={item.path}>{item.path}</span>
                  <strong>{formatBytes(item.size_bytes)}</strong>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </Modal>

      {/* Подтверждение очистки корзины */}
      <Modal
        open={trashDialog !== null}
        title="Очистить корзину библиотеки"
        subtitle={trashDialog?.preview?.path}
        onClose={trashDialog?.loading ? () => undefined : () => setTrashDialog(null)}
        size="md"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setTrashDialog(null)} disabled={trashDialog?.loading}>
              Отмена
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void confirmTrashEmpty()}
              disabled={Boolean(trashDialog?.loading) || !trashDialog?.preview}
            >
              {trashDialog?.loading ? "Очищаем…" : "Очистить безвозвратно"}
            </button>
          </>
        }
      >
        {trashDialog?.loading && !trashDialog.preview ? (
          <LoadingBlock label="Считаем корзину…" />
        ) : trashDialog?.preview ? (
          <div className="library-delete-preview">
            <div className="library-delete-stats">
              <div>
                <span>Объектов</span>
                <strong>{trashDialog.preview.entries}</strong>
              </div>
              <div>
                <span>Файлов</span>
                <strong>{trashDialog.preview.files}</strong>
              </div>
              <div>
                <span>Объём</span>
                <strong>{formatBytes(trashDialog.preview.bytes)}</strong>
              </div>
            </div>
            <ul className="library-warning-list">
              <li>
                <Icon name="alert" size={15} />
                <span>Содержимое корзины будет удалено с диска безвозвратно.</span>
              </li>
            </ul>
            {trashDialog.preview.items.length > 0 ? (
              <div className="library-garbage-preview-list">
                {trashDialog.preview.items.slice(0, 50).map((item) => (
                  <div key={item.path} className="library-garbage-preview-item">
                    <span title={item.path}>{item.name}</span>
                    <strong>{formatBytes(item.bytes)}</strong>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
