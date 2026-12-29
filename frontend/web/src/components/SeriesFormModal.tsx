import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "../api";
import { PLATFORM_OPTIONS, SERIES_STATUS_NAMES, detectPlatformCode, detectPlatformHint } from "../format";
import type { Platform, SeriesDetail, SeriesDraft, SeriesPayload, SeriesStatus } from "../types";
import { Icon } from "./Icon";
import { ErrorBanner, Modal, useToast } from "./ui";

interface SeriesFormModalProps {
  open: boolean;
  initial: SeriesDetail | null;
  draft?: SeriesDraft | null;
  onClose: () => void;
  onSaved: (series: SeriesDetail) => void;
}

interface FormState {
  title_original: string;
  title_ru: string;
  source_url: string;
  platform: Platform | "";
  cover_url: string;
  description: string;
  status: SeriesStatus;
  is_tracked: boolean;
  auto_download_new: boolean;
  next_release_date: string;
  check_interval_minutes: string;
  notes: string;
}

function emptyForm(): FormState {
  return {
    title_original: "",
    title_ru: "",
    source_url: "",
    platform: "",
    cover_url: "",
    description: "",
    status: "ongoing",
    is_tracked: true,
    auto_download_new: false,
    next_release_date: "",
    check_interval_minutes: "",
    notes: "",
  };
}

function formFromSeries(series: SeriesDetail): FormState {
  return {
    title_original: series.title_original,
    title_ru: series.title_ru || "",
    source_url: series.source_url,
    platform: series.platform,
    cover_url: series.cover_url || "",
    description: series.description || "",
    status: series.status,
    is_tracked: series.is_tracked,
    auto_download_new: Boolean(series.auto_download_new),
    next_release_date: series.next_release_date || "",
    check_interval_minutes: series.check_interval_minutes ? String(series.check_interval_minutes) : "",
    notes: series.notes || "",
  };
}

function formFromDraft(draft: SeriesDraft): FormState {
  return {
    ...emptyForm(),
    title_original: draft.title_original || "",
    title_ru: draft.title_ru || "",
    source_url: draft.source_url || "",
    platform: draft.platform ?? "",
    cover_url: draft.cover_url || "",
    description: draft.description || "",
    status: draft.status || "ongoing",
    is_tracked: draft.is_tracked ?? true,
    auto_download_new: draft.auto_download_new ?? false,
    next_release_date: draft.next_release_date || "",
    check_interval_minutes: draft.check_interval_minutes ? String(draft.check_interval_minutes) : "",
    notes: draft.notes || "",
  };
}

export function SeriesFormModal({ open, initial, draft, onClose, onSaved }: SeriesFormModalProps) {
  const toast = useToast();
  const [form, setForm] = useState<FormState>(emptyForm);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Заполняем форму только в момент открытия, чтобы фоновое обновление
  // карточки во время активных задач не сбрасывало введённые поля.
  useEffect(() => {
    if (!open) return;
    setForm(initial ? formFromSeries(initial) : draft ? formFromDraft(draft) : emptyForm());
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form.title_original.trim() || !form.source_url.trim()) {
      setError("Заполните оригинальное название и ссылку на официальный источник.");
      return;
    }
    const interval = form.check_interval_minutes.trim();
    const payload: SeriesPayload = {
      title_original: form.title_original.trim(),
      title_ru: form.title_ru.trim() || null,
      source_url: form.source_url.trim(),
      cover_url: form.cover_url.trim() || null,
      description: form.description.trim() || null,
      status: form.status,
      is_tracked: form.is_tracked,
      auto_download_new: form.auto_download_new,
      next_release_date: form.next_release_date || null,
      notes: form.notes.trim() || null,
      check_interval_minutes: interval ? Number(interval) : null,
    };
    if (form.platform) payload.platform = form.platform;
    else if (!initial) payload.platform = null;

    setBusy(true);
    setError(null);
    try {
      const saved = initial
        ? await api.patch<SeriesDetail>(`/series/${initial.id}`, payload)
        : await api.post<SeriesDetail>("/series", payload);
      toast.push(initial ? "Тайтл сохранён" : "Тайтл добавлен");
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const detected = form.source_url ? detectPlatformHint(form.source_url) : null;

  return (
    <Modal
      open={open}
      title={initial ? "Редактировать тайтл" : "Новый тайтл"}
      subtitle={initial ? "Изменения сразу появятся в трекере." : "Добавьте тайтл вручную — главы можно вести без мониторинга."}
      onClose={onClose}
      size="lg"
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="submit" form="series-form" className="btn btn-primary" disabled={busy}>
            {busy ? "Сохраняем…" : initial ? "Сохранить" : "Добавить тайтл"}
          </button>
        </>
      }
    >
      <form id="series-form" className="form-grid" onSubmit={submit}>
        {error ? (
          <div className="span-2">
            <ErrorBanner message={error} title="Проверьте форму" />
          </div>
        ) : null}
        <label className="field span-2">
          <span>Оригинальное название *</span>
          <input
            value={form.title_original}
            onChange={(event) => update("title_original", event.target.value)}
            placeholder="Например, サンプル作品"
            lang="ja"
            autoFocus
          />
        </label>
        <label className="field">
          <span>Рабочее название</span>
          <input
            value={form.title_ru}
            onChange={(event) => update("title_ru", event.target.value)}
            placeholder="Например, Пример названия"
          />
        </label>
        <label className="field">
          <span>Площадка</span>
          <select value={form.platform} onChange={(event) => update("platform", event.target.value as Platform | "")}>
            {!initial ? <option value="">Определить по ссылке</option> : null}
            {PLATFORM_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <small>
            {detected && !form.platform
              ? `По ссылке определяется: ${detected}.`
              : "Мониторинг и скачивание работают для YanMaga, ComicWalker, NicoNico Manga, Magazine Pocket, Sunday Webry, Kurage Bunch, Champion Cross и 6B Manga."}
          </small>
        </label>
        <label className="field span-2">
          <span>Ссылка на официальный источник *</span>
          <input
            value={form.source_url}
            onChange={(event) => {
              const value = event.target.value;
              const detected = detectPlatformCode(value);
              setForm((current) => ({
                ...current,
                source_url: value,
                // При вставке ссылки на поддерживаемую площадку подставляем её автоматически.
                platform: detected && detected !== current.platform ? detected : current.platform,
              }));
            }}
            placeholder="https://..."
            inputMode="url"
          />
          {initial ? (
            <small>
              Для Magazine Pocket и NicoNico ссылка автоматически приводится к странице тайтла. Для Sunday Webry и Kurage
              Bunch укажите ссылку на любую главу вида /episode/&lt;id&gt;. Для 6B Manga подойдёт ссылка на тайтл
              /w/&lt;id&gt; или на главу /read/&lt;id&gt;. Смена ссылки сбрасывает анонс и время последней проверки.
            </small>
          ) : null}
        </label>
        <label className="field span-2">
          <span>Ссылка на обложку</span>
          <input
            value={form.cover_url}
            onChange={(event) => update("cover_url", event.target.value)}
            placeholder="https://..."
            inputMode="url"
          />
        </label>
        <label className="field span-2">
          <span>Описание</span>
          <textarea
            rows={3}
            value={form.description}
            onChange={(event) => update("description", event.target.value)}
            placeholder="Синопсис или краткое описание тайтла…"
          />
        </label>
        <label className="field">
          <span>Статус тайтла</span>
          <select value={form.status} onChange={(event) => update("status", event.target.value as SeriesStatus)}>
            {Object.entries(SERIES_STATUS_NAMES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Ручная дата следующей главы</span>
          <div className="input-with-action">
            <input
              type="date"
              value={form.next_release_date}
              onChange={(event) => update("next_release_date", event.target.value)}
            />
            {form.next_release_date ? (
              <button
                type="button"
                className="icon-btn"
                title="Очистить дату"
                onClick={() => update("next_release_date", "")}
              >
                <Icon name="x" size={16} />
              </button>
            ) : null}
          </div>
          <small>Имеет приоритет над анонсом сайта и прогнозом. Оставьте пустой, чтобы использовать данные источника.</small>
        </label>
        <label className="field">
          <span>Интервал проверки, минут</span>
          <input
            type="number"
            min={10}
            max={1440}
            value={form.check_interval_minutes}
            onChange={(event) => update("check_interval_minutes", event.target.value)}
            placeholder="Как в настройках (60)"
          />
          <small>От 10 до 1440 минут. Пусто — общий интервал из настроек.</small>
        </label>
        <label className="field checkbox-field">
          <input
            type="checkbox"
            checked={form.is_tracked}
            onChange={(event) => update("is_tracked", event.target.checked)}
          />
          <span>
            <strong>Отслеживать выход глав</strong>
            <small>Снимайте галочку, если тайтл завершён или проверки не нужны.</small>
          </span>
        </label>
        <label className="field checkbox-field">
          <input
            type="checkbox"
            checked={form.auto_download_new}
            onChange={(event) => update("auto_download_new", event.target.checked)}
          />
          <span>
            <strong>Скачивать новые главы при выходе</strong>
            <small>Автоматически скачивать новые бесплатные главы, как только они появятся на сайте.</small>
          </span>
        </label>
        <label className="field span-2">
          <span>Заметки</span>
          <textarea
            rows={3}
            value={form.notes}
            onChange={(event) => update("notes", event.target.value)}
            placeholder="Команда, ссылки, особенности перевода…"
          />
        </label>
      </form>
    </Modal>
  );
}
