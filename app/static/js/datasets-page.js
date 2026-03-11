(function () {
  const datasetsTableBody = document.querySelector('#datasets-table tbody');
  if (!datasetsTableBody) {
    return;
  }

  const { fetchJSON, fmtDate, escapeHtml } = window.K2D;

  async function refreshDatasets() {
    const rows = await fetchJSON('/api/datasets?limit=200');
    datasetsTableBody.innerHTML = rows
      .map(
        (dataset) => `<tr class="dataset-row" data-dataset-id="${dataset.id}">
          <td>${dataset.id}</td>
          <td>${escapeHtml(dataset.source || '-')}</td>
          <td><code>${escapeHtml(dataset.sample_schema || '-')}</code></td>
          <td title="${escapeHtml(dataset.slug)}">${escapeHtml(dataset.slug)}</td>
          <td title="${escapeHtml(dataset.title || '')}">${escapeHtml(dataset.title || '-')}</td>
          <td>${fmtDate(dataset.last_synced_at)}</td>
        </tr>`
      )
      .join('');
  }

  datasetsTableBody.addEventListener('click', (event) => {
    const row = event.target.closest('tr.dataset-row');
    if (!row) return;
    const datasetId = row.getAttribute('data-dataset-id');
    if (!datasetId) return;
    window.location.href = `/explorer?dataset_id=${encodeURIComponent(datasetId)}`;
  });

  const refreshButton = document.querySelector('[data-action="refresh-datasets"]');
  if (refreshButton) {
    refreshButton.addEventListener('click', () => {
      refreshDatasets().catch(() => null);
    });
  }

  refreshDatasets().catch(() => null);
})();
