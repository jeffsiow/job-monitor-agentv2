// Runs dashboard.js against a tiny fake DOM + fake GitHub API and prints a JSON report.
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const scenario = process.argv[3];  // "sync_twice" | "reload_before_rebuild" | "reload_after_rebuild"

function makeEnv(store, builtAt, github) {
  const els = {};
  const el = (id) => els[id] || (els[id] = {
    id, style: {}, value: '', defaultValue: 'o/r', innerText: '', disabled: false, classList: {add() {}, remove() {}},
    setAttribute(k, v) { this[k] = v; }, getAttribute() { return ''; }, querySelector() { return null; },
    querySelectorAll() { return []; },
  });
  const row = el('job-row-j1'); row.status = 'dismissed';
  row.setAttribute = function(k, v) { if (k === 'data-status') this.status = v; };
  const document = { getElementById: el, querySelectorAll: () => [], querySelector: () => null };
  const localStorage = {
    getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; },
  };
  const alerts = [];
  const fn = new Function('document', 'localStorage', 'fetch', 'alert', 'window', 'setTimeout',
    'const BUILT_AT = ' + JSON.stringify(builtAt) + '; const DATA_BRANCH = "data";\n' + src +
    '\nreturn {syncNow, queueStatusChange, onload: window.onload};');
  const win = {};
  const api = fn(document, localStorage, github, (m) => alerts.push(m), win, () => {});
  win.onload = win.onload || api.onload;
  return {api, win, row, alerts, el};
}

function fakeGithub(state) {
  return async (url, opts) => {
    const method = (opts && opts.method) || 'GET';
    const headers = {ok: true, status: 200, json: async () => ({})};
    if (method === 'GET') {
      state.gets.push(url);
      return {ok: true, status: 200, json: async () => ({sha: 'sha' + state.version, content: Buffer.from(JSON.stringify(state.cache)).toString('base64')})};
    }
    const body = JSON.parse(opts.body);
    if (body.sha !== 'sha' + state.version) return {ok: false, status: 409, json: async () => ({message: 'does not match'})};
    state.cache = JSON.parse(Buffer.from(body.content, 'base64').toString());
    state.version += 1;
    return {ok: true, status: 200, json: async () => ({})};
  };
}

(async () => {
  const store = {gh_pat: 't', gh_repo: 'o/r'};
  const state = {version: 1, cache: {j1: {status: 'dismissed'}, j2: {status: 'dismissed'}}, gets: []};
  const gh = fakeGithub(state);
  const report = {};
  if (scenario === 'sync_twice') {
    const e = makeEnv(store, '2026-12-22T00:00:00Z', gh);
    e.win.onload();
    e.api.queueStatusChange('j1', 'new');
    await e.api.syncNow();
    report.first = state.cache.j1.status;
    report.btnAfterFirst = {disabled: e.el('syncBtn').disabled, text: e.el('syncBtn').innerText};
    e.api.queueStatusChange('j2', 'interested');
    report.btnAfterChange = {disabled: e.el('syncBtn').disabled, text: e.el('syncBtn').innerText};
    await e.api.syncNow();
    report.second = state.cache.j2.status;
    report.alerts = e.alerts;
    report.getsUnique = new Set(state.gets).size === state.gets.length;
  } else {
    const built = scenario === 'reload_before_rebuild' ? '2026-12-22T00:00:00Z' : '2099-01-01T00:00:00Z';
    store.gh_synced_changes = JSON.stringify({j1: {status: 'new', updated_at: '2026-12-22T20:00:00Z'}});
    const e = makeEnv(store, built, gh);
    e.win.onload();
    report.rowStatus = e.row.status;
    report.syncedLeft = Object.keys(JSON.parse(store.gh_synced_changes)).length;
  }
  console.log(JSON.stringify(report));
})();
