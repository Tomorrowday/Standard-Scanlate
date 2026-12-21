import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, ErrorBanner, LoadingBlock, useToast } from "../components/ui";
import { chapterNumberBadge } from "../format";
import type { Chapter, LibraryVolumeInfo } from "../types";

interface Marker {
  number: string;
  label?: string;
  title?: string;
  start_page: number;
  target_chapter_id?: number | null;
}

interface SplitChapterInfo {
  chapter_id?: number;
  translator_title_id?: number;
  translator_chapter_id?: number;
  number: number | null;
  label: string;
  pages: number;
  start_page: number;
  end_page: number;
  action?: string;
  idempotent?: boolean;
  existing_chapter_id?: number | null;
  existing_label?: string | null;
}

interface SplitResult {
  volume: LibraryVolumeInfo;
  chapters: SplitChapterInfo[];
  dry_run?: boolean;
  requires_confirmation?: boolean;
  preview?: {
    volume: LibraryVolumeInfo;
    chapters: SplitChapterInfo[];
    translation_mode?: string;
    existing_action?: string;
  };
}

function nextChapterNumber(markers: Marker[]): string {
  const nums = markers
    .map((m) => Number(m.number.replace(",", ".")))
    .filter((n) => Number.isFinite(n));
  if (nums.length === 0) return "1";
  // После дробной главы 3.5 следующая обычная — 4, а не 4.5.
  return String(Math.floor(Math.max(...nums)) + 1);
}

/**
 * Показывает страницу без «мигания»: предыдущий кадр остаётся на месте,
 * пока новый не загрузится и не декодируется, после чего кадры плавно
 * перекрестно затухают.
 */
function VolumePageStage({ url, alt }: { url: string | null; alt: string }) {
  const [shown, setShown] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const shownRef = useRef<string | null>(null);
  const desiredRef = useRef<string | null>(url);
  desiredRef.current = url;

  useEffect(() => {
    setFailedUrl(null);
    if (url && url === shownRef.current) {
      setLeaving(null);
    }
  }, [url]);

  useEffect(() => {
    if (!leaving) return;
    const timer = window.setTimeout(() => setLeaving(null), 220);
    return () => window.clearTimeout(timer);
  }, [leaving]);

  const reveal = useCallback((loadedUrl: string, img: HTMLImageElement) => {
    const commit = () => {
      if (desiredRef.current !== loadedUrl) return;
      const previous = shownRef.current;
      if (previous === loadedUrl) return;
      shownRef.current = loadedUrl;
      setLeaving(previous);
      setShown(loadedUrl);
      setFailedUrl(null);
    };
    if (typeof img.decode === "function") {
      void img.decode().then(commit, commit);
    } else {
      commit();
    }
  }, []);

  const handleError = (failed: string) => {
    if (desiredRef.current === failed) setFailedUrl(failed);
  };

  const pending = Boolean(url && url !== shown && failedUrl !== url);
  const failed = Boolean(url && url !== shown && failedUrl === url);

  return (
    <div className="volume-viewer-image-wrap">
      <div className="volume-viewer-stage">
        {leaving && leaving !== shown && leaving !== url ? (
          <img
            key={leaving}
            src={leaving}
            alt=""
            aria-hidden="true"
            className="volume-viewer-image is-leaving"
            draggable={false}
          />
        ) : null}
        {shown ? (
          <img
            key={shown}
            src={shown}
            alt={alt}
            className="volume-viewer-image is-shown"
            draggable={false}
          />
        ) : null}
        {url && url !== shown ? (
          <img
            key={url}
            src={url}
            alt=""
            aria-hidden="true"
            className="volume-viewer-image is-incoming"
            draggable={false}
            onLoad={(event) => reveal(url, event.currentTarget)}
            onError={() => handleError(url)}
          />
        ) : null}
        {pending ? <span className="volume-viewer-loading">Загружаем…</span> : null}
        {failed ? (
          <span className="volume-viewer-loading is-error">Не удалось загрузить страницу</span>
        ) : null}
      </div>
    </div>
  );
}

export function VolumeSplitPage() {
  const { id } = useParams();
  const volumeId = Number(id);
  const navigate = useNavigate();
  const toast = useToast();
  const [volume, setVolume] = useState<LibraryVolumeInfo | null>(null);
  const [seriesChapters, setSeriesChapters] = useState<Chapter[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState(0);
  const [markers, setMarkers] = useState<Marker[]>([]);
  const [newNumber, setNewNumber] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [splitting, setSplitting] = useState(false);
  const [splitResult, setSplitResult] = useState<SplitResult | null>(null);
  const [splitPreview, setSplitPreview] = useState<SplitResult["preview"] | null>(null);
  const [existingAction, setExistingAction] = useState<"auto" | "append" | "replace">("auto");
  const [translationMode, setTranslationMode] = useState<"auto" | "after_upscale" | "without_upscale" | "none">("auto");
  const preloadCacheRef = useRef<Map<string, HTMLImageElement>>(new Map());
  const filmstripRef = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    if (!Number.isFinite(volumeId)) {
      setError("Некорректный номер тома");
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const data = await api.get<LibraryVolumeInfo>(`/volumes/${volumeId}`);
      setVolume(data);
      const saved = (data.chapter_markers || []).map((m) => ({ ...m }));
      setMarkers(saved.length > 0 ? saved : [{ number: "1", start_page: 0 }]);
      setNewNumber("");
      setError(null);
      try {
        const seriesData = await api.get<{ chapters: Chapter[] }>(`/series/${data.series_id}`);
        setSeriesChapters(seriesData.chapters || []);
      } catch {
        setSeriesChapters([]);
      }
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [volumeId]);

  useEffect(() => {
    void load();
  }, [load]);

  const pages = useMemo(() => volume?.pages || [], [volume]);
  const page = pages[current];
  const startsByPage = useMemo(() => {
    const map = new Map<number, Marker[]>();
    for (const marker of markers) {
      const list = map.get(marker.start_page) || [];
      list.push(marker);
      map.set(marker.start_page, list);
    }
    return map;
  }, [markers]);

  // Подгружаем соседние страницы заранее, чтобы листание было мгновенным.
  useEffect(() => {
    if (pages.length === 0) return;
    const cache = preloadCacheRef.current;
    const keep = new Set<string>();
    for (const offset of [-1, 1, 2]) {
      const item = pages[current + offset];
      if (!item) continue;
      keep.add(item.url);
      if (cache.has(item.url)) continue;
      const img = new Image();
      img.decoding = "async";
      img.src = item.url;
      cache.set(item.url, img);
    }
    for (const key of Array.from(cache.keys())) {
      if (!keep.has(key)) cache.delete(key);
    }
  }, [current, pages]);

  // Горячие клавиши: Q — предыдущая страница, E — следующая.
  useEffect(() => {
    if (pages.length === 0) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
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
      if (event.code === "KeyQ") {
        event.preventDefault();
        setCurrent((value) => Math.max(0, value - 1));
      } else if (event.code === "KeyE") {
        event.preventDefault();
        setCurrent((value) => Math.min(pages.length - 1, value + 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pages.length]);

  // Держим активную миниатюру в зоне видимости вертикальной ленты.
  useEffect(() => {
    const container = filmstripRef.current;
    if (!container) return;
    const active = container.querySelector<HTMLElement>(".volume-film-item.is-active");
    if (!active) return;
    const containerRect = container.getBoundingClientRect();
    const activeRect = active.getBoundingClientRect();
    if (activeRect.top < containerRect.top) {
      container.scrollTop -= containerRect.top - activeRect.top + 8;
    } else if (activeRect.bottom > containerRect.bottom) {
      container.scrollTop += activeRect.bottom - containerRect.bottom + 8;
    }
  }, [current]);

  const saveMarkers = async (list: Marker[], silent = false) => {
    setSaving(true);
    try {
      const res = await api.put<{ volume: LibraryVolumeInfo }>(`/volumes/${volumeId}/markers`, {
        markers: list,
      });
      setVolume((prev) => (prev ? { ...prev, ...res.volume, pages: prev.pages } : prev));
      if (!silent) toast.push("Разметка глав сохранена");
      return true;
    } catch (err) {
      toast.push(errorMessage(err), "error");
      return false;
    } finally {
      setSaving(false);
    }
  };

  const addMarkerHere = async () => {
    const title = newTitle.trim();
    // Если указано только название — создаём спецглаву/экстру без номера.
    const number = newNumber.trim() || (title ? "" : nextChapterNumber(markers));
    if (!number && !title) return;
    if (markers.some((m) => m.start_page === current)) {
      toast.push("На этой странице уже начинается глава", "error");
      return;
    }
    const marker: Marker = { number, start_page: current };
    if (title) marker.title = title;
    const next = [...markers, marker].sort((a, b) => a.start_page - b.start_page);
    setMarkers(next);
    setNewNumber("");
    setNewTitle("");
    await saveMarkers(next, true);
  };

  const removeMarker = async (startPage: number) => {
    const next = markers.filter((m) => m.start_page !== startPage);
    setMarkers(next);
    await saveMarkers(next, true);
  };

  const updateMarker = (startPage: number, patch: Partial<Marker>) => {
    const next = markers.map((m) => (m.start_page === startPage ? { ...m, ...patch } : m));
    next.sort((a, b) => a.start_page - b.start_page);
    setMarkers(next);
  };

  const applySplit = async (confirm = false) => {
    if (splitting) return;
    setSplitting(true);
    try {
      const saved = await saveMarkers(markers, true);
      if (!saved) return;
      const result = await api.post<SplitResult>(`/volumes/${volumeId}/split`, {
        markers,
        confirm,
        existing_action: existingAction,
        translation_mode: translationMode,
      });
      if (result.dry_run && result.preview) {
        setSplitPreview(result.preview);
        setSplitResult(null);
      } else {
        setSplitPreview(null);
        setSplitResult(result);
        const created = result.chapters.filter((c) => c.action !== "skip").length;
        const skipped = result.chapters.filter((c) => c.action === "skip").length;
        toast.push(
          skipped > 0 && created === 0
            ? `Изменений нет: диапазоны уже применены (${skipped})`
            : `Том разбит на главы: ${created}${skipped ? `, пропущено повторных: ${skipped}` : ""}`,
        );
        await load();
      }
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setSplitting(false);
    }
  };

  if (loading && !volume) {
    return (
      <div className="page">
        <LoadingBlock label="Загружаем том…" />
      </div>
    );
  }

  if (error || !volume) {
    return (
      <div className="page">
        <Link to="/volumes" className="back-link">
          <Icon name="chevronLeft" size={16} /> Все тома
        </Link>
        <ErrorBanner message={error || "Том не найден"} onRetry={() => void load()} />
      </div>
    );
  }

  const sortedMarkers = [...markers].sort((a, b) => a.start_page - b.start_page);

  return (
    <div className="page volume-split-page">
      <Link to="/volumes" className="back-link">
        <Icon name="chevronLeft" size={16} /> Все тома
      </Link>

      <header className="page-head">
        <div>
          <span className="eyebrow">Разбиение тома на главы</span>
          <h1>
            {volume.series_title} · {volume.label}
          </h1>
          <p>
            {volume.pages_count} стр. Источник просмотра: <strong>{volume.source_stage || "raw"}</strong>.
            Пролистайте том, отметьте страницу начала каждой главы и примените разбиение — главы
            появятся в папках серии и в редакторе перевода.
          </p>
        </div>
        <div className="head-actions">
          {volume.clean_project_id ? (
            <Link to={`/clean?project=${volume.clean_project_id}`} className="btn">
              <Icon name="brush" size={15} /> Чистка тома
            </Link>
          ) : null}
          <Link to={`/upscale?volume=${volume.volume_id}`} className="btn">
            <Icon name="upscale" size={15} /> Апскейл тома
          </Link>
          <Link to={`/series/${volume.series_id}`} className="btn">
            <Icon name="books" size={15} /> Тайтл
          </Link>
        </div>
      </header>

      {pages.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="folder"
            title="В томе нет страниц"
            text="Проверьте папку raw тома в библиотеке."
          />
        </div>
      ) : (
        <>
          <div className="volume-split-layout">
            <section className="card volume-filmstrip-card">
              <div className="volume-filmstrip-head">
                <strong>Страницы тома</strong>
                <span className="muted">Клик — перейти; зелёная метка — начало главы</span>
              </div>
              <div className="volume-filmstrip" ref={filmstripRef}>
                {pages.map((item, index) => {
                  const starts = startsByPage.get(index) || [];
                  return (
                    <button
                      key={item.index}
                      type="button"
                      className={`volume-film-item ${index === current ? "is-active" : ""} ${
                        starts.length ? "has-marker" : ""
                      }`}
                      onClick={() => setCurrent(index)}
                      title={item.filename}
                    >
                      <img src={item.thumb_url} alt="" loading="lazy" draggable={false} />
                      <span className="volume-film-num">{index + 1}</span>
                      {starts.length ? (
                        <span className="volume-film-marker">
                          {starts.map((m) => m.number).join(", ")}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="card volume-viewer-card">
              <div className="volume-viewer-head">
                <div className="volume-viewer-nav">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={current <= 0}
                    onClick={() => setCurrent((value) => Math.max(0, value - 1))}
                    title="Предыдущая страница (Q)"
                  >
                    <Icon name="chevronLeft" size={15} /> Назад <kbd>Q</kbd>
                  </button>
                  <span className="pill">
                    Стр. {current + 1} / {pages.length}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={current >= pages.length - 1}
                    onClick={() => setCurrent((value) => Math.min(pages.length - 1, value + 1))}
                    title="Следующая страница (E)"
                  >
                    <kbd>E</kbd> Вперёд <Icon name="chevronRight" size={15} />
                  </button>
                </div>
                <span className="muted">{page?.filename}</span>
                <div className="volume-viewer-add">
                  <input
                    value={newNumber}
                    onChange={(event) => setNewNumber(event.target.value)}
                    placeholder={nextChapterNumber(markers)}
                    aria-label="Номер главы"
                    style={{ width: 80 }}
                  />
                  <input
                    value={newTitle}
                    onChange={(event) => setNewTitle(event.target.value)}
                    placeholder="Название / метка спецглавы"
                    aria-label="Название главы"
                    style={{ width: 190 }}
                  />
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => void addMarkerHere()}>
                    <Icon name="plus" size={15} /> Глава с этой страницы
                  </button>
                </div>
              </div>
              <VolumePageStage url={page?.url ?? null} alt={`Страница ${current + 1}`} />
              {(startsByPage.get(current) || []).length > 0 ? (
                <div className="volume-viewer-marker-banner">
                  {(startsByPage.get(current) || []).map((marker) => (
                    <span key={marker.start_page} className="status-chip chip-green">
                      Начало главы {marker.number}
                      {marker.title ? ` — ${marker.title}` : ""}
                    </span>
                  ))}
                </div>
              ) : null}
            </section>

            <aside className="volume-split-sidebar">
              <section className="card volume-markers-card">
                <h2>Главы и маркеры</h2>
                <p className="muted">
                  Страницы нумеруются с 1. Первая глава может начинаться с любой страницы — всё до первого маркера
                  в главы не попадёт (удобно, если нужна только последняя глава тома). Номер может быть дробным
                  (3.5); пустой номер или текстовая метка создают спецглаву.
                </p>
                <div className="volume-marker-list">
                  {sortedMarkers.map((marker) => (
                    <div key={marker.start_page} className="volume-marker-row">
                      <input
                        value={marker.number}
                        onChange={(event) => updateMarker(marker.start_page, { number: event.target.value })}
                        aria-label="Номер главы"
                        placeholder="1 или 3.5"
                      />
                      <input
                        value={marker.title || ""}
                        onChange={(event) => updateMarker(marker.start_page, { title: event.target.value })}
                        aria-label="Название главы"
                        placeholder="Название / метка"
                      />
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setCurrent(marker.start_page)}
                        title="Перейти к странице начала"
                      >
                        Стр. {marker.start_page + 1}
                      </button>
                      <button
                        type="button"
                        className="icon-btn icon-btn-sm icon-btn-danger"
                        title="Удалить маркер"
                        onClick={() => void removeMarker(marker.start_page)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                      <select
                        className="marker-target"
                        value={marker.target_chapter_id ? String(marker.target_chapter_id) : ""}
                        onChange={(event) =>
                          updateMarker(marker.start_page, {
                            target_chapter_id: event.target.value ? Number(event.target.value) : null,
                          })
                        }
                        aria-label="Привязать к существующей главе"
                        title="Куда добавить страницы: автоматически по номеру/новой главе или в выбранную существующую главу (включая спецглавы)"
                      >
                        <option value="">Авто по номеру / новая глава</option>
                        {seriesChapters.map((chapter) => (
                          <option key={chapter.id} value={chapter.id}>
                            {chapterNumberBadge(chapter.number)} · {chapter.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>
                <div className="form-grid" style={{ marginTop: 12 }}>
                  <label className="field">
                    <span>Если глава уже есть</span>
                    <select
                      value={existingAction}
                      onChange={(event) => {
                        setExistingAction(event.target.value as "auto" | "append" | "replace");
                        setSplitPreview(null);
                      }}
                    >
                      <option value="auto">Автоматически (дополнить пустую / заменить с файлами)</option>
                      <option value="append">Дополнить страницы</option>
                      <option value="replace">Заменить страницы</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>После разбиения</span>
                    <select
                      value={translationMode}
                      onChange={(event) => {
                        setTranslationMode(event.target.value as "auto" | "after_upscale" | "without_upscale" | "none");
                        setSplitPreview(null);
                      }}
                    >
                      <option value="auto">В перевод</option>
                      <option value="none">Не подключать к переводу</option>
                    </select>
                  </label>
                </div>
                <div className="volume-split-actions">
                  <button
                    type="button"
                    className="btn"
                    disabled={saving}
                    onClick={() => void saveMarkers(markers)}
                  >
                    {saving ? "Сохраняем…" : "Сохранить разметку"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={splitting || markers.length === 0}
                    onClick={() => void applySplit(false)}
                  >
                    {splitting ? "Проверяем…" : "Разбить на главы"}
                  </button>
                </div>
              </section>

              {splitPreview ? (
                <section className="card volume-split-result">
                  <h2>Подтвердите разбиение</h2>
                  <p className="muted">
                    Найдены существующие главы. Проверьте сопоставление диапазонов и выберите действие.
                  </p>
                  <div className="volume-split-created">
                    {splitPreview.chapters.map((chapter, index) => (
                      <div key={`${chapter.number}-${index}`} className="volume-split-created-row">
                        <div>
                          <strong>{chapter.label || (chapter.number !== null ? `Глава ${chapter.number}` : "Спецглава")}</strong>
                          <span className="muted">
                            {" "}
                            · стр. {chapter.start_page + 1}–{chapter.end_page} ({chapter.pages} стр.) ·{" "}
                            {chapter.action === "create"
                              ? "создать новую"
                              : chapter.action === "append"
                                ? "дополнить существующую"
                                : chapter.action === "replace"
                                  ? "заменить страницы существующей"
                                  : "без изменений"}
                          </span>
                          {chapter.existing_label && chapter.existing_label !== chapter.label ? (
                            <div className="muted">Существующая: {chapter.existing_label}</div>
                          ) : null}
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="volume-split-actions">
                    <button type="button" className="btn" onClick={() => setSplitPreview(null)} disabled={splitting}>
                      Отмена
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => void applySplit(true)}
                      disabled={splitting}
                    >
                      {splitting ? "Применяем…" : "Подтвердить и разбить"}
                    </button>
                  </div>
                </section>
              ) : null}

              {splitResult ? (
                <section className="card volume-split-result">
                  <h2>Главы созданы</h2>
                  <div className="volume-split-created">
                    {splitResult.chapters.map((chapter) => (
                      <div key={chapter.chapter_id} className="volume-split-created-row">
                        <div>
                          <strong>{chapter.label}</strong>
                          <span className="muted">
                            {" "}
                            · стр. {chapter.start_page + 1}–{chapter.end_page} ({chapter.pages})
                          </span>
                        </div>
                        <div className="volume-card-actions">
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            onClick={() =>
                              navigate(
                                `/translation?title=${chapter.translator_title_id}&chapter=${chapter.translator_chapter_id}`,
                              )
                            }
                          >
                            <Icon name="translate" size={14} /> В перевод
                          </button>
                          <Link
                            to={`/series/${volume.series_id}?chapter=${chapter.chapter_id}`}
                            className="btn btn-sm"
                          >
                            <Icon name="books" size={14} /> В тайтл
                          </Link>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>
              ) : volume.split_chapters && volume.split_chapters.length > 0 ? (
                <section className="card volume-split-result">
                  <h2>Уже разбит</h2>
                  <div className="volume-split-created">
                    {volume.split_chapters.map((chapter) => (
                      <div key={chapter.chapter_id} className="volume-split-created-row">
                        <div>
                          <strong>{chapter.label}</strong>
                          <span className="muted"> · {chapter.pages} стр.</span>
                        </div>
                        <Link to={`/series/${volume.series_id}?chapter=${chapter.chapter_id}`} className="btn btn-sm">
                          Открыть в тайтле
                        </Link>
                      </div>
                    ))}
                  </div>
                </section>
              ) : null}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
