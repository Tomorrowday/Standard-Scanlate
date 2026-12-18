import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { SeriesFormModal } from "../components/SeriesFormModal";
import { EmptyState, ErrorBanner, LoadingBlock, useToast } from "../components/ui";
import { fmtDateShort, fmtDateTime, relativeTime, truncate } from "../format";
import type {
  DiscoveryFeedResponse,
  DiscoveryGenre,
  DiscoveryItem,
  DiscoveryMeta,
  DiscoverySource,
  Platform,
  SeriesDetail,
  SeriesDraft,
  SeriesStatus,
  SeriesSummary,
} from "../types";

const PAGE_SIZE = 24;
const OFFICIAL_PLATFORMS: Platform[] = [
  "yanmaga",
  "comicdays",
  "comicwalker",
  "pocket",
  "webry",
  "kuragebunch",
  "championcross",
  "nicovideo",
];

function statusChipClass(status: string): string {
  if (status === "ongoing") return "chip-green";
  if (status === "announcement") return "chip-blue";
  if (status === "hiatus" || status === "cancelled") return "chip-red";
  return "chip-muted";
}

function DiscoveryCover({ item }: { item: DiscoveryItem }) {
  const [failed, setFailed] = useState(false);
  if (!item.cover_url || failed) {
    return (
      <div className="series-cover cover-lg cover-fallback discovery-cover" aria-hidden="true">
        <span>{(item.title_ru || item.title_original || "漫").trim().slice(0, 1)}</span>
      </div>
    );
  }
  return (
    <div className="series-cover cover-lg discovery-cover">
      <img
        src={item.cover_url}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

function draftFromItem(item: DiscoveryItem): SeriesDraft {
  const status: SeriesStatus =
    item.status === "completed" || item.status === "released"
      ? "completed"
      : item.status === "hiatus"
        ? "hiatus"
        : "ongoing";
  const notes: string[] = [];
  if (item.genres.length > 0) notes.push(`Жанры: ${item.genres.join(", ")}`);
  if (item.publisher) notes.push(`Издатель: ${item.publisher}`);
  if (item.author) notes.push(`Автор: ${item.author}`);
  notes.push(`Источник: ${item.source_name}`);
  const platform = OFFICIAL_PLATFORMS.includes(item.source as Platform)
    ? (item.source as Platform)
    : "other";
  return {
    title_original: item.title_native || item.title_original || item.title,
    title_ru: item.title_ru || null,
    source_url: item.url,
    platform,
    cover_url: item.cover_url,
    description: item.description,
    notes: notes.join("\n"),
    status,
    is_tracked: item.status !== "announcement",
  };
}

function itemMeta(item: DiscoveryItem): string[] {
  const parts: string[] = [];
  if (item.aired_on) parts.push(`Старт: ${fmtDateShort(item.aired_on)}`);
  else if (item.released_on) parts.push(`Вышло: ${fmtDateShort(item.released_on)}`);
  else if (item.year) parts.push(`Год: ${item.year}`);
  if (item.updated_at) parts.push(`Последняя глава: ${fmtDateShort(item.updated_at)}`);
  if (item.added_at) parts.push(`Добавлен: ${fmtDateShort(item.added_at)}`);
  if (item.chapters) parts.push(`Глав: ${item.chapters}`);
  if (item.volumes) parts.push(`Томов: ${item.volumes}`);
  if (item.author) parts.push(item.author);
  if (item.publisher) parts.push(item.publisher);
  return parts;
}

export function DiscoveryPage() {
  const toast = useToast();
  const [meta, setMeta] = useState<DiscoveryMeta | null>(null);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [metaLoading, setMetaLoading] = useState(true);

  const [source, setSource] = useState("");
  const [feed, setFeed] = useState("");
  const [genre, setGenre] = useState("");
  const [kind, setKind] = useState("");
  const [day, setDay] = useState("");
  const [sort, setSort] = useState("");
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [page, setPage] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);
  const refreshRef = useRef(false);

  const [genres, setGenres] = useState<DiscoveryGenre[]>([]);
  const [genresLoading, setGenresLoading] = useState(false);
  const [genresError, setGenresError] = useState<string | null>(null);

  const [feedData, setFeedData] = useState<DiscoveryFeedResponse | null>(null);
  const [feedLoading, setFeedLoading] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  const [mySeries, setMySeries] = useState<Record<string, SeriesSummary>>({});
  const [draft, setDraft] = useState<SeriesDraft | null>(null);
  const [draftOpen, setDraftOpen] = useState(false);

  const loadMeta = useCallback(async () => {
    setMetaLoading(true);
    setMetaError(null);
    try {
      const data = await api.get<DiscoveryMeta>("/discovery/meta");
      setMeta(data);
      const first = data.sources[0];
      if (first) {
        setSource(first.id);
        setFeed(first.feeds[0]?.id || "");
      }
    } catch (err) {
      setMetaError(errorMessage(err));
    } finally {
      setMetaLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMeta();
  }, [loadMeta]);

  const loadMySeries = useCallback(async () => {
    try {
      const list = await api.get<SeriesSummary[]>("/series");
      const map: Record<string, SeriesSummary> = {};
      for (const item of list) map[item.source_url] = item;
      setMySeries(map);
    } catch {
      // Сверка с моими тайтлами — вспомогательная функция, ошибку не показываем.
    }
  }, []);

  useEffect(() => {
    void loadMySeries();
  }, [loadMySeries]);

  useEffect(() => {
    if (!source) return;
    let cancelled = false;
    setGenresLoading(true);
    setGenresError(null);
    setGenres([]);
    api
      .get<{ source: string; items: DiscoveryGenre[] }>(`/discovery/genres?source=${encodeURIComponent(source)}`)
      .then((data) => {
        if (!cancelled) setGenres(data.items);
      })
      .catch((err) => {
        if (!cancelled) setGenresError(errorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setGenresLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [source]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setAppliedQuery(query.trim());
      setPage(1);
    }, 450);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!source || !feed) return;
    const seq = ++requestSeq.current;
    const params = new URLSearchParams({
      source,
      feed,
      page: String(page),
      limit: String(PAGE_SIZE),
    });
    if (genre) params.set("genre", genre);
    if (kind) params.set("kind", kind);
    if (day) params.set("day", day);
    if (sort) params.set("sort", sort);
    if (appliedQuery) params.set("q", appliedQuery);
    if (refreshRef.current) {
      params.set("refresh", "true");
      refreshRef.current = false;
    }
    setFeedLoading(true);
    setFeedError(null);
    api
      .get<DiscoveryFeedResponse>(`/discovery/feed?${params.toString()}`)
      .then((data) => {
        if (seq === requestSeq.current) setFeedData(data);
      })
      .catch((err) => {
        if (seq === requestSeq.current) setFeedError(errorMessage(err));
      })
      .finally(() => {
        if (seq === requestSeq.current) setFeedLoading(false);
      });
  }, [source, feed, genre, kind, day, sort, appliedQuery, page, reloadKey]);

  const selectedSource: DiscoverySource | null = useMemo(
    () => meta?.sources.find((item) => item.id === source) || null,
    [meta, source],
  );

  const selectSource = (nextId: string) => {
    if (nextId === source) return;
    const next = meta?.sources.find((item) => item.id === nextId);
    setSource(nextId);
    setFeed(next?.feeds[0]?.id || "");
    setGenre("");
    setKind("");
    setDay("");
    setSort("");
    setQuery("");
    setAppliedQuery("");
    setPage(1);
    setFeedData(null);
    setFeedError(null);
  };

  const selectFeed = (nextFeed: string) => {
    if (nextFeed === feed) return;
    setFeed(nextFeed);
    setPage(1);
  };

  const refresh = () => {
    refreshRef.current = true;
    setReloadKey((value) => value + 1);
  };

  const onSaved = (saved: SeriesDetail) => {
    setMySeries((current) => ({ ...current, [saved.source_url]: saved }));
    toast.push(`«${saved.title_ru || saved.title_original}» добавлен в тайтлы`);
  };

  const items = feedData?.items || [];
  const selectedGenreName = genres.find((item) => item.id === genre)?.name;
  const selectedDayName = (selectedSource?.days || []).find((item) => item.id === day)?.name;
  const sortLabel =
    sort === "ranking"
      ? "по рейтингу"
      : sort === "latest"
        ? "по дате последней главы"
        : sort === "newest"
          ? "по дате старта"
          : "";

  if (metaLoading && !meta) {
    return (
      <div className="page">
        <LoadingBlock label="Подключаем каталоги новинок…" />
      </div>
    );
  }

  return (
    <div className="page discovery-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Каталог</span>
          <h1>Новинки и анонсы</h1>
          <p>
            Прямой парсинг официальных площадок: новые тайтлы, жанры и анонсы следующего обновления — без сторонних
            каталогов и задержек. Отдельно от ваших тайтлов: понравившееся добавляется в трекер одной кнопкой.
          </p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={refresh} disabled={feedLoading || !source}>
            <Icon name="refresh" size={16} />
            {feedLoading ? "Обновляем…" : "Обновить"}
          </button>
        </div>
      </header>

      {metaError ? <ErrorBanner message={metaError} onRetry={() => void loadMeta()} /> : null}

      {meta ? (
        <>
          <div className="discovery-sources" role="tablist" aria-label="Источник каталога">
            {meta.sources.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={item.id === source}
                className={`discovery-source-tab ${item.id === source ? "is-active" : ""}`}
                onClick={() => selectSource(item.id)}
              >
                <span className="discovery-source-icon">
                  <Icon name="spark" size={17} />
                </span>
                <span>
                  <strong>{item.name}</strong>
                  <small>{item.description}</small>
                </span>
              </button>
            ))}
          </div>

          {selectedSource && selectedSource.feeds.length > 1 ? (
            <div className="discovery-feeds" role="tablist" aria-label="Лента источника">
              {selectedSource.feeds.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={item.id === feed}
                  className={`discovery-feed-tab ${item.id === feed ? "is-active" : ""}`}
                  onClick={() => selectFeed(item.id)}
                >
                  {item.name}
                </button>
              ))}
            </div>
          ) : null}

          <div className="toolbar discovery-toolbar">
            <div className="search-box">
              <Icon name="search" size={17} />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Поиск по названию…"
                aria-label="Поиск по каталогу"
              />
              {query ? (
                <button
                  type="button"
                  className="icon-btn icon-btn-sm"
                  onClick={() => setQuery("")}
                  aria-label="Очистить поиск"
                >
                  <Icon name="x" size={14} />
                </button>
              ) : null}
            </div>
            {genresLoading || genres.length > 0 ? (
              <select
                value={genre}
                onChange={(event) => {
                  setGenre(event.target.value);
                  setPage(1);
                }}
                aria-label="Фильтр по жанру"
                disabled={genresLoading}
              >
                <option value="">{genresLoading ? "Загружаем жанры…" : "Все жанры"}</option>
                {genres.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            ) : null}
            {(selectedSource?.kinds || []).length > 0 ? (
              <select
                value={kind}
                onChange={(event) => {
                  setKind(event.target.value);
                  setPage(1);
                }}
                aria-label="Тип тайтла"
              >
                <option value="">Все типы</option>
                {(selectedSource?.kinds || []).map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            ) : null}
            {(selectedSource?.days || []).length > 0 ? (
              <select
                value={day}
                onChange={(event) => {
                  setDay(event.target.value);
                  setPage(1);
                }}
                aria-label="День выхода"
              >
                <option value="">Все дни</option>
                {(selectedSource?.days || []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            ) : null}
            <select
              value={sort}
              onChange={(event) => {
                setSort(event.target.value);
                setPage(1);
              }}
              aria-label="Сортировка"
            >
              <option value="">Сортировка: по умолчанию</option>
              <option value="ranking">По рейтингу</option>
              <option value="latest">По дате последней главы</option>
              <option value="newest">По дате старта</option>
            </select>
            <span className="toolbar-count">
              {feedData
                ? feedData.total != null
                  ? `Найдено ${feedData.total}`
                  : `На странице ${items.length}`
                : ""}
            </span>
          </div>

          {genresError ? (
            <div className="discovery-note discovery-note-warn">
              <Icon name="alert" size={14} />
              <span>Не удалось загрузить список жанров: {genresError}</span>
            </div>
          ) : null}

          {feedData ? (
            <div className="discovery-statusline">
              <span>
                {feedData.feed_name}
                {selectedGenreName ? ` · жанр «${selectedGenreName}»` : ""}
                {selectedDayName ? ` · ${selectedDayName}` : ""}
                {sortLabel ? ` · ${sortLabel}` : ""}
                {appliedQuery ? ` · поиск «${appliedQuery}»` : ""}
              </span>
              <span title={fmtDateTime(feedData.fetched_at)}>
                Обновлено {relativeTime(feedData.fetched_at)}
                {feedData.cached ? " · из кэша" : ""}
              </span>
            </div>
          ) : null}

          {feedError ? <ErrorBanner message={feedError} onRetry={refresh} /> : null}

          {feedLoading && items.length === 0 ? (
            <LoadingBlock label="Загружаем тайтлы с площадки…" />
          ) : !feedLoading && !feedError && items.length === 0 ? (
            <div className="card">
              <EmptyState
                icon="search"
                title="Ничего не найдено"
                text="Попробуйте изменить запрос, жанр или тип тайтла."
                action={
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setQuery("");
                      setAppliedQuery("");
                      setGenre("");
                      setKind("");
                      setDay("");
                      setSort("");
                      setPage(1);
                    }}
                  >
                    Сбросить фильтры
                  </button>
                }
              />
            </div>
          ) : (
            <div className={`discovery-grid ${feedLoading ? "is-loading" : ""}`}>
              {items.map((item) => {
                const existing = mySeries[item.url];
                const metaParts = itemMeta(item);
                return (
                  <article key={item.id} className="card discovery-card">
                    <div className="discovery-card-top">
                      <DiscoveryCover item={item} />
                      <div className="discovery-card-info">
                        <div className="series-card-badges">
                          <span className="status-chip chip-muted">{item.kind_name}</span>
                          <span className={`status-chip ${statusChipClass(item.status)}`}>{item.status_name}</span>
                          {item.year ? <span className="status-chip chip-muted">{item.year}</span> : null}
                          {item.rank ? (
                            <span className="status-chip chip-amber" title="Место в рейтинге">
                              #{item.rank}
                            </span>
                          ) : null}
                          {item.score ? (
                            <span className="status-chip chip-amber">★ {item.score.toFixed(1)}</span>
                          ) : null}
                        </div>
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          className="discovery-card-title"
                          title={item.title}
                        >
                          {item.title}
                        </a>
                        {item.title_original && item.title_original !== item.title ? (
                          <span className="series-card-original">{item.title_original}</span>
                        ) : null}
                        {item.title_native && item.title_native !== item.title ? (
                          <span className="series-card-original" lang="ja">
                            {item.title_native}
                          </span>
                        ) : null}
                        {metaParts.length > 0 ? (
                          <div className="discovery-meta">{metaParts.join(" · ")}</div>
                        ) : null}
                      </div>
                    </div>

                    {item.genres.length > 0 ? (
                      <div className="discovery-genres">
                        {item.genres.map((name) => (
                          <span key={name} className="genre-chip">
                            {name}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <div className="discovery-no-genres">Жанры не указаны на сайте</div>
                    )}

                    {item.next_update ? (
                      <div className="discovery-announcement">
                        <Icon name="calendar" size={14} />
                        <span>{item.next_update}</span>
                      </div>
                    ) : null}

                    {item.description ? <p className="discovery-description">{truncate(item.description, 220)}</p> : null}

                    <div className="discovery-card-foot">
                      <span className="series-queue-note">{item.source_name}</span>
                      <div className="series-card-actions">
                        <a href={item.url} target="_blank" rel="noreferrer" className="btn btn-sm">
                          <Icon name="external" size={14} />
                          Источник
                        </a>
                        {existing ? (
                          <Link to={`/series/${existing.id}`} className="btn btn-sm btn-soft-green">
                            <Icon name="check" size={14} />
                            В тайтлах
                          </Link>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-sm btn-primary-soft"
                            onClick={() => {
                              setDraft(draftFromItem(item));
                              setDraftOpen(true);
                            }}
                          >
                            <Icon name="plus" size={14} />
                            В тайтлы
                          </button>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}

          {feedData && (items.length > 0 || feedData.has_more || page > 1) ? (
            <div className="discovery-pagination">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                disabled={page <= 1 || feedLoading}
              >
                <Icon name="chevronLeft" size={14} />
                Назад
              </button>
              <span>Страница {feedData?.page || page}</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setPage((value) => value + 1)}
                disabled={!feedData?.has_more || feedLoading}
              >
                Далее
                <Icon name="chevronRight" size={14} />
              </button>
            </div>
          ) : null}
        </>
      ) : null}

      <SeriesFormModal
        open={draftOpen}
        initial={null}
        draft={draft}
        onClose={() => setDraftOpen(false)}
        onSaved={onSaved}
      />
    </div>
  );
}
