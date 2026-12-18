"use client"

import { useState, type KeyboardEvent as ReactKeyboardEvent } from "react"
import { UserPlus, Trash2, Loader2, Pencil, Check, X } from "lucide-react"
import type { CharacterItem } from "@/lib/types"

export interface CharactersTabProps {
  characters: CharacterItem[]
  loading: boolean
  isAdding: boolean
  name: string
  originalName: string
  role: string
  description: string
  onNameChange: (value: string) => void
  onOriginalNameChange: (value: string) => void
  onRoleChange: (value: string) => void
  onDescriptionChange: (value: string) => void
  onAdd: () => void
  onUpdate: (
    id: number,
    patch: { name: string; original_name: string; role: string; description: string }
  ) => Promise<void>
  onDelete: (id: number) => Promise<void>
}

export function CharactersTab({
  characters,
  loading,
  isAdding,
  name,
  originalName,
  role,
  description,
  onNameChange,
  onOriginalNameChange,
  onRoleChange,
  onDescriptionChange,
  onAdd,
  onUpdate,
  onDelete,
}: CharactersTabProps) {
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editName, setEditName] = useState("")
  const [editOriginal, setEditOriginal] = useState("")
  const [editRole, setEditRole] = useState("")
  const [editDescription, setEditDescription] = useState("")
  const [saving, setSaving] = useState(false)

  const startEdit = (item: CharacterItem) => {
    setEditingId(item.id)
    setEditName(item.name || "")
    setEditOriginal(item.original_name || "")
    setEditRole(item.role || "")
    setEditDescription(item.description || "")
  }

  const saveEdit = async () => {
    if (editingId === null || saving || !editName.trim()) return
    setSaving(true)
    try {
      await onUpdate(editingId, {
        name: editName.trim(),
        original_name: editOriginal.trim(),
        role: editRole.trim(),
        description: editDescription.trim(),
      })
      setEditingId(null)
    } catch (err) {
      alert("Не удалось сохранить персонажа: " + String(err))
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
      if (!saving) setEditingId(null)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2.5 rounded-xl border border-indigo-950 bg-indigo-950/30 p-3.5 text-xs text-indigo-200">
        <UserPlus className="mt-0.5 h-4 w-4 shrink-0 text-indigo-400" />
        <p>
          Персонажи тайтла доступны также из карточки тайтла в трекере и попадают в подсказки поля Speaker.
          Здесь можно вести имена, роли и описание внешности/речи.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault()
          onAdd()
        }}
        className="grid grid-cols-2 gap-2 rounded-xl border border-slate-800 bg-slate-950 p-3"
      >
        <input
          type="text"
          required
          placeholder="Имя персонажа"
          value={name}
          onChange={(e) => onNameChange(e.target.value)}
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Оригинал (日本語)"
          value={originalName}
          onChange={(e) => onOriginalNameChange(e.target.value)}
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Роль (главный герой, антагонист…)"
          value={role}
          onChange={(e) => onRoleChange(e.target.value)}
          className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <div className="flex gap-2">
          <input
            type="text"
            placeholder="Описание / особенности речи"
            value={description}
            onChange={(e) => onDescriptionChange(e.target.value)}
            className="flex-1 rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={isAdding}
            className="flex h-8 w-10 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50 transition-colors"
          >
            {isAdding ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />}
          </button>
        </div>
      </form>

      <div className="overflow-hidden rounded-xl border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-slate-950 text-slate-400">
            <tr>
              <th className="px-4 py-2.5 font-semibold">Имя</th>
              <th className="px-4 py-2.5 font-semibold">Оригинал</th>
              <th className="px-4 py-2.5 font-semibold">Роль</th>
              <th className="px-4 py-2.5 font-semibold">Описание</th>
              <th className="w-20 px-4 py-2.5 text-right"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60 bg-slate-900/40">
            {loading ? (
              <tr>
                <td colSpan={5} className="p-6 text-center text-slate-500">
                  <Loader2 className="mx-auto h-5 w-5 animate-spin mb-1 text-slate-400" />
                  Загрузка персонажей...
                </td>
              </tr>
            ) : characters.length === 0 ? (
              <tr>
                <td colSpan={5} className="p-6 text-center text-slate-500">
                  Персонажи пока не добавлены.
                </td>
              </tr>
            ) : (
              characters.map((item) => {
                if (editingId === item.id) {
                  return (
                    <tr key={item.id} className="bg-slate-800/60">
                      <td className="px-2 py-2">
                        <input autoFocus value={editName} onChange={(e) => setEditName(e.target.value)} onKeyDown={onEditKeyDown} className="w-full rounded border border-emerald-600/80 bg-slate-950 px-2 py-1 text-xs text-white focus:outline-none" />
                      </td>
                      <td className="px-2 py-2">
                        <input value={editOriginal} onChange={(e) => setEditOriginal(e.target.value)} onKeyDown={onEditKeyDown} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 focus:outline-none" />
                      </td>
                      <td className="px-2 py-2">
                        <input value={editRole} onChange={(e) => setEditRole(e.target.value)} onKeyDown={onEditKeyDown} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300 focus:outline-none" />
                      </td>
                      <td className="px-2 py-2">
                        <input value={editDescription} onChange={(e) => setEditDescription(e.target.value)} onKeyDown={onEditKeyDown} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300 focus:outline-none" />
                      </td>
                      <td className="px-2 py-2">
                        <div className="flex items-center justify-end gap-1">
                          <button type="button" onClick={() => void saveEdit()} disabled={saving || !editName.trim()} className="rounded p-1 text-emerald-400 hover:bg-emerald-950/60 disabled:opacity-40" title="Сохранить">
                            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                          </button>
                          <button type="button" onClick={() => setEditingId(null)} disabled={saving} className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-rose-400" title="Отмена">
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                }
                return (
                  <tr key={item.id} className="hover:bg-slate-800/40 transition-colors">
                    <td className="px-4 py-2.5 font-medium text-emerald-400">{item.name}</td>
                    <td className="px-4 py-2.5 font-semibold text-slate-200">{item.original_name || "—"}</td>
                    <td className="px-4 py-2.5 text-slate-300">{item.role || "—"}</td>
                    <td className="px-4 py-2.5 text-slate-400">{item.description || "—"}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center justify-end gap-1">
                        <button onClick={() => startEdit(item)} className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-indigo-300" title="Редактировать">
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button onClick={() => onDelete(item.id)} className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-rose-400" title="Удалить">
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
