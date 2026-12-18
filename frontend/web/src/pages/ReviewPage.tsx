import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import {
  ConfirmDialog,
  EmptyState,
  ErrorBanner,
  LoadingBlock,
  ProgressBar,
  useToast,
} from "../components/ui";
import { fmtDateTime, formatBytes, plural } from "../format";
import type {
  ReviewChapterDetail,
  ReviewChapterStatus,
  ReviewChapterSummary,
  ReviewChaptersResponse,
  ReviewPageEntry,
  ReviewPageStatus,
  ReviewUpdateResponse,
} from "../types";

type ReviewListFilter = "all" | "new" | "in_progress" | "done" | "issues";
type ReviewFitMode = "height" | "width" | "actual";

const REVIEW_STATUS_LABELS: Record<string, string> = {
  new: "Не начато",
  in_progress: "В работе",
  done: "Вычитано",
};

function reviewStatusLabel(status: string): string {
  return REVIEW_STATUS_LABELS[status] || status || "Не начато";
}

function reviewStatusTone(status: string): string {
  if (status === "done") return "chip-green";
  if (status === "in_progress") return "chip-blue";
  return "chip-muted";
}

function pageHasIssue(entry: ReviewPageEntry | undefined): boolean {
  if (!entry) return false;
  return entry.status === "issue" || Boolean((entry.comment || "").trim());
}

function pageTone(entry: ReviewPageEntry | undefined): "" | "ok" | "issue" {
  if (pageHasIssue(entry)) return "issue";
  if (entry?.status === "ok") return "ok";
  return "";
}

function ReviewCard({
  item,
  onOpen,
}: {
  item: ReviewChapterSummary;
  onOpen: (chapterId: number) => void;
}) {
  const review = item.review;
  const percent = review.pages_total > 0 ? (review.reviewed_pages / review.pages_total) * 100 : 0;
  const hasIssues = review.issue_pages > 0;
  const actionLabel =
    review.status === "done"
      ? "Открыть"
      : review.status === "in_progress" || review.reviewed_pages > 0
        ? "Продолжить"
        : "Начать вычитку";

  return (
    <article className={`card review-chapter-card ${hasIssues ? "has-issues" : ""}`}>
      <button
        type="button"
        className="review-card-cover"
        onClick={() => onOpen(item.chapter_id)}
        title="Открыть просмотр"
      >
        <img src={item.cover_url} alt={`Обложка: ${item.label}`} loading="lazy" />
        {item.published ? <span className="review-cover-badge">Опубликовано</span> : null}
      </button>
      <div className="review-card-body">
        <div className="review-card-top">
          <strong>{item.label}</strong>
          <span className={`status-chip ${reviewStatusTone(review.status)}`}>
            {reviewStatusLabel(review.status)}
          </span>
        </div>
        {item.title ? <p className="review-card-title">{item.title}</p> : null}
        <div className="review-card-meta">
          <span>
            {item.pages_count} {plural(item.pages_count, ["страница", "страницы", "страниц"])}
          </span>
          <span>
            Проверено {review.reviewed_pages} / {review.pages_total}
          </span>
        </div>
        <ProgressBar
          value={percent}
          tone={review.status === "done" ? "green" : hasIssues ? "accent" : "blue"}
          compact
        />
        <div className="review-card-foot">
          {hasIssues ? (
            <span className="review-card-issues">Замечаний: {review.issue_pages}</span>
          ) : (
            <span className="review-card-ok">
              {review.reviewed_pages > 0 ? "Без замечаний" : "Ещё не проверялось"}
            </span>
          )}
          <button
            type="button"
            className="btn btn-sm btn-primary-soft"
            onClick={() => onOpen(item.chapter_id)}
          >
            {actionLabel}
          </button>
        </div>
      </div>
    </article>
  );
}

export function ReviewPage() {
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const chapterId = Number(searchParams.get("chapter")) || null;

  const [chapters, setChapters] = useState<ReviewChapterSummary[]>([]);
  const [libraryRoot, setLibraryRoot] = useState("");
  const [listLoading, setListLoading] = useState(true);
  const [listRefreshing, setListRefreshing] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [seriesFilter, setSeriesFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState<ReviewListFilter>("all");

  const [detail, setDetail] = useState<ReviewChapterDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [spread, setSpread] = useState(false);
  const [fitMode, setFitMode] = useState<ReviewFitMode>("height");
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const [chapterBusy, setChapterBusy] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);
  const [pagesOpen, setPagesOpen] = useState(true);

  const loadList = useCallback(
    async (silent = false) => {
      if (!silent) setListLoading(true);
      else setListRefreshing(true);
      try {
        const data = await api.get<ReviewChaptersResponse>("/review/chapters");
        setChapters(data.chapters);
        setLibraryRoot(data.library_root);
        setListError(null);
      } catch (err) {
        if (!silent) setListError(errorMessage(err));
        else toast.push(errorMessage(err), "error");
      } finally {
        if (!silent) setListLoading(false);
        setListRefreshing(false);
      }
    },
    [toast],
  );

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (!chapterId) {
      setDetail(null);
      setDetailError(null);
      setDetailLoading(false);
      return;
    }
    let cancelled = false;
    const requestedPage = Number(searchParams.get("page"));
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    setComment("");
    setResetOpen(false);
    (async () => {
      try {
        const data = await api.get<ReviewChapterDetail>(`/review/chapters/${chapterId}`);
        if (cancelled) return;
        const pageCount = data.pages.length;
        let initial = Number.isFinite(requestedPage) && requestedPage > 0 ? Math.floor(requestedPage) - 1 : -1;
        if (initial < 0 && typeof data.review.last_page === "number") {
          initial = data.review.last_page;
        }
        if (initial < 0) {
          const stored = window.localStorage.getItem(`review:last-page:${chapterId}`);
          if (stored !== null) {
            const parsed = Number(stored);
            if (Number.isFinite(parsed)) initial = parsed;
          }
        }
        initial = Math.max(0, Math.min(Math.max(0, pageCount - 1), initial < 0 ? 0 : initial));
        setDetail(data);
        setActiveIndex(initial);
      } catch (err) {
        if (!cancelled) setDetailError(errorMessage(err));
      } finally {
        if (!cancelled) setDetailLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // Загружаем главу только при смене её id; номер страницы из URL читаем при входе.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chapterId]);

  const activePage = detail?.pages[activeIndex];
  const activeEntry = activePage ? detail?.review.entries?.[activePage.filename] : undefined;
  const savedComment = activeEntry?.comment ?? "";

  // Синхронизируем поле заметки при переходе на другую страницу/главу,
  // не сбрасывая набранный текст при сохранении той же страницы.
  useEffect(() => {
    setComment(savedComment);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chapterId, activePage?.filename]);

  // Запоминаем последнюю открытую страницу локально и в review.json.
  useEffect(() => {
    if (!chapterId || !detail) return;
    window.localStorage.setItem(`review:last-page:${chapterId}`, String(activeIndex));
    const timer = window.setTimeout(() => {
      void api
        .patch<ReviewUpdateResponse>(`/review/chapters/${chapterId}`, { last_page: activeIndex })
        .catch(() => undefined);
    }, 900);
    return () => window.clearTimeout(timer);
  }, [chapterId, detail, activeIndex]);

  const persistPage = useCallback(
    async (
      index: number,
      status: ReviewPageStatus | "unchecked",
      text: string,
    ): Promise<boolean> => {
      if (!chapterId) return false;
      setSaving(true);
      try {
        const response = await api.put<ReviewUpdateResponse>(
          `/review/chapters/${chapterId}/pages/${index}`,
          { status, comment: text, last_page: index },
        );
        setDetail((current) => (current ? { ...current, review: response.review } : current));
        return true;
      } catch (err) {
        toast.push(errorMessage(err), "error");
        return false;
      } finally {
        setSaving(false);
      }
    },
    [chapterId, toast],
  );

  const commitActiveIfDirty = async (): Promise<boolean> => {
    if (!activePage) return true;
    if (comment === savedComment) return true;
    return persistPage(activeIndex, activeEntry?.status || "unchecked", comment);
  };

  const goToPage = async (target: number, skipCommit = false) => {
    if (!detail || target < 0 || target >= detail.pages.length) return;
    if (target === activeIndex || saving) return;
    if (!skipCommit) {
      const ok = await commitActiveIfDirty();
      if (!ok) return;
    }
    setActiveIndex(target);
    setSearchParams({ chapter: String(chapterId), page: String(target + 1) }, { replace: true });
  };

  const navigatePage = async (direction: 1 | -1, skipCommit = false) => {
    if (!detail) return;
    const total = detail.pages.length;
    if (total === 0) return;
    if (!spread) {
      const target = activeIndex + direction;
      if (target < 0 || target >= total) return;
      await goToPage(target, skipCommit);
      return;
    }
    const start = Math.floor(activeIndex / 2) * 2;
    const lastStart = Math.floor((total - 1) / 2) * 2;
    const targetStart =
      direction > 0 ? Math.min(lastStart, start + 2) : Math.max(0, start - 2);
    if (targetStart === start) return;
    await goToPage(targetStart, skipCommit);
  };

  const markOkAndNext = async () => {
    if (!activePage || saving) return;
    const ok = await persistPage(activeIndex, "ok", comment);
    if (!ok) return;
    await navigatePage(1, true);
  };

  const toggleSpread = async () => {
    if (saving) return;
    const ok = await commitActiveIfDirty();
    if (!ok) return;
    setSpread((value) => !value);
  };

  const togglePageStatus = async (nextStatus: ReviewPageStatus) => {
    if (!activePage || saving) return;
    const status = activeEntry?.status === nextStatus ? "unchecked" : nextStatus;
    await persistPage(activeIndex, status, comment);
  };

  const saveComment = async () => {
    if (!activePage || saving) return;
    if (comment === savedComment) {
      toast.push("Заметка уже сохранена", "info");
      return;
    }
    const ok = await persistPage(activeIndex, activeEntry?.status || "unchecked", comment);
    if (ok) toast.push("Заметка сохранена", "success");
  };

  const changeChapterStatus = async (status: ReviewChapterStatus) => {
    if (!chapterId || chapterBusy) return;
    setChapterBusy(true);
    try {
      const response = await api.patch<ReviewUpdateResponse>(`/review/chapters/${chapterId}`, {
        status,
      });
      setDetail((current) => (current ? { ...current, review: response.review } : current));
      toast.push(
        status === "done"
          ? "Вычитка отмечена завершённой"
          : status === "in_progress"
            ? "Глава в работе"
            : "Статус вычитки сброшен",
        "success",
      );
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setChapterBusy(false);
    }
  };

  const resetReview = async () => {
    if (!chapterId) return;
    setResetBusy(true);
    try {
      const response = await api.delete<ReviewUpdateResponse>(`/review/chapters/${chapterId}`);
      setDetail((current) => (current ? { ...current, review: response.review } : current));
      setComment("");
      setResetOpen(false);
      toast.push("Вычитка сброшена", "success");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setResetBusy(false);
    }
  };

  const openFolder = async () => {
    if (!detail) return;
    try {
      await api.post("/stitch/open-folder", { path: detail.chapter.folder_path });
    } catch (err) {
      toast.push(errorMessage(err), "error");
    }
  };

  const closeReader = async () => {
    if (saving) return;
    const ok = await commitActiveIfDirty();
    if (!ok) return;
    setSearchParams({}, { replace: true });
    void loadList(true);
  };

  const openChapter = (id: number) => {
    setSearchParams({ chapter: String(id) });
  };

  // Горячие клавиши читалки: Q/E — листать, Пробел — «Норма» и на следующую,
  // Ctrl+Enter — сохранить, Esc — выйти.
  useEffect(() => {
    if (!chapterId || !detail || resetOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey && event.key === "Enter") {
        event.preventDefault();
        void saveComment();
        return;
      }
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        void closeReader();
      } else if (event.code === "KeyQ") {
        event.preventDefault();
        void navigatePage(-1);
      } else if (event.code === "KeyE") {
        event.preventDefault();
        void navigatePage(1);
      } else if (event.code === "Space") {
        event.preventDefault();
        void markOkAndNext();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const counts = useMemo(
    () => ({
      all: chapters.length,
      new: chapters.filter((item) => item.review.status === "new").length,
      in_progress: chapters.filter((item) => item.review.status === "in_progress").length,
      done: chapters.filter((item) => item.review.status === "done").length,
      issues: chapters.filter((item) => item.review.issue_pages > 0).length,
    }),
    [chapters],
  );

  const seriesOptions = useMemo(() => {
    const map = new Map<number, string>();
    for (const item of chapters) map.set(item.series_id, item.series_title);
    return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1], "ru"));
  }, [chapters]);

  const filteredChapters = useMemo(() => {
    const term = query.trim().toLowerCase();
    return chapters.filter((item) => {
      if (seriesFilter !== "all" && String(item.series_id) !== seriesFilter) return false;
      if (statusFilter === "issues") {
        if (item.review.issue_pages === 0) return false;
      } else if (statusFilter !== "all" && item.review.status !== statusFilter) {
        return false;
      }
      if (!term) return true;
      return (
        item.series_title.toLowerCase().includes(term) ||
        (item.series_title_original || "").toLowerCase().includes(term) ||
        item.label.toLowerCase().includes(term) ||
        (item.title || "").toLowerCase().includes(term) ||
        String(item.number ?? "").includes(term)
      );
    });
  }, [chapters, query, seriesFilter, statusFilter]);

  const groupedChapters = useMemo(() => {
    const map = new Map<number, { series_id: number; series_title: string; chapters: ReviewChapterSummary[] }>();
    for (const item of filteredChapters) {
      const group = map.get(item.series_id) || {
        series_id: item.series_id,
        series_title: item.series_title,
        chapters: [],
      };
      group.chapters.push(item);
      map.set(item.series_id, group);
    }
    return Array.from(map.values()).sort((a, b) => a.series_title.localeCompare(b.series_title, "ru"));
  }, [filteredChapters]);

  if (chapterId) {
    if (detailLoading && !detail) {
      return (
        <div className="page review-page">
          <LoadingBlock label="Открываем главу для вычитки…" />
        </div>
      );
    }
    if (detailError && !detail) {
      return (
        <div className="page review-page">
          <div className="head-actions">
            <button
              type="button"
              className="btn"
              onClick={() => {
                setSearchParams({}, { replace: true });
                void loadList(true);
              }}
            >
              <Icon name="chevronLeft" size={16} />
              К списку глав
            </button>
          </div>
          <ErrorBanner
            message={detailError}
            onRetry={() => {
              const params = new URLSearchParams(searchParams);
              setSearchParams({}, { replace: true });
              window.setTimeout(() => setSearchParams(params), 0);
            }}
          />
        </div>
      );
    }
    if (!detail) return null;

    const chapter = detail.chapter;
    const review = detail.review;
    const totalPages = detail.pages.length;
    const progress = totalPages > 0 ? (review.reviewed_pages / totalPages) * 100 : 0;
    const dirty = comment !== savedComment;
    const tone = pageTone(activeEntry);
    const spreadStart = Math.floor(activeIndex / 2) * 2;
    const visibleIndices = spread
      ? [spreadStart + 1, spreadStart].filter((index) => index >= 0 && index < totalPages)
      : [activeIndex];
    const chapterStatus = review.status;

    return (
      <div className="page review-page review-reader-page">
        <header className="review-reader-head">
          <div className="review-reader-title">
            <button type="button" className="btn btn-sm" onClick={() => void closeReader()} disabled={saving}>
              <Icon name="chevronLeft" size={15} />
              К списку
            </button>
            <div>
              <span className="eyebrow">Просмотр · вычитка</span>
              <h1>{chapter.series_title}</h1>
              <p>
                {chapter.label}
                {chapter.title ? ` — ${chapter.title}` : ""}
              </p>
            </div>
          </div>
          <div className="review-reader-status">
            <span className={`status-chip ${reviewStatusTone(chapterStatus)}`}>
              {reviewStatusLabel(chapterStatus)}
            </span>
            <span className="pill pill-blue">
              Проверено {review.reviewed_pages} / {review.pages_total}
            </span>
            {review.issue_pages > 0 ? (
              <span className="status-chip chip-red">Замечаний: {review.issue_pages}</span>
            ) : null}
            {chapterStatus === "new" ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={chapterBusy}
                onClick={() => void changeChapterStatus("in_progress")}
              >
                Взять в работу
              </button>
            ) : null}
            {chapterStatus === "done" ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={chapterBusy}
                onClick={() => void changeChapterStatus("in_progress")}
              >
                Вернуть в работу
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-sm btn-primary-soft"
                disabled={chapterBusy}
                onClick={() => void changeChapterStatus("done")}
                title={
                  review.reviewed_pages < totalPages
                    ? `Осталось проверить страниц: ${totalPages - review.reviewed_pages}`
                    : "Все страницы проверены"
                }
              >
                <Icon name="check" size={15} />
                Завершить вычитку
              </button>
            )}
          </div>
        </header>

        <div className={`review-reader-layout ${pagesOpen ? "has-pages" : ""}`}>
          <aside className={`card review-pages-panel ${pagesOpen ? "is-open" : ""}`}>
            <div className="review-panel-head">
              <strong>Страницы</strong>
              <span className="count-chip count-ink">{totalPages}</span>
            </div>
            <div className="review-pages-list">
              {detail.pages.map((page) => {
                const entry = review.entries?.[page.filename];
                const isActive = page.index === activeIndex;
                const itemTone = pageTone(entry);
                return (
                  <button
                    key={page.filename}
                    type="button"
                    className={`review-page-item ${isActive ? "is-active" : ""} ${itemTone ? `is-${itemTone}` : ""}`}
                    onClick={() => void goToPage(page.index)}
                    disabled={saving}
                    title={`${page.filename}${entry?.comment ? ` — ${entry.comment}` : ""}`}
                  >
                    <span className="review-page-item-thumb">
                      <img src={page.thumb_url} alt="" loading="lazy" />
                    </span>
                    <span className="review-page-item-main">
                      <strong>Стр. {page.index + 1}</strong>
                      <small>
                        {page.width && page.height
                          ? `${page.width}×${page.height}`
                          : formatBytes(page.size)}
                      </small>
                    </span>
                    <span className={`review-page-dot ${itemTone ? `is-${itemTone}` : ""}`} />
                  </button>
                );
              })}
            </div>
          </aside>

          <section className="card review-stage-card">
            <div className="review-toolbar">
              <div className="review-toolbar-group">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void navigatePage(-1)}
                  disabled={saving || activeIndex <= 0}
                  title="Предыдущая страница (Q)"
                >
                  <Icon name="chevronLeft" size={15} />
                </button>
                <span className="review-page-counter">
                  {activeIndex + 1} / {totalPages}
                </span>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void navigatePage(1)}
                  disabled={
                    saving ||
                    (spread
                      ? Math.floor(activeIndex / 2) * 2 >= Math.floor((totalPages - 1) / 2) * 2
                      : activeIndex >= totalPages - 1)
                  }
                  title="Следующая страница (E)"
                >
                  <Icon name="chevronRight" size={15} />
                </button>
              </div>
              <div className="review-toolbar-group">
                <button
                  type="button"
                  className={`btn btn-sm ${spread ? "is-active" : ""}`}
                  onClick={() => void toggleSpread()}
                  disabled={saving}
                  title="Показать две страницы рядом (справа — меньшая, слева — большая)"
                >
                  <Icon name="book" size={15} />
                  Разворот
                </button>
                <select
                  value={fitMode}
                  onChange={(event) => setFitMode(event.target.value as ReviewFitMode)}
                  aria-label="Масштаб страницы"
                >
                  <option value="height">По высоте</option>
                  <option value="width">По ширине</option>
                  <option value="actual">100%</option>
                </select>
                <button
                  type="button"
                  className={`btn btn-sm ${pagesOpen ? "is-active" : ""}`}
                  onClick={() => setPagesOpen((value) => !value)}
                  title="Показать или скрыть список страниц"
                >
                  Страницы
                </button>
              </div>
            </div>

            <div
              className={`review-canvas mode-${fitMode} ${
                spread ? "is-spread" : "is-single"
              } ${visibleIndices.length === 2 ? "has-two" : ""}`}
            >
              <div className="review-pages-row">
                {visibleIndices.map((index) => {
                  const page = detail.pages[index];
                  if (!page) return null;
                  const entry = review.entries?.[page.filename];
                  const pageState = pageTone(entry);
                  const isActive = index === activeIndex;
                  return (
                    <figure
                      key={page.filename}
                      className={`review-page-figure ${isActive ? "is-active" : ""} ${
                        pageState ? `is-${pageState}` : ""
                      }`}
                      onClick={() => {
                        if (!isActive && !saving) void goToPage(index);
                      }}
                      title={isActive ? "Текущая страница" : "Сделать страницей для заметок"}
                    >
                      <span className="review-page-label">Стр. {index + 1}</span>
                      {pageState ? (
                        <span className={`review-page-badge is-${pageState}`}>
                          {pageState === "ok" ? "Норма" : "Правка"}
                        </span>
                      ) : null}
                      <img
                        src={page.url}
                        alt={`Страница ${index + 1}: ${page.filename}`}
                        draggable={false}
                      />
                    </figure>
                  );
                })}
              </div>
            </div>

            <div className="review-stage-foot">
              <span>
                {activePage
                  ? `${activePage.filename} · ${activePage.width && activePage.height ? `${activePage.width}×${activePage.height}` : formatBytes(activePage.size)}`
                  : ""}
              </span>
              <span className="review-keys-hint">Q/E — листать · Пробел — норма и далее · Ctrl+Enter — сохранить заметку</span>
            </div>
          </section>

          <aside className="card review-notes-panel">
            <div className="review-notes-head">
              <div>
                <span className="eyebrow">Вычитка</span>
                <h2>Страница {activeIndex + 1}</h2>
              </div>
              {tone ? (
                <span className={`status-chip ${tone === "ok" ? "chip-green" : "chip-red"}`}>
                  {tone === "ok" ? "Норма" : "Правка"}
                </span>
              ) : (
                <span className="status-chip chip-muted">Не проверено</span>
              )}
            </div>
            {activePage ? <p className="review-notes-file">{activePage.filename}</p> : null}

            <div className="review-mark-buttons">
              <button
                type="button"
                className={`review-mark-btn is-ok ${activeEntry?.status === "ok" ? "is-active" : ""}`}
                disabled={saving || !activePage}
                aria-pressed={activeEntry?.status === "ok"}
                onClick={() => void markOkAndNext()}
                title="Страница проверена, правок нет — отметить и перейти к следующей (Пробел)"
              >
                <Icon name="check" size={16} />
                Норма
              </button>
              <button
                type="button"
                className={`review-mark-btn is-issue ${activeEntry?.status === "issue" ? "is-active" : ""}`}
                disabled={saving || !activePage}
                aria-pressed={activeEntry?.status === "issue"}
                onClick={() => void togglePageStatus("issue")}
                title="Нужна правка (нажмите повторно, чтобы снять отметку)"
              >
                <Icon name="alert" size={16} />
                Правка
              </button>
            </div>

            <label className="field review-comment-field">
              <span>Заметка к странице</span>
              <textarea
                rows={7}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                placeholder="Что поправить: опечатка, съехал шрифт, не переведён звук…"
                disabled={!activePage}
              />
            </label>
            <div className="review-notes-actions">
              <span className={dirty ? "review-dirty" : "review-saved"}>
                {saving ? "Сохраняем…" : dirty ? "Есть несохранённые изменения" : "Заметка сохранена"}
              </span>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void saveComment()}
                disabled={saving || !dirty || !activePage}
              >
                Сохранить
              </button>
            </div>

            <div className="review-progress-box">
              <div className="review-progress-row">
                <span>Проверено страниц</span>
                <strong>
                  {review.reviewed_pages} / {totalPages}
                </strong>
              </div>
              <ProgressBar
                value={progress}
                tone={review.status === "done" ? "green" : "accent"}
                compact
              />
              <div className="review-progress-meta">
                <span>Норма: {review.ok_pages}</span>
                <span>Замечаний: {review.issue_pages}</span>
              </div>
              {review.updated_at ? (
                <div className="review-progress-updated">
                  Обновлено: {fmtDateTime(review.updated_at)}
                </div>
              ) : null}
            </div>

            <div className="review-notes-footer">
              <button type="button" className="btn btn-sm" onClick={() => void openFolder()}>
                <Icon name="folder" size={15} />
                Открыть папку
              </button>
              <button
                type="button"
                className="btn btn-sm btn-ghost-danger"
                onClick={() => setResetOpen(true)}
                disabled={saving || chapterBusy}
              >
                <Icon name="trash" size={15} />
                Сбросить вычитку
              </button>
            </div>
          </aside>
        </div>

        <ConfirmDialog
          open={resetOpen}
          title="Сбросить вычитку?"
          message={
            <div className="review-reset-message">
              Все отметки и заметки главы «{chapter.series_title} · {chapter.label}» будут удалены.
              Сами переведённые страницы не затрагиваются.
            </div>
          }
          confirmLabel="Сбросить"
          busy={resetBusy}
          onConfirm={() => void resetReview()}
          onClose={() => setResetOpen(false)}
        />
      </div>
    );
  }

  if (listLoading && chapters.length === 0) {
    return (
      <div className="page review-page">
        <LoadingBlock label="Собираем готовые главы…" />
      </div>
    );
  }

  if (listError && chapters.length === 0) {
    return (
      <div className="page review-page">
        <ErrorBanner message={listError} onRetry={() => void loadList()} />
      </div>
    );
  }

  return (
    <div className="page review-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Пайплайн · после перевода</span>
          <h1>Просмотр</h1>
          <p>
            Вычитка готовой манги: читайте запечённые страницы глав из папки translated, отмечайте страницы
            «Норма» или «Правка» и оставляйте заметки. Прогресс хранится рядом с главой в review.json, а
            последняя открытая страница запоминается для продолжения.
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
            onClick={() => void loadList(true)}
            disabled={listLoading || listRefreshing}
          >
            <Icon name="refresh" size={16} />
            {listRefreshing ? "Обновляем…" : "Обновить"}
          </button>
        </div>
      </header>

      {listError ? <ErrorBanner message={listError} onRetry={() => void loadList()} /> : null}

      {chapters.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="eye"
            title="Готовых глав для вычитки пока нет"
            text="Глава появится здесь после того, как в её папке translated окажутся запечённые переведённые страницы."
            action={
              <Link to="/translation" className="btn btn-primary">
                <Icon name="translate" size={16} />
                Открыть перевод
              </Link>
            }
          />
        </div>
      ) : (
        <>
          <div className="toolbar library-toolbar">
            <label className="search-box">
              <Icon name="search" size={17} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Поиск по тайтлу или главе…"
                aria-label="Поиск по готовым главам"
              />
              {query ? (
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setQuery("")}
                  aria-label="Очистить поиск"
                >
                  <Icon name="x" size={14} />
                </button>
              ) : null}
            </label>
            <select
              value={seriesFilter}
              onChange={(event) => setSeriesFilter(event.target.value)}
              aria-label="Фильтр по тайтлу"
            >
              <option value="all">Все тайтлы</option>
              {seriesOptions.map(([id, title]) => (
                <option key={id} value={String(id)}>
                  {title}
                </option>
              ))}
            </select>
            <div className="library-view-tabs" role="group" aria-label="Фильтр по статусу вычитки">
              {(
                [
                  ["all", "Все", counts.all],
                  ["new", "Не начато", counts.new],
                  ["in_progress", "В работе", counts.in_progress],
                  ["done", "Вычитано", counts.done],
                  ["issues", "С замечаниями", counts.issues],
                ] as Array<[ReviewListFilter, string, number]>
              ).map(([value, label, count]) => (
                <button
                  key={value}
                  type="button"
                  className={`library-view-tab ${statusFilter === value ? "is-active" : ""}`}
                  onClick={() => setStatusFilter(value)}
                >
                  {label}
                  <span>{count}</span>
                </button>
              ))}
            </div>
            <span className="toolbar-count">
              Показано {filteredChapters.length} из {chapters.length} глав
            </span>
          </div>

          {groupedChapters.length === 0 ? (
            <div className="card">
              <EmptyState
                icon="search"
                title="Главы не найдены"
                text="Измените поиск или фильтр по статусу вычитки."
                action={
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setQuery("");
                      setSeriesFilter("all");
                      setStatusFilter("all");
                    }}
                  >
                    Сбросить фильтры
                  </button>
                }
              />
            </div>
          ) : (
            <div className="review-series-list">
              {groupedChapters.map((group) => (
                <section key={group.series_id} className="card review-series-card">
                  <div className="review-series-head">
                    <div>
                      <h2>{group.series_title}</h2>
                      <small>
                        {group.chapters.length}{" "}
                        {plural(group.chapters.length, ["глава", "главы", "глав"])}
                      </small>
                    </div>
                  </div>
                  <div className="review-chapter-grid">
                    {group.chapters.map((item) => (
                      <ReviewCard key={item.chapter_id} item={item} onOpen={openChapter} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
