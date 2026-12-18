"use client"

// manga_ui/components/project-modal.tsx
/**
 * Контракт модального окна управления глоссарием и синопсисом проекта.
 */

import { useState, useEffect, useCallback } from "react"
import { createPortal } from "react-dom"
import { BookMarked, Sliders, X } from "lucide-react"
import type { CharacterItem, GlossaryItem, ReferenceItem } from "@/lib/types"
import {
  getGlossary,
  addGlossaryItem,
  updateGlossaryItem,
  deleteGlossaryItem,
  getCharacters,
  addCharacter,
  updateCharacter,
  deleteCharacter,
  getReference,
  addReferenceItem,
  updateReferenceItem,
  deleteReferenceItem,
  getProjectTree,
  updateTitleSettings,
  clearDictionaryAnalyzeCache,
} from "@/lib/api"
import { ReferenceTab } from "@/components/project-modal/reference-tab"
import { SynopsisTab } from "@/components/project-modal/synopsis-tab"
import { openUiLayer } from "@/lib/ui-layer-store"

export interface ProjectModalProps {
  titleId: number
  titleName: string
  initialTab?: "glossary" | "characters" | "synopsis"
  onClose: () => void
  onSettingsUpdated?: (newDescription: string) => void
}

export function ProjectModal({
  titleId,
  titleName,
  initialTab = "glossary",
  onClose,
  onSettingsUpdated,
}: ProjectModalProps) {
  const [mounted, setMounted] = useState(false)

  // Пока модалка открыта, глобальные хоткеи страницы не должны срабатывать.
  useEffect(() => openUiLayer(), [])

  const [activeTab, setActiveTab] = useState<"reference" | "synopsis">(
    initialTab === "synopsis" ? "synopsis" : "reference"
  )
  const [reference, setReference] = useState<ReferenceItem[]>([])
  const [loadingReference, setLoadingReference] = useState(false)
  const [isAddingReference, setIsAddingReference] = useState(false)

  const [description, setDescription] = useState("")
  const [loadingDesc, setLoadingDesc] = useState(false)
  const [isSavingSettings, setIsSavingSettings] = useState(false)
  const [settingsSavedSuccess, setSettingsSavedSuccess] = useState(false)

  const [glossary, setGlossary] = useState<GlossaryItem[]>([])
  const [loadingGlossary, setLoadingGlossary] = useState(false)
  const [japWord, setJapWord] = useState("")
  const [rusWord, setRusWord] = useState("")
  const [context, setContext] = useState("")
  const [isAdding, setIsAdding] = useState(false)

  const [characters, setCharacters] = useState<CharacterItem[]>([])
  const [loadingCharacters, setLoadingCharacters] = useState(false)
  const [charName, setCharName] = useState("")
  const [charOriginal, setCharOriginal] = useState("")
  const [charRole, setCharRole] = useState("")
  const [charDescription, setCharDescription] = useState("")
  const [isAddingCharacter, setIsAddingCharacter] = useState(false)

  useEffect(() => {
    setMounted(true)
  }, [])

  useEffect(() => {
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose()
    }
    window.addEventListener("keydown", handleEsc)
    return () => window.removeEventListener("keydown", handleEsc)
  }, [onClose])

  const loadProjectInfo = useCallback(async () => {
    setLoadingDesc(true)
    try {
      const data = await getProjectTree(titleId)
      if (data && data.description !== undefined) {
        setDescription(data.description || "")
      }
    } catch (e) {
      console.warn("Не удалось загрузить настройки тайтла (возможно, он удалён):", e)
    } finally {
      setLoadingDesc(false)
    }
  }, [titleId])

  const loadGlossary = useCallback(async () => {
    setLoadingGlossary(true)
    try {
      const list = await getGlossary(titleId)
      setGlossary(list)
    } finally {
      setLoadingGlossary(false)
    }
  }, [titleId])

  useEffect(() => {
    loadProjectInfo()
  }, [loadProjectInfo])

  const loadCharacters = useCallback(async () => {
    setLoadingCharacters(true)
    try {
      setCharacters(await getCharacters(titleId))
    } finally {
      setLoadingCharacters(false)
    }
  }, [titleId])

  const loadReference = useCallback(async () => {
    setLoadingReference(true)
    try {
      setReference(await getReference(titleId))
    } finally {
      setLoadingReference(false)
    }
  }, [titleId])

  useEffect(() => {
    if (activeTab === "reference") void loadReference()
    if (activeTab === "synopsis") void loadProjectInfo()
  }, [activeTab, loadReference, loadProjectInfo])

  const handleAddReference = async (item: {
    entry_type: string
    jap_word: string
    rus_word: string
    context: string
    description: string
    role: string
  }) => {
    setIsAddingReference(true)
    try {
      const created = await addReferenceItem(titleId, item)
      if (created) {
        setReference((prev) => [created, ...prev])
        clearDictionaryAnalyzeCache()
      }
    } finally {
      setIsAddingReference(false)
    }
  }

  const handleUpdateReference = async (id: number, patch: Partial<ReferenceItem>) => {
    const updated = await updateReferenceItem(titleId, id, patch)
    if (updated) {
      setReference((prev) => prev.map((it) => (it.id === id ? updated : it)))
      clearDictionaryAnalyzeCache()
    }
  }

  const handleDeleteReference = async (id: number) => {
    await deleteReferenceItem(titleId, id)
    setReference((prev) => prev.filter((it) => it.id !== id))
    clearDictionaryAnalyzeCache()
  }

  const handleSaveSettings = async () => {
    setIsSavingSettings(true)
    try {
      const res = await updateTitleSettings(titleId, {
        description: description.trim(),
      })
      if (res.success) {
        setSettingsSavedSuccess(true)
        onSettingsUpdated?.(res.description)
        setTimeout(() => setSettingsSavedSuccess(false), 2000)
      }
    } finally {
      setIsSavingSettings(false)
    }
  }

  const handleAddGlossary = async () => {
    if (!rusWord.trim()) return

    setIsAdding(true)
    try {
      const item = await addGlossaryItem(titleId, {
        jap_word: japWord.trim(),
        rus_word: rusWord.trim(),
        context: context.trim(),
      })
      if (item) {
        setGlossary((prev) => [item, ...prev])
        setJapWord("")
        setRusWord("")
        setContext("")
        clearDictionaryAnalyzeCache()
      }
    } finally {
      setIsAdding(false)
    }
  }

  const handleDeleteGlossary = async (id: number) => {
    await deleteGlossaryItem(titleId, id)
    setGlossary((prev) => prev.filter((it) => it.id !== id))
    clearDictionaryAnalyzeCache()
  }

  const handleUpdateGlossary = async (
    id: number,
    patch: { jap_word: string; rus_word: string; context: string }
  ) => {
    const updated = await updateGlossaryItem(titleId, id, patch)
    if (updated) {
      setGlossary((prev) => prev.map((it) => (it.id === id ? updated : it)))
      clearDictionaryAnalyzeCache()
    }
  }

  const handleAddCharacter = async () => {
    if (!charName.trim()) return
    setIsAddingCharacter(true)
    try {
      const item = await addCharacter(titleId, {
        name: charName.trim(),
        original_name: charOriginal.trim(),
        role: charRole.trim(),
        description: charDescription.trim(),
      })
      if (item) {
        setCharacters((prev) => [item, ...prev])
        setCharName("")
        setCharOriginal("")
        setCharRole("")
        setCharDescription("")
      }
    } finally {
      setIsAddingCharacter(false)
    }
  }

  const handleDeleteCharacter = async (id: number) => {
    await deleteCharacter(titleId, id)
    setCharacters((prev) => prev.filter((item) => item.id !== id))
  }

  const handleUpdateCharacter = async (
    id: number,
    patch: { name: string; original_name: string; role: string; description: string }
  ) => {
    const updated = await updateCharacter(titleId, id, patch)
    if (updated) {
      setCharacters((prev) => prev.map((item) => (item.id === id ? updated : item)))
    }
  }

  if (!mounted) return null

  return createPortal(
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    >
      <div className="flex h-[620px] w-full max-w-3xl flex-col rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">

        <header className="flex items-center justify-between border-b border-slate-800 bg-slate-950 px-6 py-4">
          <div>
            <h3 className="text-base font-semibold text-white">{titleName}</h3>
            <p className="text-xs text-slate-400">Единый справочник тайтла и синопсис</p>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 p-1">
              <button
                onClick={() => setActiveTab("reference")}
                className={[
                  "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all",
                  activeTab === "reference"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                <BookMarked className="h-3.5 w-3.5" />
                Справочник
              </button>

              <button
                onClick={() => setActiveTab("synopsis")}
                className={[
                  "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all",
                  activeTab === "synopsis"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200",
                ].join(" ")}
              >
                <Sliders className="h-3.5 w-3.5" />
                Синопсис
              </button>
            </div>

            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white transition-colors"
              title="Закрыть (Esc)"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-6">
          {activeTab === "reference" && (
            <ReferenceTab
              items={reference}
              loading={loadingReference}
              isAdding={isAddingReference}
              onAdd={handleAddReference}
              onUpdate={handleUpdateReference}
              onDelete={handleDeleteReference}
            />
          )}

          {activeTab === "synopsis" && (
            <SynopsisTab
              description={description}
              onDescriptionChange={setDescription}
              loading={loadingDesc}
              isSaving={isSavingSettings}
              savedSuccess={settingsSavedSuccess}
              onSave={handleSaveSettings}
            />
          )}
        </div>
      </div>
    </div>,
    document.body
  )
}
