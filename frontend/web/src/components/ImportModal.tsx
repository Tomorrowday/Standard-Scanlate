import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "../api";
import { PLATFORM_NAMES } from "../format";
import type { ImportPreview, ImportResult } from "../types";
import { Icon } from "./Icon";
import { ErrorBanner, LoadingBlock, Modal, PlatformBadge, useToast } from "./ui";

interface ImportModalProps {
  open: boolean;
  onClose: () => void;
  onImported: (result: ImportResult) => void;
}

export function ImportModal({ open, onClose, onImported }: ImportModalProps) {
  const toast = useToast();
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.post<ImportPreview>("/import/ongoing/preview");
      setPreview(data);
    } catch (err) {
      setError(errorMessage(err));
      setPreview(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      setPreview(null);
      void load();
    }
  }, [open, load]);

  const apply = async () => {
    setApplying(true);
    try {
      const result = await api.post<ImportResult>("/import/ongoing/apply");
      const jobsCount = result.jobs.length;
      toast.push(
        result.created.length > 0
          ? `Добавлено тайтлов: ${result.created.length}${jobsCount ? `, проверки поставлены в очередь: ${jobsCount}` : ""}`
          : "Новых тайтлов нет — всё уже в трекере",
        result.created.length > 0 ? "success" : "info",
      );
      onImported(result);
      onClose();
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setApplying(false);
    }
  };

  const candidates = preview?.candidates ?? [];
  const newCount = candidates.filter((item) => !item.exists).length;

  return (
    <Modal
      open={open}
      title="Импорт из «Онгоинги.txt»"
      subtitle="Берём только активный список до раздела «Интересное». Исходный файл не изменяется."
      onClose={onClose}
      size="lg"
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={applying}>
            Отмена
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={apply}
            disabled={loading || applying || !preview || newCount === 0}
          >
            <Icon name="import" size={16} />
            {applying ? "Импортируем…" : newCount > 0 ? `Импортировать новые (${newCount})` : "Новых тайтлов нет"}
          </button>
        </>
      }
    >
      {loading ? <LoadingBlock label="Читаем файл и проверяем, что уже есть в трекере…" /> : null}
      {error ? <ErrorBanner message={error} onRetry={load} title="Не удалось прочитать файл" /> : null}
      {!loading && preview ? (
        <>
          <div className="import-summary">
            <span>
              Найдено тайтлов: <strong>{candidates.length}</strong>
            </span>
            <span>
              Новых: <strong>{newCount}</strong>
            </span>
            <span>
              Уже в трекере: <strong>{candidates.length - newCount}</strong>
            </span>
          </div>
          {candidates.length === 0 ? (
            <p className="muted">В активном разделе файла не найдено ни одной ссылки на тайтл.</p>
          ) : (
            <div className="import-list">
              {candidates.map((item) => (
                <div key={item.source_url} className={`import-row ${item.exists ? "is-existing" : ""}`}>
                  <div className="import-row-main">
                    <strong lang="ja">{item.title_original}</strong>
                    <span className="import-url">{item.source_url}</span>
                  </div>
                  <div className="import-row-side">
                    <PlatformBadge platform={item.platform} name={PLATFORM_NAMES[item.platform] || item.platform_name} />
                    {item.date_hint ? (
                      <span className="hint-chip" title="Дата из файла сохранена в заметках. Укажите дату в карточке тайтла вручную.">
                        Дата в файле: {item.date_hint}
                      </span>
                    ) : null}
                    {item.exists ? <span className="status-chip chip-muted">Уже в трекере</span> : <span className="status-chip chip-green">Новый</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
          <p className="modal-note">
            После импорта для новых тайтлов сразу запустится проверка официальных источников — список глав и анонсы подтянутся автоматически.
          </p>
        </>
      ) : null}
    </Modal>
  );
}
