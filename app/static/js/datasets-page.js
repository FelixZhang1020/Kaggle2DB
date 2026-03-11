(function () {
  const datasetsTableBody = document.querySelector('#datasets-table tbody');
  const messageEl = document.getElementById('datasets-message');
  if (!datasetsTableBody) {
    return;
  }

  const COL_SPAN = 9;
  const { fetchJSON, fmtDate, escapeHtml, numberFmt } = window.K2D;
  const expandedCache = {};
  let datasetMap = {};
  let schemaDatasetCounts = {};
  let expandedId = null;

  function setMessage(text, color) {
    if (!messageEl) return;
    messageEl.textContent = text || '';
    messageEl.style.color = color || '#6b7280';
  }

  function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) return '-';
    if (value === 0) return '0 B';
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

  function rowsCell(dataset) {
    const total = Number(dataset.total_rows);
    const sampled = Number(dataset.sampled_rows);
    if (!Number.isFinite(total) || total === 0) return '-';
    const main = numberFmt(total);
    if (Number.isFinite(sampled) && sampled > 0 && sampled < total) {
      return `${main} <span class="muted" style="font-size:0.78rem">(${numberFmt(sampled)} sampled total)</span>`;
    }
    return main;
  }

  function fileRowsCell(file) {
    const total = Number(file.total_rows);
    const sampled = Number(file.sampled_rows);
    if (!Number.isFinite(total) || total === 0) return '-';
    const main = numberFmt(total);
    if (Number.isFinite(sampled) && sampled > 0) {
      if (sampled < total) {
        return `${main} <span class="muted" style="font-size:0.78rem">(sampled ${numberFmt(sampled)})</span>`;
      }
      return `${main} <span class="muted" style="font-size:0.78rem">(sampled = total)</span>`;
    }
    return main;
  }

  function getSchemaDeleteControl(schemaName) {
    if (!schemaName) return '';
    const datasetCount = Math.max(1, Number(schemaDatasetCounts[schemaName] || 0));
    return `<button
      type="button"
      class="ghost danger"
      data-action="delete-schema"
      data-schema-name="${escapeHtml(schemaName)}"
      data-schema-dataset-count="${datasetCount}"
      title="Delete entire schema and all ${datasetCount} datasets in it"
    >
      Delete Schema
    </button>`;
  }

  function renderExpandedRow(dataset, files) {
    const datasetId = dataset.id;
    const schemaName = String(dataset.sample_schema || '').trim();
    const schemaDeleteControl = getSchemaDeleteControl(schemaName);

    if (!files || files.length === 0) {
      return `<tr class="dataset-detail-row" data-parent-id="${datasetId}">
        <td colspan="${COL_SPAN}">
          <div class="dataset-files-expand">
            <span class="muted">No tables found for this dataset.</span>
            <div class="dataset-expand-actions">
              ${schemaDeleteControl}
            </div>
          </div>
        </td>
      </tr>`;
    }

    const tableRows = files
      .map(
        (f) => `<tr class="file-detail-tr">
          <td class="file-detail-indent"></td>
          <td>${escapeHtml(f.table_name || '-')}</td>
          <td>${escapeHtml(f.file_name || '-')}</td>
          <td>${escapeHtml(f.file_format || '-')}</td>
          <td class="num-cell">${fileRowsCell(f)}</td>
          <td class="num-cell">${formatBytes(f.file_size_bytes)}</td>
        </tr>`
      )
      .join('');

    return `<tr class="dataset-detail-row" data-parent-id="${datasetId}">
      <td colspan="${COL_SPAN}" style="padding:0">
        <div class="dataset-files-expand">
          <table class="files-subtable">
            <thead>
              <tr>
                <th style="width:24px"></th>
                <th>Table</th>
                <th>File</th>
                <th>Format</th>
                <th>Rows / Sampled</th>
                <th>Size</th>
              </tr>
            </thead>
            <tbody>${tableRows}</tbody>
          </table>
          <div class="dataset-expand-actions">
            <a href="/explorer?dataset_id=${datasetId}" class="button-link ghost">
              Open in Explorer
            </a>
            ${schemaDeleteControl}
          </div>
        </div>
      </td>
    </tr>`;
  }

  function renderLoadingRow(datasetId) {
    return `<tr class="dataset-detail-row" data-parent-id="${datasetId}">
      <td colspan="${COL_SPAN}"><span class="muted">Loading tables...</span></td>
    </tr>`;
  }

  function removeDetailRow(datasetId) {
    const existing = datasetsTableBody.querySelector(`tr.dataset-detail-row[data-parent-id="${datasetId}"]`);
    if (existing) existing.remove();
  }

  function collapseExpanded() {
    if (expandedId !== null) {
      const prev = datasetsTableBody.querySelector(`tr.dataset-row[data-dataset-id="${expandedId}"]`);
      if (prev) prev.classList.remove('expanded');
      removeDetailRow(expandedId);
      expandedId = null;
    }
  }

  async function toggleDataset(datasetId, parentRow) {
    if (String(expandedId) === String(datasetId)) {
      collapseExpanded();
      return;
    }

    collapseExpanded();
    expandedId = datasetId;
    parentRow.classList.add('expanded');
    parentRow.insertAdjacentHTML('afterend', renderLoadingRow(datasetId));

    try {
      let files;
      if (expandedCache[datasetId]) {
        files = expandedCache[datasetId];
      } else {
        const detail = await fetchJSON(`/api/datasets/${datasetId}`);
        files = detail.files || [];
        expandedCache[datasetId] = files;
      }
      removeDetailRow(datasetId);
      const dataset = datasetMap[String(datasetId)] || { id: datasetId, slug: '' };
      parentRow.insertAdjacentHTML('afterend', renderExpandedRow(dataset, files));
    } catch (_) {
      removeDetailRow(datasetId);
      parentRow.insertAdjacentHTML(
        'afterend',
        `<tr class="dataset-detail-row" data-parent-id="${datasetId}">
          <td colspan="${COL_SPAN}"><span class="muted" style="color:var(--err)">Failed to load tables.</span></td>
        </tr>`
      );
    }
  }

  async function refreshDatasets() {
    expandedId = null;
    datasetMap = {};
    schemaDatasetCounts = {};
    setMessage('', '#6b7280');
    const rows = await fetchJSON('/api/datasets?limit=200');
    rows.forEach((dataset) => {
      datasetMap[String(dataset.id)] = dataset;
      const schemaName = String(dataset.sample_schema || '').trim();
      if (schemaName) {
        schemaDatasetCounts[schemaName] = (schemaDatasetCounts[schemaName] || 0) + 1;
      }
    });
    datasetsTableBody.innerHTML = rows
      .map(
        (dataset) => `<tr class="dataset-row" data-dataset-id="${dataset.id}">
          <td>${dataset.id}</td>
          <td>${escapeHtml(dataset.source || '-')}</td>
          <td><code>${escapeHtml(dataset.sample_schema || '-')}</code></td>
          <td title="${escapeHtml(dataset.slug)}">${escapeHtml(dataset.slug)}</td>
          <td title="${escapeHtml(dataset.title || '')}">${escapeHtml(dataset.title || '-')}</td>
          <td>${numberFmt(dataset.file_count || 0)}</td>
          <td>${rowsCell(dataset)}</td>
          <td>${formatBytes(dataset.total_size_bytes)}</td>
          <td>${fmtDate(dataset.last_synced_at)}</td>
        </tr>`
      )
      .join('');
  }

  async function deleteSchema(buttonEl) {
    const schemaName = String(buttonEl.getAttribute('data-schema-name') || '').trim();
    const schemaDatasetCount = Math.max(1, Number(buttonEl.getAttribute('data-schema-dataset-count') || 0));
    if (!schemaName) {
      setMessage('Invalid schema name.', '#dc2626');
      return;
    }

    const confirmed = window.confirm(
      `Delete entire schema ${schemaName}?\n\nThis will remove ALL ${schemaDatasetCount} datasets in this schema, including tables and runs.`
    );
    if (!confirmed) return;

    buttonEl.disabled = true;
    setMessage(`Deleting schema ${schemaName}...`, '#6b7280');
    try {
      const result = await fetchJSON(`/api/schemas/${encodeURIComponent(schemaName)}`, { method: 'DELETE' });
      const droppedTables = Array.isArray(result.dropped_tables) ? result.dropped_tables.length : 0;
      setMessage(
        `Deleted schema ${schemaName}. Removed ${numberFmt(droppedTables)} tables, ${numberFmt(
          result.deleted_datasets || 0
        )} datasets, ${numberFmt(result.deleted_runs || 0)} runs.`,
        '#059669'
      );
      Object.keys(expandedCache).forEach((key) => delete expandedCache[key]);
      await refreshDatasets();
    } catch (err) {
      setMessage(`Schema delete failed: ${err.message}`, '#dc2626');
    } finally {
      buttonEl.disabled = false;
    }
  }

  datasetsTableBody.addEventListener('click', (event) => {
    const deleteSchemaBtn = event.target.closest('button[data-action="delete-schema"]');
    if (deleteSchemaBtn) {
      event.preventDefault();
      event.stopPropagation();
      deleteSchema(deleteSchemaBtn).catch(() => null);
      return;
    }

    if (event.target.closest('a')) return;
    const row = event.target.closest('tr.dataset-row');
    if (!row) return;
    const datasetId = row.getAttribute('data-dataset-id');
    if (!datasetId) return;
    toggleDataset(datasetId, row);
  });

  const refreshButton = document.querySelector('[data-action="refresh-datasets"]');
  if (refreshButton) {
    refreshButton.addEventListener('click', () => {
      refreshDatasets().catch(() => null);
    });
  }

  refreshDatasets().catch(() => null);
})();
