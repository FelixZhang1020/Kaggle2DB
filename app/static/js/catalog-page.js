(function () {
  const catalogGrid = document.getElementById('catalog-grid');
  const previewCard = document.getElementById('preview-card');
  const previewTitle = document.getElementById('preview-title');
  const previewOut = document.getElementById('db-preview-out');
  const messageEl = document.getElementById('catalog-message');
  const refreshBtn = document.getElementById('refresh-catalog');

  if (!catalogGrid || !previewOut || !messageEl) return;

  const { fetchJSON, escapeHtml, numberFmt, renderDataTable } = window.K2D;

  function renderCatalog(schemas) {
    if (!schemas.length) {
      catalogGrid.innerHTML = '<p class="muted">No tables found in the database.</p>';
      return;
    }

    catalogGrid.innerHTML = schemas
      .map(
        (schema) => `<div class="catalog-schema-card">
          <h4>${escapeHtml(schema.schema_name)}</h4>
          <div class="catalog-table-list">
            ${schema.tables
              .map(
                (table) => `<button class="catalog-table-btn" data-action="preview-db-table" data-schema="${escapeHtml(
                  schema.schema_name
                )}" data-table="${escapeHtml(table.table_name)}">
                  <span>${escapeHtml(table.table_name)}</span>
                  <span class="muted">~${numberFmt(table.row_estimate)} rows</span>
                </button>`
              )
              .join('')}
          </div>
        </div>`
      )
      .join('');
  }

  async function loadCatalog() {
    messageEl.textContent = 'Loading catalog...';
    messageEl.style.color = '#636a73';

    try {
      const payload = await fetchJSON('/api/db/catalog');
      renderCatalog(payload.schemas || []);
      const tableCount = (payload.schemas || []).reduce(
        (sum, s) => sum + s.tables.length,
        0
      );
      messageEl.textContent = `${tableCount} table(s) across ${(payload.schemas || []).length} schema(s).`;
      messageEl.style.color = '#22a45d';
    } catch (err) {
      messageEl.textContent = `Failed to load catalog: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  }

  async function loadDbPreview(schemaName, tableName) {
    const limitInput = document.getElementById('db-preview-limit');
    const limit = Number(limitInput?.value || 20);

    if (previewCard) previewCard.style.display = '';
    if (previewTitle) {
      previewTitle.textContent = `${schemaName}.${tableName}`;
    }
    previewOut.innerHTML = '<p class="muted">Loading table preview...</p>';

    try {
      const payload = await fetchJSON(
        `/api/db/preview?schema=${encodeURIComponent(schemaName)}&table=${encodeURIComponent(tableName)}&limit=${Math.max(1, Math.min(200, limit))}`
      );

      previewOut.innerHTML = `
        <div class="table-meta-row">
          <span><strong>Schema:</strong> <code>${escapeHtml(payload.schema_name)}</code></span>
          <span><strong>Table:</strong> <code>${escapeHtml(payload.table_name)}</code></span>
          <span><strong>Rows returned:</strong> ${numberFmt(payload.row_count)}</span>
        </div>
        ${renderDataTable(payload.rows || [])}
      `;
    } catch (err) {
      previewOut.innerHTML = `<p class="muted">Preview failed: ${escapeHtml(err.message)}</p>`;
    }
  }

  catalogGrid.addEventListener('click', (event) => {
    const target = event.target.closest('[data-action="preview-db-table"]');
    if (!target) return;

    const schemaName = target.getAttribute('data-schema');
    const tableName = target.getAttribute('data-table');
    if (schemaName && tableName) {
      loadDbPreview(schemaName, tableName);
    }
  });

  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => loadCatalog());
  }

  loadCatalog();
})();
