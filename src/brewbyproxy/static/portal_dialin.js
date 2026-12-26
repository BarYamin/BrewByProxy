// ---- Dial-in log: beans, per-bean recipe, taste rating, "next shot" coach ---------------------
// Layers: bean chip (always one line) → coach (after a shot: one action + taste chips)
// → "Why?" (checks, what changed since the last shot of these beans; only on request).

let _dial = { active_id: null, finer_is_lower: true, beans: [] };
let _histAllBeans = false;
let _coachWhyOpen = false;
let _coachShot = null;
let _activeBeanKey = '';

function activeBean() {
  return _dial.beans.find(b => b.id === _dial.active_id) || null;
}

function beanMetaText(b) {
  const parts = [];
  if (b.age_days !== null && b.age_days !== undefined) parts.push(`${b.age_days} d off roast`);
  if (b.dose_in_g) parts.push(`${Number(b.dose_in_g).toFixed(1)} g in`);
  if (b.grind) parts.push(`grind ${b.grind}`);
  return parts.length ? parts.join(' · ') : 'tap to add dose in & grind';
}

function renderBeanChip(bean) {
  document.getElementById('beanName').textContent = bean ? bean.name : 'Add your beans';
  document.getElementById('beanMeta').textContent = bean ? beanMetaText(bean) : 'for ratio & dial-in coaching';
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
  if (d.beans) _dial = { active_id: d.active_id, finer_is_lower: d.finer_is_lower !== false, beans: d.beans };
  return d;
}

async function loadDialIn() {
  try {
    const r = await fetch('/api/dialin', { cache: 'no-store' });
    if (!r.ok) return;
    const d = await r.json();
    _dial = { active_id: d.active_id, finer_is_lower: d.finer_is_lower !== false, beans: d.beans || [] };
    renderBeanChip(activeBean());
    fillBeanSheet(_dial.active_id);
  } catch (_) {}
}

function fillBeanSheet(beanId) {
  const sel = document.getElementById('beanSelect');
  sel.replaceChildren();
  const open = _dial.beans.filter(b => !b.archived);
  const done = _dial.beans.filter(b => b.archived);
  open.forEach(b => sel.add(new Option(b.name, b.id)));
  if (done.length) {
    const grp = document.createElement('optgroup');
    grp.label = 'Finished bags';
    done.forEach(b => grp.appendChild(new Option(b.name, b.id)));
    sel.appendChild(grp);
  }
  sel.add(new Option('+ New beans…', '__new'));
  const bean = beanId && beanId !== '__new' ? _dial.beans.find(b => b.id === beanId) : null;
  sel.value = bean ? bean.id : '__new';
  document.getElementById('beanNameIn').value = bean ? bean.name : '';
  document.getElementById('beanRoastIn').value = bean && bean.roast_date ? bean.roast_date : '';
  // a new bag starts from the current recipe
  const base = bean || activeBean();
  document.getElementById('beanDoseIn').value = base && base.dose_in_g ? Number(base.dose_in_g).toFixed(1) : '';
  document.getElementById('beanGrindIn').value = base && base.grind ? base.grind : '';
  document.getElementById('finerLowerIn').checked = _dial.finer_is_lower !== false;
  document.getElementById('beanArchiveBtn').hidden = !bean || bean.archived;
  const best = bean && bean.best_shot_id ? cachedShots.find(s => s.id === bean.best_shot_id) : null;
  document.getElementById('beanBest').textContent = best
    ? `★ Best shot: ${best.dose_in_g ? `${Number(best.dose_in_g).toFixed(1)} g → ` : ''}${Number(best.final_weight_g).toFixed(1)} g`
      + `${best.grind ? ` · grind ${best.grind}` : ''} · ${Number(best.extraction_time_s).toFixed(0)} s`
    : '';
}

function setBeanSheetOpen(open) {
  document.getElementById('beanSheet').hidden = !open;
  const chip = document.getElementById('beanChip');
  chip.setAttribute('aria-expanded', open ? 'true' : 'false');
  chip.classList.toggle('open', open);
}

function toggleBeanSheet() {
  const open = document.getElementById('beanSheet').hidden;
  if (open) fillBeanSheet(_dial.active_id || '__new');
  setBeanSheetOpen(open);
  if (open && !_dial.active_id) document.getElementById('beanNameIn').focus();
}

async function onBeanSelect(value) {
  if (value === '__new') {
    fillBeanSheet('__new');
    document.getElementById('beanNameIn').focus();
    return;
  }
  try {
    await postDialIn('select', { id: value });
    fillBeanSheet(value);
    renderBeanChip(activeBean());
    toast(`Switched to ${activeBean() ? activeBean().name : 'beans'}`);
    renderSelectedShot();
  } catch (e) {
    toast(`Could not switch beans: ${e.message}`);
  }
}

async function saveBean() {
  const sel = document.getElementById('beanSelect').value;
  const payload = {
    name: document.getElementById('beanNameIn').value,
    roast_date: document.getElementById('beanRoastIn').value,
    dose_in_g: document.getElementById('beanDoseIn').value,
    grind: document.getElementById('beanGrindIn').value,
  };
  if (sel !== '__new') payload.id = sel;
  else if (!payload.name.trim()) { toast('Give the beans a name'); document.getElementById('beanNameIn').focus(); return; }
  try {
    const finer = document.getElementById('finerLowerIn').checked;
    if (finer !== _dial.finer_is_lower) await postDialIn('settings', { finer_is_lower: finer });
    await postDialIn('bean', payload);
    if (sel !== '__new' && sel !== _dial.active_id) await postDialIn('select', { id: sel });
    renderBeanChip(activeBean());
    setBeanSheetOpen(false);
    toast(`Saved recipe for ${activeBean() ? activeBean().name : 'beans'}`);
    fetchShotHistory();
  } catch (e) {
    toast(`Could not save: ${e.message}`);
  }
}

async function archiveBean() {
  const sel = document.getElementById('beanSelect').value;
  const bean = _dial.beans.find(b => b.id === sel);
  if (!bean || !confirm(`Mark "${bean.name}" as a finished bag? Its shots and best recipe stay in the history.`)) return;
  try {
    await postDialIn('bean', { id: sel, archived: true });
    renderBeanChip(activeBean());
    fillBeanSheet(_dial.active_id || '__new');
    toast(`${bean.name} moved to finished bags`);
  } catch (e) {
    toast(`Could not archive: ${e.message}`);
  }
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
    bar.className = 'chips hist-filter';
    hist.parentNode.insertBefore(bar, hist);
  }
  const bean = activeBean();
  const hasMine = bean && cachedShots.some(s => s.bean_id === bean.id);
  bar.hidden = !hasMine;
  if (!hasMine) return;
  bar.replaceChildren();
  [[false, bean.name], [true, 'All beans']].forEach(([all, label]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip';
    b.textContent = label;
    b.setAttribute('aria-pressed', _histAllBeans === all ? 'true' : 'false');
    b.onclick = () => { _histAllBeans = all; renderSelectedShot(); };
    bar.appendChild(b);
  });
}

// ---- coach ---------------------------------------------------------------------------------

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

function flowHintText(shot) {
  const lean = { fast: ' Fast shots often taste sour.', slow: ' Slow shots often taste bitter.', choked: '', channeling: '' }[shot.dial_in_tag] || '';
  return `Flow: ${flowLabel(shot.dial_in_label).replace(/ flow$/, '').toLowerCase()} (${Number(shot.avg_flow_gps).toFixed(1)} g/s, ${Number(shot.extraction_time_s).toFixed(0)} s).${lean}`;
}

function syncCoach(shot) {
  _coachShot = shot || null;
  const coach = document.getElementById('coach');
  const hint = document.getElementById('shotHint');
  if (!shot || _liveRenderMode || !shot.advice) {
    coach.hidden = true;
    return;
  }
  coach.hidden = false;
  if (hint) hint.style.display = 'none';  // the coach carries the flow hint now
  const adv = shot.advice;
  coach.dataset.status = adv.status;
  setPressed('#coach [data-taste]', 'data-taste', shot.taste || '');
  setPressed('#coach [data-strength]', 'data-strength', shot.strength || '');
  document.getElementById('coachStrength').hidden = !shot.taste;
  document.getElementById('coachQ').textContent = shot.taste ? 'Taste' : 'How did it taste?';
  // Unrated: only the question + what the flow suggests. Rated: one clear next step.
  const unrated = adv.status === 'needs_taste';
  document.getElementById('coachKicker').textContent = adv.status === 'dialed' ? 'DIALED IN' : 'NEXT SHOT';
  document.getElementById('coachKicker').hidden = unrated;
  document.getElementById('coachAction').hidden = unrated;
  document.getElementById('coachAction').textContent = adv.action.label;
  const detail = document.getElementById('coachDetail');
  detail.classList.toggle('coach-flow', unrated);
  detail.textContent = unrated ? flowHintText(shot) : adv.action.detail;

  const apply = document.getElementById('coachApply');
  const bean = activeBean();
  const g = adv.action.apply && adv.action.apply.grind;
  const canApply = !!(g && bean && shot.bean_id === bean.id && bean.grind !== g && shot.id === (cachedShots[0] || {}).id);
  apply.hidden = !canApply;
  if (canApply) apply.textContent = `Set grind ${g} for next shot`;

  document.getElementById('coachWhy').hidden = !_coachWhyOpen;
  const whyBtn = document.getElementById('coachWhyBtn');
  whyBtn.setAttribute('aria-expanded', _coachWhyOpen ? 'true' : 'false');
  whyBtn.classList.toggle('open', _coachWhyOpen);
  if (_coachWhyOpen) renderCoachWhy(shot);
}

function renderCoachWhy(shot) {
  const adv = shot.advice;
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
  if (!shot.bean_id) {
    head.textContent = 'Add beans to compare shots of the same coffee.';
    ch.appendChild(head);
  } else if (!adv.changes.length) {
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
  const mk = (label, el) => { const l = document.createElement('label'); l.className = 'bean-field'; l.append(label, el); return l; };
  const sel = document.createElement('select');
  sel.add(new Option('No beans', ''));
  _dial.beans.forEach(b => sel.add(new Option(b.name, b.id)));
  sel.value = shot.bean_id || '';
  const dose = document.createElement('input');
  dose.type = 'number'; dose.step = '0.1'; dose.min = '5'; dose.max = '30'; dose.inputMode = 'decimal';
  dose.value = shot.dose_in_g ? Number(shot.dose_in_g).toFixed(1) : '';
  const grind = document.createElement('input');
  grind.type = 'text'; grind.maxLength = 12; grind.value = shot.grind || '';
  const grid = document.createElement('div');
  grid.className = 'bean-grid';
  grid.append(mk('Beans', sel), mk('Dose in (g)', dose), mk('Grind', grind));
  const save = document.createElement('button');
  save.type = 'button'; save.className = 'primary'; save.textContent = 'Save for this shot';
  save.onclick = async () => {
    try {
      await postDialIn('shot-recipe', { id: shot.id, bean_id: sel.value, dose_in_g: dose.value, grind: grind.value });
      toast('Shot corrected');
      fetchShotHistory();
    } catch (e) {
      toast(`Could not save: ${e.message}`);
    }
  };
  const acts = document.createElement('div');
  acts.className = 'actions';
  acts.appendChild(save);
  cs.append(grid, acts);
}

function toggleCoachWhy() {
  _coachWhyOpen = !_coachWhyOpen;
  try { localStorage.setItem('bridge.coachWhyOpen', _coachWhyOpen ? '1' : '0'); } catch (_) {}
  if (_coachShot) syncCoach(_coachShot);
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

try { _coachWhyOpen = localStorage.getItem('bridge.coachWhyOpen') === '1'; } catch (_) {}
loadDialIn();
