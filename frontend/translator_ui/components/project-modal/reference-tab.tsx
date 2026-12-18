"use client"

// Единый справочник тайтла: термины и персонажи в одной таблице.

import { useState, type KeyboardEvent as ReactKeyboardEvent } from "react"
import { Loader2, Plus, Trash2, Pencil, Check, X } from "lucide-react"
import type { ReferenceItem } from "@/lib/types"

export interface ReferenceTabProps {
  items: ReferenceItem[]
  loading: boolean
  isAdding: boolean
  onAdd: (item: { entry_type: string; jap_word: string; rus_word: string; context: string; description: string; role: string }) => Promise<void>
  onUpdate: (id: number, patch: Partial<ReferenceItem>) => Promise<void>
  onDelete: (id: number) => Promise<void>
}

export function ReferenceTab({ items, loading, isAdding, onAdd, onUpdate, onDelete }: ReferenceTabProps) {
  const [entryType, setEntryType] = useState<"term" | "character">("term")
  const [jap, setJap] = useState("")
  const [rus, setRus] = useState("")
  const [context, setContext] = useState("")
  const [description, setDescription] = useState("")
  const [role, setRole] = useState("")
  const [editingId, setEditingId] = useState<number | null>(null)
  const [edit, setEdit] = useState<Partial<ReferenceItem>>({})
  const [saving, setSaving] = useState(false)

  const startEdit = (item: ReferenceItem) => {
    setEditingId(item.id)
    setEdit({ ...item })
  }

  const saveEdit = async () => {
    if (editingId === null || saving) return
    setSaving(true)
    try {
      await onUpdate(editingId, {
        entry_type: edit.entry_type,
        jap_word: edit.jap_word || "",
        rus_word: edit.rus_word || "",
        context: edit.context || "",
        original_name: edit.original_name || "",
        description: edit.description || "",
        role: edit.role || "",
      })
      setEditingId(null)
    } finally {
      setSaving(false)
    }
  }

  const onEditKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault()
      void saveEdit()
    } else if (e.key === "Escape") {
      e.preventDefault()
      setEditingId(null)
    }
  }

  return (
    <div className="space-y-4">
      <p className="rounded-xl border border-indigo-950 bg-indigo-950/30 p-3 text-xs text-indigo-200">
        Единый справочник терминов и персонажей. Записи попадают в контекст перевода, подсказки Speaker и автоматический глоссарий.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!rus.trim() || isAdding) return
          void onAdd({
            entry_type: entryType,
            jap_word: jap.trim(),
            rus_word: rus.trim(),
            context: context.trim(),
            description: description.trim(),
            role: role.trim(),
          }).then(() => {
            setJap("")
            setRus("")
            setContext("")
            setDescription("")
            setRole("")
          })
        }}
        className="grid grid-cols-2 gap-2 rounded-xl border border-slate-800 bg-slate-950 p-3"
      >
        <select
          value={entryType}
          onChange={(e) => setEntryType(e.target.value as "term" | "character")}
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
        >
          <option value="term">Термин</option>
          <option value="character">Персонаж</option>
        </select>
        <input
          value={rus}
          onChange={(e) => setRus(e.target.value)}
          placeholder={entryType === "character" ? "Имя персонажа" : "Перевод термина"}
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
        />
        <input
          value={jap}
          onChange={(e) => setJap(e.target.value)}
          placeholder="Японский оригинал"
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
        />
        <input
          value={context}
          onChange={(e) => setContext(e.target.value)}
          placeholder="Контекст"
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
        />
        {entryType === "character" ? (
          <>
            <input
              value={role}
              onChange={(e) => setRole(e.target.value)}
              placeholder="Роль"
              className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
            />
            <div className="flex gap-2">
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Описание персонажа"
                className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100"
              />
              <button type="submit" disabled={isAdding} className="flex h-8 w-10 items-center justify-center rounded-lg bg-indigo-600 text-white disabled:opacity-50">
                {isAdding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              </button>
            </div>
          </>
        ) : (
          <button type="submit" disabled={isAdding} className="col-span-2 flex items-center justify-center gap-1 rounded-lg bg-indigo-600 px-3 py-2 text-xs text-white disabled:opacity-50">
            {isAdding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Добавить запись
          </button>
        )}
      </form>

      <div className="overflow-hidden rounded-xl border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-slate-950 text-slate-400">
            <tr>
              <th className="px-3 py-2">Тип</th>
              <th className="px-3 py-2">Оригинал</th>
              <th className="px-3 py-2">Перевод / имя</th>
              <th className="px-3 py-2">Контекст / описание</th>
              <th className="w-20 px-3 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60 bg-slate-900/40">
            {loading ? (
              <tr><td colSpan={5} className="p-6 text-center text-slate-500"><Loader2 className="mx-auto mb-1 h-5 w-5 animate-spin" />Загрузка справочника...</td></tr>
            ) : items.length === 0 ? (
              <tr><td colSpan={5} className="p-6 text-center text-slate-500">Справочник пока пуст.</td></tr>
            ) : (
              items.map((item) => editingId === item.id ? (
                <tr key={item.id} className="bg-slate-800/60">
                  <td className="px-2 py-2">
                    <select value={edit.entry_type || "term"} onChange={(e) => setEdit({ ...edit, entry_type: e.target.value })} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100">
                      <option value="term">Термин</option>
                      <option value="character">Персонаж</option>
                    </select>
                  </td>
                  <td className="px-2 py-2"><input value={edit.jap_word || ""} onChange={(e) => setEdit({ ...edit, jap_word: e.target.value })} onKeyDown={onEditKeyDown} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100" /></td>
                  <td className="px-2 py-2"><input value={edit.rus_word || ""} onChange={(e) => setEdit({ ...edit, rus_word: e.target.value })} onKeyDown={onEditKeyDown} className="w-full rounded border border-emerald-600/80 bg-slate-950 px-2 py-1 text-xs text-white" /></td>
                  <td className="px-2 py-2"><input value={edit.context || ""} onChange={(e) => setEdit({ ...edit, context: e.target.value })} onKeyDown={onEditKeyDown} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300" /></td>
                  <td className="px-2 py-2">
                    <div className="flex justify-end gap-1">
                      <button type="button" onClick={() => void saveEdit()} disabled={saving} className="rounded p-1 text-emerald-400" title="Сохранить"><Check className="h-3.5 w-3.5" /></button>
                      <button type="button" onClick={() => setEditingId(null)} className="rounded p-1 text-slate-500" title="Отмена"><X className="h-3.5 w-3.5" /></button>
                    </div>
                  </td>
                </tr>
              ) : (
                <tr key={item.id} className="hover:bg-slate-800/40">
                  <td className="px-3 py-2"><span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">{item.entry_type === "character" ? "персонаж" : "термин"}</span></td>
                  <td className="px-3 py-2 text-slate-200">{item.jap_word || item.original_name || "—"}</td>
                  <td className="px-3 py-2 font-medium text-emerald-400">{item.rus_word}</td>
                  <td className="px-3 py-2 text-slate-400">{item.description || item.context || item.role || "—"}</td>
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-1">
                      <button type="button" onClick={() => startEdit(item)} className="rounded p-1 text-slate-500 hover:text-indigo-300" title="Редактировать"><Pencil className="h-3.5 w-3.5" /></button>
                      <button type="button" onClick={() => void onDelete(item.id)} className="rounded p-1 text-slate-500 hover:text-rose-400" title="Удалить"><Trash2 className="h-3.5 w-3.5" /></button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
