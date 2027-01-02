const _rawFetch = window.fetch.bind(window);
const _isHaProxy = window.location.pathname.indexOf('/brewbyproxy/') !== -1 || window.location.pathname.indexOf('/bookoo_lm_pi/') !== -1;
const _apiPrefix = '/' + 'api/';
window.fetch = async (input, init) => {
  const opts = Object.assign({}, init || {});
  const urlStr = (typeof input === 'string') ? input : (input && input.url ? input.url : '');
  const sess = _isHaProxy ? null : BK_AUTH.loadSession();
  if (sess && urlStr) {
    try {
      const u = new URL(urlStr, window.location.origin);
      if (u.origin === window.location.origin && u.pathname.startsWith(_apiPrefix)) {
        const method = (opts.method || 'GET').toUpperCase();
        const bodyStr = (typeof opts.body === 'string') ? opts.body : '';
        const hdrs = new Headers(opts.headers || {});
        if (!hdrs.has('Authorization')) {
          hdrs.set('Authorization', BK_AUTH.buildHeader(sess, method, u.pathname + u.search, bodyStr));
        }
        opts.headers = hdrs;
      }
    } catch (_) {}
  }
  return _rawFetch(input, opts);
};
let _reloadingForAuth = false;
async function handleAuthExpired() {
  if (_reloadingForAuth) return;
  _reloadingForAuth = true;
  BK_AUTH.clearSession();
  try { await _rawFetch('/api/auth/logout', { method: 'POST' }); } catch (_) {}
  window.location.reload();
}
const VALID_TABS = ['live', 'scale', 'brew', 'labs', 'system'];
const NEW_FEATURES = [
  { id: 'smart_flush_filter', tab: 'labs', el: 'smartFlushFilterRow' },
  { id: 'bluetooth_toggle', tab: 'system', el: 'btEnabledRow' },
];
const SEEN_FEATURES_KEY = 'bbp_seen_features';
const LEGACY_SEEN_FEATURES_KEY = 'bk_seen_features';
const SEEN_VERSION_KEY = 'bbp_seen_version';
const LEGACY_SEEN_VERSION_KEY = 'bk_seen_version';
const SESS_NEW_FEATURES_KEY = 'bbp_session_new_features';
const SESS_VISITED_TABS_KEY = 'bbp_session_visited_tabs';
let _activeTab = 'live';
let _sessionNewFeatureIds = [];
let _sessionVisitedTabs = new Set();
let _newFeaturesVersion = null;

function _readJsonArray(store, key) {
  try {
    const raw = store && store.getItem(key);
    const parsed = raw ? JSON.parse(raw) : null;
    return Array.isArray(parsed) ? parsed : null;
  } catch (_) {
    return null;
  }
}

function resolveSessionNewFeatures(features, localStore, sessStore, version, isExistingInstall) {
  const allIds = features.map(f => f.id);
  const existingSess = _readJsonArray(sessStore, SESS_NEW_FEATURES_KEY);
  const seen = _readJsonArray(localStore, SEEN_FEATURES_KEY) || _readJsonArray(localStore, LEGACY_SEEN_FEATURES_KEY);
  let prevVer = null;
  try {
    prevVer = (localStore && (localStore.getItem(SEEN_VERSION_KEY) || localStore.getItem(LEGACY_SEEN_VERSION_KEY))) || null;
  } catch (_) {}

  // Brand-new setup with no prior browser state and no paired scale: seed silently without NEW badges.
  if (seen === null && !prevVer && !isExistingInstall) {
    try {
      localStore && localStore.setItem(SEEN_FEATURES_KEY, JSON.stringify(allIds));
      if (version) localStore && localStore.setItem(SEEN_VERSION_KEY, String(version));
      sessStore && sessStore.setItem(SESS_NEW_FEATURES_KEY, '[]');
    } catch (_) {}
    return [];
  }

  const seenSet = new Set(seen || []);
  const newlyAdded = allIds.filter(id => !seenSet.has(id));
  const activeSet = new Set(existingSess || []);
  newlyAdded.forEach(id => activeSet.add(id));
  const activeIds = allIds.filter(id => activeSet.has(id));

  if (newlyAdded.length || seen === null || (version && prevVer !== String(version))) {
    newlyAdded.forEach(id => seenSet.add(id));
    try {
      localStore && localStore.setItem(SEEN_FEATURES_KEY, JSON.stringify(Array.from(seenSet)));
      if (version) localStore && localStore.setItem(SEEN_VERSION_KEY, String(version));
      sessStore && sessStore.setItem(SESS_NEW_FEATURES_KEY, JSON.stringify(activeIds));
    } catch (_) {}
  }
  return activeIds;
}

function renderNewFeatureIndicators() {
  const activeSet = new Set(_sessionNewFeatureIds);
  const tabHasNew = new Set();
  NEW_FEATURES.forEach(f => {
    const isNew = activeSet.has(f.id);
    if (isNew && !_sessionVisitedTabs.has(f.tab)) tabHasNew.add(f.tab);
    const row = document.getElementById(f.el);
    if (!row) return;
    const host = row.querySelector('.opt-title') || row;
    let pill = row.querySelector('.new-pill[data-new-id="' + f.id + '"]');
    if (isNew && !pill) {
      pill = document.createElement('span');
      pill.className = 'new-pill';
      pill.dataset.newId = f.id;
      pill.textContent = 'NEW';
      host.insertAdjacentElement('afterend', pill);
    } else if (!isNew && pill) {
      pill.remove();
    }
  });
  document.querySelectorAll('[data-new-dot]').forEach(dot => {
    dot.classList.toggle('show', tabHasNew.has(dot.dataset.newDot));
  });
}

function syncNewFeatures(d) {
  const ver = d && d.version ? String(d.version) : '';
  if (!ver || _newFeaturesVersion === ver) return;
  _newFeaturesVersion = ver;
  const sc = (d && (d.scale || d.bookoo)) || {};
  const isExistingInstall = !!(
    sc.bound_mac
    || d.last_shot
    || (function () {
      try { return !!(localStorage.getItem('bbp_conn_open') || localStorage.getItem('bbp_hmac_v1') || localStorage.getItem('bookoo_hmac_v1')); } catch (_) { return false; }
    })()
  );
  _sessionNewFeatureIds = resolveSessionNewFeatures(
    NEW_FEATURES,
    typeof localStorage !== 'undefined' ? localStorage : null,
    typeof sessionStorage !== 'undefined' ? sessionStorage : null,
    ver,
    isExistingInstall
  );
  const visited = _readJsonArray(typeof sessionStorage !== 'undefined' ? sessionStorage : null, SESS_VISITED_TABS_KEY) || [];
  _sessionVisitedTabs = new Set(visited);
  if (_activeTab) {
    _sessionVisitedTabs.add(_activeTab);
    try { sessionStorage.setItem(SESS_VISITED_TABS_KEY, JSON.stringify(Array.from(_sessionVisitedTabs))); } catch (_) {}
  }
  renderNewFeatureIndicators();
}

function switchTab(tabId) {
  const next = VALID_TABS.includes(tabId) ? tabId : 'live';
  _activeTab = next;
  document.querySelectorAll('.tab-btn').forEach(btn => {
    const active = btn.dataset.tab === next;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  document.querySelectorAll('.tab-panel').forEach(panel => {
    panel.classList.toggle('active', panel.id === 'tab-' + next);
  });
  try { sessionStorage.setItem('bbp_active_tab', next); } catch (_) {}
  if (_sessionNewFeatureIds.length) {
    _sessionVisitedTabs.add(next);
    try { sessionStorage.setItem(SESS_VISITED_TABS_KEY, JSON.stringify(Array.from(_sessionVisitedTabs))); } catch (_) {}
    renderNewFeatureIndicators();
  }
}
(function initTab() {
  const hashTab = (window.location.hash || '').replace('#', '');
  let saved = '';
  try { saved = sessionStorage.getItem('bbp_active_tab') || sessionStorage.getItem('bk_active_tab') || ''; } catch (_) {}
  switchTab(VALID_TABS.includes(hashTab) ? hashTab : (VALID_TABS.includes(saved) ? saved : 'live'));
})();
let nameDirty = false;
let standbyDirty = false;
let firstDropDirty = false;
let pairingActive = false;
let releaseActive = false;
let lastLogText = '';
let lastOtaNotesKey = '';
let bridgeVersion = null;
let uptimeAnchorMs = null;
let ghBusy = '';
const advInput = document.getElementById('advName');
advInput.addEventListener('input', () => { nameDirty = true; });
let advNameUnlocked = false;
let lastAdvName = '';
let lastDefaultAdvName = '';
const standbyInput = document.getElementById('standbyInput');
standbyInput.addEventListener('input', () => { standbyDirty = true; });
const firstDropInput = document.getElementById('firstDropInput');
firstDropInput.addEventListener('input', () => { firstDropDirty = true; });
let scannedScales = [];

function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(() => el.classList.remove('show'), 2400);
}

function fmtTimer(sec) {
  const t = Math.max(0, Math.floor(sec * 10));
  const m = String(Math.floor(t / 600) % 60).padStart(2, '0');
  const s = String(Math.floor(t / 10) % 60).padStart(2, '0');
  return `${m}:${s}.${t % 10}`;
}

function fmtCountdown(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}m ${String(r).padStart(2, '0')}s` : `${r}s`;
}

function fmtUptime(totalSec) {
  const s = Math.max(0, Math.floor(totalSec || 0));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const pad = n => String(n).padStart(2, '0');
  if (d > 0) return `${d}d ${pad(h)}h ${pad(m)}m ${pad(r)}s`;
  if (h > 0) return `${h}h ${pad(m)}m ${pad(r)}s`;
  if (m > 0) return `${m}m ${pad(r)}s`;
  return `${r}s`;
}

function renderUptime() {
  if (bridgeVersion === null || uptimeAnchorMs === null) return;
  const sec = Math.max(0, Math.floor((performance.now() - uptimeAnchorMs) / 1000));
  document.getElementById('ver').textContent = `v${bridgeVersion} · up ${fmtUptime(sec)}`;
}

function syncUptime(version, uptimeSec) {
  const verChanged = bridgeVersion !== version;
  bridgeVersion = version;
  const expectedAnchor = performance.now() - Math.max(0, Number(uptimeSec) || 0) * 1000;
  const anchorChanged = uptimeAnchorMs === null || Math.abs(expectedAnchor - uptimeAnchorMs) > 2500;
  if (anchorChanged) {
    uptimeAnchorMs = expectedAnchor;
  }
  if (verChanged || anchorChanged) {
    renderUptime();
  }
}

let _activeBrewLive = false;
let _scaleConnected = false;
let _sseConnected = false;
let _liveRenderMode = false;
let _scaleType = 'none';
let _scaleBrand = 'Scale';
let _scaleBrandSynced = false;
let _scaleCaps = null;

function hasScaleCap(cap) {
  if (!_scaleCaps || typeof _scaleCaps !== 'object') return true;
  return _scaleCaps[cap] !== false;
}

function syncScaleDriverUi(bk) {
  if (!bk) return;
  const nextType = bk.scale_type || 'none';
  const nextBrand = bk.display_name || 'Scale';
  const nextCaps = (bk.capabilities && typeof bk.capabilities === 'object') ? bk.capabilities : null;
  _scaleType = nextType;
  _scaleCaps = nextCaps;
  if (!_scaleBrandSynced || nextBrand !== _scaleBrand) {
    _scaleBrandSynced = true;
    _scaleBrand = nextBrand;
    const isGeneric = !nextBrand || nextBrand.toLowerCase() === 'scale';
    const ctlTitle = document.getElementById('scaleControlsTitle');
    if (ctlTitle) ctlTitle.textContent = isGeneric ? 'Scale Controls' : `${nextBrand} Scale Controls`;
    const relDesc = document.getElementById('releaseDesc');
    if (relDesc) {
      relDesc.textContent = isGeneric
        ? 'Need the official scale app? Release the scale so your phone can connect:'
        : `Need the official ${nextBrand} app? Release the scale so your phone can connect:`;
    }
    const pairLink = document.getElementById('pairShortcut');
    if (pairLink) pairLink.textContent = isGeneric ? 'Pair a scale →' : `Pair a ${nextBrand} scale →`;
    const autoShutLbl = document.getElementById('autoShutdownLbl');
    if (autoShutLbl) {
      autoShutLbl.textContent = isGeneric
        ? 'Auto power-off scale when Linea Mini enters standby'
        : `Auto power-off ${nextBrand} when Linea Mini enters standby`;
    }
    document.querySelectorAll('.brand-name').forEach(el => { el.textContent = nextBrand; });
  }
  const tapHint = document.getElementById('tapGesturesHint');
  if (tapHint) {
    tapHint.textContent = hasScaleCap('tap_chime')
      ? '(emits HA event + 2 beeps; paused while brewing)'
      : '(emits HA event; paused while brewing)';
  }
  if (nextCaps) {
    document.querySelectorAll('[data-cap]').forEach(el => {
      const cap = el.getAttribute('data-cap');
      if (!cap) return;
      if (nextCaps[cap] === false) {
        el.style.display = 'none';
      } else if (el.style.display === 'none' && !['fastStartupRow', 'bkModeSection', 'bkUltraSection'].includes(el.id)) {
        el.style.display = '';
      }
    });
  }
}

const CONN_OPEN_KEY = 'bridge.connDetailsOpen';
let _connDebugText = '';
let _connUserToggled = false;

function setConnDetailsOpen(open) {
  const panel = document.getElementById('connDetails');
  const strip = document.getElementById('connStrip');
  if (!panel || !strip) return;
  panel.hidden = !open;
  strip.setAttribute('aria-expanded', open ? 'true' : 'false');
  strip.classList.toggle('open', open);
}

function toggleConnDetails() {
  const open = document.getElementById('connDetails').hidden;
  _connUserToggled = true;
  setConnDetailsOpen(open);
  try { localStorage.setItem(CONN_OPEN_KEY, open ? '1' : '0'); } catch (_) {}
}

function restoreConnDetails() {
  let open = false;
  try { open = localStorage.getItem(CONN_OPEN_KEY) === '1'; } catch (_) {}
  setConnDetailsOpen(open);
}

function connDebugRows(d) {
  const bk = d.scale || d.bookoo || {};
  const mini = d.mini || {};
  const caps = bk.capabilities || {};
  const relRem = bk.released_remaining_s || 0;
  const yn = v => (v ? 'yes' : 'no');
  const btEnabled = mini.bluetooth_enabled !== false;
  let scaleState = 'not paired';
  if (!btEnabled) scaleState = 'paused (Bluetooth off)';
  else if (relRem > 0) scaleState = `released (${fmtCountdown(relRem)} left)`;
  else if (bk.connected && bk.fresh) scaleState = 'connected, streaming';
  else if (bk.connected) scaleState = 'connected, no fresh weight';
  else if (bk.scanning) scaleState = 'scanning';
  else if (bk.bound_mac) scaleState = 'waiting for scale';
  let miniState = 'standby (not advertising)';
  if (!btEnabled) miniState = 'paused (Bluetooth off)';
  else if (mini.connected) miniState = mini.streaming ? `connected, streaming ${mini.stream_hz} Hz` : 'connected';
  else if (mini.client_subscribed) miniState = 'subscribed, awaiting IDENTIFY';
  else if (mini.advertising) miniState = 'advertising';
  const rows = [
    ['Scale', `${bk.display_name || _scaleBrand} (${bk.scale_type || _scaleType})`],
    ['Scale state', scaleState],
    ['Scale name', bk.bound_name || '—'],
    ['Scale MAC', bk.bound_mac || '—'],
    ['Scale RSSI', (bk.rssi !== null && bk.rssi !== undefined) ? `${bk.rssi} dBm (last scan)` : '—'],
    ['Battery', (bk.battery !== null && bk.battery !== undefined && bk.bound_mac) ? `${bk.battery}%` : '—'],
    ['Flow source', caps.native_flow === false ? 'estimated from weight' : 'scale'],
  ];
  if (bk.firmware_version) rows.push(['Scale firmware', `v${bk.firmware_version}${bk.model ? ` (${bk.model})` : ''}`]);
  if (caps.modes !== false && bk.cmd_notify_subscribed !== undefined) rows.push(['0xFF12 notify', yn(bk.cmd_notify_subscribed)]);
  rows.push(
    ['Mini state', miniState],
    ['Advertised as', mini.advertise_name || '—'],
    ['Bridge BLE MAC', mini.static_mac || '—'],
    ['LM BBW mode', yn(mini.lm_bbw)],
    ['Notify transport', mini.notify_transport || '—'],
    ['Scale off', mini.keepalive_when_off ? '0.00 g keepalive' : 'Smart Standby'],
    ['Bluetooth comms', btEnabled ? 'enabled' : 'paused (System tab)'],
    ['BLE debug log', yn(mini.ble_debug)],
  );
  return rows;
}

// Header capsule state: one vocabulary for scale and Mini (ok / wait / alert / off).
// batt is '' | 'low' | 'crit'; a bolt badge then replaces the green dot.
function connStripState(d) {
  const bk = d.scale || d.bookoo || {};
  const mini = d.mini || {};
  const btEnabled = mini.bluetooth_enabled !== false;
  const released = (bk.released_remaining_s || 0) > 0;
  let bkState = 'wait';
  if (!btEnabled) bkState = 'off';
  else if (!bk.bound_mac || released) bkState = 'alert';
  else if (bk.connected && bk.fresh) bkState = 'ok';
  const hasBatt = bkState === 'ok' && typeof bk.battery === 'number';
  const level = hasBatt ? Math.max(0, Math.min(100, bk.battery)) : null;
  const batt = level === null ? '' : (level < 10 ? 'crit' : (level < 20 ? 'low' : ''));
  const lmState = !btEnabled ? 'off' : (mini.connected ? 'ok' : ((mini.advertising || mini.client_subscribed) ? 'wait' : 'off'));
  const shot = d.active_shot;
  const filterOn = !!mini.smart_flush_filter;
  const shotLive = !!(
    shot
    && shot.state === 'brewing'
    && (!filterOn || shot.cup_present || (shot.first_drop_s !== null && shot.first_drop_s !== undefined))
  );
  const brewing = lmState === 'ok' && (shotLive || (filterOn ? !!mini.brew_by_time_active : !!mini.timer_running));
  const bkTip = !btEnabled ? 'Bluetooth paused (System tab)' : {
    ok: batt === 'crit' ? `Charge the ${_scaleBrand} now – ${level}%`
      : (batt === 'low' ? `Charge the ${_scaleBrand} soon – ${level}%`
        : `${_scaleBrand} connected${level === null ? '' : ` – battery ${level}%`}`),
    wait: bk.connected ? `${_scaleBrand} connected, waiting for weight` : `${_scaleBrand} asleep or out of range`,
    alert: released ? `${_scaleBrand} released for the phone app` : 'No scale paired',
  }[bkState];
  const lmTip = !btEnabled
    ? 'Linea Mini advertising paused (Bluetooth off)'
    : { ok: brewing ? 'Linea Mini brewing' : 'Linea Mini connected', wait: 'Linea Mini on standby', off: 'Linea Mini not connected' }[lmState];
  return { bk: bkState, lm: lmState, level, batt, brewing, bkTip, lmTip };
}

function syncConnStrip(d) {
  // First run: open the details so the "Pair a scale" link is visible without a click.
  if (!(d.scale || d.bookoo || {}).bound_mac && !_connUserToggled) setConnDetailsOpen(true);
  const st = connStripState(d);
  const bkDev = document.getElementById('bkDev');
  const lmDev = document.getElementById('lmDev');
  bkDev.dataset.state = st.bk;
  lmDev.dataset.state = st.lm;
  if (st.batt) bkDev.dataset.batt = st.batt; else delete bkDev.dataset.batt;
  if (st.brewing) lmDev.dataset.brewing = ''; else delete lmDev.dataset.brewing;
  document.getElementById('bkLvl').setAttribute('width', st.level === null ? '0' : (st.level / 10).toFixed(2));
  const tip = `${st.bkTip} · ${st.lmTip}`;
  const strip = document.getElementById('connStrip');
  strip.title = tip;
  strip.setAttribute('aria-label', `${tip}. Connection details`);
  const rows = connDebugRows(d);
  _connDebugText = rows.map(([k, v]) => `${k}: ${v}`).join('\n');
  const dl = document.getElementById('connDebug');
  if (dl.dataset.txt !== _connDebugText) {
    dl.dataset.txt = _connDebugText;
    dl.replaceChildren(...rows.flatMap(([k, v]) => {
      const dt = document.createElement('dt'); dt.textContent = k;
      const dd = document.createElement('dd'); dd.textContent = v;
      return [dt, dd];
    }));
  }
}

async function copyText(txt) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(txt);
      return true;
    }
  } catch (e) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = txt;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, txt.length);
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch (e) {
    return false;
  }
}

async function copyConnDebug() {
  const ver = document.getElementById('ver').textContent;  // e.g. "v2.0.0 · up 3h 12m"
  toast(await copyText(`Version: ${ver}\n${_connDebugText}`) ? 'Copied connection details' : 'Copy failed');
}

restoreConnDetails();

async function poll() {
  try {
    const r = await fetch('/api/status', { cache: 'no-store' });
    if (r.status === 401) { await handleAuthExpired(); return; }
    const d = await r.json();
    applyStatus(d);
  } catch (e) {}
}

function isLiveShotVisible(d) {
  const shot = d && d.active_shot;
  if (!shot || (shot.state !== 'brewing' && shot.state !== 'settling')) return false;
  if (!(d.mini && d.mini.smart_flush_filter)) return true;
  return !!(
    shot.cup_present
    || (shot.first_drop_s !== null && shot.first_drop_s !== undefined)
    || shot.state === 'settling'
  );
}

function isBrewProgressVisible(d) {
  if (isLiveShotVisible(d)) return true;
  const mini = (d && d.mini) || {};
  if (!mini.smart_flush_filter) return !!mini.timer_running;
  return !!mini.brew_by_time_active;
}

function appendSafeInlineMarkdown(parent, text) {
  const src = String(text || '');
  const re = /\*\*([^*]+)\*\*|`([^`]+)`/g;
  let last = 0;
  let m;
  while ((m = re.exec(src)) !== null) {
    if (m.index > last) parent.appendChild(document.createTextNode(src.slice(last, m.index)));
    if (m[1] !== undefined) {
      const strong = document.createElement('strong');
      strong.textContent = m[1];
      parent.appendChild(strong);
    } else if (m[2] !== undefined) {
      const code = document.createElement('code');
      code.textContent = m[2];
      parent.appendChild(code);
    }
    last = re.lastIndex;
  }
  if (last < src.length) parent.appendChild(document.createTextNode(src.slice(last)));
}

function renderOtaReleaseNotes(container, notesText, releaseUrl) {
  container.textContent = '';
  const lines = String(notesText || '').replace(/\r\n/g, '\n').split('\n');
  let list = null;
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) { list = null; continue; }
    const hdrMatch = line.match(/^#{1,4}\s+(.+)$/);
    if (hdrMatch) {
      list = null;
      const hdr = document.createElement('div');
      hdr.className = 'ota-notes-hdr';
      hdr.textContent = hdrMatch[1].trim();
      container.appendChild(hdr);
      continue;
    }
    const bulletMatch = line.match(/^[-*]\s+(.+)$/);
    if (bulletMatch) {
      if (!list) {
        list = document.createElement('ul');
        list.className = 'ota-notes-list';
        container.appendChild(list);
      }
      const li = document.createElement('li');
      appendSafeInlineMarkdown(li, bulletMatch[1]);
      list.appendChild(li);
      continue;
    }
    list = null;
    const p = document.createElement('div');
    p.style.margin = '4px 0';
    appendSafeInlineMarkdown(p, line);
    container.appendChild(p);
  }
  if (typeof releaseUrl === 'string' && releaseUrl.startsWith('https://github.com/')) {
    const a = document.createElement('a');
    a.className = 'ota-notes-link';
    a.href = releaseUrl;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.textContent = 'View full release on GitHub ↗';
    container.appendChild(a);
  }
}

function applyStatus(d) {
  try {
    const sc = d.scale || d.bookoo || {};
    syncUptime(d.version, d.uptime_s);
    syncNewFeatures(d);
    syncAuthUi(!!(d.auth && d.auth.enabled));
    syncScaleDriverUi(sc);

    const wEl = document.getElementById('weight');
    if (sc.connected && sc.fresh) {
      wEl.textContent = `${sc.grams.toFixed(2)} g`;
      wEl.classList.remove('stale');
    } else {
      wEl.textContent = '--.- g';
      wEl.classList.add('stale');
    }
    document.getElementById('timer').textContent = fmtTimer(d.mini.timer_s || 0);
    document.getElementById('flow').textContent = `${(sc.flow_gps || 0).toFixed(2)} g/s`;
    document.getElementById('batt').textContent = sc.connected ? `${sc.battery}%` : '--%';
    document.getElementById('tareBtn').disabled = !sc.connected;

    // Live target-dose progress bar (shown only during active brewing / settling)
    const doseWrap = document.getElementById('doseBarWrap');
    const inActiveBrew = isBrewProgressVisible(d);
    const targetDose = (d.active_shot && d.active_shot.target_dose_g) || d.mini.target_dose_g;
    if (doseWrap && inActiveBrew && d.mini.connected && targetDose && Number(targetDose) > 0) {
      const tgt = Number(targetDose);
      const curG = (d.active_shot && typeof d.active_shot.current_weight_g === 'number')
        ? Math.max(0, d.active_shot.current_weight_g)
        : (sc.connected && sc.fresh ? Math.max(0, Number(sc.grams) || 0) : 0);
      const pct = Math.max(0, Math.min(100, (curG / tgt) * 100));
      doseWrap.style.display = 'block';
      document.getElementById('doseBarLbl').textContent = d.mini.brew_by_time_enabled
        ? `BBT ${Number(d.mini.brew_by_time_sec || 28).toFixed(0)}s · TARGET ${tgt.toFixed(1)} g`
        : `TARGET DOSE ${tgt.toFixed(1)} g`;
      document.getElementById('doseBarVal').textContent = `${curG.toFixed(1)} / ${tgt.toFixed(1)} g · ${Math.round(pct)}%`;
      const fill = document.getElementById('doseBarFill');
      fill.style.width = `${pct.toFixed(1)}%`;
      fill.className = 'dose-fill' + (curG > tgt * 1.05 ? ' over' : (curG >= tgt * 0.94 ? ' near' : ''));
    } else if (doseWrap) {
      doseWrap.style.display = 'none';
    }

    const scaleConn = !!sc.connected;
    _scaleConnected = scaleConn;
    const relRem = sc.released_remaining_s || 0;
    releaseActive = relRem > 0;
    document.getElementById('smoothCheck').disabled = !scaleConn;
    if (scaleConn && sc.flow_smoothing !== null && sc.flow_smoothing !== undefined) {
      document.getElementById('smoothCheck').checked = !!sc.flow_smoothing;
    }
    const beepSel = document.getElementById('beepSelect');
    beepSel.disabled = !scaleConn;
    if (scaleConn && sc.buzzer_level !== null && sc.buzzer_level !== undefined && document.activeElement !== beepSel) {
      beepSel.value = String(sc.buzzer_level);
    }
    standbyInput.disabled = !scaleConn;
    document.getElementById('standbyBtn').disabled = !scaleConn;
    if (scaleConn && sc.standby_minutes !== null && sc.standby_minutes !== undefined && !standbyDirty && document.activeElement !== standbyInput) {
      standbyInput.value = String(sc.standby_minutes);
    }
    document.getElementById('tareStartBtn').disabled = !scaleConn;
    document.getElementById('shutdownBtn').disabled = !scaleConn;
    const relBtn = document.getElementById('releaseBtn');
    relBtn.textContent = releaseActive
      ? `Resume Auto-Reconnect (${fmtCountdown(relRem)})`
      : `Release ${_scaleBrand} (5 min)`;
    relBtn.className = releaseActive ? 'primary' : '';

    const btEnabled = d.mini.bluetooth_enabled !== false;
    const scaleDot = document.getElementById('bkDot');
    scaleDot.className = 'dot ' + (!btEnabled ? '' : (sc.connected && sc.fresh ? 'ok' : ((sc.bound_mac && !releaseActive) ? 'wait' : '')));
    document.getElementById('forgetBtn').disabled = !sc.bound_mac;
    document.getElementById('bkTitle').textContent = sc.bound_name ? `${_scaleBrand} · ${sc.bound_name}` : `${_scaleBrand} Scale`;
    const scaleMeta = [];
    if (sc.model) scaleMeta.push(sc.model === 'ultra' ? 'Ultra' : 'Mini');
    if (sc.firmware_version) scaleMeta.push(`v${sc.firmware_version}`);
    if (sc.current_mode_label) scaleMeta.push(sc.current_mode_label);
    if (sc.serial_number) scaleMeta.push(sc.serial_number);
    const scaleMetaStr = scaleMeta.length ? ` · ${scaleMeta.join(' · ')}` : '';
    document.getElementById('bkSub').textContent = !btEnabled
      ? 'Bluetooth comms paused (re-enable in System tab)'
      : (releaseActive
        ? `Released for official ${_scaleBrand} app (${fmtCountdown(relRem)} left)`
        : (sc.connected
          ? `Connected (${sc.battery}%)${scaleMetaStr} · ${sc.bound_mac || ''}`
          : (sc.bound_mac ? `Waiting for ${sc.bound_mac}...` : 'No scale paired — click Scan Scales to choose one')));
    const pairShortcut = document.getElementById('pairShortcut');
    if (pairShortcut) pairShortcut.style.display = sc.bound_mac ? 'none' : 'inline-block';
    const scaleFw = sc.firmware_update || null;
    const scaleFwAvail = !!(scaleFw && scaleFw.update_available);
    const scaleTabDot = document.getElementById('scaleTabDot');
    if (scaleTabDot) scaleTabDot.classList.toggle('show', releaseActive || scaleFwAvail || sc.bbw_compatible_mode === false);
    const scaleFwSec = document.getElementById('scaleFwSection');
    if (scaleFwSec && hasScaleCap('firmware_check') && scaleFw && (scaleFw.installed_version || scaleFw.latest_version)) {
      scaleFwSec.style.display = 'block';
      const mdl = scaleFw.model === 'ultra' ? 'BOOKOO Ultra' : (scaleFw.model === 'mini' ? 'BOOKOO Mini' : 'BOOKOO Scale');
      document.getElementById('scaleFwTitle').textContent = `${mdl} Firmware`;
      const instTxt = scaleFw.installed_version ? `v${scaleFw.installed_version}` : 'unknown';
      const latTxt = scaleFw.latest_version ? `v${scaleFw.latest_version}` : 'not checked yet';
      const agoTxt = (scaleFw.last_checked_ago_s !== null && scaleFw.last_checked_ago_s !== undefined)
        ? ` · checked ${fmtUptime(scaleFw.last_checked_ago_s)} ago` : '';
      document.getElementById('scaleFwSub').textContent = `Installed ${instTxt} · Latest ${latTxt}${agoTxt}`;
      const fwBadge = document.getElementById('scaleFwBadge');
      if (scaleFw.update_available) {
        fwBadge.textContent = `v${scaleFw.latest_version}`;
        fwBadge.className = 'badge fast';
        fwBadge.title = `Update available: v${scaleFw.latest_version}`;
        fwBadge.setAttribute('aria-label', `Update available: v${scaleFw.latest_version}`);
      } else if (scaleFw.installed_version && scaleFw.latest_version) {
        fwBadge.textContent = '✓';
        fwBadge.className = 'fw-ok';
        fwBadge.title = 'Up to date';
        fwBadge.setAttribute('aria-label', 'Up to date');
      } else {
        fwBadge.textContent = scaleFw.checking ? '…' : '?';
        fwBadge.className = 'badge';
        fwBadge.title = scaleFw.checking ? 'Checking...' : 'Unknown';
        fwBadge.setAttribute('aria-label', fwBadge.title);
      }
      const chkBtn = document.getElementById('scaleFwCheckBtn');
      if (chkBtn) chkBtn.disabled = !!scaleFw.checking;
      const fwBanner = document.getElementById('scaleFwBanner');
      if (scaleFw.update_available) {
        fwBanner.className = 'ota-banner show';
        document.getElementById('scaleFwBannerMsg').textContent =
          `Update available: v${scaleFw.installed_version} → v${scaleFw.latest_version}. Click "Release ${_scaleBrand} (5 min)" below and update via the official BOOKOO N app.`;
        const notesWrap = document.getElementById('scaleFwNotesWrap');
        if (scaleFw.release_notes) {
          notesWrap.style.display = 'block';
          document.getElementById('scaleFwNotes').textContent = scaleFw.release_notes;
        } else {
          notesWrap.style.display = 'none';
        }
      } else if (scaleFw.last_error) {
        fwBanner.className = 'ota-banner show err';
        document.getElementById('scaleFwBannerMsg').textContent = `Firmware check error: ${scaleFw.last_error}`;
        document.getElementById('scaleFwNotesWrap').style.display = 'none';
      } else {
        fwBanner.className = 'ota-banner';
      }
    } else if (scaleFwSec) {
      scaleFwSec.style.display = 'none';
    }
    document.getElementById('autoCompatibleModeCheck').checked = sc.auto_compatible_mode !== false;
    document.getElementById('tapGesturesCheck').checked = sc.tap_gestures_enabled !== false;
    document.getElementById('autoTareOnCupCheck').checked = sc.auto_tare_on_cup !== false;
    const fsRow = document.getElementById('fastStartupRow');
    const hasFastStartup = hasScaleCap('fast_startup') && scaleConn && (
      sc.fast_startup !== null && sc.fast_startup !== undefined
      || (sc.model === 'mini' && (sc.firmware_raw || 0) >= 151)
    );
    if (fsRow) {
      fsRow.style.display = hasFastStartup ? 'flex' : 'none';
      const fsSel = document.getElementById('fastStartupSel');
      if (hasFastStartup && fsSel && sc.fast_startup !== null && sc.fast_startup !== undefined && document.activeElement !== fsSel) {
        fsSel.value = sc.fast_startup ? '1' : '0';
      }
    }
    const tgChk = document.getElementById('touchGuardCheck');
    const tgHint = document.getElementById('touchGuardHint');
    const hasTouchGuard = hasScaleCap('touch_guard') && scaleConn && (
      sc.touch_guard !== null && sc.touch_guard !== undefined
      || (sc.model === 'mini' && (sc.firmware_raw || 0) >= 151)
    );
    if (tgChk) {
      tgChk.disabled = !hasTouchGuard;
      if (sc.touch_guard !== null && sc.touch_guard !== undefined) {
        tgChk.checked = !!sc.touch_guard;
      } else if (!scaleConn) {
        tgChk.checked = false;
      }
      if (tgHint) {
        tgHint.textContent = hasTouchGuard
          ? '(Mini v1.5.1+ · guards accidental short-hold mode switch & power-off)'
          : (scaleConn ? '(requires BOOKOO Mini v1.5.1+)' : '(connect BOOKOO Mini v1.5.1+ to configure)');
      }
    }
    const bkModeSec = document.getElementById('bkModeSection');
    const hasMode = scaleConn && sc.current_mode !== null && sc.current_mode !== undefined;
    bkModeSec.style.display = hasMode ? 'block' : 'none';
    if (hasMode) {
      const isUltra = sc.model === 'ultra';
      document.getElementById('bkModeOpt2').textContent = isUltra ? 'Ratio' : 'Auto';
      document.getElementById('modeVis2Lbl').textContent = isUltra ? 'Ratio' : 'Auto';
      document.getElementById('modeVis3Wrap').style.display = isUltra ? 'flex' : 'none';
      const badge = document.getElementById('bkModeBadge');
      badge.textContent = sc.current_mode_label || `Mode ${sc.current_mode}`;
      badge.style.color = sc.bbw_compatible_mode === false ? 'var(--amber)' : 'var(--green)';
      const mSel = document.getElementById('bkModeSelect');
      if (document.activeElement !== mSel) mSel.value = String(sc.current_mode);
      const mask = sc.enabled_modes_mask;
      if (mask !== null && mask !== undefined) {
        [0, 1, 2, 3].forEach(idx => {
          const el = document.getElementById(`modeVis${idx}`);
          if (el) el.checked = ((mask >> idx) & 1) === 1;
        });
      }
    }
    const bkUltraSec = document.getElementById('bkUltraSection');
    const showUltra = scaleConn && sc.model === 'ultra';
    bkUltraSec.style.display = showUltra ? 'block' : 'none';
    if (showUltra && sc.ultra) {
      const u = sc.ultra;
      const wl = document.getElementById('ultraWeightLimitSel');
      if (u.weight_limit_code && document.activeElement !== wl) wl.value = String(u.weight_limit_code);
      const bc = document.getElementById('ultraBodyColorSel');
      if (u.body_color_code && document.activeElement !== bc) bc.value = String(u.body_color_code);
      const ast = document.getElementById('ultraAutoStopSel');
      if (u.auto_stop_timing !== null && u.auto_stop_timing !== undefined && document.activeElement !== ast) {
        ast.value = String(u.auto_stop_timing);
      }
    }

    const lmDot = document.getElementById('lmDot');
    lmDot.className = 'dot ' + (d.mini.connected ? 'ok' : ((d.mini.advertising || d.mini.client_subscribed) ? 'wait' : ''));
    document.getElementById('lmTitle').textContent = `Linea Mini (${d.mini.advertise_name})`;
    const pairRem = d.mini.pairing_remaining_s || 0;
    pairingActive = pairRem > 0;
    document.getElementById('pairBtn').textContent = pairingActive
      ? `Stop Pairing / Test (${pairRem}s)`
      : 'Pairing / Test Mode (3m)';
    document.getElementById('keepaliveCheck').checked = !!d.mini.keepalive_when_off;
    document.getElementById('autoShutdownCheck').checked = d.mini.auto_shutdown_on_standby !== false;
    document.getElementById('readyChimeCheck').checked = d.mini.ready_chime_enabled !== false;
    document.getElementById('firstDropCheck').checked = !!d.mini.timer_start_on_first_drop;
    if (d.mini.first_drop_threshold_g !== null && d.mini.first_drop_threshold_g !== undefined && !firstDropDirty && document.activeElement !== firstDropInput) {
      firstDropInput.value = Number(d.mini.first_drop_threshold_g).toFixed(1);
    }
    const bbt = d.mini.brew_by_time || {};
    const bbtReady = !!bbt.ready;
    const bbtRefs = Number(bbt.reference_shots || 0);
    const bbtMin = Math.max(1, Number(bbt.min_reference_shots || 3));
    const bbtPct = Math.min(100, Math.round((bbtRefs / bbtMin) * 100));
    document.getElementById('bbtStatusText').textContent = bbt.status_text || `Gathering BBW data (${bbtRefs}/${bbtMin} real BBW shots)`;
    const bbtProg = document.getElementById('bbtProg');
    bbtProg.className = 'exp-prog' + (bbtReady ? ' ready' : '');
    document.getElementById('bbtProgBar').style.width = `${bbtPct}%`;
    const bbtChk = document.getElementById('bbtEnableCheck');
    bbtChk.disabled = !bbtReady;
    bbtChk.checked = bbtReady && !!d.mini.brew_by_time_enabled;
    const sffChk = document.getElementById('smartFlushFilterCheck');
    if (sffChk) sffChk.checked = !!d.mini.smart_flush_filter;
    const doseTxt = (d.mini.target_dose_g !== null && d.mini.target_dose_g !== undefined)
      ? `(active Dose ${Number(d.mini.target_dose_g).toFixed(1)}g)`
      : (d.mini.connected ? "(select Dose 1 or 2 — Continuous won't auto-stop)" : '');
    document.getElementById('bbtDoseHint').textContent = doseTxt;
    document.getElementById('bbtFirstDropCheck').checked = !!d.mini.brew_by_time_from_first_drop;
    if (d.mini.brew_by_time_sec !== null && d.mini.brew_by_time_sec !== undefined && !bbtSecDirty && document.activeElement !== bbtSecInput) {
      bbtSecInput.value = Number(d.mini.brew_by_time_sec).toFixed(1);
    }
    document.getElementById('bleDebugCheck').checked = !!d.mini.ble_debug;
    const btChk = document.getElementById('btEnabledCheck');
    if (btChk) btChk.checked = btEnabled;
    const btBadge = document.getElementById('btStatusBadge');
    if (btBadge) {
      btBadge.textContent = btEnabled ? 'Active' : 'Paused';
      btBadge.className = 'badge ' + (btEnabled ? 'ok' : 'fast');
    }
    const pairBtnEl = document.getElementById('pairBtn');
    if (pairBtnEl) pairBtnEl.disabled = !btEnabled;

    if (!btEnabled) {
      document.getElementById('lmSub').textContent = 'Bluetooth comms paused (re-enable in System tab)';
    } else if (d.mini.connected) {
      const srcTag = sc.connected && sc.fresh ? '' : ' · 0.00g Keepalive';
      document.getElementById('lmSub').textContent =
        `Connected${d.mini.lm_bbw ? ' · LM BBW' : ''}${srcTag}${d.mini.streaming ? ` · ${d.mini.stream_hz} Hz` : ''}`;
    } else if (d.mini.client_subscribed) {
      document.getElementById('lmSub').textContent = 'Client subscribed (awaiting IDENTIFY...)';
    } else if (d.mini.advertising) {
      document.getElementById('lmSub').textContent = pairingActive
        ? `Advertising ${d.mini.advertise_name} (Pairing/Test ${pairRem}s)`
        : `Advertising ${d.mini.advertise_name}`;
    } else {
      const standbyScaleLabel = (_scaleBrand && _scaleBrand.toLowerCase() !== 'scale') ? _scaleBrand : 'scale';
      document.getElementById('lmSub').textContent = `Smart Standby (advertises when ${standbyScaleLabel} turns ON)`;
    }

    document.getElementById('staticMac').textContent = d.mini.static_mac || 'Unavailable';
    lastAdvName = d.mini.advertise_name || '';
    lastDefaultAdvName = d.mini.default_advertise_name || '';
    if (!nameDirty && document.activeElement !== advInput) {
      advInput.value = lastAdvName || lastDefaultAdvName || '';
    }
    const advDefaultPreview = document.getElementById('advDefaultPreview');
    if (advDefaultPreview) {
      advDefaultPreview.textContent = lastDefaultAdvName || 'LMZ-XXXXXX';
    }
    const advNameHint = document.getElementById('advNameHint');
    if (advNameHint) {
      const defLabel = lastDefaultAdvName || lastAdvName || 'LMZ-XXXXXX';
      advNameHint.textContent = d.mini.advertise_name_is_custom
        ? `Custom BLE name active (MAC default: ${defLabel}) — click Unlock to edit or reset.`
        : `Locked to default MAC postfix (${defLabel}) for La Marzocco Coffee Station compatibility.`;
    }

    if (d.ota) {
      document.getElementById('ghRepo').textContent = d.ota.github_repo || 'BarYamin/BrewByProxy';
      const ch = d.ota.channel === 'beta' ? 'beta' : 'stable';
      const st = document.getElementById('ghChannelState');
      st.textContent = ch === 'beta' ? 'Beta (Experimental)' : 'Stable';
      st.style.color = ch === 'beta' ? '#ffd54f' : '#4fc3f7';
      const chSel = document.getElementById('otaChannelSel');
      if (chSel && document.activeElement !== chSel) chSel.value = ch;

      const checking = !!d.ota.checking || ghBusy === 'check';
      const updAvail = !!d.ota.update_available;
      const latestVer = d.ota.latest_version || null;
      const curVer = d.ota.current_version || d.version || '';
      const pollMin = Math.max(1, Math.round((d.ota.poll_interval_s || 900) / 60));
      const agoTxt = (d.ota.last_checked_ago_s !== null && d.ota.last_checked_ago_s !== undefined)
        ? ` · checked ${fmtCountdown(d.ota.last_checked_ago_s)} ago`
        : '';
      const relTag = (d.ota.release && d.ota.release.tag_name) ? ` · ${d.ota.release.tag_name}` : '';

      const updEl = document.getElementById('ghUpdateStatus');
      if (checking) {
        updEl.textContent = `Checking GitHub Releases (${ch}) for latest version...`;
        updEl.style.color = '#ffa726';
      } else if (updAvail && latestVer) {
        updEl.textContent = `Update available (${ch}): v${latestVer} (installed v${curVer}${agoTxt})`;
        updEl.style.color = '#66bb6a';
      } else if (latestVer) {
        updEl.textContent = `Up to date — latest ${ch} is v${latestVer}${relTag}${agoTxt} (auto-checks every ${pollMin}m)`;
        updEl.style.color = '#90a4ae';
      } else if (d.ota.last_error) {
        updEl.textContent = `Last check failed: ${d.ota.last_error}${agoTxt}`;
        updEl.style.color = '#ef9a9a';
      } else {
        updEl.textContent = `Auto-checks every ${pollMin} min — click Check Latest to check now`;
        updEl.style.color = '#90a4ae';
      }

      const checkBtn = document.getElementById('ghCheckBtn');
      const pullBtn = document.getElementById('ghPullBtn');
      checkBtn.disabled = checking || ghBusy === 'pull';
      checkBtn.textContent = checking ? 'Checking...' : 'Check Latest';
      pullBtn.disabled = !updAvail || checking || !!ghBusy;
      const sysTabDot = document.getElementById('sysTabDot');
      if (sysTabDot) sysTabDot.classList.toggle('show', !!updAvail);
      pullBtn.textContent = ghBusy === 'pull'
        ? 'Installing...'
        : (updAvail && latestVer ? `Pull & Install v${latestVer}` : 'Pull & Install');

      const notesWrap = document.getElementById('ghNotesWrap');
      const notesSummary = document.getElementById('ghNotesSummary');
      const notesBody = document.getElementById('ghNotesBody');
      const relNotes = (d.ota.release && d.ota.release.release_notes) ? String(d.ota.release.release_notes) : '';
      const relUrl = (d.ota.release && d.ota.release.html_url) ? String(d.ota.release.html_url) : '';
      if (notesWrap && notesBody) {
        if (updAvail && relNotes) {
          const notesKey = `${latestVer || ''}|${relNotes}|${relUrl}`;
          notesWrap.style.display = 'block';
          if (notesSummary) notesSummary.textContent = latestVer ? `What's new in v${latestVer}` : "What's new";
          if (notesKey !== lastOtaNotesKey) {
            lastOtaNotesKey = notesKey;
            renderOtaReleaseNotes(notesBody, relNotes, relUrl);
          }
        } else {
          notesWrap.style.display = 'none';
          lastOtaNotesKey = '';
        }
      }
    }

    if (Array.isArray(d.logs)) {
      const lb = document.getElementById('logBox');
      const newLogs = d.logs.join('\n');
      const sel = window.getSelection ? window.getSelection().toString() : '';
      if (newLogs !== lastLogText && !sel) {
        const atBottom = lb.scrollHeight - lb.scrollTop - lb.clientHeight < 30;
        lb.textContent = newLogs;
        lastLogText = newLogs;
        if (atBottom) lb.scrollTop = lb.scrollHeight;
      }
    }
    syncConnStrip(d);
    _activeBrewLive = !!(d.active_shot || (d.mini && d.mini.timer_running));
    if (isLiveShotVisible(d)) {
      renderLiveExtraction(d.active_shot);
    } else {
      const exitedLive = _liveRenderMode;
      if (exitedLive) {
        _liveRenderMode = false;
        const hdr = document.getElementById('shotCardTitle');
        if (hdr) hdr.textContent = 'Last Shot & Dial-In';
      }
      const shotChanged = syncLastShot(d.last_shot || null);
      if (exitedLive && !shotChanged) {
        renderSelectedShot();
        fetchShotHistory();
      }
    }
  } catch (e) {}
}
