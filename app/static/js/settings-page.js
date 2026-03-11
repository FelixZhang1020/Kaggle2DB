(function () {
  const form = document.getElementById('kaggle-settings-form');
  const usernameInput = document.getElementById('kaggle_username');
  const keyInput = document.getElementById('kaggle_key');
  const keyStatusEl = document.getElementById('kaggle-key-status');
  const messageEl = document.getElementById('kaggle-settings-message');

  if (!form || !usernameInput || !keyInput || !keyStatusEl || !messageEl) {
    return;
  }

  const { fetchJSON, escapeHtml } = window.K2D;

  function renderKeyStatus(hasKey, keyPreview) {
    if (hasKey) {
      keyInput.placeholder = keyPreview;
      keyStatusEl.textContent = 'Leave blank to keep existing key';
      keyStatusEl.className = 'field-hint';
    } else {
      keyInput.placeholder = 'Paste your Kaggle API key';
      keyStatusEl.textContent = 'No API key configured';
      keyStatusEl.className = 'field-hint field-hint-warn';
    }
  }

  async function loadSettings() {
    try {
      const payload = await fetchJSON('/api/settings/kaggle');
      usernameInput.value = payload.username || '';
      keyInput.value = '';
      renderKeyStatus(payload.has_key, payload.key_preview);
      messageEl.textContent = '';
    } catch (err) {
      keyStatusEl.textContent = 'Failed to load settings';
      keyStatusEl.className = 'field-hint field-hint-warn';
      messageEl.textContent = `Load failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const payload = {
      username: usernameInput.value.trim(),
      key: keyInput.value.trim() || null,
    };

    messageEl.textContent = 'Saving settings...';
    messageEl.style.color = '#636a73';

    try {
      const updated = await fetchJSON('/api/settings/kaggle', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      keyInput.value = '';
      renderKeyStatus(updated.has_key, updated.key_preview);
      messageEl.textContent = 'Kaggle credentials saved to .env.';
      messageEl.style.color = '#22a45d';
    } catch (err) {
      messageEl.textContent = `Save failed: ${err.message}`;
      messageEl.style.color = '#c0392b';
    }
  });

  loadSettings().catch(() => null);
})();
