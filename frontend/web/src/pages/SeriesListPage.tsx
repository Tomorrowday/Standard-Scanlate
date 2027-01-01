import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { SeriesFormModal } from "../components/SeriesFormModal";
import { EmptyState, ErrorBanner, LoadingBlock, PlatformBadge, SegmentedStat, useToast } from "../components/ui";
import {
  PLATFORM_OPTIONS,
  SERIES_STATUS_NAMES,
  daysUntil,
  fmtDateShort,
  nextReleaseSourceLabel,
  relativeTime,
  truncate,
} from "../format";
import type { SeriesDetail, SeriesSummary } from "../types";

type SortKey = "default" | "updated" | "chapters" | "activity" | "custom";
type ViewMode = "grid" | "list";

const VIEW_STORAGE_KEY = "series-view-mode";
const ARCHIVE_STORAGE_KEY = "series-archive-open";

function readStored<T extends string>(key: string, fallback: T, allowed: T[]): T {
  try {
    const value = window.localStorage.getItem(key);
    if (value && (allowed as string[]).includes(value)) return value as T;
  } catch {
    // localStorage может быть недоступен — не критично.
  }
  return fallback;
}

function SeriesCover({
  series,
  size = "md",
}: {
  series: Pick<SeriesSummary, "cover_url" | "title_ru" | "title_original">;
  size?: "sm" | "md" | "lg";
}) {
  const [failed, setFailed] = useState(false);
  if (!series.cover_url || failed) {
    return (
      <div className={`series-cover cover-fallback cover-${size}`} aria-hidden="true">
        <span>{(series.title_ru || series.title_original || "漫").trim().slice(0, 1)}</span>
      </div>
    );
  }
  return (
    <div className={`series-cover cover-${size}`}>
      <img
        src={series.cover_url}
        alt=""
        loading="lazy"
        draggable={false}
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

export { SeriesCover };

function seriesOrderKey(a: SeriesSummary, b: SeriesSummary): number {
  return (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id;
}

// Прямоугольник карточки в координатах документа без учёта transform:
// FLIP-анимация и hover-подъём сдвигают getBoundingClientRect(), из-за чего
// hit-test во время перетаскивания попадает в карточку, которая ещё летит
// на новое место, и порядок дёргается туда-сюда.
function layoutRect(element: HTMLElement): DOMRect {
  let left = 0;
  let top = 0;
  let node: HTMLElement | null = element;
  while (node) {
    left += node.offsetLeft;
    top += node.offsetTop;
    const parent = node.offsetParent as HTMLElement | null;
    if (parent) {
      left += parent.clientLeft;
      top += parent.clientTop;
    }
    node = parent;
  }
  return new DOMRect(left, top, element.offsetWidth, element.offsetHeight);
}

export function SeriesListPage() {
  const toast = useToast();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [series, setSeries] = useState<SeriesSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [platform, setPlatform] = useState("all");
  const [sort, setSort] = useState<SortKey>("custom");
  const [view, setView] = useState<ViewMode>(() => readStored(VIEW_STORAGE_KEY, "grid", ["grid", "list"]));
  const [archivedOpen, setArchivedOpen] = useState<boolean>(
    () => readStored(ARCHIVE_STORAGE_KEY, "0", ["0", "1"]) === "1",
  );
  const [formOpen, setFormOpen] = useState(false);
  const [checking, setChecking] = useState<Record<number, boolean>>({});
  const [archiving, setArchiving] = useState<Record<number, boolean>>({});
  const [ordering, setOrdering] = useState(false);
  const [dragId, setDragId] = useState<number | null>(null);

  const seriesRef = useRef(series);
  seriesRef.current = series;
  const cardRefs = useRef(new Map<number, HTMLElement>());
  const flipRectsRef = useRef<Map<number, DOMRect> | null>(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);

  // FLIP-анимация: после изменения порядка карточки плавно переезжают на новые места.
  useLayoutEffect(() => {
    const previous = flipRectsRef.current;
    if (!previous) return;
    flipRectsRef.current = null;
    cardRefs.current.forEach((element, id) => {
      const before = previous.get(id);
      if (!before) return;
      const after = element.getBoundingClientRect();
      const dx = before.left - after.left;
      const dy = before.top - after.top;
      if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
      element.animate(
        [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "translate(0, 0)" }],
        { duration: 260, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" },
      );
    });
  }, [series]);

  useEffect(
    () => () => {
      dragCleanupRef.current?.();
      document.body.classList.remove("is-series-dragging");
    },
    [],
  );

  useEffect(() => {
    try {
      window.localStorage.setItem(VIEW_STORAGE_KEY, view);
    } catch {
      // ignore
    }
  }, [view]);

  useEffect(() => {
    try {
      window.localStorage.setItem(ARCHIVE_STORAGE_KEY, archivedOpen ? "1" : "0");
    } catch {
      // ignore
    }
  }, [archivedOpen]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await api.get<SeriesSummary[]>("/series");
      setSeries(data);
      setError(null);
    } catch (err) {
      if (!silent) setError(errorMessage(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (searchParams.get("new") === "1") {
      setFormOpen(true);
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase();
    const list = series.filter((item) => {
      if (platform !== "all" && item.platform !== platform) return false;
      if (!term) return true;
      return (
        item.title_original.toLowerCase().includes(term) ||
        (item.title_ru || "").toLowerCase().includes(term) ||
        item.platform_name.toLowerCase().includes(term)
      );
    });
    const time = (value?: string | null) => {
      if (!value) return 0;
      const parsed = Date.parse(value);
      return Number.isFinite(parsed) ? parsed : 0;
    };
    if (sort === "updated") {
      list.sort(
        (a, b) =>
          time(b.latest_release_at || b.updated_at) - time(a.latest_release_at || a.updated_at) || b.id - a.id,
      );
    } else if (sort === "chapters") {
      list.sort((a, b) => b.chapters_total - a.chapters_total || b.id - a.id);
    } else if (sort === "activity") {
      list.sort(
        (a, b) => time(b.last_activity_at || b.updated_at) - time(a.last_activity_at || a.updated_at) || b.id - a.id,
      );
    } else if (sort === "custom") {
      list.sort(seriesOrderKey);
    }
    return list;
  }, [series, query, platform, sort]);

  const activeSeries = useMemo(() => filtered.filter((item) => !item.archived), [filtered]);
  const archivedSeries = useMemo(() => filtered.filter((item) => item.archived), [filtered]);
  const totalArchived = useMemo(() => series.filter((item) => item.archived).length, [series]);

  const checkSeries = async (item: SeriesSummary) => {
    setChecking((current) => ({ ...current, [item.id]: true }));
    try {
      await api.post(`/series/${item.id}/check`);
      toast.push(`«${item.title_ru || item.title_original}»: проверка поставлена в очередь`);
      window.setTimeout(() => {
        void load(true);
        setChecking((current) => ({ ...current, [item.id]: false }));
      }, 2500);
    } catch (err) {
      toast.push(errorMessage(err), "error");
      setChecking((current) => ({ ...current, [item.id]: false }));
    }
  };

  const toggleArchive = async (item: SeriesSummary) => {
    if (archiving[item.id]) return;
    const next = !item.archived;
    setArchiving((current) => ({ ...current, [item.id]: true }));
    try {
      await api.patch(`/series/${item.id}`, { archived: next });
      setSeries((current) => current.map((row) => (row.id === item.id ? { ...row, archived: next } : row)));
      toast.push(
        next
          ? `«${item.title_ru || item.title_original}» перенесён в архив`
          : `«${item.title_ru || item.title_original}» возвращён из архива`,
      );
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setArchiving((current) => {
        const copy = { ...current };
        delete copy[item.id];
        return copy;
      });
    }
  };

  const combinedOrderIds = (rows: SeriesSummary[]) => [
    ...rows
      .filter((row) => !row.archived)
      .sort(seriesOrderKey)
      .map((row) => row.id),
    ...rows
      .filter((row) => row.archived)
      .sort(seriesOrderKey)
      .map((row) => row.id),
  ];

  const applySeriesOrder = (ids: number[], animate: boolean) => {
    const current = seriesRef.current;
    const positions = new Map(ids.map((id, index) => [id, index]));
    if (animate) {
      const rects = new Map<number, DOMRect>();
      cardRefs.current.forEach((element, id) => {
        element.getAnimations().forEach((animation) => animation.cancel());
        rects.set(id, element.getBoundingClientRect());
      });
      flipRectsRef.current = rects;
    }
    const next = current.map((row) => ({
      ...row,
      sort_order: positions.get(row.id) ?? row.sort_order,
    }));
    seriesRef.current = next;
    setSeries(next);
  };

  // Перетаскиваемый тайтл встаёт ровно на место карточки, над которой его отпустили.
  const moveSeriesLocal = (draggedId: number, targetId: number): boolean => {
    const current = seriesRef.current;
    const dragged = current.find((row) => row.id === draggedId);
    const target = current.find((row) => row.id === targetId);
    if (!dragged || !target || dragged.archived !== target.archived) return false;
    const activeIds = current
      .filter((row) => !row.archived)
      .sort(seriesOrderKey)
      .map((row) => row.id);
    const archivedIds = current
      .filter((row) => row.archived)
      .sort(seriesOrderKey)
      .map((row) => row.id);
    const groupIds = dragged.archived ? archivedIds : activeIds;
    const fromIndex = groupIds.indexOf(draggedId);
    const targetIndex = groupIds.indexOf(targetId);
    if (fromIndex < 0 || targetIndex < 0 || fromIndex === targetIndex) return false;
    groupIds.splice(fromIndex, 1);
    groupIds.splice(targetIndex, 0, draggedId);
    applySeriesOrder([...activeIds, ...archivedIds], true);
    return true;
  };

  const beginPointerDrag = (item: SeriesSummary, event: ReactPointerEvent<HTMLElement>) => {
    if (sort !== "custom" || ordering || event.button !== 0) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest("a, button, input, select, textarea, label")) return;
    if (dragCleanupRef.current) return;
    const card = cardRefs.current.get(item.id);
    if (!card) return;
    event.preventDefault();

    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    const initialRect = card.getBoundingClientRect();
    const initialSeries = seriesRef.current;
    const initialKey = combinedOrderIds(initialSeries).join(",");
    let started = false;
    let changed = false;
    let clone: HTMLElement | null = null;
    let rafId: number | null = null;
    let lastX = startX;
    let lastY = startY;
    let offsetX = 0;
    let offsetY = 0;

    const moveClone = () => {
      if (!clone) return;
      clone.style.transform = `translate3d(${lastX - offsetX}px, ${lastY - offsetY}px, 0) scale(1.02) rotate(0.4deg)`;
    };

    const updateTarget = () => {
      if (!started) return;
      const docX = lastX + window.scrollX;
      const docY = lastY + window.scrollY;
      let targetId: number | null = null;
      for (const [id, element] of cardRefs.current) {
        if (id === item.id || element.offsetParent === null) continue;
        const rect = layoutRect(element);
        if (docX >= rect.left && docX <= rect.right && docY >= rect.top && docY <= rect.bottom) {
          targetId = id;
          break;
        }
      }
      if (targetId === null) return;
      if (moveSeriesLocal(item.id, targetId)) changed = true;
    };

    const autoScrollStep = () => {
      if (!started) return;
      const edge = 110;
      const maxSpeed = 22;
      let speed = 0;
      if (lastY < edge) {
        speed = -Math.ceil((1 - Math.max(lastY, 0) / edge) * maxSpeed);
      } else if (lastY > window.innerHeight - edge) {
        speed = Math.ceil((1 - Math.max(window.innerHeight - lastY, 0) / edge) * maxSpeed);
      }
      if (speed !== 0) {
        window.scrollBy(0, speed);
        updateTarget();
      }
      rafId = window.requestAnimationFrame(autoScrollStep);
    };

    const onWheel = (wheelEvent: WheelEvent) => {
      if (!started) return;
      wheelEvent.preventDefault();
      const unit =
        wheelEvent.deltaMode === 1 ? 16 : wheelEvent.deltaMode === 2 ? window.innerHeight : 1;
      window.scrollBy(0, wheelEvent.deltaY * unit);
      updateTarget();
    };

    const onPointerMove = (moveEvent: PointerEvent) => {
      if (moveEvent.pointerId !== pointerId) return;
      lastX = moveEvent.clientX;
      lastY = moveEvent.clientY;
      if (!started) {
        if (Math.hypot(lastX - startX, lastY - startY) < 6) return;
        started = true;
        offsetX = startX - initialRect.left;
        offsetY = startY - initialRect.top;
        clone = card.cloneNode(true) as HTMLElement;
        clone.removeAttribute("data-series-id");
        clone.classList.remove("is-dragging");
        clone.classList.add("series-drag-ghost");
        clone.style.width = `${initialRect.width}px`;
        clone.style.height = `${initialRect.height}px`;
        clone.style.left = "0";
        clone.style.top = "0";
        moveClone();
        document.body.appendChild(clone);
        document.body.classList.add("is-series-dragging");
        window.addEventListener("wheel", onWheel, { capture: true, passive: false });
        setDragId(item.id);
        rafId = window.requestAnimationFrame(autoScrollStep);
      }
      moveEvent.preventDefault();
      moveClone();
      updateTarget();
    };

    const cleanup = () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerCancel);
      window.removeEventListener("wheel", onWheel, true);
      if (rafId !== null) window.cancelAnimationFrame(rafId);
      document.body.classList.remove("is-series-dragging");
      if (clone) {
        clone.remove();
        clone = null;
      }
      setDragId(null);
      if (dragCleanupRef.current === cleanup) dragCleanupRef.current = null;
    };

    const onPointerUp = (upEvent: PointerEvent) => {
      if (upEvent.pointerId !== pointerId) return;
      if (!started) {
        cleanup();
        return;
      }
      upEvent.preventDefault();
      const finalIds = combinedOrderIds(seriesRef.current);
      const finalKey = finalIds.join(",");
      cleanup();
      // После перетаскивания гасим случайный клик по элементам под курсором.
      const suppressClick = (clickEvent: MouseEvent) => {
        clickEvent.preventDefault();
        clickEvent.stopPropagation();
      };
      window.addEventListener("click", suppressClick, true);
      window.setTimeout(() => window.removeEventListener("click", suppressClick, true), 60);
      if (!changed || finalKey === initialKey) return;
      setOrdering(true);
      void (async () => {
        try {
          await api.put("/series/order", { ids: finalIds });
        } catch (err) {
          toast.push(errorMessage(err), "error");
          seriesRef.current = initialSeries;
          setSeries(initialSeries);
          void load(true);
        } finally {
          setOrdering(false);
        }
      })();
    };

    const onPointerCancel = (cancelEvent: PointerEvent) => {
      if (cancelEvent.pointerId !== pointerId) return;
      if (started && changed) {
        seriesRef.current = initialSeries;
        setSeries(initialSeries);
      }
      cleanup();
    };

    dragCleanupRef.current = cleanup;
    window.addEventListener("pointermove", onPointerMove, { passive: false });
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerCancel);
  };

  const dragClass = (item: SeriesSummary) => {
    if (sort !== "custom") return "";
    return " is-draggable" + (dragId === item.id ? " is-dragging" : "");
  };

  const onSaved = (saved: SeriesDetail) => {
    navigate(`/series/${saved.id}`);
  };

  const renderActionButtons = (item: SeriesSummary) => (
    <>
      <button
        type="button"
        className="btn btn-sm"
        onClick={() => void checkSeries(item)}
        disabled={Boolean(checking[item.id]) || !item.is_tracked || item.platform === "other"}
        title={item.platform === "other" ? "Мониторинг этой площадки не поддерживается" : "Проверить источник"}
      >
        <Icon name={checking[item.id] ? "clock" : "refresh"} size={14} />
        {checking[item.id] ? "В очереди" : "Проверить"}
      </button>
      <button
        type="button"
        className="btn btn-sm btn-ghost"
        onClick={() => void toggleArchive(item)}
        disabled={Boolean(archiving[item.id])}
        title={item.archived ? "Вернуть из архива" : "Перенести в архив"}
      >
        <Icon name="archive" size={14} />
        {item.archived ? "Из архива" : "В архив"}
      </button>
      <Link to={`/series/${item.id}`} className="btn btn-sm btn-primary-soft">
        Открыть
        <Icon name="chevronRight" size={14} />
      </Link>
    </>
  );

  const renderCard = (item: SeriesSummary) => {
    const title = item.title_ru || item.title_original;
    const percentDownloaded = item.chapters_released > 0 ? (item.chapters_downloaded / item.chapters_released) * 100 : 0;
    const percentTranslated = item.chapters_released > 0 ? (item.chapters_translated / item.chapters_released) * 100 : 0;
    const percentPublished = item.chapters_translated > 0 ? (item.chapters_published / item.chapters_translated) * 100 : 0;
    const wait = item.next_release ? daysUntil(item.next_release.date) : null;
    return (
      <article
        key={item.id}
        data-series-id={item.id}
        ref={(element) => {
          if (element) cardRefs.current.set(item.id, element);
          else cardRefs.current.delete(item.id);
        }}
        onPointerDown={(event) => beginPointerDrag(item, event)}
        className={`card series-card ${item.last_check_status === "error" ? "has-error" : ""}${dragClass(item)}`}
      >
        <div className="series-card-top">
          <SeriesCover series={item} />
          <div className="series-card-info">
            <div className="series-card-badges">
              <PlatformBadge platform={item.platform} name={item.platform_name} />
              {!item.is_tracked ? <span className="status-chip chip-muted">Не отслеживается</span> : null}
              {item.status !== "ongoing" ? (
                <span className="status-chip chip-muted">{SERIES_STATUS_NAMES[item.status] || item.status}</span>
              ) : null}
              {item.last_check_status === "error" ? (
                <span className="status-chip chip-red" title={item.last_check_error || ""}>
                  <Icon name="alert" size={12} /> Ошибка проверки
                </span>
              ) : null}
            </div>
            <Link to={`/series/${item.id}`} className="series-card-title">
              {title}
            </Link>
            {item.title_ru ? (
              <span className="series-card-original" lang="ja">
                {item.title_original}
              </span>
            ) : null}
            <div className="series-card-meta">
              <span>
                <Icon name="clock" size={13} />
                {item.last_checked_at ? `Проверен ${relativeTime(item.last_checked_at)}` : "Ещё не проверялся"}
              </span>
              <span>
                <Icon name="book" size={13} />
                {item.latest_chapter ? `Последняя: ${item.latest_chapter.label}` : "Глав пока нет"}
              </span>
            </div>
          </div>
        </div>

        {item.next_release ? (
          <div className={`next-line next-${item.next_release.source}`}>
            <span className="next-line-date">
              <Icon name="calendar" size={15} />
              {fmtDateShort(item.next_release.date)}
            </span>
            <span className="next-line-source">
              {nextReleaseSourceLabel(item.next_release.source)}
              {wait && wait.days >= 0 && wait.days <= 14 ? ` · ${wait.label}` : ""}
            </span>
            {item.next_release.note ? (
              <span className="next-line-note" title={item.next_release.note}>
                {truncate(item.next_release.note.replace(/^Анонс:\s*/i, ""), 46)}
              </span>
            ) : null}
          </div>
        ) : item.status === "completed" ? (
          <div className="next-line next-none">
            <Icon name="check" size={15} />
            <span>Тайтл завершён — следующая глава не ожидается</span>
          </div>
        ) : (
          <div className="next-line next-none">
            <Icon name="calendar" size={15} />
            <span>Следующая глава: дата пока неизвестна</span>
          </div>
        )}

        <div className="series-stats">
          <div>
            <strong>{item.chapters_released}</strong>
            <span>вышло</span>
          </div>
          <div>
            <strong>{item.chapters_downloaded}</strong>
            <span>скачано</span>
          </div>
          <div>
            <strong>{item.chapters_translated}</strong>
            <span>переведено</span>
          </div>
          <div>
            <strong>{item.chapters_published}</strong>
            <span>выложено</span>
          </div>
          <div className="series-stats-bars">
            <span>
              Скачано <b>{Math.round(percentDownloaded)}%</b>
            </span>
            <SegmentedStat value={item.chapters_downloaded} total={item.chapters_released} tone="accent" />
            <span>
              Перевод <b>{Math.round(percentTranslated)}%</b>
            </span>
            <SegmentedStat value={item.chapters_translated} total={item.chapters_released} tone="blue" />
            <span>
              Выкладка <b>{Math.round(percentPublished)}%</b>
            </span>
            <SegmentedStat value={item.chapters_published} total={item.chapters_translated} tone="green" />
          </div>
        </div>

        {item.last_check_status === "error" && item.last_check_error ? (
          <div className="series-error" title={item.last_check_error}>
            <Icon name="alert" size={14} />
            <span>{truncate(item.last_check_error, 150)}</span>
          </div>
        ) : null}

        <div className="series-card-foot">
          <span className="series-queue-note">
            {item.chapters_awaiting_translation > 0
              ? `Ждут перевода: ${item.chapters_awaiting_translation}`
              : item.chapters_awaiting_publish > 0
                ? `Ждут выкладки: ${item.chapters_awaiting_publish}`
                : item.chapters_total > 0
                  ? "Всё отмечено"
                  : "Нет глав"}
          </span>
          <div className="series-card-actions">{renderActionButtons(item)}</div>
        </div>
      </article>
    );
  };

  const renderRow = (item: SeriesSummary) => {
    const title = item.title_ru || item.title_original;
    const wait = item.next_release ? daysUntil(item.next_release.date) : null;
    return (
      <article
        key={item.id}
        data-series-id={item.id}
        ref={(element) => {
          if (element) cardRefs.current.set(item.id, element);
          else cardRefs.current.delete(item.id);
        }}
        onPointerDown={(event) => beginPointerDrag(item, event)}
        className={`card series-row ${item.last_check_status === "error" ? "has-error" : ""}${dragClass(item)}`}
      >
        <SeriesCover series={item} size="sm" />
        <div className="series-row-main">
          <div className="series-row-title-line">
            <Link to={`/series/${item.id}`} className="series-row-title" title={title}>
              {title}
            </Link>
            {item.status !== "ongoing" ? (
              <span className="status-chip chip-muted">{SERIES_STATUS_NAMES[item.status] || item.status}</span>
            ) : null}
            {item.last_check_status === "error" ? (
              <span className="status-chip chip-red" title={item.last_check_error || ""}>
                <Icon name="alert" size={11} /> Ошибка
              </span>
            ) : null}
          </div>
          <span className="series-row-sub">
            {item.platform_name}
            {item.title_ru ? ` · ${item.title_original}` : ""}
            {item.latest_chapter ? ` · ${item.latest_chapter.label}` : ""}
          </span>
        </div>
        <div className="series-row-next">
          {item.next_release ? (
            <>
              <Icon name="calendar" size={13} />
              <span>
                {fmtDateShort(item.next_release.date)} · {nextReleaseSourceLabel(item.next_release.source)}
                {wait && wait.days >= 0 && wait.days <= 14 ? ` · ${wait.label}` : ""}
              </span>
            </>
          ) : item.status === "completed" ? (
            <>
              <Icon name="check" size={13} />
              <span>Завершён</span>
            </>
          ) : (
            <>
              <Icon name="calendar" size={13} />
              <span>Дата неизвестна</span>
            </>
          )}
        </div>
        <div className="series-row-stats">
          <span title="Вышло глав">
            <strong>{item.chapters_released}</strong>вышло
          </span>
          <span title="Скачано глав">
            <strong>{item.chapters_downloaded}</strong>скачано
          </span>
          <span title="Переведено глав">
            <strong>{item.chapters_translated}</strong>переведено
          </span>
          <span title="Выложено глав">
            <strong>{item.chapters_published}</strong>выложено
          </span>
        </div>
        <div className="series-row-actions">{renderActionButtons(item)}</div>
      </article>
    );
  };

  if (loading && series.length === 0) {
    return (
      <div className="page">
        <LoadingBlock label="Загружаем список тайтлов…" />
      </div>
    );
  }

  return (
    <div className="page series-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Библиотека</span>
          <h1>Тайтлы</h1>
          <p>Карточки онгоингов: прогресс по трём статусам, следующая глава и состояние мониторинга.</p>
        </div>
        <div className="head-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setFormOpen(true);
            }}
          >
            <Icon name="plus" size={17} />
            Добавить тайтл
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      {series.length > 0 ? (
        <div className="toolbar">
          <div className="search-box">
            <Icon name="search" size={17} />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Поиск по названию или площадке…"
              aria-label="Поиск тайтлов"
            />
            {query ? (
              <button type="button" className="icon-btn icon-btn-sm" onClick={() => setQuery("")} aria-label="Очистить поиск">
                <Icon name="x" size={14} />
              </button>
            ) : null}
          </div>
          <select value={platform} onChange={(event) => setPlatform(event.target.value)} aria-label="Фильтр по площадке">
            <option value="all">Все площадки</option>
            {PLATFORM_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <select value={sort} onChange={(event) => setSort(event.target.value as SortKey)} aria-label="Сортировка тайтлов">
            <option value="default">Сортировка: по умолчанию</option>
            <option value="updated">По дате обновления</option>
            <option value="chapters">По количеству глав</option>
            <option value="activity">По дате последней работы</option>
            <option value="custom">Пользовательская (вручную)</option>
          </select>
          <div className="view-toggle" role="group" aria-label="Режим просмотра">
            <button
              type="button"
              className={`icon-btn icon-btn-sm ${view === "grid" ? "is-active" : ""}`}
              aria-pressed={view === "grid"}
              title="Карточками"
              onClick={() => setView("grid")}
            >
              <Icon name="grid" size={15} />
            </button>
            <button
              type="button"
              className={`icon-btn icon-btn-sm ${view === "list" ? "is-active" : ""}`}
              aria-pressed={view === "list"}
              title="Строками (сжатый вид)"
              onClick={() => setView("list")}
            >
              <Icon name="list" size={15} />
            </button>
          </div>
          <span className="toolbar-count">
            Показано {filtered.length} из {series.length}
          </span>
        </div>
      ) : null}

      {series.length > 0 && sort === "custom" ? (
        <p className="series-sort-hint muted">
          Пользовательский порядок: перетаскивайте карточки мышью, чтобы изменить порядок — он сохраняется.
        </p>
      ) : null}

      {series.length === 0 && !loading ? (
        <div className="card">
          <EmptyState
            icon="books"
            title="В трекере пока ни одного тайтла"
            text="Добавьте тайтл вручную по ссылке на официальный источник."
            action={
              <button type="button" className="btn btn-primary" onClick={() => setFormOpen(true)}>
                <Icon name="plus" size={16} />
                Добавить тайтл
              </button>
            }
          />
        </div>
      ) : filtered.length === 0 && series.length > 0 ? (
        <div className="card">
          <EmptyState
            icon="search"
            title="Ничего не найдено"
            text="Попробуйте изменить запрос или выбрать другую площадку."
            action={
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setQuery("");
                  setPlatform("all");
                }}
              >
                Сбросить фильтры
              </button>
            }
          />
        </div>
      ) : (
        <>
          {activeSeries.length > 0 ? (
            <div className={`series-grid ${view === "list" ? "is-list" : ""}`}>
              {activeSeries.map((item) =>
                view === "list" ? renderRow(item) : renderCard(item),
              )}
            </div>
          ) : (
            <div className="card">
              <EmptyState
                icon="archive"
                title="Активных тайтлов нет"
                text="Все тайтлы находятся в архиве — откройте подраздел ниже, чтобы вернуть нужные."
              />
            </div>
          )}

          {totalArchived > 0 ? (
            <section className={`series-archive ${archivedOpen ? "is-open" : ""}`}>
              <button
                type="button"
                className="series-archive-head"
                onClick={() => setArchivedOpen((value) => !value)}
                aria-expanded={archivedOpen}
              >
                <span className="series-archive-title">
                  <Icon name="chevronRight" size={16} className="series-archive-chevron" />
                  <Icon name="archive" size={16} />
                  Архив тайтлов
                  <span className="count-chip count-ink">{totalArchived}</span>
                </span>
                <span className="muted">{archivedOpen ? "Скрыть" : "Показать"}</span>
              </button>
              {archivedOpen ? (
                archivedSeries.length > 0 ? (
                  <div className={`series-grid ${view === "list" ? "is-list" : ""}`}>
                    {archivedSeries.map((item) =>
                      view === "list" ? renderRow(item) : renderCard(item),
                    )}
                  </div>
                ) : (
                  <p className="muted series-archive-empty">В архиве ничего не найдено по текущему фильтру.</p>
                )
              ) : null}
            </section>
          ) : null}
        </>
      )}

      <SeriesFormModal
        open={formOpen}
        initial={null}
        onClose={() => setFormOpen(false)}
        onSaved={onSaved}
      />
    </div>
  );
}
