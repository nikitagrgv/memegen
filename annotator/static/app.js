'use strict';
// Annotator page: process a dataset (images → text blocks) and look at what was found.

const PREFS_KEY = 'memebot.annotator.prefs';
const BATCH = 24;   // cards rendered per infinite-scroll step

const state = {
  name: '', posts: [], postCount: 0, spec: null,
  shown: [], rendered: 0, show: 'usable', sort: 'likes', lines: false,
};

// ---------------------------------------------------------------- what a post shows

const nTexts = p => p.check ? p.check.texts.length : -1;
const FILTERS = {
  usable: p => p.ann && !p.check.problem,
  problem: p => p.ann && !!p.check.problem,
  all: p => !!p.ann,
  todo: p => !p.ann,
};
const SORTS = {
  likes: (a, b) => (b.likes ?? 0) - (a.likes ?? 0),
  date: (a, b) => b.date - a.date,
  blocks: (a, b) => nTexts(b) - nTexts(a) || (b.likes ?? 0) - (a.likes ?? 0),
};
const KIND_LABEL = { junk: 'junk', watermark: 'wm' };

function badge(p) {
  if (!p.ann) return '<span class="badge none">not processed</span>';
  if (p.ann.error) return '<span class="badge bad">failed</span>';
  if (p.check.problem) return `<span class="badge bad">${esc(p.check.problem)}</span>`;
  return `<span class="badge">${plural(nTexts(p), 'text block')}</span>`;
}

// Labels of a post's blocks: text blocks are numbered 1, 2, …; the others say what they are.
function blockLabels(p) {
  let n = 0;
  return p.check.kinds.map(k => k === 'text' ? String(++n) : KIND_LABEL[k]);
}

function imageWithBoxes(p) {
  const labels = blockLabels(p);
  const blocks = p.ann.blocks.map((b, i) => ({
    box: b.box, cls: p.check.kinds[i], label: labels[i],
    title: `${p.check.kinds[i]} · score ${b.score}\n${b.text || '(nothing read)'}`,
  }));
  const lines = state.lines ? p.ann.lines.map(l => ({ box: l.box, cls: 'line', title: `${l.text || '(nothing read)'} · ${l.score}` })) : [];
  return boxedImage(p.src, p.ann.w, p.ann.h, [...lines, ...blocks]);
}

function textsList(p) {
  const labels = blockLabels(p);
  return `<ol class="texts">${p.ann.blocks.map((b, i) =>
    `<li class="${p.check.kinds[i]}"><b>${labels[i]}</b>${esc(b.text || '(nothing read)')}</li>`).join('')}</ol>`;
}

function card(p) {
  const el = document.createElement('article');
  el.className = 'card';
  el.dataset.key = p.key;
  const head = `<div class="card-head"><a href="${postUrl(p)}" ${NEW_TAB} title="Open the post in VK">${fmtDay(p.date)}</a>` +
               `<span>♥ ${fmtInt(p.likes)}</span><span class="end">${badge(p)}</span></div>`;
  const body = !p.ann ? `<img class="thumb" src="${safeUrl(p.thumb)}" loading="lazy" referrerpolicy="no-referrer" alt="">`
    : p.ann.error ? `<p class="error-text">${esc(p.ann.error)}</p>`
    : imageWithBoxes(p) + textsList(p);
  el.innerHTML = head + body;
  return el;
}

// ---------------------------------------------------------------- list

function render() {
  state.shown = state.posts.filter(FILTERS[state.show]).sort(SORTS[state.sort]);
  state.rendered = 0;
  $('cards').innerHTML = '';
  const done = state.posts.filter(p => p.ann).length, usable = state.posts.filter(FILTERS.usable).length;
  $('summary').textContent = `${plural(state.posts.length, 'single-image post')} of ${fmtInt(state.postCount)} · ` +
    `${fmtInt(done)} processed: ${fmtInt(usable)} usable, ${fmtInt(done - usable)} not · ${fmtInt(state.posts.length - done)} not processed`;
  $('empty').hidden = state.shown.length > 0;
  $('empty').textContent = !state.posts.length ? 'This dataset has no posts with exactly one image.'
    : !done && state.show !== 'todo' ? 'Nothing processed yet: press Process.'
    : 'No posts here.';
  renderMore();
}

function renderMore() {
  const end = Math.min(state.rendered + BATCH, state.shown.length);
  if (state.rendered >= end) return;
  const frag = document.createDocumentFragment();
  for (let i = state.rendered; i < end; i++) frag.append(card(state.shown[i]));
  $('cards').append(frag);
  state.rendered = end;
  requestAnimationFrame(() => { if ($('sentinel').getBoundingClientRect().top < innerHeight + 1200) renderMore(); });
}
new IntersectionObserver(es => { if (es[0].isIntersecting) renderMore(); }, { rootMargin: '1200px' }).observe($('sentinel'));

$('show').addEventListener('change', e => { state.show = e.target.value; savePrefs(); render(); });
$('sort').addEventListener('change', e => { state.sort = e.target.value; savePrefs(); render(); });
$('show-lines').addEventListener('change', e => { state.lines = e.target.checked; savePrefs(); render(); });

// A bigger view of one post: click its image; click anywhere or press Esc to close.
$('cards').addEventListener('click', e => {
  const img = e.target.closest('.boxed');
  if (!img) return;
  const p = state.posts.find(x => x.key === img.closest('.card').dataset.key);
  const width = `min(92vw, calc(80vh * ${p.ann.w / p.ann.h}))`;
  $('lightbox').innerHTML = `<div class="modal-box"><div class="modal-body"><div style="width:${width}">${imageWithBoxes(p)}</div>${textsList(p)}</div></div>`;
  $('lightbox').hidden = false;
});
$('lightbox').addEventListener('click', () => { $('lightbox').hidden = true; });
document.addEventListener('keydown', e => { if (e.key === 'Escape') $('lightbox').hidden = true; });

// ---------------------------------------------------------------- dataset

let datasets = [];
async function refreshDatasets() {
  try {
    datasets = (await api('/api/datasets')).datasets;
  } catch (err) {
    showStatus(`Couldn't list the datasets: ${err.message}`, { error: true });
  }
  fillDatasetSelect($('ds-select'), datasets, state.name);
}

let loadReq = 0;
async function loadDataset(name, { quiet = false } = {}) {
  const my = ++loadReq;
  if (!quiet) showStatus(`Loading “${name}”…`, { progress: 'busy' });
  try {
    const r = await api(`/api/annotations?name=${encodeURIComponent(name)}`);
    if (my !== loadReq) return;
    Object.assign(state, { name: r.meta.name, posts: r.posts, postCount: r.post_count });
    $('ds-select').value = state.name;
    $('run').disabled = false;
    $('view-row').hidden = false;
    render();
    savePrefs();
    if (!quiet) showStatus(`Loaded “${state.name}”`, { fade: true });
  } catch (err) {
    if (my === loadReq) showStatus(`Couldn't load “${name}”: ${err.message}`, { error: true });
  }
}

function clearDataset() {
  loadReq++;
  Object.assign(state, { name: '', posts: [], shown: [] });
  $('cards').innerHTML = '';
  $('run').disabled = true;
  $('view-row').hidden = true;
  $('empty').hidden = false;
  $('empty').textContent = 'Choose a dataset. Process downloads the images of its posts that have exactly one image, and finds the text blocks on them.';
  savePrefs();
}

$('ds-select').addEventListener('change', e => e.target.value ? loadDataset(e.target.value) : clearDataset());

// ---------------------------------------------------------------- processing

let aborter = null;
function setRunning(on) {
  $('run').textContent = on ? 'Stop' : 'Process';
  $('run').classList.toggle('stop', on);
  $('ds-select').disabled = on;
}

$('run').addEventListener('click', async () => {
  if (aborter) { aborter.abort(); return; }   // the button doubles as Stop
  aborter = new AbortController();
  setRunning(true);
  startProgress();
  showStatus('Starting…', { progress: 'busy' });
  let result = null, failed = false;
  try {
    const res = await fetch('/api/process', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: state.name, redo: $('redo').checked, keep_images: $('keep-images').checked }),
      signal: aborter.signal,
    });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: 'busy' });
      else if (m.type === 'progress') showProgress(m.done, m.total, 'Processed', 'images');
      else if (m.type === 'error') { failed = true; showStatus(m.message, { error: true }); }
      else if (m.type === 'result') result = m;
    }
  } catch (err) {
    failed = err.name !== 'AbortError';
    showStatus(failed ? `Error: ${err.message}` : 'Stopped. What was done is saved.', { error: failed });
  } finally {
    aborter = null;
    setRunning(false);
  }
  await loadDataset(state.name, { quiet: true });
  if (result) {
    const removed = result.removed ? ` · ${plural(result.removed, 'image')} removed from disk` : '';
    showStatus((result.processed
      ? `Processed ${plural(result.processed, 'image')}${result.failed ? `, ${fmtInt(result.failed)} failed (see “not usable”)` : ''}`
      : 'Nothing to do: every single-image post is processed. Tick “redo” to find the text again.') + removed, { fade: true });
  }
});

// ---------------------------------------------------------------- validation settings

function renderSettings(values) {
  $('settings-fields').innerHTML = Object.entries(state.spec).map(([k, s]) =>
    `<label title="${esc(s.help)}">${esc(s.label)} <input type="number" id="s-${k}" min="${s.min}" max="${s.max}" ` +
    `step="${Number.isInteger(s.default) ? 1 : 0.05}" value="${values[k]}" required></label>`).join('');
}

$('settings-toggle').addEventListener('click', () => {
  const open = $('settings').hidden;
  $('settings').hidden = !open;
  $('settings-toggle').setAttribute('aria-expanded', String(open));
});

$('settings-defaults').addEventListener('click', () => {
  for (const [k, s] of Object.entries(state.spec)) $(`s-${k}`).value = s.default;
});

$('settings').addEventListener('submit', async e => {
  e.preventDefault();
  const values = Object.fromEntries(Object.keys(state.spec).map(k => [k, Number($(`s-${k}`).value)]));
  try {
    const r = await api('/api/settings', { method: 'POST', body: { settings: values } });
    renderSettings(r.settings);
    showStatus('Validation settings saved', { fade: true });
    if (state.name) await loadDataset(state.name, { quiet: true });   // the server validates with them
  } catch (err) {
    showStatus(err.message, { error: true });
  }
});

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({
      name: state.name, show: state.show, sort: state.sort, lines: state.lines, keepImages: $('keep-images').checked,
    }));
  } catch { /* storage unavailable: prefs are optional */ }
}

(async function init() {
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { /* no prefs */ }
  if (FILTERS[prefs.show]) state.show = prefs.show;
  if (SORTS[prefs.sort]) state.sort = prefs.sort;
  state.lines = !!prefs.lines;
  $('show').value = state.show;
  $('sort').value = state.sort;
  $('show-lines').checked = state.lines;
  $('keep-images').checked = prefs.keepImages !== false;
  $('keep-images').addEventListener('change', savePrefs);
  clearDataset();
  const untouched = loadReq;   // changes if the user picks a dataset before the list arrives
  try {
    const r = await api('/api/settings');
    state.spec = r.spec;
    renderSettings(r.settings);
  } catch (err) {
    showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  await refreshDatasets();
  if (prefs.name && datasets.some(d => d.name === prefs.name) && loadReq === untouched) loadDataset(prefs.name);
})();
