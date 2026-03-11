(function () {
  const storageEl = document.getElementById('kpi-storage');
  const kaggleEl = document.getElementById('kpi-kaggle');
  const datasetsEl = document.getElementById('kpi-datasets');
  const runEl = document.getElementById('kpi-run');

  if (!storageEl || !kaggleEl || !datasetsEl || !runEl) {
    return;
  }

  const { fetchJSON, numberFmt } = window.K2D;
  let pollTimer = null;

  function paint(el, state, text) {
    el.classList.remove('text-ok', 'text-warn', 'text-bad');
    if (state) el.classList.add(state);
    el.textContent = text;
  }

  function render(payload) {
    const storage = payload?.storage || {};
    const kaggle = payload?.kaggle || {};
    const latestRun = payload?.runs?.latest || null;
    const latestProgress = latestRun?.progress || {};
    const runStatus = String(latestRun?.status || '').toLowerCase();

    const storageReady = Boolean(storage.configured) && Boolean(storage.initialized);
    paint(
      storageEl,
      storageReady ? 'text-ok' : 'text-bad',
      storageReady ? `${String(storage.backend || 'db').toUpperCase()} Ready` : 'Not Ready'
    );

    const kaggleReady = Boolean(kaggle.ready);
    paint(kaggleEl, kaggleReady ? 'text-ok' : 'text-bad', kaggleReady ? 'Ready' : 'Missing');

    paint(datasetsEl, null, numberFmt(payload?.datasets?.count ?? 0));

    if (!latestRun) {
      paint(runEl, 'text-warn', 'No Runs');
      return false;
    }

    if (runStatus === 'completed') {
      paint(runEl, 'text-ok', `#${latestRun.id} Completed`);
      return false;
    }
    if (runStatus === 'failed') {
      paint(runEl, 'text-bad', `#${latestRun.id} Failed`);
      return false;
    }

    const pct = Number(latestProgress.percent);
    const pctLabel = Number.isFinite(pct) ? ` ${Math.round(pct)}%` : '';
    paint(runEl, 'text-warn', `#${latestRun.id} Running${pctLabel}`);
    return runStatus === 'running' || runStatus === 'queued';
  }

  function schedule(delayMs) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
      try {
        const payload = await fetchJSON('/api/process/summary');
        const isActive = render(payload);
        schedule(isActive ? 2000 : 12000);
      } catch (_) {
        paint(storageEl, 'text-bad', 'Load Error');
        paint(kaggleEl, 'text-bad', 'Load Error');
        paint(runEl, 'text-bad', 'Load Error');
        schedule(5000);
      }
    }, delayMs);
  }

  schedule(0);
})();
