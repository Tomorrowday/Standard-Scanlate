import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { ImportModal } from "../components/ImportModal";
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
import type { ImportResult, SeriesDetail, SeriesSummary } from "../types";

function SeriesCover({ series, size = "md" }: { series: Pick<SeriesSummary, "cover_url" | "title_ru" | "title_original">; size?: "md" | "lg" }) {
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
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

export { SeriesCover };

export function SeriesListPage() {
  const toast = useToast();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [series, setSeries] = useState<SeriesSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [platform, setPlatform] = useState("all");
  const [sort, setSort] = useState<"default" | "updated" | "chapters" | "activity">("default");
  const [importOpen, setImportOpen] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [checking, setChecking] = useState<Record<number, boolean>>({});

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
    }
    return list;
  }, [series, query, platform, sort]);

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

  const onSaved = (saved: SeriesDetail) => {
    navigate(`/series/${saved.id}`);
  };

  const onImported = (result: ImportResult) => {
    void result;
    void load();
  };

  if (loading && series.length === 0) {
    return (
      <div className="page">
        <LoadingBlock label="Загружаем список тайтлов…" />
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Библиотека</span>
          <h1>Тайтлы</h1>
          <p>Карточки онгоингов: прогресс по трём статусам, следующая глава и состояние мониторинга.</p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={() => setImportOpen(true)}>
            <Icon name="import" size={16} />
            Импорт «Онгоинги.txt»
          </button>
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
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value as "default" | "updated" | "chapters" | "activity")}
            aria-label="Сортировка тайтлов"
          >
            <option value="default">Сортировка: по умолчанию</option>
            <option value="updated">По дате обновления</option>
            <option value="chapters">По количеству глав</option>
            <option value="activity">По дате последней работы</option>
          </select>
          <span className="toolbar-count">
            Показано {filtered.length} из {series.length}
          </span>
        </div>
      ) : null}

      {series.length === 0 && !loading ? (
        <div className="card">
          <EmptyState
            icon="books"
            title="В трекере пока ни одного тайтла"
            text="Импортируйте активный список из «Онгоинги.txt» или добавьте тайтл вручную по ссылке на официальный источник."
            action={
              <div className="inline-actions">
                <button type="button" className="btn btn-primary" onClick={() => setImportOpen(true)}>
                  <Icon name="import" size={16} />
                  Импортировать «Онгоинги.txt»
                </button>
                <button type="button" className="btn" onClick={() => setFormOpen(true)}>
                  <Icon name="plus" size={16} />
                  Добавить вручную
                </button>
              </div>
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
        <div className="series-grid">
          {filtered.map((item) => {
            const title = item.title_ru || item.title_original;
            const percentDownloaded = item.chapters_released > 0 ? (item.chapters_downloaded / item.chapters_released) * 100 : 0;
            const percentTranslated = item.chapters_released > 0 ? (item.chapters_translated / item.chapters_released) * 100 : 0;
            const percentPublished = item.chapters_translated > 0 ? (item.chapters_published / item.chapters_translated) * 100 : 0;
            const wait = item.next_release ? daysUntil(item.next_release.date) : null;
            return (
              <article key={item.id} className={`card series-card ${item.last_check_status === "error" ? "has-error" : ""}`}>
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
                  <div className="series-card-actions">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => checkSeries(item)}
                      disabled={Boolean(checking[item.id]) || !item.is_tracked || item.platform === "other"}
                      title={item.platform === "other" ? "Мониторинг этой площадки не поддерживается" : "Проверить источник"}
                    >
                      <Icon name={checking[item.id] ? "clock" : "refresh"} size={14} />
                      {checking[item.id] ? "В очереди" : "Проверить"}
                    </button>
                    <Link to={`/series/${item.id}`} className="btn btn-sm btn-primary-soft">
                      Открыть
                      <Icon name="chevronRight" size={14} />
                    </Link>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <ImportModal open={importOpen} onClose={() => setImportOpen(false)} onImported={onImported} />
      <SeriesFormModal
        open={formOpen}
        initial={null}
        onClose={() => setFormOpen(false)}
        onSaved={onSaved}
      />
    </div>
  );
}
