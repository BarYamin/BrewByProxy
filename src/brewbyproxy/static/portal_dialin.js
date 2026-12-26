// ---- Dial-in log: beans, per-bean recipe, optional taste coach ---------------------------------
// Layers: bean subtitle under the card title → bean sheet (bottom sheet on phones) · taste pill in
// the card header → panel right below it (taste → one next step) → "Why?" sheet with the checks.

let _dial = { active_id: null, finer_is_lower: true, beans: [] };
let _histAllBeans = false;
let _coachShot = null;
let _tasteOpenFor = null;  // shot id whose taste panel is open
let _activeBeanKey = '';
let _coachEnabled = true;
let _editBeanId = null;

function activeBean() {
  return _dial.beans.find(b => b.id === _dial.active_id) || null;
}

function beanMetaText(b) {
  const parts = [];
  if (b.age_days !== null && b.age_days !== undefined) parts.push(`${b.age_days} d off roast`);
  if (b.dose_in_g) parts.push(`${Number(b.dose_in_g).toFixed(1)} g in`);
  if (b.grind) parts.push(`grind ${b.grind}`);
  return parts.length ? parts.join(' · ') : 'tap to set dose & grind';
}

function beanLineMeta(b) {
  // the subtitle stays quiet: only what is set, no call to action
  const parts = [];
  if (b.dose_in_g) parts.push(`${Number(b.dose_in_g).toFixed(1)} g`);
  if (b.grind) parts.push(`grind ${b.grind}`);
  return parts.length ? ` · ${parts.join(' · ')}` : '';
}

function renderBeanChip(bean) {
  document.getElementById('beanName').textContent = bean ? bean.name : 'House beans';
  document.getElementById('beanMeta').textContent = bean ? beanLineMeta(bean) : '';
}

function setDial(d) {
  _dial = { active_id: d.active_id, finer_is_lower: d.finer_is_lower !== false, beans: d.beans || [] };
}

async function postDialIn(action, payload) {
  const r = await fetch(`/api/dialin/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
  });
  let d = {};
  try { d = await r.json(); } catch (_) {}
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  if (d.beans) setDial(d);
  return d;
}

async function loadDialIn() {
  try {
    const r = await fetch('/api/dialin', { cache: 'no-store' });
    if (!r.ok) return;
    setDial(await r.json());
    renderBeanChip(activeBean());
  } catch (_) {}
}

// ---- sheets (native <dialog>: focus trap, Esc, backdrop) -------------------------------------

function openSheet(id) {
  const dlg = document.getElementById(id);
  if (!dlg.open) {
    if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
  }
  document.documentElement.classList.add('sheet-open');
}

function closeSheet(id) {
  const dlg = document.getElementById(id);
  if (typeof dlg.close === 'function' && dlg.open) dlg.close(); else dlg.removeAttribute('open');
  if (!document.querySelector('dialog[open]')) document.documentElement.classList.remove('sheet-open');
}

function wireSheet(id) {
  const dlg = document.getElementById(id);
  if (!dlg) return;
  // tap on the backdrop closes (the dialog box itself fills the visible sheet)
  dlg.addEventListener('click', e => { if (e.target === dlg) closeSheet(id); });
  dlg.addEventListener('close', () => {
    if (!document.querySelector('dialog[open]')) document.documentElement.classList.remove('sheet-open');
  });
}

// ---- bean sheet ------------------------------------------------------------------------------

function beanRow(b, active) {
  const row = document.createElement('div');
  row.className = 'bean-row';
  const pick = document.createElement('button');
  pick.type = 'button';
  pick.className = 'bean-pick';
  pick.setAttribute('role', 'radio');
  pick.setAttribute('aria-checked', active ? 'true' : 'false');
  const radio = document.createElement('span');
  radio.className = 'radio';
  radio.setAttribute('aria-hidden', 'true');
  const txt = document.createElement('span');
  txt.className = 'bean-txt';
  const name = document.createElement('strong');
  name.textContent = b.name;
  const meta = document.createElement('span');
  meta.className = 'bean-meta';
  meta.textContent = beanMetaText(b) + (b.best_shot_id ? ' · ★ dialed in' : '');
  txt.append(name, meta);
  pick.append(radio, txt);
  pick.onclick = () => selectBean(b.id);
  const edit = document.createElement('button');
  edit.type = 'button';
  edit.className = 'icon-btn';
  edit.setAttribute('aria-label', `Edit ${b.name}`);
  edit.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>';
  edit.onclick = () => editBean(b.id);
  row.append(pick, edit);
  return row;
}

function renderBeanList() {
  const open = _dial.beans.filter(b => !b.archived);
  const done = _dial.beans.filter(b => b.archived);
  document.getElementById('beanList').replaceChildren(...open.map(b => beanRow(b, b.id === _dial.active_id)));
  const doneBox = document.getElementById('beanDone');
  doneBox.hidden = !done.length;
  document.getElementById('beanDoneSum').textContent = `Finished bags (${done.length})`;
  document.getElementById('beanDoneList').replaceChildren(...done.map(b => beanRow(b, false)));
  document.getElementById('coachOnIn').checked = _coachEnabled;
}

function showBeanList() {
  document.getElementById('beanEditView').hidden = true;
  document.getElementById('beanListView').hidden = false;
  renderBeanList();
}

function openBeanSheet() {
  showBeanList();
  openSheet('beanSheet');
}

async function selectBean(id) {
  if (id === _dial.active_id) { closeSheet('beanSheet'); return; }
  try {
    await postDialIn('select', { id });
    renderBeanChip(activeBean());
    closeSheet('beanSheet');
    toast(`Brewing ${activeBean() ? activeBean().name : 'beans'}`);
    renderSelectedShot();
  } catch (e) {
    toast(`Could not switch beans: ${e.message}`);
  }
}

function syncBeanAge() {
  const v = document.getElementById('beanRoastIn').value;
  const hint = document.getElementById('beanAgeHint');
  if (!v) { hint.textContent = ''; return; }
  const days = Math.floor((Date.now() - new Date(`${v}T12:00:00`).getTime()) / 86400000);
  hint.textContent = days < 0 ? 'in the future?' : `${days} days off roast${days < 5 ? ' · still resting' : (days > 45 ? ' · getting stale' : '')}`;
}

function editBean(id) {
  _editBeanId = id;
  const isNew = id === '__new';
  const bean = isNew ? null : _dial.beans.find(b => b.id === id);
  const base = bean || activeBean();  // a new bag starts from the current recipe
  document.getElementById('beanEditTitle').textContent = isNew ? 'New beans' : 'Edit beans';
  document.getElementById('beanNameIn').value = bean ? bean.name : '';
  document.getElementById('beanRoastIn').value = bean && bean.roast_date ? bean.roast_date : '';
  document.getElementById('beanDoseIn').value = base && base.dose_in_g ? Number(base.dose_in_g).toFixed(1) : '';
  document.getElementById('beanGrindIn').value = base && base.grind ? base.grind : '';
  document.getElementById('finerLowerIn').checked = _dial.finer_is_lower !== false;
  document.getElementById('beanArchiveBtn').hidden = !bean || bean.archived;
  syncBeanAge();
  const best = bean && bean.best_shot_id ? cachedShots.find(s => s.id === bean.best_shot_id) : null;
  const bestEl = document.getElementById('beanBest');
  bestEl.hidden = !best;
  bestEl.textContent = best
    ? `★ Dialed in: ${best.dose_in_g ? `${Number(best.dose_in_g).toFixed(1)} g → ` : ''}${Number(best.final_weight_g).toFixed(1)} g`
      + `${best.grind ? ` · grind ${best.grind}` : ''} · ${Number(best.extraction_time_s).toFixed(0)} s`
    : '';
  document.getElementById('beanListView').hidden = true;
  document.getElementById('beanEditView').hidden = false;
  if (!document.getElementById('beanSheet').open) openSheet('beanSheet');
  if (isNew) document.getElementById('beanNameIn').focus();
}

function stepDose(delta) {
  const el = document.getElementById('beanDoseIn');
  const cur = parseFloat(el.value) || 18;
  el.value = Math.min(30, Math.max(5, Math.round((cur + delta) * 10) / 10)).toFixed(1);
}

function stepGrindIn(finer) {
  const el = document.getElementById('beanGrindIn');
  const cur = parseFloat(String(el.value).replace(',', '.'));
  if (!Number.isFinite(cur)) { el.focus(); return; }
  const step = /[.,]5$/.test(el.value) ? 0.5 : 1;
  const lower = finer === (document.getElementById('finerLowerIn').checked);
  const next = Math.max(0, cur + (lower ? -step : step));
  el.value = Number.isInteger(next) ? String(next) : next.toFixed(1);
}

async function saveBean() {
  const isNew = _editBeanId === '__new';
  const payload = {
    name: document.getElementById('beanNameIn').value,
    roast_date: document.getElementById('beanRoastIn').value,
    dose_in_g: document.getElementById('beanDoseIn').value,
    grind: document.getElementById('beanGrindIn').value,
  };
  if (!isNew) payload.id = _editBeanId;
  else if (!payload.name.trim()) { toast('Give the beans a name'); document.getElementById('beanNameIn').focus(); return; }
  try {
    const finer = document.getElementById('finerLowerIn').checked;
    if (finer !== _dial.finer_is_lower) await postDialIn('settings', { finer_is_lower: finer });
    await postDialIn('bean', payload);
    renderBeanChip(activeBean());
    closeSheet('beanSheet');
    toast(isNew ? `Brewing ${activeBean() ? activeBean().name : 'beans'}` : 'Recipe saved');
    fetchShotHistory();
  } catch (e) {
    toast(`Could not save: ${e.message}`);
  }
}

async function archiveBean() {
  const bean = _dial.beans.find(b => b.id === _editBeanId);
  if (!bean || !confirm(`Finished "${bean.name}"? Its shots and best recipe stay in the history.`)) return;
  try {
    await postDialIn('bean', { id: bean.id, archived: true });
    renderBeanChip(activeBean());
    showBeanList();
    toast(`${bean.name} moved to finished bags`);
  } catch (e) {
    toast(`Could not archive: ${e.message}`);
  }
}

function setCoachEnabled(on) {
  _coachEnabled = !!on;
  try { localStorage.setItem('bridge.coachOn', _coachEnabled ? '1' : '0'); } catch (_) {}
  if (typeof renderSelectedShot === 'function') renderSelectedShot();
}

function syncDialInStatus(d) {
  const bean = (d.dial_in && d.dial_in.active_bean) || null;
  const key = JSON.stringify(bean);
  if (key !== _activeBeanKey) {
    _activeBeanKey = key;
    if (bean) {
      const idx = _dial.beans.findIndex(b => b.id === bean.id);
      if (idx >= 0) _dial.beans[idx] = bean; else _dial.beans.unshift(bean);
    }
    _dial.active_id = bean ? bean.id : null;
    renderBeanChip(bean);
  }
  // Live brew ratio next to the target yield
  const valEl = document.getElementById('doseBarVal');
  const wrap = document.getElementById('doseBarWrap');
  const grams = d.bookoo ? Number(d.bookoo.grams) || 0 : 0;
  if (bean && bean.dose_in_g && valEl && wrap && wrap.style.display !== 'none' && d.bookoo && d.bookoo.fresh && grams >= 1) {
    const ratio = grams / Number(bean.dose_in_g);
    valEl.textContent = `${valEl.textContent} · 1:${ratio.toFixed(1)}`;
  }
  const dial = document.getElementById('dialIn');
  if (dial) dial.hidden = !!_liveRenderMode;
}

// ---- shot history filter (this bean / all) ---------------------------------------------------

function dialInVisibleShots() {
  if (_histAllBeans || !_dial.active_id) return cachedShots;
  const mine = cachedShots.filter(s => s.bean_id === _dial.active_id);
  return mine.length ? mine : cachedShots;
}

function renderHistFilter() {
  let bar = document.getElementById('histFilter');
  const hist = document.getElementById('shotHist');
  if (!hist) return;
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'histFilter';
    bar.className = 'seg seg-sm hist-filter';
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', 'Shot history');
    hist.parentNode.insertBefore(bar, hist);
  }
  const bean = activeBean();
  const hasMine = bean && cachedShots.some(s => s.bean_id === bean.id);
  const hasOthers = cachedShots.some(s => !bean || s.bean_id !== bean.id);
  bar.hidden = !(hasMine && hasOthers);
  if (bar.hidden) return;
  bar.replaceChildren();
  [[false, bean.name], [true, 'All beans']].forEach(([all, label]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.setAttribute('aria-pressed', _histAllBeans === all ? 'true' : 'false');
    b.onclick = () => { _histAllBeans = all; renderSelectedShot(); };
    bar.appendChild(b);
  });
}

// ---- taste coach -----------------------------------------------------------------------------

function setPressed(selector, attr, value) {
  document.querySelectorAll(selector).forEach(el => {
    el.setAttribute('aria-pressed', el.getAttribute(attr) === value ? 'true' : 'false');
  });
}

function flowLabel(label) {
  // "Fast — Grind Finer" → "Fast flow": the badge describes the flow; the coach owns the advice.
  const head = String(label || 'Balanced').split(' — ')[0];
  return head === 'Channeling Detected' ? 'Channeling' : `${head} flow`;
}

function setFlowBadge(badge, label) {
  // "Fast flow": the word "flow" is a CSS suffix so phones can drop it (header shares the row)
  const full = flowLabel(label);
  const head = full.replace(/ flow$/, '');
  badge.textContent = head;
  if (head !== full) badge.dataset.suffix = ' flow'; else delete badge.dataset.suffix;
}

const TASTE_WORD = { sour: 'Sour', balanced: 'Balanced', bitter: 'Bitter' };

function syncCoach(shot) {
  _coachShot = shot || null;
  const pill = document.getElementById('tasteAsk');
  const panel = document.getElementById('coach');
  if (!shot || _liveRenderMode || !shot.advice || !_coachEnabled) {
    pill.hidden = true;
    panel.hidden = true;
    return;
  }
  const adv = shot.advice;
  const rated = adv.status !== 'needs_taste';
  const open = _tasteOpenFor === shot.id;
  pill.hidden = false;
  pill.className = `taste-pill ${shot.taste || ''}`;
  pill.setAttribute('aria-expanded', open ? 'true' : 'false');
  pill.title = rated ? adv.action.label : 'How did it taste?';
  document.getElementById('tasteTag').textContent = TASTE_WORD[shot.taste] || 'Taste';
  panel.hidden = !open;
  panel.dataset.status = adv.status;
  setPressed('#coach [data-taste]', 'data-taste', shot.taste || '');
  setPressed('#coach [data-strength]', 'data-strength', shot.strength || '');
  document.getElementById('coachStrength').hidden = !shot.taste;
  document.getElementById('coachNext').hidden = !rated;
  document.getElementById('coachAction').textContent = adv.status === 'dialed' ? '★ Dialed in – keep this recipe' : adv.action.label.replace(/ → /g, '\u00a0→\u00a0');

  const apply = document.getElementById('coachApply');
  const bean = activeBean();
  const g = adv.action.apply && adv.action.apply.grind;
  const canApply = !!(g && bean && shot.bean_id === bean.id && bean.grind !== g && shot.id === (cachedShots[0] || {}).id);
  apply.hidden = !canApply;
  if (canApply) apply.textContent = `Set ${g}`;
  if (document.getElementById('coachWhy').open) renderCoachWhy(shot);
}

function toggleTastePick() {
  if (!_coachShot) return;
  _tasteOpenFor = _tasteOpenFor === _coachShot.id ? null : _coachShot.id;
  syncCoach(_coachShot);
}

function openCoachWhy() {
  if (!_coachShot) return;
  renderCoachWhy(_coachShot);
  openSheet('coachWhy');
}

function renderCoachWhy(shot) {
  const adv = shot.advice;
  document.getElementById('coachDetail').textContent = adv.status === 'needs_taste'
    ? 'Rate the taste first: it decides the next step.'
    : `${adv.action.label}. ${adv.action.detail || ''}`.trim();
  const ul = document.getElementById('coachChecks');
  ul.replaceChildren(...adv.checks.map(c => {
    const li = document.createElement('li');
    li.className = `check ${c.state}`;
    const dot = document.createElement('span');
    dot.className = 'check-dot';
    dot.setAttribute('aria-label', c.state);
    const lbl = document.createElement('span');
    lbl.className = 'check-lbl';
    lbl.textContent = c.label;
    const val = document.createElement('span');
    val.className = 'check-val';
    val.textContent = c.value;
    const tgt = document.createElement('span');
    tgt.className = 'check-tgt';
    tgt.textContent = c.target;
    li.append(dot, lbl, val, tgt);
    if (c.note) {
      const note = document.createElement('span');
      note.className = 'check-note';
      note.textContent = c.note;
      li.appendChild(note);
    }
    return li;
  }));

  const ch = document.getElementById('coachChanges');
  ch.replaceChildren();
  const head = document.createElement('div');
  head.className = 'm-lbl';
  if (!adv.changes.length) {
    const older = cachedShots.some(s => s.bean_id === shot.bean_id && s.started_at < shot.started_at);
    head.textContent = older ? `Same recipe as the last ${shot.bean_name || 'bean'} shot.` : `First shot of ${shot.bean_name || 'these beans'}.`;
    ch.appendChild(head);
  } else {
    head.textContent = `Changed since the last ${shot.bean_name || ''} shot`.trim();
    ch.appendChild(head);
    adv.changes.forEach(c => {
      const row = document.createElement('div');
      row.className = 'change-row';
      row.textContent = `${c.label}: ${c.before} → ${c.after}`;
      ch.appendChild(row);
    });
    if (adv.changes.filter(c => !['Taste', 'Time', 'Yield'].includes(c.label)).length > 1) {
      const warn = document.createElement('div');
      warn.className = 'sub change-warn';
      warn.textContent = 'More than one thing changed: hard to tell which one helped.';
      ch.appendChild(warn);
    }
  }

  const cs = document.getElementById('coachShot');
  cs.replaceChildren();
  const txt = document.createElement('span');
  const parts = [shot.bean_name || 'No beans', shot.dose_in_g ? `${Number(shot.dose_in_g).toFixed(1)} g in` : 'dose in ?', shot.grind ? `grind ${shot.grind}` : 'grind ?'];
  txt.textContent = `This shot: ${parts.join(' · ')}`;
  const edit = document.createElement('button');
  edit.type = 'button';
  edit.className = 'link-btn';
  edit.textContent = 'Correct';
  edit.onclick = () => openShotRecipeForm(shot);
  cs.append(txt, edit);
  document.getElementById('coachPrinciple').textContent = adv.principle;
}

function openShotRecipeForm(shot) {
  const cs = document.getElementById('coachShot');
  cs.replaceChildren();
  const mk = (label, el) => { const l = document.createElement('label'); l.className = 'field'; l.append(label, el); return l; };
  const sel = document.createElement('select');
  sel.add(new Option('No beans', ''));
  _dial.beans.forEach(b => sel.add(new Option(b.name, b.id)));
  sel.value = shot.bean_id || '';
  const dose = document.createElement('input');
  dose.type = 'number'; dose.step = '0.1'; dose.min = '5'; dose.max = '30'; dose.inputMode = 'decimal';
  dose.value = shot.dose_in_g ? Number(shot.dose_in_g).toFixed(1) : '';
  const grind = document.createElement('input');
  grind.type = 'text'; grind.maxLength = 12; grind.inputMode = 'decimal'; grind.value = shot.grind || '';
  const row = document.createElement('div');
  row.className = 'field-row';
  row.append(mk('Dose in (g)', dose), mk('Grind', grind));
  const save = document.createElement('button');
  save.type = 'button'; save.className = 'primary sheet-save'; save.textContent = 'Save for this shot';
  save.onclick = async () => {
    try {
      await postDialIn('shot-recipe', { id: shot.id, bean_id: sel.value, dose_in_g: dose.value, grind: grind.value });
      toast('Shot corrected');
      closeSheet('coachWhy');
      fetchShotHistory();
    } catch (e) {
      toast(`Could not save: ${e.message}`);
    }
  };
  cs.append(mk('Beans', sel), row, save);
}

async function rateShot(kind, value) {
  if (!_coachShot) return;
  const current = kind === 'taste' ? _coachShot.taste : _coachShot.strength;
  const payload = { id: _coachShot.id };
  payload[kind] = current === value ? null : value;  // tap again to clear
  try {
    await postDialIn('rate', payload);
    await fetchShotHistory();
  } catch (e) {
    toast(`Could not save rating: ${e.message}`);
  }
}

async function applyCoach() {
  const adv = _coachShot && _coachShot.advice;
  const bean = activeBean();
  const g = adv && adv.action.apply && adv.action.apply.grind;
  if (!g || !bean) return;
  try {
    await postDialIn('bean', { id: bean.id, grind: g });
    renderBeanChip(activeBean());
    toast(`Next shot: grind ${g}`);
    syncCoach(_coachShot);
  } catch (e) {
    toast(`Could not update grind: ${e.message}`);
  }
}

try { _coachEnabled = localStorage.getItem('bridge.coachOn') !== '0'; } catch (_) {}
wireSheet('beanSheet');
wireSheet('coachWhy');
loadDialIn();
