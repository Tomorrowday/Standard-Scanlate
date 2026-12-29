import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "../api";
import { Icon } from "../components/Icon";
import { ErrorBanner, LoadingBlock, useToast } from "../components/ui";
import type { SeriesSummary, Settings } from "../types";

interface FrontendRebuildTarget {
  id: string;
  label: string;
  ok: boolean;
  returncode: number | null;
  duration_ms: number;
  output_tail: string;
}

interface FrontendRebuildResult {
  ok: boolean;
  targets: FrontendRebuildTarget[];
}

interface DeviceSystemInfo {
  platform: string;
  device_mode: string;
  cuda_device_index: number;
  torch_version: string | null;
  torch_cuda_version: string | null;
  cuda_available: boolean;
  gpu_count: number;
  gpu_name: string | null;
  gpu_vram_total_mb: number | null;
  gpu_vram_free_mb: number | null;
  gpu_compute_capability: string | null;
  cuda_supported?: boolean;
  device_warning?: string | null;
  bfloat16_supported: boolean;
  selected_device: string;
  error: string | null;
}

interface SystemInfo {
  app_version: string;
  python_version: string;
  platform: string;
  cpu_count: number | null;
  cpu_name: string;
  memory: { total_mb: number; available_mb: number } | null;
  base_dir: string;
  data_dir: string;
  library_root: string;
  models_dir: string;
  disk: Record<string, { path: string; total_bytes: number; used_bytes: number; free_bytes: number } | null>;
  device: DeviceSystemInfo;
}

interface CatalogModel {
  id: string;
  kind: string;
  title: string;
  description: string;
  repo_id: string;
  repo_url: string;
  path: string;
  destination?: string | null;
  required: boolean;
  recommended?: boolean;
  auto_download: boolean;
  download_mode: string;
  installed: boolean;
  status: "ready" | "partial" | "missing" | string;
  size_bytes: number;
  size_hint: string;
  vram_hint: string;
  license_note: string;
  missing_files: string[];
  command: string;
  manual_hint: string;
  filename?: string | null;
}

interface ModelsPayload {
  models_dir: string;
  models: CatalogModel[];
  required_missing: string[];
  custom_ocr_folders: string[];
  custom_ocr_hint: string;
}

interface UpdateInfo {
  current_version: string;
  latest_version: string;
  tag: string | null;
  update_available: boolean;
  release_name: string | null;
  notes: string;
  release_url: string;
  published_at: string | null;
  asset: { name?: string; size?: number; browser_download_url?: string } | null;
  checked_at: number;
  disabled: boolean;
  error: string | null;
  mode: "git" | "archive" | string;
  auto_apply: boolean;
  pending: { version: string; from_version: string; created_at: number } | null;
  last_update?: { version: string; applied_at: number; backup_dir: string } | null;
}

function formatBytes(value: number | null | undefined): string {
  if (!value || value <= 0) return "—";
  const units = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
  let current = value;
  let index = 0;
  while (current >= 1024 && index < units.length - 1) {
    current /= 1024;
    index += 1;
  }
  return `${current >= 10 || index === 0 ? current.toFixed(0) : current.toFixed(1)} ${units[index]}`;
}

const KIND_LABELS: Record<string, string> = {
  detector: "Детектор",
  cleaner: "Клин (LaMa)",
  brush: "Маска текста",
  ocr: "OCR",
};

export function SettingsPage() {
  const toast = useToast();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [series, setSeries] = useState<SeriesSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [libraryRoot, setLibraryRoot] = useState("");
  const [profileDir, setProfileDir] = useState("");
  const [interval, setIntervalValue] = useState("60");
  const [scanMode, setScanMode] = useState("interval");
  const [releasePollInterval, setReleasePollInterval] = useState("30");
  const [headless, setHeadless] = useState(true);
  const [deleteToTrash, setDeleteToTrash] = useState(false);

  const [loginTarget, setLoginTarget] = useState("");
  const [customUrl, setCustomUrl] = useState("https://yanmaga.jp/");
  const [openingBrowser, setOpeningBrowser] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildError, setRebuildError] = useState<string | null>(null);

  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [systemError, setSystemError] = useState<string | null>(null);
  const [modelsData, setModelsData] = useState<ModelsPayload | null>(null);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [downloadingModel, setDownloadingModel] = useState<string | null>(null);
  const [deletingModel, setDeletingModel] = useState<string | null>(null);
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [downloadingUpdate, setDownloadingUpdate] = useState(false);

  const applySettings = (data: Settings) => {
    setSettings(data);
    setLibraryRoot(data.library_root || "");
    setProfileDir(data.browser_profile_dir);
    setIntervalValue(String(data.check_interval_minutes));
    setScanMode(data.scan_mode || "interval");
    setReleasePollInterval(String(data.release_poll_interval_minutes ?? 30));
    setHeadless(data.browser_headless);
    setDeleteToTrash(Boolean(data.delete_to_trash));
  };

  const loadModels = async (silent = false) => {
    if (!silent) setModelsLoading(true);
    try {
      const data = await api.get<ModelsPayload>("/system/models");
      setModelsData(data);
      setModelsError(null);
    } catch (err) {
      setModelsError(errorMessage(err));
    } finally {
      if (!silent) setModelsLoading(false);
    }
  };

  const loadUpdate = async (force: boolean) => {
    setCheckingUpdate(true);
    try {
      const data = await api.get<UpdateInfo>(`/system/update${force ? "?force=true" : ""}`);
      setUpdateInfo(data);
      setUpdateError(data.error);
    } catch (err) {
      setUpdateError(errorMessage(err));
    } finally {
      setCheckingUpdate(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setLoading(true);
      try {
        const [settingsData, seriesData] = await Promise.all([
          api.get<Settings>("/settings"),
          api.get<SeriesSummary[]>("/series"),
        ]);
        if (cancelled) return;
        applySettings(settingsData);
        setSeries(seriesData);
        const first = seriesData.find((item) => item.is_tracked) || seriesData[0];
        if (first) setLoginTarget(first.source_url);
        else setLoginTarget("custom");
        setError(null);
      } catch (err) {
        if (!cancelled) setError(errorMessage(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();

    // Диагностика и проверка обновлений не должны задерживать загрузку настроек.
    api
      .get<SystemInfo>("/system/info")
      .then((data) => {
        if (!cancelled) {
          setSystemInfo(data);
          setSystemError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setSystemError(errorMessage(err));
      });
    void loadModels().catch(() => undefined);
    void loadUpdate(false);
    return () => {
      cancelled = true;
    };
  }, []);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    const minutes = Number(interval);
    const pollMinutes = Number(releasePollInterval);
    if (!Number.isFinite(minutes) || !Number.isFinite(pollMinutes)) {
      toast.push("Интервалы проверки должны быть числами", "error");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.patch<Settings>("/settings", {
        library_root: libraryRoot.trim(),
        browser_profile_dir: profileDir.trim(),
        check_interval_minutes: minutes,
        scan_mode: scanMode,
        release_poll_interval_minutes: pollMinutes,
        browser_headless: headless,
        delete_to_trash: deleteToTrash,
      });
      applySettings(updated);
      void api
        .get<SystemInfo>("/system/info")
        .then((data) => setSystemInfo(data))
        .catch(() => undefined);
      toast.push("Настройки сохранены");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  };

  const openLoginBrowser = async () => {
    const url = (loginTarget === "custom" ? customUrl : loginTarget).trim();
    if (!url.startsWith("http://") && !url.startsWith("https://")) {
      toast.push("Укажите ссылку на сайт, начинающуюся с http:// или https://", "error");
      return;
    }
    setOpeningBrowser(true);
    try {
      const result = await api.post<{ opened: boolean; message: string }>("/browser/open", { url });
      toast.push(result.message, "info");
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setOpeningBrowser(false);
    }
  };

  const rebuildFrontend = async () => {
    setRebuilding(true);
    setRebuildError(null);
    try {
      const result = await api.post<FrontendRebuildResult>("/frontend/rebuild");
      if (!result.ok) {
        const details = result.targets
          .filter((target) => !target.ok)
          .map((target) => `${target.label}:\n${target.output_tail || "сборка завершилась с ошибкой"}`)
          .join("\n\n");
        setRebuildError(details || "Сборка интерфейса завершилась с ошибкой");
        toast.push("Сборка интерфейса завершилась с ошибкой", "error");
        return;
      }
      toast.push("Интерфейс пересобран, перезагружаю страницу…");
      window.setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      const message = errorMessage(err);
      setRebuildError(message);
      toast.push(message, "error");
    } finally {
      setRebuilding(false);
    }
  };

  const downloadModel = async (model: CatalogModel) => {
    setDownloadingModel(model.id);
    try {
      const result = await api.post<{ ok: boolean; model: CatalogModel }>(`/system/models/${model.id}/download`);
      toast.push(
        result.ok ? `Модель «${model.title}» готова` : `Модель «${model.title}» скачана не полностью`,
        result.ok ? "info" : "error",
      );
      await loadModels(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDownloadingModel(null);
    }
  };

  const downloadRequiredModels = async () => {
    if (!modelsData) return;
    const missing = modelsData.models.filter(
      (model) => model.required && !model.installed && model.auto_download,
    );
    if (missing.length === 0) return;
    for (const model of missing) {
      setDownloadingModel(model.id);
      try {
        const result = await api.post<{ ok: boolean; model: CatalogModel }>(
          `/system/models/${model.id}/download`,
        );
        toast.push(
          result.ok ? `Модель «${model.title}» готова` : `Модель «${model.title}» скачана не полностью`,
          result.ok ? "info" : "error",
        );
      } catch (err) {
        toast.push(errorMessage(err), "error");
      }
    }
    setDownloadingModel(null);
    await loadModels(true);
  };

  const deleteModel = async (model: CatalogModel) => {
    if (model.required) return;
    if (typeof window !== "undefined" && !window.confirm(`Удалить модель «${model.title}» из папки models?`)) {
      return;
    }
    setDeletingModel(model.id);
    try {
      const result = await api.delete<{ ok: boolean; removed: boolean }>(`/system/models/${model.id}`);
      toast.push(
        result.removed ? `Модель «${model.title}» удалена` : `Модель «${model.title}» уже не скачана`,
        "info",
      );
      await loadModels(true);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDeletingModel(null);
    }
  };

  const openModelFolder = async (model: CatalogModel) => {
    try {
      await api.post(`/system/models/${model.id}/open-folder`);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    }
  };

  const copyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.push(`Скопировано: ${label}`);
    } catch {
      toast.push("Не удалось скопировать в буфер обмена", "error");
    }
  };

  const downloadUpdate = async () => {
    setDownloadingUpdate(true);
    try {
      const result = await api.post<{ message: string }>("/system/update/download");
      toast.push(result.message, "info");
      await loadUpdate(false);
    } catch (err) {
      toast.push(errorMessage(err), "error");
    } finally {
      setDownloadingUpdate(false);
    }
  };

  if (loading && !settings) {
    return (
      <div className="page">
        <LoadingBlock label="Загружаем настройки…" />
      </div>
    );
  }

  if (error && !settings) {
    return (
      <div className="page">
        <ErrorBanner message={error} onRetry={() => window.location.reload()} />
      </div>
    );
  }

  const device = systemInfo?.device;
  const pendingUpdate = updateInfo?.pending || null;

  return (
    <div className="page settings-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">Конфигурация</span>
          <h1>Настройки</h1>
          <p>Проверка системы, модели, обновления, мониторинг источников и вход на площадки.</p>
        </div>
      </header>

      <div className="settings-grid">
        <form className="card settings-card" onSubmit={save}>
          <div className="card-head">
            <div>
              <h2>Хранилище и мониторинг</h2>
              <p>Изменения применяются к новым задачам и следующим проверкам.</p>
            </div>
          </div>
          <div className="form-grid">
            <label className="field span-2">
              <span>Папка проектов и библиотеки</span>
              <input
                value={libraryRoot}
                onChange={(event) => setLibraryRoot(event.target.value)}
                placeholder="library"
              />
              <small>
                Сюда складываются тайтлы, главы и рабочие файлы. При изменении пути существующие проекты будут
                автоматически перемещены вместе с содержимым в новую папку, а пути в базе обновятся.
              </small>
            </label>
            <label className="field span-2">
              <span>Папка профиля браузера</span>
              <input
                value={profileDir}
                onChange={(event) => setProfileDir(event.target.value)}
                placeholder="data\browser-profile"
              />
              <small>
                Постоянный профиль Chromium для Playwright: куки и входы на сайты. Не удаляйте папку, если не хотите
                заново входить на площадки. Пароли в базе трекера не хранятся.
              </small>
            </label>
            <label className="field">
              <span>Частота сканирования тайтлов</span>
              <select value={scanMode} onChange={(event) => setScanMode(event.target.value)}>
                <option value="on_start">При каждом запуске приложения</option>
                <option value="daily">Не чаще раза в день</option>
                <option value="weekly">Раз в неделю</option>
                <option value="interval">Свой интервал</option>
              </select>
              <small>
                Для отдельного тайтла можно задать свой интервал в его карточке. В день выхода анонсированной
                главы тайтл дополнительно опрашивается чаще, пока глава не появится.
              </small>
            </label>
            {scanMode === "interval" ? (
              <label className="field">
                <span>Интервал проверки по умолчанию, минут</span>
                <input
                  type="number"
                  min={10}
                  max={1440}
                  value={interval}
                  onChange={(event) => setIntervalValue(event.target.value)}
                />
                <small>От 10 до 1440 минут.</small>
              </label>
            ) : null}
            <label className="field">
              <span>Интервал опроса в день выхода главы, минут</span>
              <input
                type="number"
                min={5}
                max={240}
                value={releasePollInterval}
                onChange={(event) => setReleasePollInterval(event.target.value)}
              />
              <small>От 5 до 240 минут. Работает, когда у тайтла известна дата следующей главы.</small>
            </label>
            <label className="field checkbox-field settings-checkbox">
              <input type="checkbox" checked={headless} onChange={(event) => setHeadless(event.target.checked)} />
              <span>
                <strong>Скрытый режим браузера</strong>
                <small>
                  Включён — окно Chromium не показывается при проверках и скачивании. Если площадка не отдаёт данные в
                  скрытом режиме, выключите: окно будет появляться на время задачи.
                </small>
              </span>
            </label>
            <label className="field checkbox-field settings-checkbox">
              <input
                type="checkbox"
                checked={deleteToTrash}
                onChange={(event) => setDeleteToTrash(event.target.checked)}
              />
              <span>
                <strong>Сначала в корзину</strong>
                <small>
                  Удаляемые этапы и элементы мусора перемещаются в папку .trash внутри библиотеки, а не стираются
                  безвозвратно. Корзину можно очистить в разделе «Библиотека».
                </small>
              </span>
            </label>
          </div>
          <div className="settings-actions">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Icon name="check" size={16} />
              {saving ? "Сохраняем…" : "Сохранить настройки"}
            </button>
          </div>
        </form>

        <section className="card settings-card">
          <div className="card-head">
            <div>
              <h2>Проверка системы</h2>
              <p>Железо, PyTorch и пути. Если ML работает на CPU, интерфейс и трекер всё равно доступны.</p>
            </div>
          </div>
          {systemError ? <ErrorBanner message={systemError} /> : null}
          {systemInfo && device ? (
            <div className="system-list">
              <div className="system-row">
                <span>Устройство ML</span>
                <strong>
                  {device.selected_device}
                  {device.device_mode !== "auto" ? ` (режим ${device.device_mode})` : ""}
                </strong>
              </div>
              <div className="system-row">
                <span>GPU</span>
                <strong>
                  {device.cuda_available && device.gpu_name
                    ? `${device.gpu_name} · ${formatBytes((device.gpu_vram_total_mb || 0) * 1024 * 1024)} VRAM`
                    : "NVIDIA CUDA недоступна — используется CPU"}
                </strong>
              </div>
              {device.gpu_name ? (
                <div className="system-row">
                  <span>Свободно VRAM</span>
                  <strong>
                    {formatBytes((device.gpu_vram_free_mb || 0) * 1024 * 1024)} · compute {device.gpu_compute_capability || "—"}
                    {device.bfloat16_supported ? " · bf16" : " · без bf16"}
                  </strong>
                </div>
              ) : null}
              <div className="system-row">
                <span>PyTorch / CUDA</span>
                <strong>
                  {device.torch_version || "—"} / {device.torch_cuda_version || "—"}
                </strong>
              </div>
              <div className="system-row">
                <span>CPU и RAM</span>
                <strong>
                  {systemInfo.cpu_count ?? "—"} ядер ·{" "}
                  {systemInfo.memory
                    ? `${formatBytes(systemInfo.memory.total_mb * 1024 * 1024)} (свободно ${formatBytes(
                        systemInfo.memory.available_mb * 1024 * 1024,
                      )})`
                    : "RAM: —"}
                </strong>
              </div>
              <div className="system-row system-row-path">
                <span>Папка моделей</span>
                <code>{systemInfo.models_dir}</code>
              </div>
              <div className="system-row system-row-path">
                <span>Библиотека</span>
                <code>{systemInfo.library_root}</code>
              </div>
              {systemInfo.disk.models ? (
                <div className="system-row">
                  <span>Свободно на диске моделей</span>
                  <strong>{formatBytes(systemInfo.disk.models.free_bytes)}</strong>
                </div>
              ) : null}
              {device.device_warning ? (
                <div className="info-callout info-callout-muted">
                  <Icon name="alert" size={18} />
                  <div>
                    <p>{device.device_warning}</p>
                    <p className="muted">
                      Если после обновления драйвера NVIDIA и программы предупреждение осталось — закройте программу,
                      удалите папку <code>.venv</code> в корне и снова запустите <code>start.bat</code>: окружение
                      переустановится, данные и модели сохранятся.
                    </p>
                  </div>
                </div>
              ) : null}
              {device.error ? <p className="muted">{device.error}</p> : null}
            </div>
          ) : !systemError ? (
            <p className="muted">Загружаем диагностику…</p>
          ) : null}
        </section>

        <section className="card settings-card settings-wide">
          <div className="card-head settings-card-head-row">
            <div>
              <h2>Модели</h2>
              <p>
                Веса не входят в репозиторий и скачиваются с HuggingFace. Для кастомных OCR-моделей можно положить папку
                вручную в <code>models/ocr/&lt;имя&gt;/</code>.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void loadModels()}
              disabled={modelsLoading}
            >
              <Icon name="refresh" size={14} />
              {modelsLoading ? "Проверяем…" : "Проверить"}
            </button>
          </div>
          {modelsError ? <ErrorBanner message={modelsError} /> : null}
          {modelsData ? (
            <>
              <p className="muted settings-path-line">
                Папка моделей: <code>{modelsData.models_dir}</code>
              </p>
              {modelsData.required_missing.length > 0 ? (
                <div className="info-callout">
                  <Icon name="alert" size={18} />
                  <div>
                    <strong>
                      Не установлены обязательные модели: {modelsData.required_missing.join(", ")}
                    </strong>
                    <p>
                      Веса не входят в релиз и скачиваются один раз с HuggingFace. Без них недоступны детекция, клин и OCR.
                    </p>
                    <div className="model-actions">
                      <button
                        type="button"
                        className="btn btn-primary-soft btn-sm"
                        onClick={() => void downloadRequiredModels()}
                        disabled={downloadingModel !== null}
                      >
                        <Icon name="download" size={14} />
                        {downloadingModel !== null && modelsData.required_missing.includes(downloadingModel)
                          ? "Скачиваем…"
                          : "Скачать обязательные"}
                      </button>
                    </div>
                  </div>
                </div>
              ) : null}
              <div className="model-list">
                {modelsData.models.map((model) => (
                  <div className="model-item" key={model.id}>
                    <div className="model-item-head">
                      <div>
                        <strong>{model.title}</strong>
                        <span className="model-meta">
                          {KIND_LABELS[model.kind] || model.kind} ·{" "}
                          {model.recommended
                            ? "базовая, рекомендуется"
                            : model.required
                              ? "обязательно"
                              : "опционально"}
                          {model.size_hint ? ` · ${model.size_hint}` : ""}
                        </span>
                      </div>
                      <span
                        className={`status-chip ${
                          model.status === "ready"
                            ? "chip-green"
                            : model.status === "partial"
                              ? "chip-amber"
                              : model.required
                                ? "chip-red"
                                : "chip-muted"
                        }`}
                      >
                        {model.status === "ready"
                          ? "Готово"
                          : model.status === "partial"
                            ? "Неполная"
                            : model.required
                              ? "Не найдено"
                              : "Не скачана"}
                      </span>
                    </div>
                    <p className="model-description">{model.description}</p>
                    <div className="model-path">
                      <code>{model.path}</code>
                      <button
                        type="button"
                        className="btn btn-ghost btn-xs"
                        onClick={() => void openModelFolder(model)}
                        title="Открыть папку модели"
                      >
                        <Icon name="folder" size={13} /> Открыть
                      </button>
                    </div>
                    {model.status !== "ready" &&
                    model.missing_files.length > 0 &&
                    (model.required || model.status === "partial") ? (
                      <p
                        className={`model-missing ${
                          model.status === "partial" && !model.required ? "model-missing-partial" : ""
                        }`}
                      >
                        {model.status === "partial" ? "Загрузка неполная, не хватает: " : "Не хватает: "}
                        {model.missing_files.join(", ")}
                      </p>
                    ) : null}
                    {model.status !== "ready" && model.manual_hint ? (
                      <p className="model-hint">{model.manual_hint}</p>
                    ) : null}
                    {model.vram_hint && model.status !== "ready" ? (
                      <p className="model-hint">VRAM: {model.vram_hint}</p>
                    ) : null}
                    <div className="model-actions">
                      {model.auto_download && model.status !== "ready" ? (
                        <button
                          type="button"
                          className="btn btn-primary-soft btn-sm"
                          onClick={() => void downloadModel(model)}
                          disabled={downloadingModel !== null}
                        >
                          <Icon name="download" size={14} />
                          {downloadingModel === model.id ? "Скачиваем…" : "Скачать"}
                        </button>
                      ) : null}
                      <a href={model.repo_url} target="_blank" rel="noreferrer" className="btn btn-ghost btn-sm">
                        <Icon name="external" size={14} /> HuggingFace
                      </a>
                      {model.command ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => void copyText(model.command, model.title)}
                        >
                          <Icon name="copy" size={14} /> Команда hf
                        </button>
                      ) : null}
                      {!model.required ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => void deleteModel(model)}
                          disabled={downloadingModel !== null || deletingModel !== null || model.status === "missing"}
                          title="Удалить скачанные файлы опциональной модели"
                        >
                          <Icon name="trash" size={14} />
                          {deletingModel === model.id ? "Удаляем…" : "Удалить"}
                        </button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
              <div className="info-callout info-callout-muted settings-models-note">
                <Icon name="alert" size={18} />
                <div>
                  <strong>Ручная загрузка OCR</strong>
                  <p>{modelsData.custom_ocr_hint}</p>
                  {modelsData.custom_ocr_folders.length > 0 ? (
                    <p>Найдены пользовательские папки: {modelsData.custom_ocr_folders.join(", ")}</p>
                  ) : null}
                  <p>
                    Подробные ссылки, пути и команды: <code>docs/MODELS.md</code>.
                  </p>
                </div>
              </div>
            </>
          ) : !modelsError ? (
            <p className="muted">Загружаем каталог моделей…</p>
          ) : null}
        </section>

        <section className="card settings-card settings-wide">
          <div className="card-head settings-card-head-row">
            <div>
              <h2>Обновления</h2>
              <p>
                Проверка и установка автоматически при запуске <code>start.bat</code>: обновление скачивается с GitHub
                Releases, проверяется SHA-256, база сохраняется в <code>data/backups/updates/</code>.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void loadUpdate(true)}
              disabled={checkingUpdate}
            >
              <Icon name="refresh" size={14} />
              {checkingUpdate ? "Проверяем…" : "Проверить обновления"}
            </button>
          </div>
          {updateError ? <p className="update-error">{updateError}</p> : null}
          {updateInfo ? (
            <div className="update-box">
              <div className="update-versions">
                <div>
                  <span>Установлено</span>
                  <strong>v{updateInfo.current_version}</strong>
                </div>
                <div>
                  <span>Последний релиз</span>
                  <strong>v{updateInfo.latest_version}</strong>
                </div>
                <div>
                  <span>Режим</span>
                  <strong>{updateInfo.mode === "git" ? "git-клон" : "release-архив"}</strong>
                </div>
              </div>
              {updateInfo.update_available ? (
                <div className="info-callout">
                  <Icon name="spark" size={18} />
                  <div>
                    <strong>
                      Доступно обновление v{updateInfo.latest_version}
                      {updateInfo.release_name ? ` — ${updateInfo.release_name}` : ""}
                    </strong>
                    {updateInfo.notes ? <pre className="update-notes">{updateInfo.notes}</pre> : null}
                    <div className="model-actions">
                      {updateInfo.mode === "archive" && !pendingUpdate ? (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={() => void downloadUpdate()}
                          disabled={downloadingUpdate}
                        >
                          <Icon name="download" size={14} />
                          {downloadingUpdate ? "Скачиваем…" : "Скачать обновление"}
                        </button>
                      ) : null}
                      <a href={updateInfo.release_url} target="_blank" rel="noreferrer" className="btn btn-ghost btn-sm">
                        <Icon name="external" size={14} /> Страница релиза
                      </a>
                    </div>
                  </div>
                </div>
              ) : (
                <p className="muted">
                  {updateInfo.disabled
                    ? "Автопроверка отключена (MANGA_UPDATE_CHECK=0)."
                    : updateInfo.error
                      ? ""
                      : "Установлена последняя версия."}
                </p>
              )}
              {updateInfo.mode === "git" ? (
                <p className="model-hint">
                  Git-клон обновляется автоматически при запуске start.bat через fast-forward, если нет локальных
                  изменений.
                </p>
              ) : null}
              {pendingUpdate ? (
                <div className="info-callout info-callout-muted">
                  <Icon name="check" size={18} />
                  <div>
                    <strong>Обновление v{pendingUpdate.version} скачано и проверено</strong>
                    <p>Закройте окно приложения и снова запустите start.bat — новая версия установится перед запуском.</p>
                  </div>
                </div>
              ) : null}
              {updateInfo.last_update ? (
                <p className="muted">
                  Последнее обновление: v{updateInfo.last_update.version}. Бэкап: <code>{updateInfo.last_update.backup_dir}</code>
                </p>
              ) : null}
            </div>
          ) : !updateError ? (
            <p className="muted">Проверяем обновления…</p>
          ) : null}
        </section>

        <section className="card settings-card">
          <div className="card-head">
            <div>
              <h2>Вход на площадки</h2>
              <p>
                Нужен для глав, доступных только после входа, и для сайтов с проверкой «вы не робот». Откроется видимое
                окно Chromium с тем же профилем, что использует фоновый воркер.
              </p>
            </div>
          </div>

          <div className="login-box">
            <label className="field">
              <span>Открыть страницу</span>
              <select value={loginTarget} onChange={(event) => setLoginTarget(event.target.value)}>
                {series.map((item) => (
                  <option key={item.id} value={item.source_url}>
                    {item.title_ru || item.title_original} · {item.platform_name}
                  </option>
                ))}
                <option value="custom">Другая ссылка…</option>
              </select>
            </label>
            {loginTarget === "custom" || series.length === 0 ? (
              <label className="field">
                <span>Адрес сайта</span>
                <input
                  value={customUrl}
                  onChange={(event) => setCustomUrl(event.target.value)}
                  placeholder="https://yanmaga.jp/"
                  inputMode="url"
                />
              </label>
            ) : null}
            <button type="button" className="btn btn-primary" onClick={openLoginBrowser} disabled={openingBrowser}>
              <Icon name="external" size={16} />
              {openingBrowser ? "Открываем окно…" : "Открыть окно входа"}
            </button>
          </div>

          <div className="info-callout">
            <Icon name="eye" size={18} />
            <div>
              <strong>Как это работает</strong>
              <ul>
                <li>Окно откроется поверх остальных приложений на этом компьютере.</li>
                <li>Войдите на сайт, при необходимости пройдите капчу. Пароль вводится только на сайте.</li>
                <li>Закройте окно браузера — сессия останется в профиле, фоновые задачи продолжатся.</li>
                <li>Пока окно входа открыто, задачи, которым нужен браузер, ждут своей очереди.</li>
              </ul>
            </div>
          </div>

          <div className="info-callout info-callout-muted">
            <Icon name="lock" size={18} />
            <div>
              <strong>Доступность глав</strong>
              <p>
                Скачиваются только страницы, которые открываются в вашей сессии на сайте. Билеты, поинты и платные
                главы автоматически не тратятся и не обходятся: если глава закрыта, задача завершится понятной ошибкой,
                а отметка о выходе главы сохранится.
              </p>
            </div>
          </div>
        </section>

        <section className="card settings-card settings-build">
          <div className="card-head">
            <div>
              <h2>Сборка интерфейса</h2>
              <p>
                Пересобирает основной интерфейс и редактор перевода из исходников. Нужно после обновления кода из
                git-клона, если интерфейс не пересобрался автоматически. Требуется Node.js.
              </p>
            </div>
          </div>
          <div className="settings-actions settings-build-actions">
            <button type="button" className="btn btn-primary" onClick={rebuildFrontend} disabled={rebuilding}>
              <Icon name="refresh" size={16} />
              {rebuilding ? "Собираем интерфейс…" : "Пересобрать интерфейс"}
            </button>
          </div>
          {rebuildError ? <pre className="settings-build-error">{rebuildError}</pre> : null}
        </section>

        <section className="card settings-card settings-about">
          <div className="card-head">
            <div>
              <h2>О приложении</h2>
              <p>Локальная версия {systemInfo?.app_version || "1.0.9"} · FastAPI, SQLite, React, Playwright.</p>
            </div>
          </div>
          <div className="about-links">
            <a href="/docs" target="_blank" rel="noreferrer" className="text-link">
              Документация API (Swagger) <Icon name="external" size={14} />
            </a>
            <p className="muted">
              Данные хранятся в единой SQLite-базе scanlate.db в папке data проекта. Резервные копии перед обновлениями
              и миграциями сохраняются в data/backups. Настройки из этого раздела не покидают компьютер.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
