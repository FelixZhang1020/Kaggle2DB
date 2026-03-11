(function () {
  const datasetSelect = document.getElementById('dataset-select');
  const detailContainer = document.getElementById('dataset-detail');
  const messageEl = document.getElementById('explorer-message');
  const refreshDatasetListBtn = document.getElementById('refresh-dataset-list');

  if (!datasetSelect || !detailContainer || !messageEl) {
    return;
  }

  const { fetchJSON, fmtDate, escapeHtml, numberFmt, renderDataTable } = window.K2D;

  const state = {
    datasets: [],
    selectedDatasetId: null,
    datasetDetail: null,
    selectedFileId: null,
  };

  function queryDatasetId() {
    const raw = new URLSearchParams(window.location.search).get('dataset_id');
    const value = Number(raw || '');
    return Number.isFinite(value) && value > 0 ? value : null;
  }

  function getSelectedFile() {
    if (!state.datasetDetail || !state.selectedFileId) return null;
    return (state.datasetDetail.files || []).find((f) => f.id === state.selectedFileId) || null;
  }

  function sampleRatioText(totalRows, sampledRows) {
    const total = Number(totalRows);
    const sampled = Number(sampledRows);
    if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(sampled) || sampled < 0) {
      return '-';
    }
    const ratio = (sampled / total) * 100;
    if (ratio >= 99.95) return '100%';
    if (ratio >= 10) return `${ratio.toFixed(1)}%`;
    if (ratio >= 1) return `${ratio.toFixed(2)}%`;
    return `${ratio.toFixed(3)}%`;
  }

  function sampledRowsHint(file, runInfo) {
    const total = Number(file?.total_rows);
    const sampled = Number(file?.sampled_rows);
    if (!Number.isFinite(total) || !Number.isFinite(sampled)) {
      return 'Row counts unavailable.';
    }

    const mode = (runInfo?.ingestion_mode || '').toLowerCase();
    if (mode === 'full') {
      return 'Full mode selected: sampled rows are expected to equal total rows.';
    }

    if (sampled >= total) {
      if (runInfo?.sample_rows_requested && Number(runInfo.sample_rows_requested) > 0) {
        return `Sample mode selected: file has ${numberFmt(total)} rows, below sample size ${numberFmt(runInfo.sample_rows_requested)}.`;
      }
      return 'Sample mode selected: this file is small enough that all rows were included.';
    }

    return `Sample mode selected: ${sampleRatioText(total, sampled)} of rows loaded into the sample table.`;
  }

  function renderColumns(file, filterTerm) {
    const tableBody = detailContainer.querySelector('#columns-body');
    if (!tableBody || !file) return;

    const needle = (filterTerm || '').trim().toLowerCase();
    const filtered = (file.columns || []).filter((col) => col.column_name.toLowerCase().includes(needle));

    tableBody.innerHTML = filtered
      .map((col) => {
        const sampleText = (col.sample_values || []).join(', ');
        const sampleDisplay = sampleText.length > 120 ? `${sampleText.slice(0, 120)}...` : sampleText || '-';
        return `<tr>
          <td>${escapeHtml(col.column_name)}</td>
          <td>${escapeHtml(col.inferred_dtype || '-')}</td>
          <td>${escapeHtml(col.suggested_sql_type || '-')}</td>
          <td>${col.null_ratio === null || col.null_ratio === undefined ? '-' : col.null_ratio.toFixed(3)}</td>
          <td>${col.distinct_ratio === null || col.distinct_ratio === undefined ? '-' : col.distinct_ratio.toFixed(3)}</td>
          <td title="${escapeHtml(sampleText)}">${escapeHtml(sampleDisplay)}</td>
        </tr>`;
      })
      .join('');

    if (!filtered.length) {
      tableBody.innerHTML = '<tr><td colspan="6" class="muted">No matching columns.</td></tr>';
    }
  }

  function renderDatasetDetail() {
    const payload = state.datasetDetail;
    if (!payload?.dataset) {
      detailContainer.innerHTML = '<div class="dataset-detail empty">No dataset selected.</div>';
      return;
    }

    const dataset = payload.dataset;
    const latestRun = dataset.latest_run || null;
    const files = payload.files || [];

    if (!files.length) {
      detailContainer.innerHTML = `
        <div class="dataset-summary-grid">
          <div><span class="muted">Dataset</span><div class="value">${escapeHtml(dataset.title || dataset.slug)}</div></div>
          <div><span class="muted">Source</span><div class="value">${escapeHtml(dataset.source || '-')}</div></div>
          <div><span class="muted">Source Schema</span><div class="value"><code>${escapeHtml(dataset.sample_schema || '-')}</code></div></div>
          <div><span class="muted">Slug</span><div class="value"><code>${escapeHtml(dataset.slug || '-')}</code></div></div>
        </div>
        <div class="dataset-detail empty">No CSV metadata found for this dataset yet.</div>
      `;
      return;
    }

    const selectedFile = getSelectedFile() || files[0];
    state.selectedFileId = selectedFile?.id || null;

    const leftNav = files
      .map(
        (file) => `<button class="file-nav-item ${file.id === state.selectedFileId ? 'active' : ''}" data-action="select-file" data-file-id="${
          file.id
        }" title="${escapeHtml(file.file_name)}">
          <div class="file-nav-title">${escapeHtml(file.file_name)}</div>
          <div class="file-nav-meta">${numberFmt(file.sampled_rows)} / ${numberFmt(file.total_rows)} rows &middot; ${sampleRatioText(file.total_rows, file.sampled_rows)}</div>
        </button>`
      )
      .join('');

    const modeLabel = latestRun?.ingestion_mode === 'full'
      ? 'full'
      : `sample (${numberFmt(latestRun?.sample_rows_requested)} rows)`;

    detailContainer.innerHTML = `
      <div class="dataset-summary-grid">
        <div><span class="muted">Dataset</span><div class="value">${escapeHtml(dataset.title || dataset.slug)}</div></div>
        <div><span class="muted">Schema</span><div class="value"><code>${escapeHtml(dataset.sample_schema || '-')}</code></div></div>
        <div><span class="muted">Mode</span><div class="value">${escapeHtml(modeLabel)}</div></div>
        <div><span class="muted">License</span><div class="value">${escapeHtml(dataset.license_name || '-')}</div></div>
        <div><span class="muted">Synced</span><div class="value">${fmtDate(dataset.last_synced_at)}</div></div>
      </div>

      <div class="explorer-grid">
        <aside class="file-nav-panel">
          <h4>Tables (${files.length})</h4>
          <div class="file-nav-list">${leftNav}</div>
        </aside>

        <section class="detail-main-panel">
          <div class="detail-main-head">
            <h4 id="selected-file-name">${escapeHtml(selectedFile.file_name)}</h4>
            <div class="detail-main-actions">
              <button class="ghost" data-action="refresh-preview">Refresh Data</button>
              <button class="ghost" data-action="copy-table">Copy Table Name</button>
            </div>
          </div>

          <div class="table-meta-row">
            <span><strong>Schema:</strong> <code>${escapeHtml(selectedFile.table_schema || dataset.sample_schema || 'sample')}</code></span>
            <span><strong>Table:</strong> <code id="selected-table-name">${escapeHtml(selectedFile.table_name || '')}</code></span>
            <span><strong>Total Rows:</strong> ${numberFmt(selectedFile.total_rows)}</span>
            <span><strong>Sampled Rows:</strong> ${numberFmt(selectedFile.sampled_rows)}</span>
            <span><strong>Coverage:</strong> ${sampleRatioText(selectedFile.total_rows, selectedFile.sampled_rows)}</span>
          </div>
          <div class="row-hint">
            ${escapeHtml(sampledRowsHint(selectedFile, latestRun))}
          </div>

          <details class="sub-card collapsible" open>
            <summary class="collapsible-head">
              <span class="collapsible-title">Schema (Columns)</span>
              <input id="column-filter" type="text" placeholder="Filter columns..." onclick="event.stopPropagation()" />
            </summary>
            <div class="collapsible-body">
              <div class="table-wrap table-wrap-wide">
                <table class="schema-table">
                  <thead>
                    <tr>
                      <th>Column</th>
                      <th>Inferred</th>
                      <th>SQL</th>
                      <th>Null %</th>
                      <th>Distinct %</th>
                      <th>Sample Values</th>
                    </tr>
                  </thead>
                  <tbody id="columns-body"></tbody>
                </table>
              </div>
            </div>
          </details>

          <details class="sub-card collapsible" open>
            <summary class="collapsible-head">
              <span class="collapsible-title">Data Preview</span>
              <div class="collapsible-actions" onclick="event.stopPropagation()">
                <span class="muted">Rows:</span>
                <select id="preview-limit" class="row-limit-select">
                  <option value="10">10</option>
                  <option value="25">25</option>
                  <option value="50">50</option>
                  <option value="100">100</option>
                  <option value="200">200</option>
                </select>
              </div>
            </summary>
            <div class="collapsible-body">
              <div id="file-preview" class="preview-out"><p class="muted">Loading preview...</p></div>
            </div>
          </details>
        </section>
      </div>
    `;

    renderColumns(selectedFile, '');
  }

  async function loadFilePreview() {
    const selectedFile = getSelectedFile();
    if (!selectedFile || !state.selectedDatasetId) return;

    const previewOut = detailContainer.querySelector('#file-preview');
    const limitInput = detailContainer.querySelector('#preview-limit');
    const limit = Number(limitInput?.value || 12);
    if (previewOut) previewOut.innerHTML = '<p class="muted">Loading preview...</p>';

    try {
      const payload = await fetchJSON(
        `/api/datasets/${state.selectedDatasetId}/preview?file_id=${selectedFile.id}&limit=${Math.max(1, Math.min(200, limit))}`
      );
      if (previewOut) previewOut.innerHTML = renderDataTable(payload.rows || []);
    } catch (err) {
      if (previewOut) previewOut.innerHTML = `<p class="muted">Preview failed: ${escapeHtml(err.message)}</p>`;
    }
  }

  async function loadDatasetDetail(datasetId) {
    state.selectedDatasetId = Number(datasetId);
    messageEl.textContent = `Loading dataset #${state.selectedDatasetId}...`;
    messageEl.style.color = '#636a73';

    const detailPayload = await fetchJSON(`/api/datasets/${datasetId}`);

    state.datasetDetail = detailPayload;
    state.selectedFileId = detailPayload.files?.[0]?.id || null;

    renderDatasetDetail();
    await loadFilePreview();

    messageEl.textContent = `Loaded ${escapeHtml(detailPayload.dataset.slug || `dataset ${datasetId}`)}.`;
    messageEl.style.color = '#22a45d';

    const url = new URL(window.location.href);
    url.searchParams.set('dataset_id', String(datasetId));
    history.replaceState({}, '', url);
  }

  async function refreshDatasetList(selectId) {
    const datasets = await fetchJSON('/api/datasets?limit=300');
    state.datasets = datasets;

    datasetSelect.innerHTML = datasets.length
      ? datasets
          .map(
            (dataset) =>
              `<option value="${dataset.id}">#${dataset.id} · ${escapeHtml(dataset.source || '-')} · ${escapeHtml(dataset.slug)}</option>`
          )
          .join('')
      : '<option value="">No datasets found</option>';

    if (!datasets.length) {
      state.selectedDatasetId = null;
      state.datasetDetail = null;
      state.selectedFileId = null;
      detailContainer.innerHTML = '<div class="dataset-detail empty">No datasets found. Run ingestion first.</div>';
      messageEl.textContent = 'No datasets available.';
      messageEl.style.color = '#636a73';
      return;
    }

    let nextId = selectId || queryDatasetId();
    if (!nextId || !datasets.some((item) => item.id === Number(nextId))) {
      nextId = datasets[0].id;
    }

    datasetSelect.value = String(nextId);
    await loadDatasetDetail(nextId);
  }

  datasetSelect.addEventListener('change', () => {
    const value = Number(datasetSelect.value);
    if (!Number.isFinite(value) || value <= 0) return;
    loadDatasetDetail(value).catch((err) => {
      messageEl.textContent = `Failed to load dataset: ${err.message}`;
      messageEl.style.color = '#c0392b';
    });
  });

  if (refreshDatasetListBtn) {
    refreshDatasetListBtn.addEventListener('click', () => {
      const current = Number(datasetSelect.value || '');
      refreshDatasetList(Number.isFinite(current) ? current : null).catch((err) => {
        messageEl.textContent = `Failed to refresh list: ${err.message}`;
        messageEl.style.color = '#c0392b';
      });
    });
  }

  detailContainer.addEventListener('click', (event) => {
    const target = event.target.closest('[data-action]');
    if (!target) return;
    const action = target.getAttribute('data-action');

    if (action === 'select-file') {
      const fileId = Number(target.getAttribute('data-file-id'));
      state.selectedFileId = fileId;
      renderDatasetDetail();
      loadFilePreview();
    }

    if (action === 'refresh-preview') {
      loadFilePreview();
    }

    if (action === 'copy-table') {
      const selectedFile = getSelectedFile();
      if (selectedFile?.table_name) {
        const schemaName = selectedFile.table_schema || state.datasetDetail?.dataset?.sample_schema || 'sample';
        navigator.clipboard?.writeText(`${schemaName}.${selectedFile.table_name}`);
      }
    }

  });

  detailContainer.addEventListener('change', (event) => {
    if (event.target.id === 'preview-limit') {
      loadFilePreview();
    }
  });

  detailContainer.addEventListener('input', (event) => {
    if (event.target.id === 'column-filter') {
      renderColumns(getSelectedFile(), event.target.value || '');
    }
  });

  refreshDatasetList(null).catch((err) => {
    messageEl.textContent = `Init failed: ${err.message}`;
    messageEl.style.color = '#c0392b';
  });
})();
