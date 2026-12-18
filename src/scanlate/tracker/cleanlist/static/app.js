/* Чистый лист — студия ретуши сканов. Frontend without build step. */
(() => {
  'use strict';

  const DEFAULT_SETTINGS = { dilate: 4, context: 128, max_side: 1600 };
  const ACTIVE_STATUSES = new Set(['queued', 'running', 'cancelling']);
  const MASK_COLOR = '#ff6b45';
  const MIN_BRUSH = 4;
  const MAX_BRUSH = 96;
  const MIN_ZOOM = 1;
  const MAX_ZOOM = 8;
  const ZOOM_STEP = 1.25;

  const state = {
    system: null,
    systemPollTimer: null,

    projects: [],
    projectId: null,
    project: null,
    pages: [],
    currentIndex: 0,
    filmItems: [],

    mask: { strokes: [], settings: { ...DEFAULT_SETTINGS }, mask_hash: null, exists: false, coverage: 0 },
    baseMaskHash: null,
    baseSettings: null,
    dirtyMask: false,
    lastSaveError: false,
    saveSeq: 0,
    saveTimer: null,
    saving: false,
    pendingSave: false,
    savingPromise: null,

    tool: 'brush',
    brushPx: 26,
    showMask: true,
    view: 'mask',
    undoStack: [],
    redoStack: [],

    compareX: 50,
    drawing: false,
    activeStroke: null,
    lastPoint: null,
    comparing: false,
    pointerInside: false,
    cursorPos: null,

    zoom: 1,
    panX: 0,
    panY: 0,
    fitW: 0,
    fitH: 0,
    panning: false,
    panPointerId: null,
    panStartX: 0,
    panStartY: 0,
    panStartPanX: 0,
    panStartPanY: 0,
    spacePan: false,

    job: null,
    jobPollTimer: null,
    jobPollErrors: 0,
    pollingJobId: null,

    mediaToken: 0,
    mediaLoading: false,
    loadingTimer: null,
    loadedProjectToken: 0,
    modalOpen: false,
  };

  const els = {};

  // ------------------------------------------------------------------ helpers

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function icon(name, cls = 'icon') {
    return `<svg class="${cls}"><use href="#i-${name}"></use></svg>`;
  }

  function escapeHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function clamp(value, lo, hi) {
    return Math.max(lo, Math.min(hi, value));
  }

  function plural(n, one, few, many) {
    const abs = Math.abs(Math.round(n));
    const n100 = abs % 100;
    const n10 = abs % 10;
    if (n100 >= 11 && n100 <= 19) return many;
    if (n10 === 1) return one;
    if (n10 >= 2 && n10 <= 4) return few;
    return many;
  }

  function fmtDuration(seconds) {
    if (seconds == null || !Number.isFinite(seconds)) return '';
    const total = Math.max(0, Math.round(seconds));
    if (total < 60) return `${total} с`;
    const m = Math.floor(total / 60);
    const s = total % 60;
    return s ? `${m} мин ${s} с` : `${m} мин`;
  }

  function fmtBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return '';
    if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 ** 3).toFixed(1)} ГБ`;
    if (bytes >= 1024 * 1024) return `${Math.round(bytes / 1024 ** 2)} МБ`;
    return `${Math.max(1, Math.round(bytes / 1024))} КБ`;
  }

  function formatCoverage(value) {
    const pct = (Number(value) || 0) * 100;
    if (pct <= 0) return '0%';
    if (pct < 0.01) return '<0.01%';
    if (pct < 1) return `${pct.toFixed(2)}%`;
    return `${pct.toFixed(1)}%`;
  }

  async function api(url, options = {}) {
    const opts = { ...options, headers: { ...(options.headers || {}) } };
    if (opts.body && !opts.headers['Content-Type']) opts.headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(url, opts);
    } catch (err) {
      throw new Error('Нет связи с сервером. Проверьте, что приложение запущено.');
    }
    let data = null;
    const text = await response.text();
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (err) {
        data = null;
      }
    }
    if (!response.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = 'Некорректные данные запроса.';
      const error = new Error(detail || `Ошибка сервера (${response.status}).`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  // ------------------------------------------------------------------ toast / modal

  function toast(message, type = 'info', duration = 4200) {
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    const iconName = type === 'success' ? 'check' : type === 'error' ? 'x' : 'info';
    el.innerHTML = `${icon(iconName)}<span>${escapeHtml(message)}</span>`;
    els.toastContainer.appendChild(el);
    while (els.toastContainer.children.length > 4) els.toastContainer.firstElementChild.remove();
    window.setTimeout(() => {
      el.classList.add('leaving');
      window.setTimeout(() => el.remove(), 230);
    }, duration);
  }

  function confirmDialog({ title, text, confirmLabel = 'Подтвердить', cancelLabel = 'Отмена', danger = false }) {
    return new Promise((resolve) => {
      state.modalOpen = true;
      els.modalRoot.innerHTML = `
        <div class="modal-overlay" data-modal-backdrop>
          <div class="modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
            <div class="modal-icon">${icon(danger ? 'trash' : 'info')}</div>
            <h3 id="modalTitle">${escapeHtml(title)}</h3>
            <p>${escapeHtml(text)}</p>
            <div class="modal-actions">
              <button type="button" class="btn btn-secondary" data-modal-cancel>${escapeHtml(cancelLabel)}</button>
              <button type="button" class="btn ${danger ? 'btn-modal-danger' : 'btn-primary'}" data-modal-confirm>${escapeHtml(confirmLabel)}</button>
            </div>
          </div>
        </div>`;
      const overlay = $('.modal-overlay', els.modalRoot);
      const close = (result) => {
        state.modalOpen = false;
        els.modalRoot.innerHTML = '';
        document.removeEventListener('keydown', onKey, true);
        resolve(result);
      };
      const onKey = (event) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          close(false);
        }
      };
      document.addEventListener('keydown', onKey, true);
      overlay.addEventListener('mousedown', (event) => {
        if (event.target === overlay) close(false);
      });
      $('[data-modal-cancel]', overlay).addEventListener('click', () => close(false));
      const confirmButton = $('[data-modal-confirm]', overlay);
      confirmButton.addEventListener('click', () => close(true));
      window.setTimeout(() => {
        confirmButton.focus();
        if (danger) $('[data-modal-cancel]', overlay).focus();
      }, 30);
    });
  }

  // ------------------------------------------------------------------ system

  function isSystemReady() {
    return !!(state.system && state.system.status === 'ready');
  }

  async function loadSystem() {
    window.clearTimeout(state.systemPollTimer);
    try {
      state.system = await api('/api/clean/system');
      renderSystem();
      if (state.system.status === 'loading') {
        state.systemPollTimer = window.setTimeout(loadSystem, 650);
      } else if (state.system.status === 'error') {
        toast(`Модель не загружена: ${state.system.error || 'неизвестная ошибка'}`, 'error', 8000);
      }
    } catch (err) {
      state.system = { status: 'error', error: err.message };
      renderSystem();
      state.systemPollTimer = window.setTimeout(loadSystem, 1800);
    }
    updateActionButtons();
    updateJobUI();
  }

  function renderSystem() {
    const info = state.system;
    els.systemCard.classList.remove('is-ready', 'is-error', 'is-loading');
    if (!info) {
      els.sysDot.className = 'sys-dot loading';
      els.sysName.textContent = 'Проверка окружения…';
      els.sysSub.textContent = 'модель LaMa';
      return;
    }
    if (info.status === 'ready') {
      els.sysDot.className = 'sys-dot';
      els.sysName.textContent = info.device_name || 'Модель готова';
      els.sysSub.textContent = `${String(info.device || '').toUpperCase()} · ${info.model_name || 'LaMa'}`;
      els.systemCard.title = `Модель: ${info.model_name || '—'}\nУстройство: ${info.device_name || '—'}\nPyTorch ${info.torch_version || ''}`;
    } else if (info.status === 'error') {
      els.sysDot.className = 'sys-dot error';
      els.sysName.textContent = 'Модель недоступна';
      els.sysSub.textContent = info.error || 'ошибка загрузки';
      els.systemCard.title = info.error || 'Ошибка загрузки модели';
    } else {
      els.sysDot.className = 'sys-dot loading';
      els.sysName.textContent = 'Загрузка модели…';
      els.sysSub.textContent = 'LaMa · обычно 5–15 секунд';
      els.systemCard.title = 'Нейросеть загружается в память';
    }
  }

  // ------------------------------------------------------------------ state predicates

  function currentPage() {
    return state.pages[state.currentIndex] || null;
  }

  function isJobActive(job = state.job) {
    return !!(job && ACTIVE_STATUSES.has(job.status));
  }

  function activeJobForProject() {
    return isJobActive() && state.job.project_id === state.projectId ? state.job : null;
  }

  function settingsEqual(a, b) {
    return !!a && !!b && Number(a.dilate) === Number(b.dilate) && Number(a.context) === Number(b.context) && Number(a.max_side) === Number(b.max_side);
  }

  function isMaskInSync() {
    return !state.dirtyMask && !state.saving && !state.pendingSave && !!state.mask.exists && !!state.mask.mask_hash
      && state.mask.mask_hash === state.baseMaskHash && settingsEqual(state.mask.settings, state.baseSettings);
  }

  function isPageValid(page) {
    return !!(page && page.result && page.result.exists && page.result.valid && isMaskInSync());
  }

  function computedReadyCount() {
    return state.pages.reduce((count, page) => count + (isPageValid(page) ? 1 : 0), 0);
  }

  function existingResultsCount() {
    return state.pages.reduce((count, page) => count + (page.result && page.result.exists ? 1 : 0), 0);
  }

  function canEditMask() {
    return !!currentPage() && state.view === 'mask' && !isJobActive();
  }

  // ------------------------------------------------------------------ sidebar

  async function refreshProjects({ silent = false } = {}) {
    try {
      const data = await api('/api/clean/projects');
      state.projects = data.projects || [];
      renderSidebar();
      return true;
    } catch (err) {
      if (!silent) toast(err.message, 'error');
      return false;
    }
  }

  function renderSidebar() {
    els.projectCount.textContent = String(state.projects.length);
    const jobActive = isJobActive();
    if (!state.projects.length) {
      els.projectList.innerHTML = '<div class="project-empty">В библиотеке пока нет глав с исходниками. Скачайте главу или привяжите папку — проекты появятся здесь.</div>';
      return;
    }
    // Группируем по тайтлам; главы и тома показываем отдельными секциями.
    const groups = new Map();
    state.projects.forEach((project, idx) => {
      const key = project.series_title || project.project_name || 'Без проекта';
      if (!groups.has(key)) groups.set(key, { chapters: [], volumes: [], manual: [] });
      const bucket = groups.get(key);
      const type = project.entity_type || (project.kind === 'volume' ? 'volume' : project.kind === 'manual' ? 'manual' : 'chapter');
      if (type === 'volume') bucket.volumes.push({ project, idx });
      else if (type === 'manual') bucket.manual.push({ project, idx });
      else bucket.chapters.push({ project, idx });
    });
    const renderCard = ({ project, idx }) => {
      const isActive = project.id === state.projectId;
      const total = project.page_count || 0;
      const ready = isActive && state.project && state.pages.length ? computedReadyCount() : (project.processed_count || 0);
      const pct = total > 0 ? Math.round((ready / total) * 100) : 0;
      const thumb = total > 0
        ? `<img src="/api/clean/projects/${project.id}/pages/0/thumb" alt="" loading="lazy" draggable="false" onerror="this.remove()">`
        : '';
      const disabled = jobActive && !isActive ? 'disabled' : '';
      const cardLabel = project.entity_type === 'volume' || project.entity_type === 'chapter'
        ? (project.entity_label || project.name)
        : project.name;
      return `
        <button type="button" class="project-card${isActive ? ' active' : ''}" data-id="${project.id}" ${disabled} title="${escapeHtml(project.name)}">
          <span class="proj-thumb">${thumb}<span>${String(idx + 1).padStart(2, '0')}</span></span>
          <span class="proj-info">
            <span class="proj-name">${escapeHtml(cardLabel)}</span>
            <span class="proj-bar"><span class="proj-bar-fill" style="width:${pct}%"></span></span>
            <span class="proj-sub">
              <span>${total} стр.</span>
              <span class="${ready > 0 ? 'done' : ''}">${ready > 0 ? `готово ${ready}` : 'не начат'}</span>
            </span>
          </span>
          ${icon('chevron-right', 'icon proj-chevron')}
        </button>`;
    };
    const sections = [];
    for (const [title, bucket] of groups.entries()) {
      const parts = [];
      if (bucket.chapters.length) {
        parts.push(`<div class="project-entity-title">Главы <span>${bucket.chapters.length}</span></div>`);
        parts.push(bucket.chapters.map(renderCard).join(''));
      }
      if (bucket.volumes.length) {
        parts.push(`<div class="project-entity-title">Тома <span>${bucket.volumes.length}</span></div>`);
        parts.push(bucket.volumes.map(renderCard).join(''));
      }
      if (bucket.manual.length) {
        parts.push(`<div class="project-entity-title">Вручную <span>${bucket.manual.length}</span></div>`);
        parts.push(bucket.manual.map(renderCard).join(''));
      }
      sections.push(`<div class="project-group"><div class="project-group-title" title="${escapeHtml(title)}">${escapeHtml(title)}</div>${parts.join('')}</div>`);
    }
    els.projectList.innerHTML = sections.join('');
  }

  // ------------------------------------------------------------------ header

  function renderProjectLoading() {
    const meta = state.projects.find((p) => p.id === state.projectId);
    els.projectTitle.textContent = meta ? meta.name : 'Загрузка…';
    els.projectTitle.title = meta ? meta.name : '';
    els.projectMeta.innerHTML = '';
    els.stageInner.hidden = true;
    els.stageEmpty.hidden = true;
    els.stageHint.hidden = true;
    els.stageLoading.hidden = false;
    els.filmTrack.innerHTML = '';
    els.filmMeta.textContent = '';
    els.pageCounter.textContent = '— / —';
    els.pageName.textContent = '—';
    state.filmItems = [];
    clearZoomState();
    updateActionButtons();
  }

  function renderHeader() {
    const project = state.project;
    if (!project) {
      els.projectTitle.textContent = 'Проект не выбран';
      els.projectTitle.title = '';
      els.projectMeta.innerHTML = '';
      updateActionButtons();
      return;
    }
    els.projectTitle.textContent = project.name;
    els.projectTitle.title = project.name;
    const total = state.pages.length;
    const ready = computedReadyCount();
    const chips = [];
    chips.push(`<span class="meta-chip">${icon('layers')} ${total} ${plural(total, 'страница', 'страницы', 'страниц')}</span>`);
    chips.push(`<span class="meta-chip optional-dim">${project.width} × ${project.height} px</span>`);
    chips.push('<span class="meta-chip optional">JPG → PNG</span>');
    const strokes = state.mask.strokes.length;
    const hasEffectiveMask = state.mask.exists || (strokes > 0 && (state.mask.coverage > 0 || state.dirtyMask || state.saving));
    if (total > 0 && ready === total) {
      chips.push(`<span class="meta-chip ok">${icon('check')} ${ready} ${plural(ready, 'готова', 'готовы', 'готовы')}</span>`);
    } else if (ready > 0) {
      chips.push(`<span class="meta-chip ok">${icon('check')} готово ${ready} из ${total}</span>`);
    } else if (hasEffectiveMask) {
      chips.push(`<span class="meta-chip accent">${icon('brush')} маска: ${strokes} ${plural(strokes, 'штрих', 'штриха', 'штрихов')}</span>`);
    } else if (strokes > 0) {
      chips.push('<span class="meta-chip optional">маска пуста</span>');
    } else {
      chips.push('<span class="meta-chip optional">маска не задана</span>');
    }
    els.projectMeta.innerHTML = chips.join('');
    updateActionButtons();
  }

  function updateActionButtons() {
    const total = state.pages.length;
    const ready = computedReadyCount();
    const active = isJobActive();
    const jobHere = activeJobForProject();
    const systemReady = isSystemReady();
    const hasMask = state.mask.exists && state.mask.strokes.length > 0;
    const hasProject = !!state.project && total > 0;
    const current = activeJobForProject();

    els.runBtn.disabled = !(hasProject && hasMask && !active && systemReady);
    els.runBtn.classList.toggle('is-busy', !!jobHere);
    if (jobHere) {
      els.runBtnLabel.textContent = jobHere.status === 'cancelling' ? 'Останавливаем…' : (jobHere.scope === 'page' ? 'Проверка…' : 'Очистка…');
      els.runBtnBadge.textContent = `${jobHere.completed}/${jobHere.total}`;
    } else {
      els.runBtnLabel.textContent = 'Очистить всё';
      els.runBtnBadge.textContent = String(total);
    }

    els.testBtn.disabled = !(hasProject && hasMask && !active && systemReady && !!currentPage());
    els.openFolderBtn.disabled = !(hasProject && ready > 0 && !active);
    els.resetResultsBtn.disabled = !(hasProject && existingResultsCount() > 0 && !active);
    els.resetSettingsBtn.disabled = active || !state.project;
    els.prevPageBtn.disabled = active || !currentPage() || state.currentIndex <= 0;
    els.nextPageBtn.disabled = active || !currentPage() || state.currentIndex >= total - 1;

    els.dilateRange.disabled = active || !state.project;
    els.contextRange.disabled = active || !state.project;
  }

  // ------------------------------------------------------------------ inspector

  function updateMaskPanels() {
    const strokes = state.mask.strokes.length;
    els.maskStrokes.textContent = String(strokes);
    els.maskStrokesLabel.textContent = plural(strokes, 'штрих', 'штриха', 'штрихов');
    if (strokes === 0) {
      els.maskCoverage.textContent = '0%';
    } else if (state.dirtyMask || state.saving || state.lastSaveError) {
      els.maskCoverage.textContent = '…';
    } else {
      els.maskCoverage.textContent = formatCoverage(state.mask.coverage);
    }
    els.scopePages.textContent = String(state.pages.length);
    els.scopePagesWord.textContent = plural(state.pages.length, 'страница', 'страницы', 'страниц');

    const chip = els.maskSavedChip;
    chip.className = 'chip';
    if (state.saving) {
      chip.classList.add('chip-saving');
      chip.innerHTML = '<i></i><span>Сохраняем…</span>';
    } else if (state.dirtyMask) {
      chip.classList.add('chip-saving');
      chip.innerHTML = '<i></i><span>Есть изменения</span>';
    } else if (state.lastSaveError) {
      chip.classList.add('chip-error');
      chip.innerHTML = '<i></i><span>Не сохранено</span>';
    } else if (strokes === 0) {
      chip.innerHTML = '<span>Пустая</span>';
    } else {
      chip.classList.add('chip-saved');
      chip.innerHTML = '<i></i><span>Сохранена</span>';
    }
  }

  function updateRangeFill(input) {
    const min = Number(input.min || 0);
    const max = Number(input.max || 100);
    const value = Number(input.value);
    const pct = max > min ? ((value - min) / (max - min)) * 100 : 0;
    input.style.setProperty('--fill', `${clamp(pct, 0, 100)}%`);
  }

  function renderSettings() {
    const settings = state.mask.settings || DEFAULT_SETTINGS;
    const active = isJobActive();
    els.dilateRange.value = String(clamp(Number(settings.dilate) || 0, Number(els.dilateRange.min), Number(els.dilateRange.max)));
    els.contextRange.value = String(clamp(Number(settings.context) || 128, Number(els.contextRange.min), Number(els.contextRange.max)));
    els.dilateValue.textContent = `${els.dilateRange.value} px`;
    els.contextValue.textContent = `${els.contextRange.value} px`;
    updateRangeFill(els.dilateRange);
    updateRangeFill(els.contextRange);
    els.dilateRange.disabled = active || !state.project;
    els.contextRange.disabled = active || !state.project;
    els.resetSettingsBtn.disabled = active || !state.project;
  }

  function updateJobUI() {
    const active = isJobActive();
    const job = activeJobForProject();
    const total = state.pages.length;
    const ready = computedReadyCount();
    const pct = total > 0 ? Math.round((ready / total) * 100) : 0;
    const panel = els.jobPanel;
    const chip = els.jobStateChip;

    panel.classList.toggle('is-active', !!job);
    panel.classList.remove('is-done');
    chip.className = 'chip';

    if (job) {
      chip.classList.add('chip-active');
      const chipLabel = job.status === 'cancelling' ? 'Остановка…' : (job.scope === 'page' ? 'Проверка' : 'Очистка');
      chip.innerHTML = `<i></i><span>${chipLabel}</span>`;
      const jobPct = Math.round((Number(job.progress) || 0) * 100);
      els.readyCount.textContent = String(job.completed ?? 0);
      els.readyTotal.innerHTML = `/ ${job.total} <span>${plural(job.total, 'страница', 'страницы', 'страниц')}</span>`;
      els.readyPercent.textContent = `${jobPct}%`;
      els.progressBar.style.width = `${jobPct}%`;
      let info = '';
      if (job.status === 'queued') {
        info = 'Подготовка к обработке…';
      } else if (job.status === 'cancelling') {
        info = 'Останавливаем после текущей страницы…';
      } else {
        const filename = job.current_file || state.pages[job.current_index]?.filename || '…';
        const eta = job.eta_sec != null ? ` · осталось ≈ ${fmtDuration(job.eta_sec)}` : '';
        const pos = job.total > 1 ? ` · ${Math.min(job.completed + 1, job.total)} из ${job.total}` : '';
        info = `Сейчас: <b>${escapeHtml(filename)}</b>${pos}${eta}`;
      }
      els.jobInfo.innerHTML = info;
    } else {
      els.readyCount.textContent = String(ready);
      els.readyTotal.innerHTML = `/ ${total} <span>${plural(total, 'страница', 'страницы', 'страниц')}</span>`;
      els.readyPercent.textContent = `${pct}%`;
      els.progressBar.style.width = `${pct}%`;
      const hasMask = state.mask.exists && state.mask.strokes.length > 0;
      if (!state.project) {
        chip.innerHTML = '<span>Ожидание</span>';
        els.jobInfo.textContent = 'Выберите проект из списка слева.';
      } else if (total === 0) {
        chip.innerHTML = '<span>Нет страниц</span>';
        els.jobInfo.textContent = 'В папке проекта нет изображений.';
      } else if (!hasMask) {
        chip.innerHTML = '<span>Нет маски</span>';
        els.jobInfo.textContent = state.mask.strokes.length > 0
          ? 'Все штрихи стёрты ластиком — маска пуста. Закрасьте водяной знак или очистите маску кнопкой-корзиной.'
          : 'Выделите водяной знак кистью на странице — маска сразу применится ко всем страницам.';
      } else if (state.saving || state.dirtyMask) {
        chip.classList.add('chip-saving');
        chip.innerHTML = '<i></i><span>Сохранение</span>';
        els.jobInfo.textContent = 'Сохраняем маску и настройки…';
      } else if (ready === total && total > 0) {
        chip.classList.add('chip-saved');
        chip.innerHTML = '<i></i><span>Готово</span>';
        panel.classList.add('is-done');
        els.jobInfo.innerHTML = 'Все страницы очищены. PNG лежат в папке результатов — откройте её кнопкой вверху или сравните страницу.';
      } else if (ready > 0) {
        chip.classList.add('chip-active');
        chip.innerHTML = '<i></i><span>Частично</span>';
        els.jobInfo.innerHTML = `Готово <b>${ready}</b> из ${total}. Нажмите «Очистить всё», чтобы обработать оставшиеся страницы.`;
      } else if (state.pages.some((page) => page.result && page.result.exists)) {
        chip.classList.add('chip-saving');
        chip.innerHTML = '<i></i><span>Устарело</span>';
        els.jobInfo.textContent = 'Маска изменилась — готовые страницы больше не актуальны. Запустите очистку заново.';
      } else {
        chip.innerHTML = '<span>Готов к запуску</span>';
        els.jobInfo.textContent = 'Маска задана. Нажмите «Очистить всё» или проверьте результат на одной странице.';
      }
    }

    els.testBtn.hidden = !!job;
    els.stopBtn.hidden = !job;
    updateActionButtons();
  }

  // ------------------------------------------------------------------ filmstrip

  function buildFilmstrip() {
    els.filmTrack.innerHTML = '';
    state.filmItems = [];
    const total = state.pages.length;
    if (!total) {
      els.filmTrack.innerHTML = '<div class="film-empty">В проекте нет изображений</div>';
      els.filmMeta.textContent = '';
      return;
    }
    const fragment = document.createDocumentFragment();
    state.pages.forEach((page, index) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'film-item';
      btn.dataset.index = String(index);
      btn.title = `${page.filename} · страница ${index + 1}`;
      btn.innerHTML = `
        <span class="film-thumb">
          <img src="${page.thumb_url}" alt="" loading="lazy" draggable="false">
          <span class="film-badge" hidden></span>
        </span>
        <span class="film-num">${String(index + 1).padStart(3, '0')}</span>`;
      fragment.appendChild(btn);
      state.filmItems.push(btn);
    });
    els.filmTrack.appendChild(fragment);
    const project = state.project;
    els.filmMeta.textContent = `${total} ${plural(total, 'страница', 'страницы', 'страниц')}${project ? ` · ${project.width} × ${project.height} px` : ''}`;
    updateFilmstrip();
  }

  function filmStatusFor(page, index) {
    const job = activeJobForProject();
    if (job) {
      if (job.status !== 'cancelling' && job.current_index === index) return 'processing';
      if (Array.isArray(job.done_indices) && job.done_indices.includes(index)) {
        const failed = (job.failures || []).some((item) => item.index === index);
        return failed ? 'error' : 'ok';
      }
    }
    if (isPageValid(page)) return 'ok';
    if (page.result && page.result.exists) return 'stale';
    return 'idle';
  }

  function updateFilmstrip() {
    if (!state.filmItems || !state.filmItems.length) return;
    state.filmItems.forEach((item, index) => {
      const page = state.pages[index];
      if (!page) return;
      const isActive = index === state.currentIndex;
      item.classList.toggle('active', isActive);
      const status = filmStatusFor(page, index);
      if (item.dataset.status === status) return;
      item.dataset.status = status;
      item.classList.toggle('processing', status === 'processing');
      const badge = item.querySelector('.film-badge');
      if (!badge) return;
      if (status === 'idle') {
        badge.hidden = true;
        badge.className = 'film-badge';
        badge.innerHTML = '';
      } else if (status === 'processing') {
        badge.hidden = false;
        badge.className = 'film-badge processing';
        badge.innerHTML = '';
      } else if (status === 'ok') {
        badge.hidden = false;
        badge.className = 'film-badge';
        badge.innerHTML = icon('check');
      } else if (status === 'stale') {
        badge.hidden = false;
        badge.className = 'film-badge stale';
        badge.textContent = '!';
      } else {
        badge.hidden = false;
        badge.className = 'film-badge error';
        badge.textContent = '!';
      }
    });
  }

  function scrollFilmToSelected(smooth = true) {
    if (!state.filmItems || !state.filmItems.length) return;
    const item = state.filmItems[state.currentIndex];
    if (!item) return;
    const target = item.offsetLeft - (els.filmScroll.clientWidth - item.offsetWidth) / 2;
    if (typeof els.filmScroll.scrollTo === 'function') {
      els.filmScroll.scrollTo({ left: Math.max(0, target), behavior: smooth ? 'smooth' : 'auto' });
    } else {
      els.filmScroll.scrollLeft = Math.max(0, target);
    }
  }

  // ------------------------------------------------------------------ stage rendering

  function getStageMetrics() {
    const area = els.stageArea;
    const rect = area.getBoundingClientRect();
    const cs = window.getComputedStyle(area);
    const padLeft = parseFloat(cs.paddingLeft) || 0;
    const padRight = parseFloat(cs.paddingRight) || 0;
    const padTop = parseFloat(cs.paddingTop) || 0;
    const padBottom = parseFloat(cs.paddingBottom) || 0;
    const areaW = area.clientWidth;
    const areaH = area.clientHeight;
    return {
      rect,
      padLeft,
      padRight,
      padTop,
      padBottom,
      areaW,
      areaH,
      centerX: rect.left + padLeft + (areaW - padLeft - padRight) / 2,
      centerY: rect.top + padTop + (areaH - padTop - padBottom) / 2,
      contentX: padLeft + (areaW - padLeft - padRight) / 2,
      contentY: padTop + (areaH - padTop - padBottom) / 2,
    };
  }

  function clampPan() {
    if (state.zoom <= 1.0005) {
      state.zoom = 1;
      state.panX = 0;
      state.panY = 0;
      return;
    }
    if (!state.fitW || !state.fitH) return;
    const m = getStageMetrics();
    const scaledW = state.fitW * state.zoom;
    const scaledH = state.fitH * state.zoom;
    // Horizontal: either edge of the page can be brought to the inner padding line.
    const xA = m.padLeft - (m.contentX - scaledW / 2);
    const xB = (m.areaW - m.padRight) - (m.contentX + scaledW / 2);
    state.panX = clamp(state.panX, Math.min(xA, xB), Math.max(xA, xB));
    // Vertical: top edge can reach the top padding line, bottom edge — the bottom one.
    const yA = m.padTop - (m.contentY - scaledH / 2);
    const yB = (m.areaH - m.padBottom) - (m.contentY + scaledH / 2);
    state.panY = clamp(state.panY, Math.min(yA, yB), Math.max(yA, yB));
  }

  function updateZoomControls() {
    if (!els.zoomControl) return;
    const visible = !!currentPage() && !!state.project;
    els.zoomControl.hidden = !visible;
    if (!visible) {
      els.stageCard.classList.remove('is-zoomed');
      return;
    }
    const zoomed = state.zoom > 1.0005;
    els.zoomValueBtn.textContent = `${Math.round(state.zoom * 100)}%`;
    els.zoomValueBtn.disabled = !zoomed;
    els.zoomValueBtn.title = zoomed ? 'Сбросить масштаб до 100% (0)' : 'Страница вписана в окно';
    els.zoomOutBtn.disabled = !zoomed;
    els.zoomInBtn.disabled = state.zoom >= MAX_ZOOM - 0.001;
    els.zoomFitBtn.disabled = !zoomed;
    els.zoomControl.classList.toggle('is-zoomed', zoomed);
    els.stageCard.classList.toggle('is-zoomed', zoomed);
  }

  function updatePanCursor() {
    const panMode = !!currentPage() && (state.spacePan || (state.view === 'mask' && state.tool === 'pan'));
    els.stageInner.classList.toggle('cursor-pan', panMode && !state.panning);
    els.stageInner.classList.toggle('cursor-panning', state.panning);
  }

  function applyZoomTransform() {
    if (!state.fitW || !state.fitH) {
      updateZoomControls();
      return;
    }
    const width = state.fitW * state.zoom;
    const height = state.fitH * state.zoom;
    els.stageInner.style.width = `${width.toFixed(2)}px`;
    els.stageInner.style.height = `${height.toFixed(2)}px`;
    const tx = state.zoom > 1 ? state.panX : 0;
    const ty = state.zoom > 1 ? state.panY : 0;
    els.stageInner.style.transform = Math.abs(tx) > 0.01 || Math.abs(ty) > 0.01
      ? `translate(${tx.toFixed(2)}px, ${ty.toFixed(2)}px)`
      : 'none';
    updateZoomControls();
    updatePanCursor();
    updateBrushCursorFromState();
  }

  function resetZoom() {
    const hadZoom = state.zoom !== 1 || Math.abs(state.panX) > 0.01 || Math.abs(state.panY) > 0.01;
    state.zoom = 1;
    state.panX = 0;
    state.panY = 0;
    if (hadZoom && state.fitW && state.fitH) {
      applyZoomTransform();
    } else {
      updateZoomControls();
      updatePanCursor();
    }
  }

  function clearZoomState() {
    state.zoom = 1;
    state.panX = 0;
    state.panY = 0;
    state.fitW = 0;
    state.fitH = 0;
    state.panning = false;
    state.spacePan = false;
    if (els.stageInner) els.stageInner.style.transform = 'none';
    updateZoomControls();
    updatePanCursor();
  }

  function zoomTo(newZoom, anchorClient = null) {
    if (!currentPage()) return;
    const target = clamp(Number(newZoom) || MIN_ZOOM, MIN_ZOOM, MAX_ZOOM);
    const old = state.zoom;
    if (Math.abs(target - old) < 0.0005) return;
    const factor = target / old;
    if (anchorClient) {
      const m = getStageMetrics();
      const dx = anchorClient.x - m.centerX;
      const dy = anchorClient.y - m.centerY;
      // Keep the page point under the cursor at the same screen position.
      state.panX = dx - (dx - state.panX) * factor;
      state.panY = dy - (dy - state.panY) * factor;
    } else {
      state.panX *= factor;
      state.panY *= factor;
    }
    state.zoom = target;
    if (target <= 1.0005) {
      state.zoom = 1;
      state.panX = 0;
      state.panY = 0;
    } else {
      clampPan();
    }
    applyZoomTransform();
  }

  function onStageWheel(event) {
    if (!currentPage() || state.modalOpen) return;
    event.preventDefault();
    state.pointerInside = true;
    state.cursorPos = { x: event.clientX, y: event.clientY };
    let delta = event.deltaY;
    if (event.deltaMode === 1) delta *= 16;
    else if (event.deltaMode === 2) delta *= els.stageArea.clientHeight;
    const factor = clamp(Math.exp(-delta * 0.0015), 0.5, 2.0);
    zoomTo(state.zoom * factor, { x: event.clientX, y: event.clientY });
  }

  function startPan(event) {
    if (state.zoom <= 1.0005) return false;
    event.preventDefault();
    state.panning = true;
    state.panPointerId = event.pointerId;
    state.panStartX = event.clientX;
    state.panStartY = event.clientY;
    state.panStartPanX = state.panX;
    state.panStartPanY = state.panY;
    try {
      els.stageInner.setPointerCapture(event.pointerId);
    } catch (err) { /* synthetic events have no active pointer */ }
    hideBrushCursor();
    updatePanCursor();
    return true;
  }

  function fitStage() {
    const page = currentPage();
    if (!page || els.stageInner.hidden) {
      updateZoomControls();
      return;
    }
    const area = els.stageArea;
    const cs = window.getComputedStyle(area);
    const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    const availW = area.clientWidth - padX;
    const availH = area.clientHeight - padY;
    if (availW < 40 || availH < 40) return;
    const ratio = (page.width || 1125) / (page.height || 1600);
    let width = availW;
    let height = width / ratio;
    if (height > availH) {
      height = availH;
      width = height * ratio;
    }
    state.fitW = Math.max(40, Math.floor(width));
    state.fitH = Math.max(40, Math.floor(height));
    clampPan();
    applyZoomTransform();
  }

  function drawFullStroke(ctx, stroke, width, height) {
    const points = stroke.points || [];
    if (!points.length) return;
    const lineWidth = Math.max(1, Number(stroke.width || 0.03) * width);
    ctx.globalCompositeOperation = stroke.erase ? 'destination-out' : 'source-over';
    ctx.strokeStyle = MASK_COLOR;
    ctx.fillStyle = MASK_COLOR;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    if (points.length === 1) {
      ctx.beginPath();
      ctx.arc(points[0][0] * width, points[0][1] * height, lineWidth / 2, 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    ctx.beginPath();
    ctx.moveTo(points[0][0] * width, points[0][1] * height);
    for (let i = 1; i < points.length; i += 1) {
      ctx.lineTo(points[i][0] * width, points[i][1] * height);
    }
    ctx.stroke();
  }

  function drawDot(ctx, stroke, width, height) {
    const point = stroke.points[0];
    const lineWidth = Math.max(1, Number(stroke.width || 0.03) * width);
    ctx.save();
    ctx.globalCompositeOperation = stroke.erase ? 'destination-out' : 'source-over';
    ctx.fillStyle = MASK_COLOR;
    ctx.beginPath();
    ctx.arc(point[0] * width, point[1] * height, lineWidth / 2, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawSegment(ctx, stroke, from, to, width, height) {
    const lineWidth = Math.max(1, Number(stroke.width || 0.03) * width);
    ctx.save();
    ctx.globalCompositeOperation = stroke.erase ? 'destination-out' : 'source-over';
    ctx.strokeStyle = MASK_COLOR;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    ctx.moveTo(from[0] * width, from[1] * height);
    ctx.lineTo(to[0] * width, to[1] * height);
    ctx.stroke();
    ctx.restore();
  }

  function renderOverlay() {
    const page = currentPage();
    if (!page) {
      const ctx = els.maskOverlay.getContext('2d');
      ctx.clearRect(0, 0, els.maskOverlay.width, els.maskOverlay.height);
      return;
    }
    if (els.maskOverlay.width !== page.width || els.maskOverlay.height !== page.height) {
      els.maskOverlay.width = page.width || 1125;
      els.maskOverlay.height = page.height || 1600;
    }
    const ctx = els.maskOverlay.getContext('2d');
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.clearRect(0, 0, els.maskOverlay.width, els.maskOverlay.height);
    for (const stroke of state.mask.strokes) {
      drawFullStroke(ctx, stroke, els.maskOverlay.width, els.maskOverlay.height);
    }
    ctx.restore();
  }

  function updateCompare() {
    const x = clamp(state.compareX, 0, 100);
    const hidden = 100 - x;
    els.imgBefore.style.clipPath = `inset(0 ${hidden}% 0 0)`;
    els.compareHandle.style.left = `${x}%`;
  }

  function updateCompareFromEvent(event) {
    const rect = els.stageInner.getBoundingClientRect();
    if (!rect.width) return;
    state.compareX = clamp(((event.clientX - rect.left) / rect.width) * 100, 0, 100);
    updateCompare();
  }

  function updateBrushUI() {
    els.brushValue.textContent = String(state.brushPx);
    const dot = Math.max(6, Math.round(state.brushPx * 0.34));
    els.brushDot.style.width = `${dot}px`;
    els.brushDot.style.height = `${dot}px`;
    els.brushSize.value = String(state.brushPx);
    updateRangeFill(els.brushSize);
    if (state.pointerInside) updateBrushCursorFromState();
  }

  function hideBrushCursor() {
    els.brushCursor.hidden = true;
  }

  function brushDiameterCss() {
    const rect = els.stageInner.getBoundingClientRect();
    const refWidth = state.project?.width || currentPage()?.width || 1125;
    const diameter = state.brushPx * (rect.width / Math.max(1, refWidth));
    return Math.max(6, diameter);
  }

  function updateBrushCursorFromState() {
    if (!canEditMask() || !state.pointerInside || !state.cursorPos || state.tool === 'pan' || state.spacePan || state.panning) {
      hideBrushCursor();
      return;
    }
    const rect = els.stageInner.getBoundingClientRect();
    const x = state.cursorPos.x - rect.left;
    const y = state.cursorPos.y - rect.top;
    if (x < 0 || y < 0 || x > rect.width || y > rect.height) {
      hideBrushCursor();
      return;
    }
    const diameter = brushDiameterCss();
    els.brushCursor.style.width = `${diameter}px`;
    els.brushCursor.style.height = `${diameter}px`;
    els.brushCursor.style.left = `${x}px`;
    els.brushCursor.style.top = `${y}px`;
    els.brushCursor.classList.toggle('eraser', state.tool === 'eraser');
    els.brushCursor.hidden = false;
  }

  function renderStageChrome() {
    const page = currentPage();
    const total = state.pages.length;
    if (!page) {
      els.pageCounter.textContent = '— / —';
      els.pageName.textContent = '—';
    } else {
      els.pageCounter.textContent = `${String(state.currentIndex + 1).padStart(3, '0')} / ${String(total).padStart(3, '0')}`;
      els.pageName.textContent = page.filename;
    }
    syncStageClasses();
  }

  function syncStageClasses() {
    const page = currentPage();
    const view = state.view;
    const active = isJobActive();
    const editable = !!page && view === 'mask' && !active;

    els.stageCard.dataset.view = view;
    els.stageInner.dataset.view = view;
    els.stageInner.classList.toggle('is-locked', !editable);

    if (view === 'compare') {
      els.compareLayer.hidden = false;
      updateCompare();
    } else {
      els.compareLayer.hidden = true;
    }
    els.maskOverlay.hidden = !(view === 'mask' && state.showMask);

    $$('button', els.viewSwitch).forEach((button) => {
      const target = button.dataset.view;
      button.classList.toggle('active', target === view);
      button.disabled = target !== 'mask' && (active || !page || !page.result || !page.result.exists);
    });

    els.toolBrush.classList.toggle('active', state.tool === 'brush');
    els.toolEraser.classList.toggle('active', state.tool === 'eraser');
    els.toolPan.classList.toggle('active', state.tool === 'pan');
    els.stageInner.dataset.tool = state.tool;
    els.toggleMaskBtn.classList.toggle('active', state.showMask);
    els.toggleMaskBtn.innerHTML = `<svg class="icon"><use href="#i-${state.showMask ? 'eye' : 'eye-off'}"></use></svg>`;
    els.toggleMaskBtn.title = state.showMask ? 'Скрыть маску (M)' : 'Показать маску (M)';
    els.brushCursor.classList.toggle('eraser', state.tool === 'eraser');

    const hasEffectiveMask = state.mask.exists || (state.mask.strokes.length > 0 && (state.mask.coverage > 0 || state.dirtyMask || state.saving));
    const showHint = view === 'mask' && editable && !!page && !hasEffectiveMask;
    els.stageHint.hidden = !showHint;

    if (view === 'result' && page && page.result && page.result.exists) {
      const valid = isPageValid(page);
      els.resultBadge.hidden = false;
      els.resultBadge.classList.toggle('stale', !valid);
      els.resultBadge.innerHTML = `${icon(valid ? 'check' : 'info')} ${valid ? 'PNG готов' : 'Результат устарел'}`;
    } else {
      els.resultBadge.hidden = true;
    }

    if (!editable) hideBrushCursor();

    els.downloadPageBtn.hidden = !(page && page.result && page.result.exists);
    updateZoomControls();
    updatePanCursor();
    els.prevPageBtn.disabled = active || !page || state.currentIndex <= 0;
    els.nextPageBtn.disabled = active || !page || state.currentIndex >= state.pages.length - 1;
    updateUndoButtons();
  }

  function updateUndoButtons() {
    const editable = canEditMask();
    els.undoBtn.disabled = !editable || state.undoStack.length === 0;
    els.redoBtn.disabled = !editable || state.redoStack.length === 0;
    els.clearMaskBtn.disabled = !editable || state.mask.strokes.length === 0;
  }

  // ------------------------------------------------------------------ media loading

  function setImageSrc(img, src) {
    if (img.dataset.loadedSrc === src && img.complete && img.naturalWidth > 0) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const cleanup = () => {
        img.removeEventListener('load', onLoad);
        img.removeEventListener('error', onError);
      };
      const onLoad = () => {
        cleanup();
        img.dataset.loadedSrc = src;
        resolve();
      };
      const onError = () => {
        cleanup();
        reject(new Error('Не удалось загрузить изображение.'));
      };
      img.addEventListener('load', onLoad);
      img.addEventListener('error', onError);
      img.src = src;
    });
  }

  function showStageLoading(on) {
    window.clearTimeout(state.loadingTimer);
    state.loadingTimer = null;
    if (on) {
      state.loadingTimer = window.setTimeout(() => {
        if (state.mediaLoading) els.stageLoading.hidden = false;
      }, 150);
    } else {
      els.stageLoading.hidden = true;
    }
  }

  async function loadStageMedia(opts = {}) {
    const page = currentPage();
    if (!page) return;
    const token = ++state.mediaToken;
    const view = state.view;
    const primary = view === 'mask' ? page.url : (page.result?.url || page.url);
    state.mediaLoading = true;
    if (opts.follow) {
      window.clearTimeout(state.loadingTimer);
      els.stageLoading.hidden = true;
    } else {
      showStageLoading(true);
    }
    try {
      await setImageSrc(els.imgBase, primary);
      if (token !== state.mediaToken) return;
      if (view === 'compare') {
        await setImageSrc(els.imgBefore, page.url);
        if (token !== state.mediaToken) return;
      }
      state.mediaLoading = false;
      showStageLoading(false);
      syncStageClasses();
      if (view === 'compare') updateCompare();
      fitStage();
    } catch (err) {
      if (token !== state.mediaToken) return;
      state.mediaLoading = false;
      showStageLoading(false);
      if (view !== 'mask') {
        state.view = 'mask';
        syncStageClasses();
        await loadStageMedia();
      } else {
        toast('Не удалось загрузить изображение страницы.', 'error');
      }
    }
  }

  // ------------------------------------------------------------------ page & view navigation

  async function selectPage(index, opts = {}) {
    if (!state.pages.length) return;
    const target = clamp(Number(index) || 0, 0, state.pages.length - 1);
    const same = target === state.currentIndex;
    if (!same) resetZoom();
    state.currentIndex = target;

    let view = opts.view || state.view;
    if (opts.resetCompare) state.compareX = 50;
    if (view !== 'mask' && (isJobActive() || !currentPage()?.result?.exists)) view = 'mask';
    state.view = view;
    if (!opts.keepCompare && opts.resetCompare) state.compareX = 50;

    els.stageInner.hidden = false;
    els.stageEmpty.hidden = true;

    renderOverlay();
    renderStageChrome();
    updateFilmstrip();
    updateMaskPanels();
    renderSettings();
    updateJobUI();
    fitStage();
    scrollFilmToSelected(!opts.follow);
    window.requestAnimationFrame(fitStage);

    if (opts.forceMedia || !same || opts.view) {
      await loadStageMedia(opts);
    }
  }

  async function applyView(view, opts = {}) {
    const page = currentPage();
    if (!page) return;
    if (opts.resetCompare) state.compareX = 50;
    if (view !== 'mask' && (isJobActive() || !page.result || !page.result.exists)) {
      view = 'mask';
    }
    state.view = view;
    syncStageClasses();
    updateJobUI();
    fitStage();
    await loadStageMedia();
  }

  async function goToPage(index) {
    if (isJobActive() || state.drawing || state.comparing) return;
    if (index < 0 || index >= state.pages.length || index === state.currentIndex) return;
    await selectPage(index);
  }

  // ------------------------------------------------------------------ mask persistence

  function updateAllAfterMask() {
    updateMaskPanels();
    renderHeader();
    renderSidebar();
    renderSettings();
    updateUndoButtons();
    updateJobUI();
    syncStageClasses();
    updateFilmstrip();
  }

  function markMaskChanged({ schedule = true, immediate = false } = {}) {
    if (isJobActive()) return;
    state.dirtyMask = true;
    state.lastSaveError = false;
    state.saveSeq += 1;
    window.clearTimeout(state.saveTimer);
    state.saveTimer = null;
    updateAllAfterMask();
    if (!schedule) return;
    if (immediate) {
      queueMaskSave();
    } else {
      state.saveTimer = window.setTimeout(() => {
        state.saveTimer = null;
        queueMaskSave();
      }, 380);
    }
  }

  function queueMaskSave() {
    state.saveTimer = null;
    if (!state.projectId) return;
    if (state.saving) {
      state.pendingSave = true;
      return;
    }
    persistMask();
  }

  async function persistMask() {
    if (!state.projectId) return;
    window.clearTimeout(state.saveTimer);
    state.saveTimer = null;
    if (state.saving) {
      state.pendingSave = true;
      return state.savingPromise;
    }
    const pid = state.projectId;
    const seq = state.saveSeq;
    state.saving = true;
    state.pendingSave = false;
    const payload = { strokes: clone(state.mask.strokes), settings: { ...state.mask.settings } };
    updateAllAfterMask();

    const run = (async () => {
      try {
        const res = await api(`/api/clean/projects/${pid}/mask`, { method: 'PUT', body: JSON.stringify(payload) });
        if (pid !== state.projectId) return;
        if (seq === state.saveSeq) {
          state.mask.mask_hash = res.mask_hash;
          state.mask.exists = res.exists;
          state.mask.coverage = res.coverage;
          state.mask.stroke_count = res.stroke_count;
          state.mask.updated_at = res.updated_at;
          state.dirtyMask = false;
          state.lastSaveError = false;
        }
      } catch (err) {
        if (pid === state.projectId) {
          state.lastSaveError = true;
          toast(err.message || 'Не удалось сохранить маску.', 'error', 6000);
        }
      }
    })();

    state.savingPromise = run;
    try {
      await run;
    } finally {
      if (pid === state.projectId) {
        state.saving = false;
        state.savingPromise = null;
        updateAllAfterMask();
        if (state.pendingSave || state.saveSeq !== seq) {
          state.pendingSave = false;
          state.saveTimer = window.setTimeout(() => {
            state.saveTimer = null;
            queueMaskSave();
          }, 30);
        }
      } else {
        state.saving = false;
        state.savingPromise = null;
      }
    }
  }

  async function flushMaskSave() {
    window.clearTimeout(state.saveTimer);
    state.saveTimer = null;
    if (state.dirtyMask) state.pendingSave = true;
    let guard = 0;
    while ((state.saving || state.pendingSave) && guard < 30) {
      guard += 1;
      if (!state.saving) {
        await persistMask();
      } else if (state.savingPromise) {
        await state.savingPromise;
      } else {
        await new Promise((resolve) => window.setTimeout(resolve, 35));
      }
    }
    if (state.dirtyMask || state.lastSaveError) {
      throw new Error('Маска не сохранена. Проверьте связь с сервером и попробуйте ещё раз.');
    }
  }

  // ------------------------------------------------------------------ project loading

  function resetMaskState(mask) {
    state.mask = {
      strokes: mask && Array.isArray(mask.strokes) ? mask.strokes : [],
      settings: { ...DEFAULT_SETTINGS, ...((mask && mask.settings) || {}) },
      mask_hash: mask ? mask.mask_hash : null,
      exists: !!(mask && mask.exists),
      coverage: mask ? Number(mask.coverage) || 0 : 0,
      updated_at: mask ? mask.updated_at : null,
    };
    state.baseMaskHash = state.mask.mask_hash;
    state.baseSettings = { ...state.mask.settings };
    state.dirtyMask = false;
    state.lastSaveError = false;
    state.pendingSave = false;
    state.saving = false;
    state.savingPromise = null;
    state.saveSeq = 0;
    window.clearTimeout(state.saveTimer);
    state.saveTimer = null;
    state.undoStack = [];
    state.redoStack = [];
    state.drawing = false;
    state.activeStroke = null;
    state.lastPoint = null;
    state.comparing = false;
  }

  function renderNoProjects(title = 'Пока нет проектов', text = 'Добавьте папку с главой или томом в <code>projects</code> и нажмите кнопку обновления списка слева.') {
    state.projectId = null;
    state.project = null;
    state.pages = [];
    state.currentIndex = 0;
    state.view = 'mask';
    state.job = null;
    resetMaskState(null);
    els.stageInner.hidden = true;
    els.stageEmpty.hidden = false;
    els.emptyTitle.textContent = title;
    els.emptyText.innerHTML = text;
    els.stageHint.hidden = true;
    els.stageLoading.hidden = true;
    els.resultBadge.hidden = true;
    els.filmTrack.innerHTML = '<div class="film-empty">Нет страниц</div>';
    els.filmMeta.textContent = '';
    els.pageCounter.textContent = '— / —';
    els.pageName.textContent = '—';
    state.filmItems = [];
    clearZoomState();
    for (const img of [els.imgBase, els.imgBefore]) {
      img.removeAttribute('src');
      img.dataset.loadedSrc = '';
    }
    renderHeader();
    renderSidebar();
    renderOverlay();
    renderStageChrome();
    renderSettings();
    updateMaskPanels();
    updateJobUI();
  }

  function showNoPagesInProject() {
    els.stageInner.hidden = true;
    els.stageEmpty.hidden = false;
    els.emptyTitle.textContent = 'В проекте нет страниц';
    els.emptyText.innerHTML = 'Добавьте изображения JPG или PNG в папку этой главы и обновите проект.';
    els.stageHint.hidden = true;
    els.stageLoading.hidden = true;
    els.resultBadge.hidden = true;
    els.pageCounter.textContent = '— / —';
    els.pageName.textContent = '—';
    state.filmItems = [];
    clearZoomState();
    renderOverlay();
    syncStageClasses();
  }

  async function selectProject(pid, opts = {}) {
    if (!pid) return;
    if (!opts.skipJobCheck && isJobActive()) {
      toast('Дождитесь окончания обработки или остановите задачу — затем можно будет открыть другой проект.', 'info', 4200);
      return;
    }
    if (state.projectId === pid && state.project && !opts.force) return;

    const token = ++state.loadedProjectToken;
    state.projectId = pid;
    state.project = null;
    state.pages = [];
    state.currentIndex = 0;
    state.view = 'mask';
    state.compareX = 50;
    state.tool = 'brush';
    state.showMask = true;
    state.job = null;
    resetMaskState(null);
    try {
      window.localStorage.setItem('cleanlist.project', pid);
    } catch (err) { /* storage can be unavailable */ }

    renderProjectLoading();
    renderSidebar();
    renderSettings();
    updateMaskPanels();
    updateJobUI();

    try {
      const [project, pagesData, mask] = await Promise.all([
        api(`/api/clean/projects/${pid}`),
        api(`/api/clean/projects/${pid}/pages`),
        api(`/api/clean/projects/${pid}/mask`),
      ]);
      if (token !== state.loadedProjectToken) return;

      state.project = project;
      state.pages = pagesData.pages || [];
      resetMaskState(mask);
      state.currentIndex = 0;

      if (!state.pages.length) {
        buildFilmstrip();
        showNoPagesInProject();
        renderHeader();
        renderSidebar();
        renderSettings();
        updateMaskPanels();
        updateJobUI();
        updateFilmstrip();
        return;
      }

      const first = currentPage();
      state.view = !opts.initialJob && first && first.result && first.result.valid ? 'compare' : 'mask';
      buildFilmstrip();
      renderHeader();
      renderSidebar();
      renderSettings();
      updateMaskPanels();
      await selectPage(0, { view: state.view, forceMedia: true, resetCompare: true });
    } catch (err) {
      if (token !== state.loadedProjectToken) return;
      toast(err.message || 'Не удалось открыть проект.', 'error', 6500);
      state.project = null;
      state.pages = [];
      renderNoProjects('Не удалось открыть проект', 'Обновите список проектов и попробуйте снова. Если ошибка повторится, проверьте файлы главы.');
    }
  }

  async function reloadProjectFromServer({ silent = false } = {}) {
    const pid = state.projectId;
    if (!pid || isJobActive()) return;
    await flushMaskSave().catch(() => {});
    const token = ++state.loadedProjectToken;
    try {
      const [project, pagesData, mask] = await Promise.all([
        api(`/api/clean/projects/${pid}`),
        api(`/api/clean/projects/${pid}/pages`),
        api(`/api/clean/projects/${pid}/mask`),
      ]);
      if (token !== state.loadedProjectToken || pid !== state.projectId) return;
      state.project = project;
      state.pages = pagesData.pages || [];
      const previousView = state.view;
      resetMaskState(mask);
      state.currentIndex = clamp(state.currentIndex, 0, Math.max(0, state.pages.length - 1));
      buildFilmstrip();
      if (!state.pages.length) {
        showNoPagesInProject();
        renderHeader();
        renderSidebar();
        renderSettings();
        updateMaskPanels();
        updateJobUI();
        return;
      }
      const page = currentPage();
      const view = (previousView === 'result' || previousView === 'compare') && page.result && page.result.valid ? previousView : 'mask';
      state.view = view;
      syncStageClasses();
      renderOverlay();
      renderStageChrome();
      updateMaskPanels();
      renderHeader();
      renderSidebar();
      renderSettings();
      updateJobUI();
      await selectPage(state.currentIndex, { view, forceMedia: true, resetCompare: false });
      if (!silent) toast('Проект обновлён: маска и результаты перечитаны с диска.', 'success', 3000);
    } catch (err) {
      if (!silent) toast(err.message || 'Не удалось обновить проект.', 'error');
    }
  }

  // ------------------------------------------------------------------ drawing

  function pointFromEvent(event) {
    const rect = els.stageInner.getBoundingClientRect();
    return [
      clamp((event.clientX - rect.left) / Math.max(1, rect.width), 0, 1),
      clamp((event.clientY - rect.top) / Math.max(1, rect.height), 0, 1),
    ];
  }

  function pushUndoSnapshot() {
    state.undoStack.push(clone(state.mask.strokes));
    if (state.undoStack.length > 40) state.undoStack.shift();
    state.redoStack = [];
    updateUndoButtons();
  }

  function setTool(tool) {
    if (isJobActive()) return;
    if (tool !== 'brush' && tool !== 'eraser' && tool !== 'pan') return;
    state.tool = tool;
    els.toolBrush.classList.toggle('active', tool === 'brush');
    els.toolEraser.classList.toggle('active', tool === 'eraser');
    els.toolPan.classList.toggle('active', tool === 'pan');
    els.stageInner.dataset.tool = tool;
    els.brushCursor.classList.toggle('eraser', tool === 'eraser');
    updatePanCursor();
    updateBrushCursorFromState();
  }

  function adjustBrush(delta) {
    if (isJobActive()) return;
    state.brushPx = clamp(state.brushPx + delta, MIN_BRUSH, MAX_BRUSH);
    updateBrushUI();
  }

  function toggleMaskVisibility() {
    state.showMask = !state.showMask;
    syncStageClasses();
  }

  function undo() {
    if (!canEditMask() || !state.undoStack.length) return;
    state.redoStack.push(clone(state.mask.strokes));
    state.mask.strokes = state.undoStack.pop();
    renderOverlay();
    state.dirtyMask = true;
    markMaskChanged({ immediate: true });
  }

  function redo() {
    if (!canEditMask() || !state.redoStack.length) return;
    state.undoStack.push(clone(state.mask.strokes));
    state.mask.strokes = state.redoStack.pop();
    renderOverlay();
    state.dirtyMask = true;
    markMaskChanged({ immediate: true });
  }

  function clearMask() {
    if (!canEditMask() || !state.mask.strokes.length) return;
    pushUndoSnapshot();
    state.mask.strokes = [];
    renderOverlay();
    markMaskChanged({ immediate: true });
  }

  function releasePointer(pointerId) {
    try {
      if (els.stageInner.hasPointerCapture(pointerId)) els.stageInner.releasePointerCapture(pointerId);
    } catch (err) { /* ignore */ }
  }

  function onStagePointerDown(event) {
    const page = currentPage();
    if (!page) return;
    const isMiddle = event.pointerType === 'mouse' && event.button === 1;
    const panToolActive = state.tool === 'pan' && state.view === 'mask';
    if (isMiddle || state.spacePan || panToolActive) {
      if (state.zoom > 1.0005 && startPan(event)) return;
      if (isMiddle) event.preventDefault();
      return;
    }
    if (event.pointerType === 'mouse' && event.button !== 0) return;

    if (state.view === 'compare') {
      event.preventDefault();
      state.comparing = true;
      try { els.stageInner.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
      updateCompareFromEvent(event);
      return;
    }
    if (state.view !== 'mask' || !canEditMask() || state.tool === 'pan') return;

    event.preventDefault();
    try { els.stageInner.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
    const point = pointFromEvent(event);
    const refWidth = state.project?.width || page.width || 1125;
    const widthNorm = clamp(state.brushPx / refWidth, 0.0005, 0.65);
    pushUndoSnapshot();
    const stroke = { points: [point], width: Number(widthNorm.toFixed(5)), erase: state.tool === 'eraser' };
    state.mask.strokes.push(stroke);
    state.activeStroke = stroke;
    state.lastPoint = point;
    state.drawing = true;
    drawDot(els.maskOverlay.getContext('2d'), stroke, page.width, page.height);
    markMaskChanged({ schedule: false });
    els.stageHint.hidden = true;
    updateBrushCursorFromState();
  }

  function addDrawPoint(event) {
    const stroke = state.activeStroke;
    const page = currentPage();
    if (!stroke || !page) return;
    const point = pointFromEvent(event);
    const prev = state.lastPoint;
    if (!prev) return;
    const dx = (point[0] - prev[0]) * page.width;
    const dy = (point[1] - prev[1]) * page.height;
    if (Math.hypot(dx, dy) < 1.25) return;
    stroke.points.push([Number(point[0].toFixed(5)), Number(point[1].toFixed(5))]);
    drawSegment(els.maskOverlay.getContext('2d'), stroke, prev, point, page.width, page.height);
    state.lastPoint = [Number(point[0].toFixed(5)), Number(point[1].toFixed(5))];
  }

  function onStagePointerMove(event) {
    state.cursorPos = { x: event.clientX, y: event.clientY };
    if (state.panning) {
      event.preventDefault();
      state.panX = state.panStartPanX + (event.clientX - state.panStartX);
      state.panY = state.panStartPanY + (event.clientY - state.panStartY);
      clampPan();
      applyZoomTransform();
      return;
    }
    if (state.view === 'compare') {
      if (state.comparing) {
        event.preventDefault();
        updateCompareFromEvent(event);
      }
      return;
    }
    if (state.drawing) {
      event.preventDefault();
      let events = [event];
      if (typeof event.getCoalescedEvents === 'function') {
        try {
          const coalesced = event.getCoalescedEvents();
          if (coalesced && coalesced.length) events = coalesced;
        } catch (err) { /* ignore */ }
      }
      for (const item of events) addDrawPoint(item);
      updateBrushCursorFromState();
      return;
    }
    updateBrushCursorFromState();
  }

  function onStagePointerUp(event) {
    if (state.panning) {
      state.panning = false;
      state.panPointerId = null;
      releasePointer(event.pointerId);
      applyZoomTransform();
      return;
    }
    if (state.drawing) {
      state.drawing = false;
      state.activeStroke = null;
      state.lastPoint = null;
      releasePointer(event.pointerId);
      if (!isJobActive()) markMaskChanged({ immediate: true });
      return;
    }
    if (state.comparing) {
      state.comparing = false;
      releasePointer(event.pointerId);
    }
  }

  // ------------------------------------------------------------------ jobs

  function describeJobResult(job) {
    if (!job) return;
    if (job.status === 'done') {
      if (job.scope === 'page') {
        if (job.succeeded > 0) toast('Страница очищена. Сравните результат с оригиналом.', 'success');
        else toast(job.error || 'Не удалось обработать страницу.', 'error', 7000);
      } else if (job.failed > 0) {
        toast(`Обработка завершена: ${job.succeeded} из ${job.total} страниц. Не удалось: ${job.failed}.`, 'info', 6500);
      } else {
        toast(`Готово! Очищено ${job.succeeded} ${plural(job.succeeded, 'страница', 'страницы', 'страниц')}.`, 'success', 4500);
      }
    } else if (job.status === 'cancelled') {
      toast(`Обработка остановлена. Успели очистить ${job.succeeded} ${plural(job.succeeded, 'страница', 'страницы', 'страниц')}.`, 'info', 5000);
    } else if (job.status === 'error') {
      toast(job.error || 'Не удалось обработать страницы.', 'error', 7000);
    }
  }

  async function finishJob(job) {
    const jobId = job.id;
    if (state.pollingJobId && state.pollingJobId !== jobId) return;
    state.pollingJobId = null;
    window.clearTimeout(state.jobPollTimer);
    state.jobPollTimer = null;

    if (job.project_id === state.projectId) {
      const processed = Array.isArray(job.done_indices) && job.done_indices.length ? job.done_indices : job.indices;
      const keepIndex = job.current_index != null ? job.current_index : (processed && processed.length ? processed[processed.length - 1] : state.currentIndex);
      try {
        const [projectsData, project, pagesData, maskData] = await Promise.all([
          api('/api/clean/projects'),
          api(`/api/clean/projects/${job.project_id}`),
          api(`/api/clean/projects/${job.project_id}/pages`),
          api(`/api/clean/projects/${job.project_id}/mask`),
        ]);
        if (job.project_id === state.projectId) {
          state.projects = projectsData.projects || state.projects;
          state.project = project;
          state.pages = pagesData.pages || [];
          state.mask.mask_hash = maskData.mask_hash;
          state.mask.exists = maskData.exists;
          state.mask.coverage = maskData.coverage;
          state.mask.updated_at = maskData.updated_at;
          state.baseMaskHash = maskData.mask_hash;
          state.baseSettings = { ...state.mask.settings };
          state.dirtyMask = false;
          state.lastSaveError = false;
          state.job = null;
          const maxIndex = Math.max(0, state.pages.length - 1);
          state.currentIndex = clamp(Math.min(keepIndex, maxIndex), 0, maxIndex);
          buildFilmstrip();
          const page = currentPage();
          let targetView = 'mask';
          if (page && page.result && page.result.exists && (job.status === 'done' || (job.status === 'cancelled' && job.succeeded > 0))) {
            targetView = 'compare';
          }
          state.view = targetView;
          renderHeader();
          renderSidebar();
          renderSettings();
          updateMaskPanels();
          if (!state.pages.length) {
            showNoPagesInProject();
          } else {
            await selectPage(state.currentIndex, { view: targetView, forceMedia: true, resetCompare: true });
            scrollFilmToSelected(false);
          }
        }
      } catch (err) {
        state.job = null;
        toast(err.message || 'Не удалось обновить результаты обработки.', 'error', 6000);
        updateJobUI();
      }
    } else {
      state.job = null;
    }

    if (job.project_id === state.projectId) {
      describeJobResult(job);
      updateJobUI();
      updateFilmstrip();
      syncStageClasses();
      renderSidebar();
    }
  }

  function startJobPolling(jobId) {
    window.clearTimeout(state.jobPollTimer);
    state.pollingJobId = jobId;
    state.jobPollErrors = 0;

    const tick = async () => {
      if (state.pollingJobId !== jobId) return;
      let job;
      try {
        job = await api(`/api/clean/jobs/${jobId}`);
        state.jobPollErrors = 0;
      } catch (err) {
        state.jobPollErrors += 1;
        if (state.jobPollErrors >= 8) {
          state.pollingJobId = null;
          state.job = null;
          toast(err.message || 'Потеряна связь с задачей обработки.', 'error', 7000);
          updateAllAfterMask();
          return;
        }
        state.jobPollTimer = window.setTimeout(tick, 700);
        return;
      }
      if (state.pollingJobId !== jobId) return;
      if (job.project_id !== state.projectId) {
        state.pollingJobId = null;
        return;
      }
      state.job = job;
      if (isJobActive(job)) {
        const current = job.current_index;
        if (current != null && current !== state.currentIndex) {
          await selectPage(current, { view: 'mask', follow: true });
        }
        updateJobUI();
        updateFilmstrip();
        syncStageClasses();
        renderSidebar();
        state.jobPollTimer = window.setTimeout(tick, 320);
      } else {
        await finishJob(job);
      }
    };

    tick();
  }

  async function attachJob(job) {
    if (!job) return;
    state.job = job;
    state.jobPollErrors = 0;
    if (job.project_id !== state.projectId) return;
    state.view = 'mask';
    const targetIndex = job.current_index != null ? job.current_index : (job.scope === 'page' ? job.indices[0] : state.currentIndex);
    if (targetIndex != null && targetIndex !== state.currentIndex) {
      await selectPage(targetIndex, { view: 'mask' });
    } else {
      await applyView('mask');
    }
    renderSidebar();
    updateAllAfterMask();
    updateFilmstrip();
    if (isJobActive(job)) {
      startJobPolling(job.id);
    } else {
      await finishJob(job);
    }
  }

  async function startJob(scope) {
    if (!state.projectId || isJobActive()) return;
    if (!isSystemReady()) {
      const message = state.system && state.system.status === 'error'
        ? `Модель недоступна: ${state.system.error || 'ошибка загрузки'}`
        : 'Модель ещё загружается. Подождите несколько секунд и попробуйте снова.';
      toast(message, 'info', 4500);
      return;
    }
    if (!state.mask.strokes.length) {
      toast('Сначала закрасьте водяной знак кистью — маска пуста.', 'info', 3500);
      return;
    }
    try {
      await flushMaskSave();
      const payload = { scope };
      if (scope === 'page') payload.page_index = state.currentIndex;
      const job = await api(`/api/clean/projects/${state.projectId}/jobs`, { method: 'POST', body: JSON.stringify(payload) });
      await attachJob(job);
    } catch (err) {
      toast(err.message || 'Не удалось запустить обработку.', 'error', 6500);
      updateAllAfterMask();
    }
  }

  async function cancelJob() {
    const job = state.job;
    if (!job || !isJobActive(job)) return;
    try {
      const updated = await api(`/api/clean/jobs/${job.id}/cancel`, { method: 'POST' });
      state.job = updated;
      updateJobUI();
      updateFilmstrip();
    } catch (err) {
      toast(err.message || 'Не удалось остановить задачу.', 'error');
    }
  }

  // ------------------------------------------------------------------ actions

  async function resetResults() {
    if (!state.projectId || !state.project || isJobActive()) return;
    const count = existingResultsCount();
    if (count <= 0) return;
    const ok = await confirmDialog({
      title: 'Сбросить результаты?',
      text: `Будут удалены все готовые PNG этого проекта (${count} ${plural(count, 'файл', 'файла', 'файлов')}). Маска и настройки сохранятся — страницы можно очистить заново.`,
      confirmLabel: 'Сбросить результаты',
      cancelLabel: 'Оставить',
      danger: true,
    });
    if (!ok) return;
    try {
      await api(`/api/clean/projects/${state.projectId}/results`, { method: 'DELETE' });
    } catch (err) {
      toast(err.message || 'Не удалось сбросить результаты.', 'error');
      return;
    }
    await reloadProjectFromServer({ silent: true });
    state.view = 'mask';
    syncStageClasses();
    updateJobUI();
    toast('Результаты сброшены. Маска сохранена.', 'success', 3500);
  }

  async function openResultsFolder() {
    if (!state.projectId || els.openFolderBtn.disabled) return;
    try {
      const res = await api(`/api/clean/projects/${state.projectId}/open-folder`, { method: 'POST' });
      toast(`Открываю папку с готовыми PNG: ${res.path}`, 'success', 3600);
    } catch (err) {
      toast(err.message || 'Не удалось открыть папку с результатами.', 'error', 6500);
    }
  }

  function downloadCurrentPage() {
    const page = currentPage();
    if (!state.projectId || !page || !page.result || !page.result.exists) return;
    const link = document.createElement('a');
    link.href = `/api/clean/projects/${state.projectId}/pages/${state.currentIndex}/download`;
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
    const name = page.output_filename || `${String(state.currentIndex + 1).padStart(3, '0')}.png`;
    toast(`Скачиваем ${name}`, 'info', 2600);
  }

  async function resetSettings() {
    if (isJobActive() || !state.project) return;
    if (settingsEqual(state.mask.settings, DEFAULT_SETTINGS)) return;
    state.mask.settings = { ...DEFAULT_SETTINGS };
    renderSettings();
    markMaskChanged({ immediate: true });
  }

  async function handleRefreshProjects() {
    if (els.refreshProjects.classList.contains('spinning')) return;
    els.refreshProjects.classList.add('spinning');
    try {
      const wasEmpty = !state.projectId;
      await refreshProjects();
      if (wasEmpty && state.projects.length && !isJobActive()) {
        await selectProject(state.projects[0].id);
      } else if (state.projectId && !state.projects.some((p) => p.id === state.projectId) && !isJobActive()) {
        if (state.projects.length) await selectProject(state.projects[0].id, { force: true });
        else renderNoProjects();
      }
      toast('Список проектов обновлён.', 'success', 2200);
    } finally {
      els.refreshProjects.classList.remove('spinning');
    }
  }

  // ------------------------------------------------------------------ events

  function cacheEls() {
    const ids = [
      'projectCount', 'refreshProjects', 'projectList', 'systemCard', 'sysDot', 'sysName', 'sysSub',
      'projectTitle', 'projectMeta', 'resetResultsBtn', 'openFolderBtn', 'runBtn', 'runBtnLabel', 'runBtnBadge',
      'stageCard', 'pageCounter', 'pageName', 'viewSwitch', 'downloadPageBtn', 'prevPageBtn', 'nextPageBtn', 'stageArea',
      'stageEmpty', 'emptyTitle', 'emptyText', 'stageInner', 'imgBase', 'compareLayer', 'imgBefore', 'compareHandle',
      'maskOverlay', 'brushCursor', 'resultBadge', 'stageHint', 'stageLoading', 'toolbar', 'toolBrush', 'toolEraser', 'toolPan',
      'zoomControl', 'zoomInBtn', 'zoomValueBtn', 'zoomOutBtn', 'zoomFitBtn',
      'undoBtn', 'redoBtn', 'clearMaskBtn', 'brushSize', 'brushDot', 'brushValue', 'toggleMaskBtn', 'filmMeta',
      'filmScroll', 'filmTrack', 'maskSavedChip', 'maskCoverage', 'maskStrokes', 'maskStrokesLabel', 'scopePages',
      'scopePagesWord', 'resetSettingsBtn', 'dilateValue', 'dilateRange', 'contextValue', 'contextRange', 'jobPanel',
      'jobStateChip', 'readyCount', 'readyTotal', 'readyPercent', 'progressBar', 'jobInfo', 'testBtn', 'stopBtn',
      'toastContainer', 'modalRoot',
    ];
    for (const id of ids) {
      els[id] = document.getElementById(id);
      if (!els[id]) console.warn(`Missing element #${id}`);
    }
  }

  function bindEvents() {
    // Sidebar
    els.refreshProjects.addEventListener('click', handleRefreshProjects);
    els.projectList.addEventListener('click', (event) => {
      const card = event.target.closest('.project-card');
      if (!card || card.disabled) return;
      const pid = card.dataset.id;
      if (!pid) return;
      if (pid === state.projectId && state.project) {
        reloadProjectFromServer();
      } else {
        selectProject(pid);
      }
    });

    // Header actions
    els.runBtn.addEventListener('click', () => startJob('all'));
    els.testBtn.addEventListener('click', () => startJob('page'));
    els.stopBtn.addEventListener('click', cancelJob);
    els.openFolderBtn.addEventListener('click', openResultsFolder);
    els.downloadPageBtn.addEventListener('click', downloadCurrentPage);
    els.resetResultsBtn.addEventListener('click', resetResults);

    // View switch
    els.viewSwitch.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-view]');
      if (!button || button.disabled) return;
      applyView(button.dataset.view, { resetCompare: button.dataset.view === 'compare' && state.view !== 'compare' });
    });
    els.prevPageBtn.addEventListener('click', () => goToPage(state.currentIndex - 1));
    els.nextPageBtn.addEventListener('click', () => goToPage(state.currentIndex + 1));

    // Filmstrip
    els.filmTrack.addEventListener('click', (event) => {
      const item = event.target.closest('.film-item');
      if (!item) return;
      if (isJobActive()) {
        toast('Идёт обработка — страницы переключаются автоматически.', 'info', 2200);
        return;
      }
      const index = Number(item.dataset.index);
      if (Number.isFinite(index)) selectPage(index);
    });

    // Toolbar
    els.toolBrush.addEventListener('click', () => setTool('brush'));
    els.toolEraser.addEventListener('click', () => setTool('eraser'));
    els.toolPan.addEventListener('click', () => setTool('pan'));
    els.zoomInBtn.addEventListener('click', () => zoomTo(state.zoom * ZOOM_STEP));
    els.zoomOutBtn.addEventListener('click', () => zoomTo(state.zoom / ZOOM_STEP));
    els.zoomValueBtn.addEventListener('click', resetZoom);
    els.zoomFitBtn.addEventListener('click', resetZoom);
    els.stageArea.addEventListener('wheel', onStageWheel, { passive: false });
    // Mouse clicks on stage buttons should not leave focus there (otherwise Space
    // would re-trigger the button instead of activating the temporary hand tool).
    els.stageCard.addEventListener('click', (event) => {
      const button = event.target.closest && event.target.closest('button');
      if (button && button.closest('.toolbar, .zoom-control')) button.blur();
    });
    els.undoBtn.addEventListener('click', undo);
    els.redoBtn.addEventListener('click', redo);
    els.clearMaskBtn.addEventListener('click', clearMask);
    els.toggleMaskBtn.addEventListener('click', toggleMaskVisibility);
    els.brushSize.addEventListener('input', () => {
      state.brushPx = clamp(Number(els.brushSize.value) || 26, MIN_BRUSH, MAX_BRUSH);
      updateBrushUI();
    });

    // Settings
    els.dilateRange.addEventListener('input', () => {
      if (isJobActive() || !state.project) return;
      state.mask.settings.dilate = clamp(Number(els.dilateRange.value) || 0, 0, 24);
      renderSettings();
      markMaskChanged({ schedule: true });
    });
    els.dilateRange.addEventListener('change', () => {
      if (isJobActive() || !state.project) return;
      window.clearTimeout(state.saveTimer);
      markMaskChanged({ immediate: true });
    });
    els.contextRange.addEventListener('input', () => {
      if (isJobActive() || !state.project) return;
      state.mask.settings.context = clamp(Number(els.contextRange.value) || 128, 32, 384);
      renderSettings();
      markMaskChanged({ schedule: true });
    });
    els.contextRange.addEventListener('change', () => {
      if (isJobActive() || !state.project) return;
      window.clearTimeout(state.saveTimer);
      markMaskChanged({ immediate: true });
    });
    els.resetSettingsBtn.addEventListener('click', resetSettings);

    // Stage pointer interaction
    els.stageInner.addEventListener('pointerdown', onStagePointerDown);
    els.stageInner.addEventListener('pointermove', onStagePointerMove);
    els.stageInner.addEventListener('pointerup', onStagePointerUp);
    els.stageInner.addEventListener('pointercancel', onStagePointerUp);
    els.stageInner.addEventListener('pointerenter', (event) => {
      state.pointerInside = true;
      state.cursorPos = { x: event.clientX, y: event.clientY };
      updateBrushCursorFromState();
    });
    els.stageInner.addEventListener('pointerleave', () => {
      state.pointerInside = false;
      hideBrushCursor();
    });
    els.stageInner.addEventListener('contextmenu', (event) => {
      if (state.view === 'mask') event.preventDefault();
    });

    // Keyboard
    window.addEventListener('keydown', onGlobalKeyDown);
    window.addEventListener('keyup', (event) => {
      if (event.code === 'Space' && state.spacePan) {
        state.spacePan = false;
        updatePanCursor();
        updateBrushCursorFromState();
      }
    });

    // Resize
    if (typeof ResizeObserver === 'function') {
      const observer = new ResizeObserver(() => {
        fitStage();
        updateBrushCursorFromState();
      });
      observer.observe(els.stageArea);
    }
    window.addEventListener('resize', () => {
      fitStage();
      updateBrushCursorFromState();
    });

    // Never leave a page while a pointer interaction is active.
    window.addEventListener('blur', () => {
      if (state.drawing) {
        state.drawing = false;
        state.activeStroke = null;
        state.lastPoint = null;
        markMaskChanged({ immediate: true });
      }
      state.comparing = false;
      state.panning = false;
      state.spacePan = false;
      state.pointerInside = false;
      hideBrushCursor();
      updatePanCursor();
    });
  }

  function onGlobalKeyDown(event) {
    if (state.modalOpen) return;
    const key = event.key;
    const lower = key.toLowerCase();
    if (event.ctrlKey || event.metaKey) {
      if (lower === 'z') {
        event.preventDefault();
        if (event.shiftKey) redo();
        else undo();
      } else if (lower === 'y') {
        event.preventDefault();
        redo();
      }
      return;
    }
    const target = event.target;
    const tag = target && target.tagName ? target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || (target && target.isContentEditable)) return;
    if (event.altKey) return;

    if (event.code === 'Space') {
      if (tag === 'button' || tag === 'a') return; // keep native keyboard activation
      if (currentPage()) {
        event.preventDefault();
        if (!state.spacePan) {
          state.spacePan = true;
          updatePanCursor();
          updateBrushCursorFromState();
        }
      }
      return;
    }

    const code = event.code;
    if (lower === 'b' || code === 'KeyB') {
      event.preventDefault();
      setTool('brush');
    } else if (lower === 'e' || code === 'KeyE') {
      event.preventDefault();
      setTool('eraser');
    } else if (lower === 'h' || code === 'KeyH') {
      event.preventDefault();
      setTool('pan');
    } else if (lower === 'm' || code === 'KeyM') {
      event.preventDefault();
      toggleMaskVisibility();
    } else if (key === '[' || code === 'BracketLeft') {
      event.preventDefault();
      adjustBrush(-2);
    } else if (key === ']' || code === 'BracketRight') {
      event.preventDefault();
      adjustBrush(2);
    } else if (key === '+' || key === '=' || code === 'Equal' || code === 'NumpadAdd') {
      event.preventDefault();
      zoomTo(state.zoom * ZOOM_STEP);
    } else if (key === '-' || key === '_' || code === 'Minus' || code === 'NumpadSubtract') {
      event.preventDefault();
      zoomTo(state.zoom / ZOOM_STEP);
    } else if (key === '0' || code === 'Digit0' || code === 'Numpad0') {
      event.preventDefault();
      resetZoom();
    } else if (key === 'ArrowLeft') {
      event.preventDefault();
      goToPage(state.currentIndex - 1);
    } else if (key === 'ArrowRight') {
      event.preventDefault();
      goToPage(state.currentIndex + 1);
    }
  }

  // ------------------------------------------------------------------ init

  async function init() {
    cacheEls();
    bindEvents();
    updateBrushUI();
    updateRangeFill(els.dilateRange);
    updateRangeFill(els.contextRange);
    renderSystem();
    renderNoProjects('Загрузка…', 'Читаем папку <code>projects</code>…');

    const currentJobPromise = api('/api/clean/jobs/current').catch(() => ({ job: null }));
    loadSystem();
    await refreshProjects({ silent: true });

    let activeJob = null;
    try {
      const current = await currentJobPromise;
      if (current && current.job && current.job.active) activeJob = current.job;
    } catch (err) { /* ignore */ }

    let savedPid = null;
    try { savedPid = window.localStorage.getItem('cleanlist.project'); } catch (err) { /* ignore */ }
    let requestedPid = null;
    try { requestedPid = new URLSearchParams(window.location.search).get('project'); } catch (err) { /* ignore */ }

    if (!state.projects.length) {
      renderNoProjects();
      return;
    }

    const hasProject = (candidate) => Boolean(candidate) && state.projects.some((p) => p.id === candidate);
    let pid = [activeJob ? activeJob.project_id : null, requestedPid, savedPid].find(hasProject);
    if (!pid) pid = state.projects[0].id;

    await selectProject(pid, { skipJobCheck: true, initialJob: activeJob, force: true });
    if (activeJob && state.projectId === activeJob.project_id) {
      await attachJob(activeJob);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
