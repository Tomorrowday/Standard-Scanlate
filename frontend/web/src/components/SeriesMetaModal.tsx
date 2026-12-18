import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "../api";
import { LoadingBlock, Modal, useToast } from "./ui";
import { Icon } from "./Icon";

export interface ReferenceEntry {
  id: number;
  title_id: number;
  entry_type: "term" | "character" | string;
  jap_word: string;
  rus_word: string;
  context: string;
  original_name: string;
  description: string;
  role: string;
}

export function SeriesMetaModal({
  open,
  seriesId,
  seriesTitle,
  onClose,
}: {
  open: boolean;
  seriesId: number;
  seriesTitle: string;
  onClose: () => void;
}) {
  const toast = useToast();
  const [loading, setLoading] = useState(true);
  const [items, setItems] = useState<ReferenceEntry[]>([]);
  const [filter, setFilter] = useState<"all" | "term" | "character">("all");
  const [busy, setBusy] = useState(false);

  const [entryType, setEntryType] = useState<"term" | "character">("term");
  const [rus, setRus] = useState("");
  const [jap, setJap] = useState("");
  const [context, setContext] = useState("");
  const [role, setRole] = useState("");
  const [description, setDescription] = useState("");
  const [edit, setEdit] = useState<ReferenceEntry | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.get<{ items: ReferenceEntry[] }>(`/series/${seriesId}/reference`);
      setItems(data.items || []);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setLoading(false);
    }
  }, [seriesId, toast]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  const add = async (event: FormEvent) => {
    event.preventDefault();
    if (!rus.trim() || busy) return;
    setBusy(true);
    try {
      const res = await api.post<{ item: ReferenceEntry }>(`/series/${seriesId}/reference`, {
        entry_type: entryType,
        rus_word: rus.trim(),
        jap_word: jap.trim(),
        original_name: jap.trim(),
        context: context.trim(),
        description: description.trim(),
        role: role.trim(),
      });
      setItems((prev) => [res.item, ...prev]);
      setRus("");
      setJap("");
      setContext("");
      setRole("");
      setDescription("");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  };

  const saveEdit = async () => {
    if (!edit || !edit.rus_word.trim()) return;
    setBusy(true);
    try {
      const res = await api.put<{ item: ReferenceEntry }>(`/series/${seriesId}/reference/${edit.id}`, {
        entry_type: edit.entry_type,
        rus_word: edit.rus_word.trim(),
        jap_word: edit.jap_word.trim(),
        original_name: edit.jap_word.trim(),
        context: edit.context.trim(),
        description: edit.description.trim(),
        role: edit.role.trim(),
      });
      setItems((prev) => prev.map((item) => (item.id === res.item.id ? res.item : item)));
      setEdit(null);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await api.delete(`/series/${seriesId}/reference/${id}`);
      setItems((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      toast.push(errorMessage(err), "error");
    }
  };

  const shown = items.filter((item) => filter === "all" || item.entry_type === filter);

  return (
    <Modal
      open={open}
      title="Справочник тайтла"
      subtitle={`${seriesTitle} — единый справочник терминов и персонажей для трекера и перевода`}
      onClose={onClose}
      size="lg"
    >
      <div className="filter-tabs" role="tablist" style={{ marginBottom: 14 }}>
        <button type="button" className={`filter-tab ${filter === "all" ? "is-active" : ""}`} onClick={() => setFilter("all")}>
          Все <span>{items.length}</span>
        </button>
        <button type="button" className={`filter-tab ${filter === "term" ? "is-active" : ""}`} onClick={() => setFilter("term")}>
          Термины <span>{items.filter((i) => i.entry_type !== "character").length}</span>
        </button>
        <button type="button" className={`filter-tab ${filter === "character" ? "is-active" : ""}`} onClick={() => setFilter("character")}>
          Персонажи <span>{items.filter((i) => i.entry_type === "character").length}</span>
        </button>
      </div>

      {loading ? (
        <LoadingBlock label="Загружаем справочник…" />
      ) : (
        <div>
          <form className="form-grid" onSubmit={(e) => void add(e)}>
            <label className="field">
              <span>Тип записи</span>
              <select value={entryType} onChange={(e) => setEntryType(e.target.value as "term" | "character")}>
                <option value="term">Термин</option>
                <option value="character">Персонаж</option>
              </select>
            </label>
            <label className="field">
              <span>Японский оригинал</span>
              <input value={jap} onChange={(e) => setJap(e.target.value)} placeholder="日本語" />
            </label>
            <label className="field">
              <span>{entryType === "character" ? "Имя персонажа" : "Перевод термина"}</span>
              <input value={rus} onChange={(e) => setRus(e.target.value)} placeholder="Перевод" />
            </label>
            <label className="field">
              <span>Контекст</span>
              <input value={context} onChange={(e) => setContext(e.target.value)} placeholder="Как переводить и о ком речь" />
            </label>
            {entryType === "character" ? (
              <>
                <label className="field">
                  <span>Роль</span>
                  <input value={role} onChange={(e) => setRole(e.target.value)} placeholder="Главный герой / антагонист" />
                </label>
                <label className="field">
                  <span>Описание</span>
                  <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Внешность, характер, речь" />
                </label>
              </>
            ) : null}
            <div className="span-2">
              <button type="submit" className="btn btn-primary" disabled={busy || !rus.trim()}>
                <Icon name="plus" size={15} /> Добавить в справочник
              </button>
            </div>
          </form>
          <div className="series-meta-list">
            {shown.length === 0 ? (
              <p className="muted">Справочник пока пуст.</p>
            ) : (
              shown.map((item) =>
                edit && edit.id === item.id ? (
                  <div key={item.id} className="series-meta-row">
                    <div className="form-grid" style={{ flex: 1 }}>
                      <input value={edit.jap_word} onChange={(e) => setEdit({ ...edit, jap_word: e.target.value })} placeholder="Оригинал" />
                      <input value={edit.rus_word} onChange={(e) => setEdit({ ...edit, rus_word: e.target.value })} placeholder="Перевод / имя" />
                      <input value={edit.context} onChange={(e) => setEdit({ ...edit, context: e.target.value })} placeholder="Контекст" />
                      {edit.entry_type === "character" ? (
                        <>
                          <input value={edit.role} onChange={(e) => setEdit({ ...edit, role: e.target.value })} placeholder="Роль" />
                          <input value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} placeholder="Описание" />
                        </>
                      ) : null}
                    </div>
                    <div className="inline-actions">
                      <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void saveEdit()}>Сохранить</button>
                      <button type="button" className="btn btn-sm" onClick={() => setEdit(null)}>Отмена</button>
                    </div>
                  </div>
                ) : (
                  <div key={item.id} className="series-meta-row">
                    <div>
                      <span className="pill">{item.entry_type === "character" ? "персонаж" : "термин"}</span>{" "}
                      <strong>{item.rus_word}</strong>
                      {item.jap_word || item.original_name ? <span className="muted"> · {item.jap_word || item.original_name}</span> : null}
                      {item.role ? <span className="pill" style={{ marginLeft: 8 }}>{item.role}</span> : null}
                      {item.description || item.context ? <div className="muted">{item.description || item.context}</div> : null}
                    </div>
                    <div className="inline-actions">
                      <button type="button" className="icon-btn icon-btn-sm" title="Редактировать" onClick={() => setEdit(item)}>
                        <Icon name="edit" size={14} />
                      </button>
                      <button type="button" className="icon-btn icon-btn-sm icon-btn-danger" title="Удалить" onClick={() => void remove(item.id)}>
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                  </div>
                ),
              )
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
