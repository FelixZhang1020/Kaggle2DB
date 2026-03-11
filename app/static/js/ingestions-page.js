(function () {
  const form = document.getElementById('ingestion-form');
  const messageEl = document.getElementById('ingestion-message');
  const runsTableBody = document.querySelector('#runs-table tbody');
  const datasetRefInput = document.getElementById('dataset_ref');
  const targetSchemaInput = document.getElementById('target_schema');
  const modeSelect = document.getElementById('ingestion_mode');
  const sampleOptionsEl = document.getElementById('sample-options');
  const sampleRowsInput = document.getElementById('sample_rows');
  const sampleSeedInput = document.getElementById('sample_seed');

  if (
    !form ||
    !messageEl ||
    !runsTableBody ||
    !datasetRefInput ||
    !targetSchemaInput ||
    !modeSelect ||
    !sampleOptionsEl ||
    !sampleRowsInput ||
    !sampleSeedInput
  ) {
    return;
  }

  const { fetchJSON, fmtDate, escapeHtml, statusBadge } = window.K2D;
  let lastAutoSchema = '';
  let pollTimer = null;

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

    const message = progress.message || progress.phase || run.status || '-';
    const processedFiles = Number(progress.processed_files);
    const totalFiles = Number(progress.total_files);
    const fileHint =
      Number.isFinite(processedFiles) && Number.isFinite(totalFiles) && totalFiles > 0
        ? `${processedFiles}/${totalFiles} files`
        : '';
    const elapsed = run.started_at && !run.completed_at ? formatElapsed(run.started_at) : '';
    const rowStatusClass = String(run.status || '').toLowerCase();
    const activeClass = rowStatusClass === 'running' || rowStatusClass === 'queued' ? 'active' : '';

    return `
      <div class="progress-cell ${escapeHtml(phaseRaw)}">
        <div class="progress-top">
          <span class="phase-badge ${escapeHtml(rowStatusClass)}">${escapeHtml(phaseLabel)}</span>
          <span class="progress-percent">${percent}%</span>
        </div>
        <div class="progress-message" title="${escapeHtml(message)}">${escapeHtml(message)}</div>
        <div class="progress-track ${activeClass}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}">
          <span class="progress-fill ${escapeHtml(run.status)}" style="width: ${percent}%"></span>
        </div>
        <div class="progress-meta muted">
          ${fileHint ? escapeHtml(fileHint) : ''}
          ${fileHint && elapsed ? ' · ' : ''}
          ${elapsed ? `elapsed ${escapeHtml(elapsed)}` : ''}
        </div>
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
          <td>${run.id}</td>
          <td>${escapeHtml(run.source || '-')}</td>
          <td>${escapeHtml(run.ingestion_mode || 'sample')}</td>
          <td><code>${escapeHtml(run.target_schema || '-')}</code></td>
          <td title="${escapeHtml(run.dataset_ref)}">${escapeHtml(run.dataset_ref)}</td>
          <td>${statusBadge(escapeHtml(run.status))}</td>
          <td>${renderProgress(run)}</td>
          <td>${fmtDate(run.created_at)}</td>
          <td title="${escapeHtml(run.error_message || '')}">${escapeHtml(run.error_message || '-')}</td>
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
    const isSampleMode = modeSelect.value === 'sample';
    sampleOptionsEl.style.display = isSampleMode ? 'grid' : 'none';
    sampleRowsInput.required = isSampleMode;
    sampleRowsInput.disabled = !isSampleMode;
    sampleSeedInput.disabled = !isSampleMode;
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const formData = new FormData(form);
    const ingestionMode = String(formData.get('ingestion_mode') || 'sample').toLowerCase();
    const basePayload = {
      dataset_ref: formData.get('dataset_ref'),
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
      messageEl.textContent = 'Sample rows is required in sample mode.';
      messageEl.style.color = '#c0392b';
      return;
    }

    messageEl.textContent = 'Submitting ingestion job...';
    messageEl.style.color = '#636a73';

    try {
      const run = await fetchJSON('/api/ingestions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(basePayload),
      });
      messageEl.textContent = `Queued run #${run.id}.`;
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
          basePayload.ingestion_mode === 'sample' ? `Requested sample rows: ${basePayload.sample_rows}` : 'Requested sample rows: full dataset',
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

  modeSelect.addEventListener('change', syncModeUI);
  datasetRefInput.addEventListener('paste', () => {
    setTimeout(maybeAutoFillSchema, 0);
  });
  datasetRefInput.addEventListener('change', maybeAutoFillSchema);
  datasetRefInput.addEventListener('blur', maybeAutoFillSchema);
  syncModeUI();
  maybeAutoFillSchema();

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
