(function () {
  const form = document.getElementById('ingestion-form');
  const messageEl = document.getElementById('ingestion-message');
  const runsTableBody = document.querySelector('#runs-table tbody');
  const datasetRefInput = document.getElementById('dataset_ref');
  const targetSchemaInput = document.getElementById('target_schema');
  const modeInput = document.getElementById('ingestion_mode');
  const modeToggle = document.getElementById('mode-toggle');
  const modeSelect = modeInput; // alias for existing references
  const sampleOptionsEl = document.getElementById('sample-options');
  const sampleRowsInput = document.getElementById('sample_rows');
  const sampleSeedInput = document.getElementById('sample_seed');
  const loadFilesBtn = document.getElementById('load-dataset-files');
  const selectAllFilesBtn = document.getElementById('select-all-files');
  const selectCsvFilesBtn = document.getElementById('select-csv-files');
  const datasetFilesListEl = document.getElementById('dataset-files-list');
  const fileLoadMessageEl = document.getElementById('file-load-message');

  if (
    !form ||
    !messageEl ||
    !runsTableBody ||
    !datasetRefInput ||
    !targetSchemaInput ||
    !modeInput ||
    !modeToggle ||
    !sampleOptionsEl ||
    !sampleRowsInput ||
    !sampleSeedInput ||
    !loadFilesBtn ||
    !selectAllFilesBtn ||
    !selectCsvFilesBtn ||
    !datasetFilesListEl ||
    !fileLoadMessageEl
  ) {
    return;
  }

  const { fetchJSON, fmtDate, escapeHtml, statusBadge, numberFmt } = window.K2D;
  let lastAutoSchema = '';
  let pollTimer = null;
  let loadedDatasetRef = '';
  let loadedFiles = [];

  function sanitizeSchemaName(value) {
    let normalized = String(value || '')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_]+/g, '_')
      .replace(/_+/g, '_')
      .replace(/^_+|_+$/g, '');

    if (!normalized) return '';
    if (!/^[a-z_]/.test(normalized)) {
      normalized = `s_${normalized}`;
    }
    return normalized.slice(0, 63);
  }

  function extractDatasetName(datasetRef) {
    const ref = String(datasetRef || '').trim();
    if (!ref) return '';

    if (/^https?:\/\//i.test(ref)) {
      try {
        const parsed = new URL(ref);
        const segments = parsed.pathname.split('/').filter(Boolean);
        const idx = segments.findIndex((seg) => seg === 'datasets');
        if (idx >= 0 && segments[idx + 2]) {
          return segments[idx + 2];
        }
      } catch (_) {
        return '';
      }
      return '';
    }

    const parts = ref.split('/').filter(Boolean);
    if (parts.length === 2) {
      return parts[1];
    }
    return '';
  }

  function normalizeDatasetRef(value) {
    return String(value || '').trim();
  }

  function maybeAutoFillSchema() {
    const datasetName = extractDatasetName(datasetRefInput.value);
    const candidate = sanitizeSchemaName(datasetName);
    if (!candidate) return;

    const current = String(targetSchemaInput.value || '').trim();
    const canOverride = current === '' || current === lastAutoSchema;
    if (!canOverride) return;

    targetSchemaInput.value = candidate;
    lastAutoSchema = candidate;
  }

  function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) return '-';
    if (value < 1024) return `${value} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let next = value / 1024;
    let idx = 0;
    while (next >= 1024 && idx < units.length - 1) {
      next /= 1024;
      idx += 1;
    }
    return `${next.toFixed(next >= 10 ? 0 : 1)} ${units[idx]}`;
  }

  function getSelectedFiles() {
    return Array.from(datasetFilesListEl.querySelectorAll('input[type="checkbox"][data-file-name]:checked')).map(
      (checkbox) => checkbox.getAttribute('data-file-name')
    );
  }

  function renderLoadedFiles() {
    if (!loadedFiles.length) {
      datasetFilesListEl.innerHTML = '<p class="muted">No files found in this dataset.</p>';
      selectAllFilesBtn.disabled = true;
      selectCsvFilesBtn.disabled = true;
      return;
    }

    datasetFilesListEl.innerHTML = loadedFiles
      .map((file, idx) => {
        const name = String(file.name || '');
        const size = formatBytes(file.total_bytes);
        const created = file.creation_date || '-';
        return `<label class="dataset-file-item">
          <input type="checkbox" data-file-name="${escapeHtml(name)}" checked />
          <span class="dataset-file-name">${escapeHtml(name)}</span>
          <span class="dataset-file-meta">${escapeHtml(size)} · ${escapeHtml(created)}</span>
        </label>`;
      })
      .join('');

    selectAllFilesBtn.disabled = false;
    selectCsvFilesBtn.disabled = false;
  }

  function resetFileSelection(note) {
    loadedDatasetRef = '';
    loadedFiles = [];
    selectAllFilesBtn.disabled = true;
    selectCsvFilesBtn.disabled = true;
    datasetFilesListEl.innerHTML = `<p class="muted">${escapeHtml(note || 'Load files to choose specific resources.')}</p>`;
    fileLoadMessageEl.textContent = '';
  }

  async function loadDatasetFiles() {
    const datasetRef = normalizeDatasetRef(datasetRefInput.value);
    if (!datasetRef) {
      fileLoadMessageEl.textContent = 'Enter Kaggle URL/slug first.';
      fileLoadMessageEl.style.color = '#c0392b';
      return;
    }

    fileLoadMessageEl.textContent = 'Loading dataset files from Kaggle...';
    fileLoadMessageEl.style.color = '#636a73';
    datasetFilesListEl.innerHTML = '<p class="muted">Loading files...</p>';
    loadFilesBtn.disabled = true;
    loadFilesBtn.textContent = 'Loading...';

    try {
      const payload = await fetchJSON(`/api/kaggle/files?dataset_ref=${encodeURIComponent(datasetRef)}`);
      loadedDatasetRef = datasetRef;
      loadedFiles = Array.isArray(payload?.files) ? payload.files : [];
      renderLoadedFiles();
      fileLoadMessageEl.textContent = `Loaded ${numberFmt(loadedFiles.length)} files from ${payload.slug}.`;
      fileLoadMessageEl.style.color = '#22a45d';
    } catch (err) {
      resetFileSelection('Load files to choose specific resources.');
      fileLoadMessageEl.textContent = `Failed to load files: ${err.message}`;
      fileLoadMessageEl.style.color = '#c0392b';
    } finally {
      loadFilesBtn.disabled = false;
      loadFilesBtn.textContent = 'Load Files';
    }
  }

  function selectFilesByPredicate(predicate) {
    const checkboxes = datasetFilesListEl.querySelectorAll('input[type="checkbox"][data-file-name]');
    checkboxes.forEach((checkbox) => {
      const name = checkbox.getAttribute('data-file-name') || '';
      checkbox.checked = predicate(name);
    });
  }

  function extractSlug(ref) {
    const str = String(ref || '');
    if (/^https?:\/\//i.test(str)) {
      try {
        const parts = new URL(str).pathname.split('/').filter(Boolean);
        const idx = parts.findIndex((s) => s === 'datasets');
        if (idx >= 0 && parts[idx + 1] && parts[idx + 2]) {
          return parts[idx + 1] + '/' + parts[idx + 2];
        }
      } catch (_) { /* noop */ }
    }
    return str;
  }

  function renderProgress(run) {
    const progress = run?.details?.progress || {};
    const phaseRaw = String(progress.phase || run.status || 'queued').toLowerCase();
    const phaseLabelMap = {
      queued: 'Queued',
      prepare: 'Preparing',
      download: 'Downloading',
      ingest: 'Ingesting',
      profiling: 'Profiling',
      running: 'Running',
      completed: 'Completed',
      failed: 'Failed',
    };
    const phaseLabel = phaseLabelMap[phaseRaw] || phaseRaw;
    const rawPercent = Number(progress.percent);
    let percent = Number.isFinite(rawPercent) ? rawPercent : null;
    if (percent === null) {
      if (run.status === 'completed') percent = 100;
      else if (run.status === 'queued') percent = 0;
      else percent = 0;
    }
    percent = Math.max(0, Math.min(100, Math.round(percent)));

    const processedFiles = Number(progress.processed_files);
    const totalFiles = Number(progress.total_files);
    const fileHint =
      Number.isFinite(processedFiles) && Number.isFinite(totalFiles) && totalFiles > 0
        ? `${processedFiles}/${totalFiles} files`
        : '';
    const progressMsg = !fileHint && progress.message ? String(progress.message) : '';

    const downloadedBytes = Number(progress.downloaded_bytes);
    const totalBytesVal = Number(progress.total_bytes);
    const downloadSpeed = Number(progress.download_speed);
    let sizeHint = '';
    if (Number.isFinite(totalBytesVal) && totalBytesVal > 0) {
      const dlSize = Number.isFinite(downloadedBytes) ? formatBytes(downloadedBytes) : '0 B';
      sizeHint = `${dlSize} / ${formatBytes(totalBytesVal)}`;
    }
    const speedHint = Number.isFinite(downloadSpeed) && downloadSpeed > 0
      ? `${formatBytes(downloadSpeed)}/s`
      : '';

    const elapsed = run.started_at && !run.completed_at ? formatElapsed(run.started_at) : '';
    const rowStatusClass = String(run.status || '').toLowerCase();
    const activeClass = rowStatusClass === 'running' || rowStatusClass === 'queued' ? 'active' : '';

    const errorMsg = run.error_message && rowStatusClass === 'failed'
      ? `<div class="progress-error" title="${escapeHtml(run.error_message)}">${escapeHtml(run.error_message)}</div>`
      : '';

    const metaParts = [fileHint || progressMsg, sizeHint, speedHint, elapsed ? `${escapeHtml(elapsed)}` : ''].filter(Boolean);

    const isActive = rowStatusClass === 'running' || rowStatusClass === 'queued';
    const cancelBtn = isActive
      ? `<button class="ghost danger cancel-btn" data-action="cancel-run" data-run-id="${run.id}">Stop</button>`
      : '';

    return `
      <div class="progress-cell ${escapeHtml(phaseRaw)}">
        <div class="progress-top">
          <span class="phase-badge ${escapeHtml(rowStatusClass)}">${escapeHtml(phaseLabel)}</span>
          <span class="progress-percent">${cancelBtn}${percent}%</span>
        </div>
        <div class="progress-track ${activeClass}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}">
          <span class="progress-fill ${escapeHtml(run.status)}" style="width: ${percent}%"></span>
        </div>
        ${errorMsg}
        ${metaParts.length ? `<div class="progress-meta muted">${metaParts.join(' · ')}</div>` : ''}
      </div>
    `;
  }

  function formatElapsed(startedAt) {
    const started = new Date(startedAt);
    if (Number.isNaN(started.getTime())) return '';
    const elapsedSec = Math.max(0, Math.floor((Date.now() - started.getTime()) / 1000));
    const min = Math.floor(elapsedSec / 60);
    const sec = elapsedSec % 60;
    if (min === 0) return `${sec}s`;
    if (min < 60) return `${min}m ${sec}s`;
    const hr = Math.floor(min / 60);
    const remMin = min % 60;
    return `${hr}h ${remMin}m`;
  }

  async function refreshRuns() {
    const rows = await fetchJSON('/api/runs?limit=50');
    runsTableBody.innerHTML = rows
      .map(
        (run) => `<tr>
          <td title="${escapeHtml(run.dataset_ref)}">${escapeHtml(extractSlug(run.dataset_ref))}</td>
          <td>${run.dataset_id ? `<a href="/explorer?dataset_id=${run.dataset_id}" class="schema-link"><code>${escapeHtml(run.target_schema || '-')}</code></a>` : `<code>${escapeHtml(run.target_schema || '-')}</code>`}</td>
          <td>${escapeHtml(run.ingestion_mode || 'sample')}</td>
          <td>${renderProgress(run)}</td>
          <td>${fmtDate(run.created_at)}</td>
        </tr>`
      )
      .join('');
    return rows.some((run) => ['queued', 'running'].includes(String(run.status || '').toLowerCase()));
  }

  function scheduleRunsPolling(delayMs) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      try {
        const hasActive = await refreshRuns();
        scheduleRunsPolling(hasActive ? 1500 : 7000);
      } catch (_) {
        scheduleRunsPolling(4000);
      }
    }, delayMs);
  }

  function syncModeUI() {
    const currentMode = modeInput.value;
    const isSampleMode = currentMode === 'sample';
    sampleOptionsEl.style.display = isSampleMode ? 'grid' : 'none';
    sampleRowsInput.required = isSampleMode;
    sampleRowsInput.disabled = !isSampleMode;
    sampleSeedInput.disabled = !isSampleMode;

    const track = modeToggle.querySelector('.mode-toggle-track');
    if (track) track.setAttribute('data-state', currentMode);
    modeToggle.querySelectorAll('.mode-toggle-label').forEach((lbl) => {
      lbl.classList.toggle('active', lbl.getAttribute('data-for') === currentMode);
    });
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const formData = new FormData(form);
    const ingestionMode = String(formData.get('ingestion_mode') || 'sample').toLowerCase();
    const datasetRef = normalizeDatasetRef(formData.get('dataset_ref'));
    const basePayload = {
      dataset_ref: datasetRef,
      target_schema: String(formData.get('target_schema') || '').trim().toLowerCase(),
      ingestion_mode: ingestionMode,
      sample_seed: Number(formData.get('sample_seed') || 42),
    };

    if (ingestionMode === 'sample') {
      basePayload.sample_rows = Number(formData.get('sample_rows'));
    }

    if (!basePayload.target_schema) {
      messageEl.textContent = 'Target schema is required.';
      messageEl.style.color = '#c0392b';
      return;
    }

    if (ingestionMode === 'sample' && (!Number.isFinite(basePayload.sample_rows) || basePayload.sample_rows <= 0)) {
      messageEl.textContent = 'Sample rows per file is required in sample mode.';
      messageEl.style.color = '#c0392b';
      return;
    }

    if (loadedDatasetRef && loadedDatasetRef !== datasetRef) {
      messageEl.textContent = 'Dataset reference changed. Please click "Load Files" again before submitting.';
      messageEl.style.color = '#c0392b';
      return;
    }

    const selectedFiles = loadedDatasetRef ? getSelectedFiles() : [];
    if (loadedDatasetRef && !selectedFiles.length) {
      messageEl.textContent = 'Select at least one file or clear selection by not loading files.';
      messageEl.style.color = '#c0392b';
      return;
    }
    if (loadedDatasetRef) {
      basePayload.selected_files = selectedFiles;
    }

    messageEl.textContent = 'Submitting ingestion job...';
    messageEl.style.color = '#636a73';

    try {
      const run = await fetchJSON('/api/ingestions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(basePayload),
      });
      if (ingestionMode === 'sample') {
        messageEl.textContent = `Queued run #${run.id}. Sampling up to ${numberFmt(basePayload.sample_rows)} rows per selected file.`;
      } else {
        messageEl.textContent = `Queued run #${run.id}.`;
      }
      messageEl.style.color = '#22a45d';
      await refreshRuns();
    } catch (err) {
      const conflict = err.status === 409 && err.data?.detail?.code === 'dataset_exists';
      if (conflict) {
        const existing = err.data.detail.dataset || {};
        const summary = [
          'Dataset already exists in database.',
          `Slug: ${existing.slug || '-'}`,
          `Last synced: ${existing.last_synced_at ? fmtDate(existing.last_synced_at) : '-'}`,
          `Requested mode: ${basePayload.ingestion_mode || 'sample'}`,
          basePayload.ingestion_mode === 'sample'
            ? `Requested sample rows per file: ${basePayload.sample_rows}`
            : 'Requested sample rows: full dataset',
          basePayload.selected_files?.length
            ? `Selected files: ${basePayload.selected_files.length}`
            : 'Selected files: all',
          '',
          'Do you want to run an update ingestion now?',
        ].join('\n');

        const confirmed = window.confirm(summary);
        if (!confirmed) {
          messageEl.textContent = 'Update cancelled. Existing dataset was not re-ingested.';
          messageEl.style.color = '#cf8f00';
          return;
        }

        try {
          const run = await fetchJSON('/api/ingestions', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ...basePayload, force_update: true }),
          });
          messageEl.textContent = `Update queued for existing dataset (run #${run.id}).`;
          messageEl.style.color = '#22a45d';
          await refreshRuns();
          return;
        } catch (updateErr) {
          messageEl.textContent = `Update failed: ${updateErr.message}`;
          messageEl.style.color = '#c0392b';
          return;
        }
      }

      messageEl.textContent = `Failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  });

  const refreshButton = document.querySelector('[data-action="refresh-runs"]');
  if (refreshButton) {
    refreshButton.addEventListener('click', async () => {
      try {
        const hasActive = await refreshRuns();
        scheduleRunsPolling(hasActive ? 1500 : 7000);
      } catch (_) {
        scheduleRunsPolling(4000);
      }
    });
  }

  const clearButton = document.querySelector('[data-action="clear-runs"]');
  if (clearButton) {
    clearButton.addEventListener('click', async () => {
      if (!window.confirm('Delete all ingestion run logs? This cannot be undone.')) return;
      try {
        await fetchJSON('/api/runs', { method: 'DELETE' });
        await refreshRuns();
      } catch (err) {
        messageEl.textContent = `Clear failed: ${err.message}`;
        messageEl.style.color = '#c0392b';
      }
    });
  }

  runsTableBody.addEventListener('click', async (event) => {
    const target = event.target.closest('[data-action="cancel-run"]');
    if (!target) return;
    const runId = target.getAttribute('data-run-id');
    if (!runId) return;
    target.disabled = true;
    target.textContent = 'Stopping...';
    try {
      await fetchJSON(`/api/runs/${runId}/cancel`, { method: 'POST' });
    } catch (err) {
      messageEl.textContent = `Cancel failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  });

  loadFilesBtn.addEventListener('click', () => {
    loadDatasetFiles().catch((err) => {
      messageEl.textContent = `Failed to load files: ${err.message}`;
      messageEl.style.color = '#c0392b';
    });
  });

  selectAllFilesBtn.addEventListener('click', () => {
    selectFilesByPredicate(() => true);
  });

  selectCsvFilesBtn.addEventListener('click', () => {
    selectFilesByPredicate((name) => String(name).toLowerCase().endsWith('.csv'));
  });

  datasetRefInput.addEventListener('input', () => {
    const current = normalizeDatasetRef(datasetRefInput.value);
    if (!loadedDatasetRef || current === loadedDatasetRef) return;
    resetFileSelection('Dataset changed. Click "Load Files" to refresh selectable files.');
  });
  datasetRefInput.addEventListener('paste', () => {
    setTimeout(maybeAutoFillSchema, 0);
  });
  datasetRefInput.addEventListener('change', maybeAutoFillSchema);
  datasetRefInput.addEventListener('blur', maybeAutoFillSchema);
  modeToggle.addEventListener('click', function (e) {
    var label = e.target.closest('.mode-toggle-label');
    if (label) {
      modeInput.value = label.getAttribute('data-for');
      syncModeUI();
      return;
    }
    if (e.target.closest('.mode-toggle-track')) {
      modeInput.value = modeInput.value === 'sample' ? 'full' : 'sample';
      syncModeUI();
    }
  });

  syncModeUI();
  maybeAutoFillSchema();
  resetFileSelection('Load files to choose specific resources.');

  refreshRuns()
    .then((hasActive) => {
      scheduleRunsPolling(hasActive ? 1500 : 7000);
    })
    .catch((err) => {
      messageEl.textContent = `Init failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
      scheduleRunsPolling(4000);
    });
})();
