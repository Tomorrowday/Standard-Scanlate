import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "../api";
import type { Chapter } from "../types";
import { ErrorBanner, Modal, useToast } from "./ui";

interface ChapterFormModalProps {
  open: boolean;
  seriesId: number;
  initial: Chapter | null;
  onClose: () => void;
  onSaved: (chapter: Chapter) => void;
}

export function ChapterFormModal({ open, seriesId, initial, onClose, onSaved }: ChapterFormModalProps) {
  const toast = useToast();
  const [number, setNumber] = useState("");
  const [title, setTitle] = useState("");
  const [label, setLabel] = useState("");
  const [publishedNote, setPublishedNote] = useState("");
  const [released, setReleased] = useState(true);
  const [downloaded, setDownloaded] = useState(false);
  const [translated, setTranslated] = useState(false);
  const [published, setPublished] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Только при открытии: не сбрасываем форму при фоновом обновлении главы.
  useEffect(() => {
    if (!open) return;
    setNumber(initial?.number !== null && initial?.number !== undefined ? String(initial.number) : "");
    setTitle(initial?.title || "");
    setLabel(initial?.label || "");
    setPublishedNote(initial?.published_note || "");
    setReleased(true);
    setDownloaded(false);
    setTranslated(false);
    setPublished(false);
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    let parsedNumber: number | null = null;
    const raw = number.trim().replace(",", ".");
    if (raw) {
      parsedNumber = Number(raw);
      if (!Number.isFinite(parsedNumber) || parsedNumber < 0) {
        setError("Номер главы должен быть неотрицательным числом, например 12 или 12.5. Оставьте поле пустым для спецвыпуска.");
        return;
      }
    }
    setBusy(true);
    setError(null);
    try {
      let saved: Chapter;
      if (initial) {
        saved = await api.patch<Chapter>(`/chapters/${initial.id}`, {
          number: parsedNumber,
          title: title.trim() || null,
          label: label.trim() || null,
          published_note: publishedNote.trim() || null,
        });
        toast.push("Глава обновлена");
      } else {
        saved = await api.post<Chapter>(`/series/${seriesId}/chapters`, {
          number: parsedNumber,
          title: title.trim() || null,
          label: label.trim() || null,
          released,
          downloaded,
          translated,
          published,
          published_note: publishedNote.trim() || null,
        });
        toast.push(
          parsedNumber === null
            ? "Спецвыпуск добавлен"
            : `Глава ${parsedNumber.toLocaleString("ru-RU")} добавлена`,
        );
      }
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      title={initial ? "Редактировать главу" : "Новая глава"}
      subtitle={
        initial
          ? "Номер и подпись можно поправить, если сайт назвал главу иначе."
          : "Если номер не указан, глава сохранится как спецвыпуск / экстра."
      }
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="submit" form="chapter-form" className="btn btn-primary" disabled={busy}>
            {busy ? "Сохраняем…" : initial ? "Сохранить" : "Добавить главу"}
          </button>
        </>
      }
    >
      <form id="chapter-form" className="form-grid" onSubmit={submit}>
        {error ? (
          <div className="span-2">
            <ErrorBanner message={error} title="Проверьте форму" />
          </div>
        ) : null}
        <label className="field">
          <span>Номер главы</span>
          <input
            value={number}
            onChange={(event) => setNumber(event.target.value)}
            placeholder="12.5"
            inputMode="decimal"
            autoFocus
          />
          <small>Дробные номера через точку. Пусто — спецвыпуск.</small>
        </label>
        <label className="field">
          <span>Название главы</span>
          <input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Необязательно"
          />
          <small>Для новых глав из номера и названия составится подпись «Глава N — Название».</small>
        </label>
        <label className="field span-2">
          <span>{initial ? "Отображаемая подпись" : "Своя подпись (необязательно)"}</span>
          <input
            value={label}
            onChange={(event) => setLabel(event.target.value)}
            placeholder={initial ? "Например, Глава 12 — Название" : "Если пусто — составим автоматически"}
            lang={initial ? "ja" : undefined}
          />
          {initial ? <small>Подпись видна в таблице глав. Очистите поле, чтобы собрать её из номера и названия.</small> : null}
        </label>
        {!initial ? (
          <div className="span-2 milestone-checks">
            <label className="check-pill">
              <input type="checkbox" checked={released} onChange={(event) => setReleased(event.target.checked)} />
              <span>Вышла</span>
            </label>
            <label className="check-pill">
              <input
                type="checkbox"
                checked={downloaded}
                onChange={(event) => {
                  const value = event.target.checked;
                  setDownloaded(value);
                  if (value) setReleased(true);
                }}
              />
              <span>Скачено</span>
            </label>
            <label className="check-pill">
              <input
                type="checkbox"
                checked={translated}
                onChange={(event) => {
                  const value = event.target.checked;
                  setTranslated(value);
                  if (value) {
                    setReleased(true);
                    setDownloaded(true);
                  }
                }}
              />
              <span>Переведена</span>
            </label>
            <label className="check-pill">
              <input
                type="checkbox"
                checked={published}
                onChange={(event) => {
                  const value = event.target.checked;
                  setPublished(value);
                  if (value) {
                    setReleased(true);
                    setDownloaded(true);
                    setTranslated(true);
                  }
                }}
              />
              <span>Выложена</span>
            </label>
          </div>
        ) : null}
        <label className="field span-2">
          <span>Где выложена / комментарий к публикации</span>
          <textarea
            rows={2}
            value={publishedNote}
            onChange={(event) => setPublishedNote(event.target.value)}
            placeholder="Например, MangaDex, Remanga, ссылка на пост…"
          />
        </label>
      </form>
    </Modal>
  );
}
