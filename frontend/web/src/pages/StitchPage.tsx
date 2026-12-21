import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, ErrorBanner, LoadingBlock, useToast } from "../components/ui";

interface StitchFolder {
  chapter_id: number;
  series_id: number;
  series_title: string;
  chapter_label: string;
  number: number | null;
  folder: string;
  pages_count: number;
  released: boolean;
  downloaded: boolean;
  translated: boolean;
  published: boolean;
}

interface StitchPageInfo {
  name: string;
  path: string;
  width: number;
  height: number;
  size: number;
  mtime_ns: number;
  url: string;
}

interface StitchPagesResponse {
  folder: string;
  pages: StitchPageInfo[];
}

interface StitchResult {
  output: string;
  filename: string;
  folder: string;
  width: number;
  height: number;
  source_width: number;
  source_height: number;
  scaled: boolean;
  preview_url: string;
}

const DEFAULT_MAX_SIDE = "3000";

function chunks(value: string): string[] {
  return value.match(/\d+|\D+/g) || [];
}

function compareNatural(a: string, b: string): number {
  const ca = chunks(a);
  const cb = chunks(b);
  const length = Math.min(ca.length, cb.length);
  for (let index = 0; index < length; index += 1) {
    const partA = ca[index];
    const partB = cb[index];
    const numA = /^\d+$/.test(partA);
    const numB = /^\d+$/.test(partB);
    if (numA && numB) {
      const diff = Number(partA) - Number(partB);
      if (diff !== 0) return diff;
    } else {
      const lowA = partA.toLowerCase();
      const lowB = partB.toLowerCase();
      if (lowA !== lowB) return lowA < lowB ? -1 : 1;
    }
  }
  return ca.length - cb.length;
}

function fitInto(width: number, height: number, maxSide: number): [number, number] {
  if (maxSide <= 0 || Math.max(width, height) <= maxSide) return [width, height];
  const scale = maxSide / Math.max(width, height);
  return [Math.max(1, Math.round(width * scale)), Math.max(1, Math.round(height * scale))];
}

function outputName(first: string, second: string): string {
  const stem = (name: string) => name.replace(/\.[^.]+$/, "");
  const m1 = /^(.*?)(\d+)$/.exec(stem(first));
  const m2 = /^(.*?)(\d+)$/.exec(stem(second));
  if (m1 && m2 && m1[1] === m2[1]) {
    const numbers = [m1[2], m2[2]].sort((a, b) => Number(a) - Number(b));
    return `${m1[1]}${numbers[0]}-${numbers[1]}.png`;
  }
  const names = [stem(first), stem(second)].sort(compareNatural);
  return `${names[0]}-${names[1]}.png`;
}

function joinPath(folder: string, name: string): string {
  const separator = folder.includes("\\") ? "\\" : "/";
  return `${folder.replace(/[\\/]+$/, "")}${separator}${name}`;
}

function parseMaxSide(raw: string): { value: number; error: string | null } {
  const text = raw.trim().replace(/[\s\u00a0]/g, "");
  if (!text) return { value: 0, error: null };
  if (!/^\d+$/.test(text)) {
    return { value: 0, error: `«${raw.trim()}» — не число. Укажите целое число пикселей (0 — без ограничения).` };
  }
  const value = Math.min(20000, Number(text));
  return { value, error: null };
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

export function StitchPage() {
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialFolder = searchParams.get("folder") || "";

  const [folders, setFolders] = useState<StitchFolder[]>([]);
  const [foldersLoading, setFoldersLoading] = useState(true);
  const [chapterQuery, setChapterQuery] = useState("");
  const [chapterSeries, setChapterSeries] = useState("all");
  const [folderInput, setFolderInput] = useState(initialFolder);
  const [folder, setFolder] = useState(initialFolder);
  const [pages, setPages] = useState<StitchPageInfo[]>([]);
  const [pagesLoading, setPagesLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [manualLeft, setManualLeft] = useState(false);
  const [maxSideText, setMaxSideText] = useState(DEFAULT_MAX_SIDE);
  const [deleteSources, setDeleteSources] = useState(false);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<StitchResult | null>(null);
  const [openingFolder, setOpeningFolder] = useState(false);

  const loadFolders = useCallback(async () => {
    setFoldersLoading(true);
    try {
      const data = await api.get<StitchFolder[]>("/stitch/folders");
      setFolders(data);
    } catch {
      // Список глав трекера не критичен: всегда можно указать папку вручную.
      setFolders([]);
    } finally {
      setFoldersLoading(false);
    }
  }, []);

  const loadPages = useCallback(
    async (value: string, updateUrl = true) => {
      const target = value.trim().replace(/^"|"$/g, "");
      if (!target) {
        toast.push("Укажите папку со страницами", "info");
        return;
      }
      setPagesLoading(true);
      setError(null);
      setResult(null);
      try {
        const data = await api.get<StitchPagesResponse>(`/stitch/pages?folder=${encodeURIComponent(target)}`);
        setFolder(data.folder);
        setFolderInput(data.folder);
        setPages(data.pages);
        setSelected([]);
        setManualLeft(false);
        if (updateUrl) {
          setSearchParams({ folder: data.folder }, { replace: true });
        }
      } catch (err) {
        setPages([]);
        setSelected([]);
        setError(errorMessage(err));
      } finally {
        setPagesLoading(false);
      }
    },
    [setSearchParams, toast],
  );

  useEffect(() => {
    void loadFolders();
  }, [loadFolders]);

  const stitchSeriesOptions = useMemo(() => {
    const seen = new Map<string, string>();
    for (const item of folders) {
      if (!seen.has(item.series_title)) seen.set(item.series_title, String(item.series_id));
    }
    return Array.from(seen.entries()).map(([title, id]) => ({ id, title }));
  }, [folders]);

  const filteredFolders = useMemo(() => {
    const term = chapterQuery.trim().toLowerCase();
    return folders.filter((item) => {
      if (chapterSeries !== "all" && String(item.series_id) !== chapterSeries) return false;
      if (!term) return true;
      return (
        item.series_title.toLowerCase().includes(term) ||
        item.chapter_label.toLowerCase().includes(term) ||
        String(item.number ?? "").includes(term)
      );
    });
  }, [folders, chapterQuery, chapterSeries]);

  const groupedFolders = useMemo(() => {
    const groups = new Map<string, StitchFolder[]>();
    for (const item of filteredFolders) {
      const list = groups.get(item.series_title) || [];
      list.push(item);
      groups.set(item.series_title, list);
    }
    return Array.from(groups.entries());
  }, [filteredFolders]);

  useEffect(() => {
    if (initialFolder) {
      void loadPages(initialFolder, false);
    }
    // Папку из ссылки открываем один раз при входе на страницу.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const togglePage = (page: StitchPageInfo) => {
    setResult(null);
    setManualLeft(false);
    setSelected((current) => {
      if (current.includes(page.path)) return current.filter((item) => item !== page.path);
      if (current.length >= 2) return [current[1], page.path];
      return [...current, page.path];
    });
  };

  const pair = useMemo(() => {
    if (selected.length !== 2) return { left: null as StitchPageInfo | null, right: null as StitchPageInfo | null };
    const found = selected
      .map((path) => pages.find((page) => page.path === path))
      .filter((page): page is StitchPageInfo => Boolean(page));
    if (found.length !== 2) return { left: null, right: null };
    const [first, second] = found;
    // Как в исходной программе: слева страница с бо́льшим номером, справа — с меньшим.
    return compareNatural(first.name, second.name) >= 0
      ? { left: first, right: second }
      : { left: second, right: first };
  }, [pages, selected]);

  const orderedPair = useMemo(() => {
    if (!pair.left || !pair.right) return pair;
    return manualLeft ? { left: pair.right, right: pair.left } : pair;
  }, [manualLeft, pair]);

  const maxSide = useMemo(() => parseMaxSide(maxSideText), [maxSideText]);

  const previewSize = useMemo(() => {
    if (!pair.left || !pair.right) return null;
    const sourceWidth = pair.left.width + pair.right.width;
    const sourceHeight = Math.max(pair.left.height, pair.right.height);
    const [width, height] = fitInto(sourceWidth, sourceHeight, maxSide.value);
    return { sourceWidth, sourceHeight, width, height };
  }, [pair, maxSide.value]);

  const swapPair = () => {
    if (selected.length !== 2) return;
    setManualLeft((current) => !current);
    setResult(null);
  };

  const doStitch = async () => {
    if (!orderedPair.left || !orderedPair.right) {
      toast.push("Выберите две страницы: левую и правую", "info");
      return;
    }
    if (maxSide.error) {
      toast.push(maxSide.error, "error");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const data = await api.post<StitchResult>("/stitch", {
        left: orderedPair.left.path,
        right: orderedPair.right.path,
        max_side: maxSide.value,
        delete_sources: deleteSources,
      });
      setResult(data);
      toast.push(`Готово: ${data.width}×${data.height} px → ${data.filename}`);
    } catch (err) {
      setError(errorMessage(err));
      toast.push(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  };

  const openFolder = async () => {
    if (!result) return;
    setOpeningFolder(true);
    try {
      await api.post("/stitch/open-folder", { path: result.output });
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setOpeningFolder(false);
    }
  };

  const resetSelection = () => {
    setSelected([]);
    setResult(null);
    setManualLeft(false);
  };

  const plannedFile =
    orderedPair.left && orderedPair.right ? joinPath(folder, outputName(orderedPair.left.name, orderedPair.right.name)) : "";

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Пайплайн · после перевода</span>
          <h1>Склейка страниц</h1>
          <p>
            Соберите разворот из двух готовых страниц: слева встанет страница с бо́льшим номером, справа — с меньшим
            (манга читается справа налево). Результат сохраняется PNG рядом с левой страницей и при необходимости
            уменьшается под максимальную сторону.
          </p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn" onClick={() => void loadFolders()} disabled={foldersLoading}>
            <Icon name="refresh" size={16} />
            Обновить главы
          </button>
        </div>
      </header>

      {error ? <ErrorBanner message={error} onRetry={() => void loadPages(folderInput)} /> : null}

      <section className="card stitch-source-card">
        <div className="card-head">
          <div>
            <h2>Папка со страницами</h2>
            <p>Выберите главу трекера с папкой translated или укажите путь к папке с готовыми переведёнными страницами.</p>
          </div>
        </div>
        <div className="stitch-source-grid">
          <div className="field stitch-folder-select">
            <span>Глава трекера (translated)</span>
            <div className="stitch-folder-filters">
              <div className="search-box">
                <Icon name="search" size={15} />
                <input
                  value={chapterQuery}
                  onChange={(event) => setChapterQuery(event.target.value)}
                  placeholder="Поиск по тайтлу или главе…"
                  aria-label="Поиск главы для склейки"
                />
                {chapterQuery ? (
                  <button
                    type="button"
                    className="icon-btn icon-btn-sm"
                    onClick={() => setChapterQuery("")}
                    aria-label="Очистить поиск глав"
                  >
                    <Icon name="x" size={13} />
                  </button>
                ) : null}
              </div>
              <select
                value={chapterSeries}
                onChange={(event) => setChapterSeries(event.target.value)}
                aria-label="Фильтр по тайтлу"
              >
                <option value="all">Все тайтлы ({folders.length})</option>
                {stitchSeriesOptions.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.title}
                  </option>
                ))}
              </select>
            </div>
            <select
              value=""
              onChange={(event) => {
                const value = event.target.value;
                if (value) void loadPages(value);
              }}
              aria-label="Выбор главы для склейки"
            >
              <option value="">
                {foldersLoading
                  ? "Загружаем главы…"
                  : folders.length === 0
                    ? "Глав с папкой translated пока нет"
                    : filteredFolders.length === 0
                      ? "Ничего не найдено — измените поиск"
                      : `Выберите главу… (найдено ${filteredFolders.length})`}
              </option>
              {groupedFolders.map(([seriesTitle, items]) => (
                <optgroup key={seriesTitle} label={seriesTitle}>
                  {items.map((item) => (
                    <option key={`${item.chapter_id}:${item.folder}`} value={item.folder}>
                      {item.chapter_label} · {item.pages_count} стр.
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>
          <div className="field stitch-folder-input">
            <span>Папка на компьютере</span>
            <div className="input-with-action">
              <input
                type="text"
                value={folderInput}
                onChange={(event) => setFolderInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") void loadPages(folderInput);
                }}
                placeholder="Например: D:\Manga\Глава 12\translated"
                spellCheck={false}
              />
              <button type="button" className="btn btn-primary" onClick={() => void loadPages(folderInput)} disabled={pagesLoading}>
                <Icon name="search" size={15} />
                {pagesLoading ? "Читаем…" : "Показать"}
              </button>
            </div>
          </div>
        </div>
      </section>

      {pagesLoading ? (
        <div className="card">
          <LoadingBlock label="Читаем страницы папки…" />
        </div>
      ) : pages.length === 0 && !folder ? (
        <div className="card">
          <EmptyState
            icon="stitch"
            title="Выберите папку"
            text="Можно взять translated-главу трекера из списка выше или вставить абсолютный путь к папке translated."
          />
        </div>
      ) : pages.length === 0 ? (
        <div className="card">
          <EmptyState icon="folder" title="В папке нет изображений" text={folder} />
        </div>
      ) : (
        <div className="stitch-layout">
          <section className="card stitch-pages-card">
            <div className="card-head">
              <div>
                <h2>
                  Страницы
                  <span className="count-chip count-ink">{pages.length}</span>
                </h2>
                <p title={folder}>{folder}</p>
              </div>
              {selected.length > 0 ? (
                <button type="button" className="btn btn-sm btn-ghost" onClick={resetSelection}>
                  <Icon name="x" size={14} />
                  Сбросить выбор
                </button>
              ) : null}
            </div>
            <div className="stitch-pages-grid">
              {pages.map((page) => {
                const active = selected.includes(page.path);
                return (
                  <button
                    key={page.path}
                    type="button"
                    className={`stitch-page-tile ${active ? "is-selected" : ""}`}
                    onClick={() => togglePage(page)}
                    title={`${page.name} — ${page.width}×${page.height}`}
                  >
                    <span className="stitch-page-thumb">
                      <img src={page.url} alt={page.name} loading="lazy" />
                      {active ? (
                        <span className="stitch-page-order">
                          {orderedPair.left?.path === page.path ? "Левая" : "Правая"}
                        </span>
                      ) : null}
                    </span>
                    <span className="stitch-page-name">{page.name}</span>
                    <span className="stitch-page-meta">
                      {page.width}×{page.height} · {formatBytes(page.size)}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          <aside className="stitch-side">
            <section className="card stitch-pair-card">
              <div className="card-head">
                <div>
                  <h2>Пара для разворота</h2>
                  <p>Нажмите на две страницы в списке. Порядок можно поменять вручную.</p>
                </div>
              </div>
              <div className="stitch-pair-preview">
                <div className="stitch-pair-slot">
                  <span>Слева</span>
                  {orderedPair.left ? (
                    <>
                      <img src={orderedPair.left.url} alt={orderedPair.left.name} />
                      <strong>{orderedPair.left.name}</strong>
                      <small>
                        {orderedPair.left.width}×{orderedPair.left.height}
                      </small>
                    </>
                  ) : (
                    <div className="stitch-pair-empty">—</div>
                  )}
                </div>
                <div className="stitch-pair-slot">
                  <span>Справа</span>
                  {orderedPair.right ? (
                    <>
                      <img src={orderedPair.right.url} alt={orderedPair.right.name} />
                      <strong>{orderedPair.right.name}</strong>
                      <small>
                        {orderedPair.right.width}×{orderedPair.right.height}
                      </small>
                    </>
                  ) : (
                    <div className="stitch-pair-empty">—</div>
                  )}
                </div>
              </div>
              <div className="stitch-pair-actions">
                <button type="button" className="btn btn-sm" onClick={swapPair} disabled={selected.length !== 2}>
                  ⇄ Поменять местами
                </button>
              </div>
            </section>

            <section className="card stitch-options-card">
              <div className="card-head">
                <div>
                  <h2>Параметры</h2>
                </div>
              </div>
              <div className="stitch-options">
                <label className="field">
                  <span>Макс. сторона результата, px</span>
                  <input
                    type="text"
                    inputMode="numeric"
                    value={maxSideText}
                    onChange={(event) => setMaxSideText(event.target.value)}
                    placeholder="3000"
                  />
                  <small>0 или пусто — без ограничения. Картинка не увеличивается.</small>
                </label>
                <label className="check-pill stitch-overwrite">
                  <input
                    type="checkbox"
                    checked={deleteSources}
                    onChange={(event) => setDeleteSources(event.target.checked)}
                  />
                  <span>Удалять исходные страницы</span>
                </label>
              </div>
              <div className="stitch-info">
                {previewSize && orderedPair.left && orderedPair.right ? (
                  <>
                    <div>
                      <span>Итог</span>
                      <strong>
                        {previewSize.sourceWidth}×{previewSize.sourceHeight} → {previewSize.width}×{previewSize.height} px
                      </strong>
                    </div>
                    <div>
                      <span>Файл</span>
                      <strong title={plannedFile}>{plannedFile}</strong>
                    </div>
                  </>
                ) : (
                  <p className="muted">Выберите две страницы, чтобы увидеть итоговый размер разворота.</p>
                )}
                {maxSide.error ? <p className="error-text">{maxSide.error}</p> : null}
              </div>
              <div className="stitch-run-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-lg"
                  onClick={() => void doStitch()}
                  disabled={saving || !orderedPair.left || !orderedPair.right || Boolean(maxSide.error)}
                >
                  <Icon name="spark" size={17} />
                  {saving ? "Склеиваем…" : "Склеить и сохранить"}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void openFolder()}
                  disabled={!result || openingFolder}
                  title="Показать готовый файл в проводнике"
                >
                  <Icon name="folder" size={16} />
                  Открыть папку
                </button>
              </div>
            </section>

            {result ? (
              <section className="card stitch-result-card">
                <div className="card-head">
                  <div>
                    <h2>Готово</h2>
                    <p>
                      {result.filename} · {result.width}×{result.height} px
                      {result.scaled ? ` (исходник ${result.source_width}×${result.source_height})` : ""}
                    </p>
                  </div>
                </div>
                <img className="stitch-result-image" src={result.preview_url} alt={`Результат: ${result.filename}`} />
                <p className="stitch-result-path" title={result.output}>
                  {result.output}
                </p>
              </section>
            ) : null}
          </aside>
        </div>
      )}
    </div>
  );
}
