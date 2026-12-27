"use client"

// manga_ui/components/sidebar.tsx
/**
 * Контракт боковой панели (Explorer проектов, глав и страниц с управлением).
 */

import type { PageStatus } from "@/lib/types"
import { useState, useEffect, useCallback, useRef } from "react"
import { FolderTree, Plus, PanelLeftClose, PanelLeftOpen } from "lucide-react"
import type { TitleProject, ProjectTree, PageItem, ChapterItem } from "@/lib/types"
import {
  getProjects,
  getProjectTree,
  scanProjectFolder,
  rescanProject,
  syncChapterFiles,
  addChapterToProject,
  deleteChapter,
  deleteProject,
} from "@/lib/api"
import { ProjectModal } from "@/components/project-modal"
import { SidebarModals } from "@/components/sidebar/sidebar-modals"
import { SidebarTitleControls } from "@/components/sidebar/sidebar-title-controls"
import { SidebarChapterTree } from "@/components/sidebar/sidebar-chapter-tree"
import { currentTranslatorDeepLink } from "@/lib/deep-link"
import { confirmAction, notifyError, notifySuccess, notifyWarning } from "@/lib/ui-feedback"

function notifySyncExtras(orphanFiles: string[], warnings: string[]) {
  if (orphanFiles.length > 0) {
    const shown = orphanFiles.slice(0, 6).join(", ")
    const rest = orphanFiles.length > 6 ? ` и ещё ${orphanFiles.length - 6}` : ""
    notifyWarning(`Остались файлы без страниц (не удалялись): ${shown}${rest}.`, 9000)
  }
  if (warnings.length > 0) {
    notifyWarning(warnings.join(" "), 9000)
  }
}

export interface SidebarProps {
  currentPageId: number | null
  activePageUpdate?: { id: number; status: PageStatus; clean_path?: string } | null
  refreshTrigger?: number
  onSelectPage: (page: PageItem, chapterPages?: PageItem[]) => void
  onChapterDeleted?: (chapterId: number) => void
  /** Дерево перечитано после сверки с диском: обновить открытую страницу/главу. */
  onDiskSynced?: (tree: ProjectTree | null) => void
  onTitleSelected?: (
    titleId: number,
    defaultFontSize?: number,
    autoFontScaleWithBase?: boolean
  ) => void
  onTitleDeleted?: (titleId: number) => void
}

export function Sidebar({
  currentPageId,
  activePageUpdate,
  refreshTrigger,
  onSelectPage,
  onChapterDeleted,
  onDiskSynced,
  onTitleSelected,
  onTitleDeleted,
}: SidebarProps) {
  const [isOpen, setIsOpen] = useState(true)
  const [projects, setProjects] = useState<TitleProject[]>([])
  const [selectedTitleId, setSelectedTitleId] = useState<number | null>(null)
  const [projectTree, setProjectTree] = useState<ProjectTree | null>(null)
  const [expandedChapters, setExpandedChapters] = useState<Record<number, boolean>>({})

  const [loadingTree, setLoadingTree] = useState(false)
  const [isRescanning, setIsRescanning] = useState(false)
  const [syncingChapterId, setSyncingChapterId] = useState<number | null>(null)

  const [showScanModal, setShowScanModal] = useState(false)
  const [showAddChapterModal, setShowAddChapterModal] = useState(false)

  const [showProjectModal, setShowProjectModal] = useState(false)
  const [projectModalTab, setProjectModalTab] = useState<"glossary" | "synopsis">("glossary")

  // Переход из библиотеки: ?title=<id>&chapter=<id>&page=<id>.
  // Автооткрытие страницы выполняем один раз, чтобы фоновые refresh не сбивали выбор.
  const autoOpenRef = useRef(false)
  const onSelectPageRef = useRef(onSelectPage)
  onSelectPageRef.current = onSelectPage

  const loadProjects = useCallback(async () => {
    try {
      const response: any = await getProjects()
      const list: TitleProject[] = Array.isArray(response)
        ? response
        : Array.isArray(response?.projects)
        ? response.projects
        : []

      const deepLink = currentTranslatorDeepLink()
      setProjects(list)
      setSelectedTitleId((prev) => {
        if (deepLink.titleId && list.some((p: TitleProject) => p.id === deepLink.titleId)) {
          return deepLink.titleId
        }
        if (prev !== null && list.some((p: TitleProject) => p.id === prev)) {
          return prev
        }
        return list.length > 0 ? list[0].id : null
      })
    } catch (e) {
      console.error("Ошибка загрузки проектов:", e)
      setProjects([])
    }
  }, [])

  useEffect(() => {
    loadProjects()
  }, [loadProjects])

  // Какое дерево уже показано: при фоновом обновлении (после batch) спиннер
  // не нужен, иначе всё дерево глав мерцает и сбрасывает скролл.
  const loadedTitleIdRef = useRef<number | null>(null)
  // Отсекает устаревший ответ дерева при быстром переключении тайтлов.
  const treeReqSeqRef = useRef(0)

  const loadTree = useCallback(async (titleId: number): Promise<ProjectTree | null> => {
    const seq = ++treeReqSeqRef.current
    const isFirstLoadOrSwitch = loadedTitleIdRef.current !== titleId
    if (isFirstLoadOrSwitch) {
      setLoadingTree(true)
      setProjectTree(null)
    }
    try {
      const tree = await getProjectTree(titleId)
      // Пока шёл запрос, пользователь мог выбрать другой тайтл.
      if (seq !== treeReqSeqRef.current) return null
      setProjectTree(tree)
      loadedTitleIdRef.current = titleId
      onTitleSelected?.(
        titleId,
        tree.default_font_size,
        tree.auto_font_scale_with_base === undefined
          ? undefined
          : Boolean(Number(tree.auto_font_scale_with_base))
      )
      if (tree.chapters && tree.chapters.length > 0) {
        const deepLink = currentTranslatorDeepLink()
        const targetChapter = !autoOpenRef.current && deepLink.chapterId
          ? tree.chapters.find((c) => c.id === deepLink.chapterId)
          : undefined
        if (targetChapter) {
          autoOpenRef.current = true
          setExpandedChapters((prev) => ({ ...prev, [targetChapter.id]: true }))
          const targetPage =
            (deepLink.pageId ? targetChapter.pages.find((p) => p.id === deepLink.pageId) : undefined) ||
            targetChapter.pages[0]
          if (targetPage) {
            const pages = targetChapter.pages
            window.setTimeout(() => onSelectPageRef.current(targetPage, pages), 0)
          }
        } else {
          setExpandedChapters((prev) => {
            // Раскрываем первую главу, если ни одна глава нового дерева
            // ещё не раскрыта (prev от предыдущего тайтла не должен мешать).
            const hasExpanded = tree.chapters.some((c) => prev[c.id])
            if (hasExpanded) return prev
            return { [tree.chapters[0].id]: true }
          })
        }
      }
      return tree
    } catch (e) {
      if (seq !== treeReqSeqRef.current) return null
      console.error("Ошибка загрузки глав:", e)
      // Тайтл мог быть удалён: не оставляем чужое/устаревшее дерево в UI.
      loadedTitleIdRef.current = null
      setProjectTree(null)
      return null
    } finally {
      if (isFirstLoadOrSwitch && seq === treeReqSeqRef.current) setLoadingTree(false)
    }
  }, [onTitleSelected])

  useEffect(() => {
    if (selectedTitleId) {
      loadTree(selectedTitleId)
    } else {
      // Сбрасываем маркер: при повторном выборе тайтла нужен полный перезагруз.
      loadedTitleIdRef.current = null
      treeReqSeqRef.current += 1
      setProjectTree(null)
    }
  }, [selectedTitleId, loadTree, refreshTrigger])

  useEffect(() => {
    if (!activePageUpdate) return

    setProjectTree((prev: ProjectTree | null) => {
      if (!prev || !prev.chapters) return prev
      const updatedChapters = prev.chapters.map((ch: ChapterItem) => ({
        ...ch,
        pages: ch.pages.map((p: PageItem) =>
          p.id === activePageUpdate.id
            ? {
                ...p,
                status: activePageUpdate.status,
                clean_path: activePageUpdate.clean_path !== undefined ? activePageUpdate.clean_path : p.clean_path,
              }
            : p
        ),
      }))
      return { ...prev, chapters: updatedChapters }
    })
  }, [activePageUpdate])

  const toggleChapter = (chapterId: number) => {
    setExpandedChapters((prev) => ({ ...prev, [chapterId]: !prev[chapterId] }))
  }

  const handleScanProject = async (name: string, path: string): Promise<boolean> => {
    try {
      const res = await scanProjectFolder(name, path)
      if (res.success) {
        await loadProjects()
        return true
      }
      notifyError("Ошибка: " + (res.error || "Неизвестная ошибка"))
      return false
    } catch (e) {
      notifyError("Не удалось отсканировать папку: " + String(e))
      return false
    }
  }

  const handleAddChapter = async (path: string, chNum?: string): Promise<boolean> => {
    if (!selectedTitleId) return false
    try {
      const res = await addChapterToProject(selectedTitleId, path, chNum)
      if (res.success) {
        await loadTree(selectedTitleId)
        return true
      }
      notifyError("Ошибка: " + (res.error || res.detail || "Неизвестная ошибка"))
      return false
    } catch (e) {
      notifyError("Не удалось добавить главу: " + String(e))
      return false
    }
  }

  const handleRescanTitle = async () => {
    if (!selectedTitleId || isRescanning) return
    setIsRescanning(true)
    try {
      const res = await rescanProject(selectedTitleId)
      notifySuccess(res.message || "Сверка завершена!")
      notifySyncExtras(res.orphan_files || [], res.warnings || [])
      const tree = await loadTree(selectedTitleId)
      onDiskSynced?.(tree)
    } catch (err) {
      notifyError("Ошибка сверки с диском: " + String(err))
    } finally {
      setIsRescanning(false)
    }
  }

  const handleSyncChapter = async (
    e: React.MouseEvent,
    chapterId: number,
    chapterNumber: string
  ) => {
    e.stopPropagation()
    if (syncingChapterId !== null) return
    setSyncingChapterId(chapterId)
    try {
      const res = await syncChapterFiles(chapterId)
      notifySuccess(res.message || `Глава ${chapterNumber}: сверка завершена`)
      const orphans = (res.orphan_files || []).map(
        (path) => `Глава ${chapterNumber}: ${path}`
      )
      notifySyncExtras(orphans, res.warnings || [])
      if (selectedTitleId) {
        const tree = await loadTree(selectedTitleId)
        onDiskSynced?.(tree)
      }
    } catch (err) {
      notifyError("Ошибка сверки главы с диском: " + String(err))
    } finally {
      setSyncingChapterId(null)
    }
  }

  const handleDeleteChapter = async (e: React.MouseEvent, chapterId: number, chapterNum: string) => {
    e.stopPropagation()
    const ok = await confirmAction({
      title: "Удалить главу?",
      message: `Удалить главу "${chapterNum}" из этого тайтла? Сканы на диске останутся нетронутыми.`,
      confirmLabel: "Удалить",
      tone: "danger",
    })
    if (!ok) return

    try {
      const res = await deleteChapter(chapterId)
      if (res.success) {
        onChapterDeleted?.(chapterId)
        if (selectedTitleId) {
          await loadTree(selectedTitleId)
        }
      }
    } catch (err) {
      notifyError("Ошибка удаления главы: " + String(err))
    }
  }

  const handleDeleteTitle = async (titleId: number) => {
    const ok = await confirmAction({
      title: "Удалить тайтл?",
      message: "Удалить этот тайтл из базы? Файлы на диске затронуты не будут.",
      confirmLabel: "Удалить",
      tone: "danger",
    })
    if (!ok) return
    try {
      await deleteProject(titleId)
      onTitleDeleted?.(titleId)
      setSelectedTitleId(null)
      await loadProjects()
    } catch (err) {
      notifyError("Ошибка удаления тайтла: " + String(err))
    }
  }

  const projectList = Array.isArray(projects) ? projects : []
  const selectedProject = projectList.find((p) => p.id === selectedTitleId)

  if (!isOpen) {
    return (
      <button
        onClick={() => setIsOpen(true)}
        className="absolute left-3 top-14 z-30 flex h-8 w-8 items-center justify-center rounded-md border border-slate-700 bg-slate-900/90 text-slate-400 backdrop-blur hover:bg-slate-800 hover:text-white"
        title="Open Project Explorer"
      >
        <PanelLeftOpen className="h-4 w-4" />
      </button>
    )
  }

  return (
    <aside className="relative flex h-full w-72 shrink-0 flex-col border-r border-slate-800 bg-slate-950/80">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2">
          <FolderTree className="h-4 w-4 text-indigo-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">Explorer</span>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => setShowScanModal(true)}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-indigo-300 transition-colors"
            title="Сканировать новый тайтл"
          >
            <Plus className="h-4 w-4" />
          </button>
          <button
            onClick={() => setIsOpen(false)}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white transition-colors"
            title="Свернуть Explorer"
          >
            <PanelLeftClose className="h-4 w-4" />
          </button>
        </div>
      </div>

      <SidebarTitleControls
        projectList={projectList}
        selectedTitleId={selectedTitleId}
        isRescanning={isRescanning}
        onSelectTitle={setSelectedTitleId}
        onDeleteTitle={handleDeleteTitle}
        onOpenGlossary={() => {
          setProjectModalTab("glossary")
          setShowProjectModal(true)
        }}
        onRescan={handleRescanTitle}
        onAddChapterClick={() => setShowAddChapterModal(true)}
      />

      <SidebarChapterTree
        projectTree={projectTree}
        loadingTree={loadingTree}
        expandedChapters={expandedChapters}
        currentPageId={currentPageId}
        syncingChapterId={syncingChapterId}
        onToggleChapter={toggleChapter}
        onDeleteChapter={handleDeleteChapter}
        onSyncChapter={handleSyncChapter}
        onSelectPage={onSelectPage}
      />

      <SidebarModals
        showScanModal={showScanModal}
        showAddChapterModal={showAddChapterModal}
        selectedProjectName={selectedProject?.name}
        onCloseScanModal={() => setShowScanModal(false)}
        onCloseAddChapterModal={() => setShowAddChapterModal(false)}
        onScanProject={handleScanProject}
        onAddChapter={handleAddChapter}
      />

      {showProjectModal && selectedTitleId && (
        <ProjectModal
          titleId={selectedTitleId}
          titleName={selectedProject?.name || "Проект"}
          initialTab={projectModalTab}
          onClose={() => setShowProjectModal(false)}
        />
      )}
    </aside>
  )
}
