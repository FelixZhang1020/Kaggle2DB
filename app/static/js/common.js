(function () {
  function fmtDate(value) {
    if (!value) return '-';
    const dt = new Date(value);
    if (Number.isNaN(dt.getTime())) return value;
    return dt.toLocaleString();
  }

  function escapeHtml(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#39;');
  }

  function statusBadge(status) {
    return `<span class="status ${status}">${status}</span>`;
  }

  function numberFmt(value) {
    if (value === null || value === undefined) return '-';
    if (typeof value === 'number') return value.toLocaleString();
    return escapeHtml(value);
  }

  async function fetchJSON(url, options) {
    const response = await fetch(url, options || {});
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_) {
        data = null;
      }
    }

    if (!response.ok) {
      const detail = data && typeof data === 'object' ? data.detail : null;
      const fallback = text || `Request failed: ${response.status}`;
      const message =
        typeof detail === 'string'
          ? detail
          : detail && typeof detail === 'object' && typeof detail.message === 'string'
            ? detail.message
            : fallback;
      const err = new Error(message);
      err.status = response.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  function renderDataTable(rows) {
    if (!rows || !rows.length) return '<p class="muted">No rows available.</p>';
    const headers = Object.keys(rows[0]);
    const head = headers.map((h) => `<th>${escapeHtml(h)}</th>`).join('');
    const body = rows
      .map((row) => `<tr>${headers.map((h) => `<td>${escapeHtml(row[h])}</td>`).join('')}</tr>`)
      .join('');
    return `<div class="table-wrap table-wrap-scroll"><table class="data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  window.K2D = {
    fetchJSON,
    fmtDate,
    escapeHtml,
    statusBadge,
    numberFmt,
    renderDataTable,
  };
})();
