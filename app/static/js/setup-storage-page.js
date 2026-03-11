(function () {
  const form = document.getElementById('storage-setup-form');
  const backendSelect = document.getElementById('storage_backend');
  const postgresFields = document.getElementById('postgres-fields');
  const duckdbFields = document.getElementById('duckdb-fields');
  const messageEl = document.getElementById('storage-setup-message');

  const postgresHost = document.getElementById('postgres_host');
  const postgresPort = document.getElementById('postgres_port');
  const postgresDb = document.getElementById('postgres_db');
  const postgresUser = document.getElementById('postgres_user');
  const postgresPassword = document.getElementById('postgres_password');
  const duckdbPath = document.getElementById('duckdb_path');

  if (
    !form ||
    !backendSelect ||
    !postgresFields ||
    !duckdbFields ||
    !messageEl ||
    !postgresHost ||
    !postgresPort ||
    !postgresDb ||
    !postgresUser ||
    !postgresPassword ||
    !duckdbPath
  ) {
    return;
  }

  const { fetchJSON } = window.K2D;
  let hasStoredPostgresPassword = false;

  function syncBackendFields() {
    const backend = backendSelect.value;
    const usePostgres = backend === 'postgres';
    postgresFields.style.display = usePostgres ? 'grid' : 'none';
    duckdbFields.style.display = usePostgres ? 'none' : 'grid';

    postgresHost.required = usePostgres;
    postgresPort.required = usePostgres;
    postgresDb.required = usePostgres;
    postgresUser.required = usePostgres;
    postgresPassword.required = usePostgres && !hasStoredPostgresPassword;
    duckdbPath.required = !usePostgres;
  }

  async function loadStorageStatus() {
    try {
      const status = await fetchJSON('/api/storage/status');
      if (status.backend === 'postgres' || status.backend === 'duckdb') {
        backendSelect.value = status.backend;
      }
      postgresHost.value = status.postgres_host || postgresHost.value;
      postgresPort.value = status.postgres_port || postgresPort.value;
      postgresDb.value = status.postgres_db || postgresDb.value;
      postgresUser.value = status.postgres_user || postgresUser.value;
      hasStoredPostgresPassword = Boolean(status.postgres_password_set);
      postgresPassword.value = '';
      postgresPassword.placeholder = hasStoredPostgresPassword
        ? 'Saved password (leave blank to keep)'
        : 'Enter Postgres password';
      duckdbPath.value = status.duckdb_path || duckdbPath.value;

      if (status.configured) {
        messageEl.textContent = `Current storage backend: ${status.backend}.`;
        messageEl.style.color = '#22a45d';
      }
    } catch (err) {
      messageEl.textContent = `Failed to read storage status: ${err.message}`;
      messageEl.style.color = '#c0392b';
    } finally {
      syncBackendFields();
    }
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();

    const backend = backendSelect.value;
    const payload = { backend };

    if (backend === 'postgres') {
      payload.postgres_host = postgresHost.value.trim();
      payload.postgres_port = Number(postgresPort.value);
      payload.postgres_db = postgresDb.value.trim();
      payload.postgres_user = postgresUser.value.trim();
      payload.postgres_password = postgresPassword.value;
    } else {
      payload.duckdb_path = duckdbPath.value.trim();
    }

    messageEl.textContent = 'Saving storage configuration...';
    messageEl.style.color = '#636a73';

    try {
      const updated = await fetchJSON('/api/storage/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      hasStoredPostgresPassword =
        backend === 'postgres'
          ? Boolean(payload.postgres_password) || Boolean(updated.postgres_password_set)
          : hasStoredPostgresPassword;
      syncBackendFields();
      if (backend === 'postgres') {
        postgresPassword.value = '';
        postgresPassword.placeholder = 'Saved password (leave blank to keep)';
      }

      messageEl.textContent = `Storage configured: ${updated.backend}.`;
      messageEl.style.color = '#22a45d';
      if (!document.getElementById('kaggle-settings-form')) {
        setTimeout(() => { window.location.href = '/'; }, 800);
      }
    } catch (err) {
      messageEl.textContent = `Save failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  });

  backendSelect.addEventListener('change', syncBackendFields);
  loadStorageStatus().catch(() => null);
})();
