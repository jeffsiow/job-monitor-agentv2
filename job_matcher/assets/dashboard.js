let currentTab = 'new';
const STORAGE_TOKEN_KEY = 'gh_pat';
const STORAGE_REPO_KEY = 'gh_repo';
const STORAGE_PENDING_KEY = 'gh_pending_changes';
const STORAGE_SYNCED_KEY = 'gh_synced_changes';  // saved to GitHub, but this page's HTML predates them

function loadPending() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_PENDING_KEY) || '{}');
  } catch (e) {
    return {};
  }
}

function loadSynced() {
  // Statuses are baked into this page when the daily run builds it, so a change synced to GitHub only shows
  // up in the HTML after the next run. Until then, remember it here and re-apply it on load. Entries older
  // than this page's build are already in the HTML and are dropped.
  let all = {};
  try { all = JSON.parse(localStorage.getItem(STORAGE_SYNCED_KEY) || '{}'); } catch (e) { all = {}; }
  const built = new Date(BUILT_AT).getTime();
  const fresh = {};
  Object.keys(all).forEach(function(id) {
    if (new Date(all[id].updated_at).getTime() > built) fresh[id] = all[id];
  });
  localStorage.setItem(STORAGE_SYNCED_KEY, JSON.stringify(fresh));
  return fresh;
}

function savePending(pending) {
  localStorage.setItem(STORAGE_PENDING_KEY, JSON.stringify(pending));
  updatePendingBadge();
}

let syncing = false;

function updatePendingBadge() {
  const pending = loadPending();
  const count = Object.keys(pending).length;
  const badge = document.getElementById('pendingCount');
  const syncBtn = document.getElementById('syncBtn');
  if (badge) badge.innerText = count;
  if (syncBtn) {
    syncBtn.style.display = count > 0 ? 'inline-block' : 'none';
    if (!syncing) {  // a finished sync must not leave the button disabled / saying "Synced" for the next batch
      syncBtn.disabled = false;
      syncBtn.innerText = 'Sync Now';
    }
  }
}

function setGithubConfig() {
  const token = document.getElementById('ghTokenInput').value.trim();
  const repo = document.getElementById('ghRepoInput').value.trim();
  if (token) { localStorage.setItem(STORAGE_TOKEN_KEY, token); } else { localStorage.removeItem(STORAGE_TOKEN_KEY); }
  if (repo) { localStorage.setItem(STORAGE_REPO_KEY, repo); } else { localStorage.removeItem(STORAGE_REPO_KEY); }
  alert('Saved locally in this browser.');
}

function clearBrowserData() {
  if (!confirm('This clears your saved GitHub token, repo name, and any un-synced status clicks from this browser. Continue?')) {
    return;
  }
  localStorage.removeItem(STORAGE_TOKEN_KEY);
  localStorage.removeItem(STORAGE_REPO_KEY);
  localStorage.removeItem(STORAGE_PENDING_KEY);
  localStorage.removeItem(STORAGE_SYNCED_KEY);
  location.reload();
}

window.onload = function() {
  const savedToken = localStorage.getItem(STORAGE_TOKEN_KEY);
  const repoInput = document.getElementById('ghRepoInput');
  // The page's own repo (from config.yaml) wins over whatever an older dashboard saved: all project
  // pages of one GitHub account share an origin, hence share localStorage, so a stale value from a
  // previous repo would otherwise make every sync hit the wrong repository.
  const configuredRepo = repoInput.defaultValue.trim();
  const savedRepo = configuredRepo || localStorage.getItem(STORAGE_REPO_KEY);
  if (savedToken) document.getElementById('ghTokenInput').value = savedToken;
  if (savedRepo) {
    repoInput.value = savedRepo;
    localStorage.setItem(STORAGE_REPO_KEY, savedRepo);
  }

  const synced = loadSynced();
  Object.keys(synced).forEach(function(jobId) {
    applyStatusToRow(jobId, synced[jobId].status);
  });
  const pending = loadPending();
  Object.keys(pending).forEach(function(jobId) {
    applyStatusToRow(jobId, pending[jobId].status);
  });

  updatePendingBadge();
  filterTab('new');
};

function filterTab(tabName) {
  currentTab = tabName;
  document.querySelectorAll('.tab').forEach(function(t) { t.classList.remove('active'); });
  document.getElementById('tab-' + tabName).classList.add('active');
  applyFilters();
}

function applyFilters() {
  const searchInput = document.getElementById("searchBox").value.toLowerCase();
  const rows = document.querySelectorAll("#jobTable tbody tr");
  rows.forEach(function(row) {
    const rowStatus = row.getAttribute("data-status") || "new";
    const rowText = row.innerText.toLowerCase();
    const matchesTab = (currentTab === 'all') || (rowStatus === currentTab);
    const matchesSearch = rowText.includes(searchInput);
    row.style.display = (matchesTab && matchesSearch) ? "" : "none";
  });
}

function applyStatusToRow(jobId, status) {
  const tr = document.getElementById('job-row-' + jobId);
  if (!tr) return;
  tr.setAttribute('data-status', status);
  const tag = tr.querySelector('.status-tag');
  if (tag) {
    tag.className = 'status-tag status-' + status;
    tag.innerText = status;
  }
  tr.querySelectorAll('.btn-action').forEach(function(btn) {
    btn.classList.remove('active-new', 'active-interested', 'active-applied', 'active-dismissed');
  });
  const activeBtn = tr.querySelector('[data-status-btn="' + status + '"]');
  if (activeBtn) activeBtn.classList.add('active-' + status);
}

function queueStatusChange(jobId, status) {
  const pending = loadPending();
  pending[jobId] = { status: status, updated_at: new Date().toISOString() };
  savePending(pending);
  applyStatusToRow(jobId, status);
  applyFilters();
}

async function syncNow() {
  const token = localStorage.getItem(STORAGE_TOKEN_KEY);
  const repo = localStorage.getItem(STORAGE_REPO_KEY);
  if (!token || !repo) {
    alert("Enter your GitHub token and repo (e.g. owner/repo) above and click Save first.");
    return;
  }
  const pending = loadPending();
  const jobIds = Object.keys(pending);
  if (jobIds.length === 0) return;

  if (syncing) return;
  syncing = true;
  const syncBtn = document.getElementById('syncBtn');
  syncBtn.disabled = true;
  syncBtn.innerText = 'Syncing...';

  const apiUrl = 'https://api.github.com/repos/' + repo + '/contents/jobs_cache.json';
  const readUrl = DATA_BRANCH ? apiUrl + '?ref=' + encodeURIComponent(DATA_BRANCH) : apiUrl;

  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      // no-store + a unique query: the browser (and GitHub's 60s cache) must not hand back an old file SHA,
      // or the write below is rejected with 409 "does not match".
      const getResp = await fetch(readUrl + (readUrl.includes('?') ? '&' : '?') + '_=' + Date.now() + Math.random().toString(36).slice(2, 6), {
        cache: "no-store",
        headers: { "Authorization": "Bearer " + token, "Accept": "application/vnd.github.v3+json" }
      });
      if (!getResp.ok) throw await githubError("GitHub read failed", getResp);
      const fileData = await getResp.json();
      const rawJson = decodeURIComponent(escape(atob(fileData.content)));
      const cacheObj = JSON.parse(rawJson);

      jobIds.forEach(function(jobId) {
        if (!cacheObj[jobId]) cacheObj[jobId] = {};
        cacheObj[jobId].status = pending[jobId].status;
        cacheObj[jobId].updated_at = pending[jobId].updated_at;
      });

      const putResp = await fetch(apiUrl, {
        method: "PUT",
        headers: { "Authorization": "Bearer " + token, "Accept": "application/vnd.github.v3+json" },
        body: JSON.stringify({
          message: "Update job status (" + jobIds.length + " change(s)) from dashboard",
          content: btoa(unescape(encodeURIComponent(JSON.stringify(cacheObj, null, 2)))),
          sha: fileData.sha,
          ...(DATA_BRANCH ? { branch: DATA_BRANCH } : {})
        })
      });

      if (putResp.status === 409 && attempt === 0) {
        continue;
      }
      if (!putResp.ok) throw await githubError("GitHub write failed", putResp);

      syncing = false;
      const synced = loadSynced();
      jobIds.forEach(function(id) { synced[id] = pending[id]; });
      localStorage.setItem(STORAGE_SYNCED_KEY, JSON.stringify(synced));
      savePending({});
      syncBtn.disabled = false;
      syncBtn.innerText = 'Synced \u2713';
      setTimeout(updatePendingBadge, 1500);
      return;
    } catch (e) {
      syncing = false;
      alert("Sync failed: " + e.message + ". Your changes are still saved in this browser -- try Sync again.");
      syncBtn.disabled = false;
      syncBtn.innerText = 'Sync Now';
      return;
    }
  }
  syncing = false;
  alert("Sync failed after retry (repo changed twice). Try again.");
  syncBtn.disabled = false;
  syncBtn.innerText = 'Sync Now';
}

async function githubError(prefix, resp) {
  let detail = "";
  try { detail = (await resp.json()).message || ""; } catch (e) { /* body was not JSON */ }
  let hint = "";
  if (resp.status === 404) hint = " (check the repo name, and that your token has access to this repo with Contents: read & write)";
  if (resp.status === 401) hint = " (the token is invalid or expired)";
  if (resp.status === 403) hint = " (the token lacks write access, or you are rate limited)";
  return new Error(prefix + ": HTTP " + resp.status + (detail ? " - " + detail : "") + hint);
}

function sortTable(colIndex, type) {
  const table = document.getElementById('jobTable');
  const tbody = table.querySelector('tbody');
  const rows = Array.from(tbody.querySelectorAll('tr'));
  const th = table.querySelectorAll('th')[colIndex];
  const asc = !th.classList.contains('asc');

  table.querySelectorAll('th').forEach(function(h) { h.classList.remove('asc', 'desc'); });
  th.classList.add(asc ? 'asc' : 'desc');

  rows.sort(function(a, b) {
    let va = a.children[colIndex].innerText.trim();
    let vb = b.children[colIndex].innerText.trim();
    if (type === 'number') {
      va = parseFloat(va) || 0;
      vb = parseFloat(vb) || 0;
      return asc ? va - vb : vb - va;
    }
    return asc ? va.localeCompare(vb) : vb.localeCompare(va);
  });

  rows.forEach(function(r) { tbody.appendChild(r); });
}
