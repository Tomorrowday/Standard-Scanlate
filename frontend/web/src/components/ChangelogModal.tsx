import { useEffect, useState } from "react";
import { api } from "../api";
import { Icon } from "./Icon";
import { Modal } from "./ui";

interface ChangelogEntry {
  version: string;
  title?: string | null;
  date?: string | null;
  changes: string[];
}

interface RebuildStatus {
  status: "running" | "ok" | "failed" | "skipped" | string;
  version?: string;
  message?: string;
  duration_ms?: number;
  started_at?: number;
  finished_at?: number;
}

interface ChangelogInfo {
  current_version: string;
  previous_version: string | null;
  updated: boolean;
  entries: ChangelogEntry[];
  frontend_rebuild?: RebuildStatus | null;
}

export function ChangelogModal() {
  const [info, setInfo] = useState<ChangelogInfo | null>(null);
  const [open, setOpen] = useState(false);
  const [acknowledging, setAcknowledging] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .get<ChangelogInfo>("/system/changelog")
      .then((data) => {
        if (cancelled) return;
        setInfo(data);
        if (data.updated) setOpen(true);
      })
      .catch(() => {
        // Окно ченджлога не критично для работы приложения.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const rebuildStatus = info?.frontend_rebuild?.status || "";
  useEffect(() => {
    if (!open || rebuildStatus !== "running") return;
    const timer = window.setInterval(async () => {
      try {
        const data = await api.get<ChangelogInfo>("/system/changelog");
        setInfo((current) =>
          current ? { ...current, frontend_rebuild: data.frontend_rebuild } : data,
        );
      } catch {
        // Повторим на следующем тике.
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [open, rebuildStatus]);

  const close = async () => {
    setOpen(false);
    if (acknowledging) return;
    setAcknowledging(true);
    try {
      await api.post("/system/changelog/ack");
    } catch {
      // Если подтвердить не удалось, окно просто появится при следующем запуске.
    } finally {
      setAcknowledging(false);
    }
  };

  const reloadPage = async () => {
    await close();
    window.location.reload();
  };

  if (!info) return null;

  const entries = info.entries || [];
  const previous = info.previous_version;

  return (
    <Modal
      open={open}
      size="lg"
      title={`Что нового в v${info.current_version}`}
      subtitle={
        previous && previous !== info.current_version
          ? `Приложение обновлено с v${previous} до v${info.current_version}. Изменения по версиям — ниже, сверху самые свежие.`
          : "Список изменений по версиям, сверху самые свежие."
      }
      onClose={() => void close()}
      footer={
        <button type="button" className="btn btn-primary" onClick={() => void close()}>
          Понятно
        </button>
      }
    >
      {rebuildStatus === "running" ? (
        <div className="info-callout changelog-rebuild">
          <Icon name="refresh" size={18} />
          <div>
            <strong>Интерфейс пересобирается в фоне…</strong>
            <p>После завершения обновите страницу, чтобы загрузить новую сборку.</p>
          </div>
        </div>
      ) : null}
      {rebuildStatus === "ok" ? (
        <div className="info-callout changelog-rebuild">
          <Icon name="check" size={18} />
          <div>
            <strong>Интерфейс пересобран</strong>
            <p>
              Чтобы применить новую сборку, обновите страницу.{" "}
              <button type="button" className="text-link changelog-reload" onClick={() => void reloadPage()}>
                Обновить страницу
              </button>
            </p>
          </div>
        </div>
      ) : null}
      {rebuildStatus === "failed" ? (
        <div className="info-callout info-callout-muted changelog-rebuild">
          <Icon name="alert" size={18} />
          <div>
            <strong>Не удалось автоматически пересобрать интерфейс</strong>
            <p>{info.frontend_rebuild?.message || "Проверьте сборку в Настройках → Сборка интерфейса."}</p>
          </div>
        </div>
      ) : null}

      <div className="changelog-list">
        {entries.length === 0 ? (
          <p className="muted">Файл CHANGELOG.md не найден или пока пуст.</p>
        ) : null}
        {entries.map((entry) => {
          const isCurrent = entry.version === info.current_version;
          return (
            <section
              key={`${entry.version}-${entry.date || ""}`}
              className={`changelog-entry ${isCurrent ? "is-current" : ""}`}
            >
              <div className="changelog-entry-head">
                <h3>v{entry.version}</h3>
                {isCurrent ? <span className="changelog-badge">Текущая версия</span> : null}
                {entry.date ? <span className="changelog-date">{entry.date}</span> : null}
              </div>
              {entry.title ? <p className="changelog-entry-title">{entry.title}</p> : null}
              {entry.changes.length > 0 ? (
                <ul>
                  {entry.changes.map((change, index) => (
                    <li key={index}>{change}</li>
                  ))}
                </ul>
              ) : null}
            </section>
          );
        })}
      </div>
    </Modal>
  );
}
