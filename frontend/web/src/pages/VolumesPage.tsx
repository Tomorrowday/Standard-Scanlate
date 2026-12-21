import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { ConfirmDialog, EmptyState, ErrorBanner, LoadingBlock, Modal, useToast } from "../components/ui";
import { formatBytes } from "../format";
import type { LibraryVolumeInfo, SeriesSummary } from "../types";

function stageChip(label: string, info: { pages?: number; bytes?: number } | undefined) {
  const pages = info?.pages ?? 0;
  return (
    <span className={`stage-chip ${pages > 0 ? "is-present" : "is-empty"}`}>
      <span className="stage-chip-name">{label}</span>
      <span className="stage-chip-meta">{pages > 0 ? `${pages} стр.` : "—"}</span>
    </span>
  );
}

export function VolumesPage() {
  const toast = useToast();
  const [volumes, setVolumes] = useState<LibraryVolumeInfo[]>([]);
  const [seriesList, setSeriesList] = useState<SeriesSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [seriesId, setSeriesId] = useState("");
  const [path, setPath] = useState("");
  const [number, setNumber] = useState("");
  const [label, setLabel] = useState("");
  const [importing, setImporting] = useState(false);
  const [deletingVolume, setDeletingVolume] = useState<LibraryVolumeInfo | null>(null);
  const [deletingBusy, setDeletingBusy] = useState(false);

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const [volResp, seriesResp] = await Promise.all([
          api.get<{ volumes: LibraryVolumeInfo[] }>("/volumes"),
          api.get<SeriesSummary[]>("/series"),
        ]);
        setVolumes(volResp.volumes || []);
        setSeriesList(seriesResp || []);
        if (!seriesId && (seriesResp || []).length > 0) setSeriesId(String(seriesResp[0].id));
        setError(null);
      } catch (err) {
        if (!silent) setError(errorMessage(err));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [seriesId],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const submitImport = async (event: FormEvent) => {
    event.preventDefault();
    if (!seriesId || !path.trim() || importing) return;
    setImporting(true);
    try {
      await api.post("/volumes/import", {
        series_id: Number(seriesId),
        path: path.trim(),
        number: number.trim() || null,
        label: label.trim() || null,
      });
      toast.push("Том импортирован в библиотеку");
      setImportOpen(false);
      setPath("");
      setNumber("");
      setLabel("");
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setImporting(false);
    }
  };

  const confirmDeleteVolume = async () => {
    if (!deletingVolume) return;
    setDeletingBusy(true);
    try {
      await api.delete(`/volumes/${deletingVolume.volume_id}`);
      toast.push(`Том «${deletingVolume.label}» удалён`);
      setDeletingVolume(null);
      await load(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDeletingBusy(false);
    }
  };

  if (loading && volumes.length === 0) {
    return (
      <div className="page">
        <LoadingBlock label="Загружаем тома библиотеки…" />
      </div>
    );
  }

  if (error && volumes.length === 0) {
    return (
      <div className="page">
        <ErrorBanner message={error} onRetry={() => void load()} />
      </div>
    );
  }

  return (
    <div className="page volumes-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Пайплайн · библиотека</span>
          <h1>Тома</h1>
          <p>
            Целые тома серий: один апскейл и одна чистка водяных знаков на весь том, затем разметка
            страниц начала глав и разбиение в папки глав с переводом.
          </p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn btn-primary" onClick={() => setImportOpen(true)}>
            <Icon name="import" size={16} /> Импортировать том
          </button>
          <button type="button" className="btn" onClick={() => void load(true)}>
            <Icon name="refresh" size={16} /> Обновить
          </button>
        </div>
      </header>

      {volumes.length === 0 ? (
        <div className="card">
          <EmptyState
            icon="folder"
            title="Томов пока нет"
            text="Импортируйте папку с целым томом в одну из серий — том появится здесь для апскейла, чистки и разбиения на главы."
            action={
              <button type="button" className="btn btn-primary" onClick={() => setImportOpen(true)}>
                <Icon name="import" size={16} /> Импортировать том
              </button>
            }
          />
        </div>
      ) : (
        <div className="volume-card-grid">
          {volumes.map((vol) => (
            <article key={vol.volume_id} className="card volume-card">
              <div className="volume-card-main">
                <div className="volume-card-title">
                  <span className="chapter-badge">{vol.number ?? "—"}</span>
                  <div>
                    <strong>{vol.label}</strong>
                    <div className="muted">{vol.series_title} · {vol.pages_count} стр. · {formatBytes(vol.total_bytes)}</div>
                  </div>
                </div>
                <div className="library-stage-chips">
                  {stageChip("raw", vol.stages.raw)}
                  {vol.stages.retouch?.present ? <span className="status-chip chip-green">ретушь ✓</span> : null}
                  {vol.stages.upscale?.present ? <span className="status-chip chip-green">апскейл ✓</span> : null}
                  {vol.split_completed_at ? <span className="status-chip chip-green">разбит</span> : null}
                </div>
                <div className="upscale-chapter-paths">
                  <span title={vol.folder_path || ""}>{vol.folder_path}</span>
                </div>
              </div>
              <div className="volume-card-actions">
                <Link to={`/volumes/${vol.volume_id}`} className="btn btn-primary btn-sm">
                  <Icon name="book" size={15} /> Разбить на главы
                </Link>
                {vol.clean_project_id ? (
                  <Link to={`/clean?project=${vol.clean_project_id}`} className="btn btn-sm">
                    <Icon name="brush" size={15} /> Чистка
                  </Link>
                ) : null}
                <Link to={`/upscale?volume=${vol.volume_id}`} className="btn btn-sm">
                  <Icon name="upscale" size={15} /> Апскейл
                </Link>
                <Link to={`/series/${vol.series_id}`} className="btn btn-sm btn-ghost">
                  <Icon name="books" size={15} /> Тайтл
                </Link>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost-danger"
                  onClick={() => setDeletingVolume(vol)}
                  title="Удалить том из библиотеки и его папку"
                >
                  <Icon name="trash" size={15} /> Удалить
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      <Modal
        open={importOpen}
        title="Импортировать том"
        subtitle="Изображения копируются в series/<серия>/volumes/<том>/raw"
        onClose={() => (importing ? undefined : setImportOpen(false))}
        size="md"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setImportOpen(false)} disabled={importing}>
              Отмена
            </button>
            <button
              type="submit"
              form="volumes-import-form"
              className="btn btn-primary"
              disabled={importing || !path.trim() || !seriesId}
            >
              {importing ? "Импортируем…" : "Импортировать"}
            </button>
          </>
        }
      >
        <form id="volumes-import-form" className="form-grid" onSubmit={(e) => void submitImport(e)}>
          <label className="field span-2">
            <span>Тайтл (серия)</span>
            <select value={seriesId} onChange={(e) => setSeriesId(e.target.value)}>
              {seriesList.map((series) => (
                <option key={series.id} value={series.id}>
                  {series.title_ru || series.title_original}
                </option>
              ))}
            </select>
          </label>
          <label className="field span-2">
            <span>Папка с изображениями тома</span>
            <input
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder="D:\Manga\Series\Vol. 01"
              autoFocus
            />
          </label>
          <label className="field">
            <span>Номер тома</span>
            <input value={number} onChange={(e) => setNumber(e.target.value)} placeholder="1" />
          </label>
          <label className="field">
            <span>Название (необязательно)</span>
            <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Том 1" />
          </label>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingVolume)}
        title="Удалить том?"
        message={
          <>
            Том <strong>«{deletingVolume?.label || ""}»</strong> ({deletingVolume?.series_title || ""}) будет удалён из
            библиотеки вместе с папкой тома. Уже созданные главы останутся на месте.
          </>
        }
        confirmLabel="Удалить том"
        busy={deletingBusy}
        onConfirm={() => void confirmDeleteVolume()}
        onClose={() => setDeletingVolume(null)}
      />
    </div>
  );
}
