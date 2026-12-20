'use strict';
// Annotator page: process datasets (images → text blocks) and look at what was found.

const PREFS_KEY = 'memebot.annotator.prefs';
const BATCH = 24;   // cards rendered per infinite-scroll step

const state = {
  name: '', posts: [], postCount: 0, skipped: {}, spec: null,
  toProcess: [],   // names of the datasets ticked for processing
  order: { by: 'date', desc: true, metric: 'likes', n: 10 },   // which posts to process first (ordering.py)
  shown: [], rendered: 0, show: 'usable', sort: 'likes', lines: false,
};

// ---------------------------------------------------------------- what a post shows

const nTexts = p => p.check ? p.check.texts.length : -1;
const textArea = p => p.check ? p.check.text_area : -1;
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
  area: (a, b) => textArea(b) - textArea(a) || (b.likes ?? 0) - (a.likes ?? 0),
};
const filterFor = show => show.startsWith('why:') ? p => p.check?.reason === show.slice(4) : FILTERS[show];
const KIND_LABEL = { junk: 'junk', watermark: 'wm' };

// Why posts aren't used (codes from annotations.py). Posts without exactly one image aren't processed;
// the others are processed and found not usable.
const NOT_SINGLE = {
  several: 'several images or videos', video: 'a video', album: 'an album', gif: 'a GIF or document', no_image: 'no image',
};
const NOT_USABLE = {
  no_text: 'no text', blocks: 'too many text blocks', area: 'too much text',
  // failed to get the image, by the kind of error (imgutil.error_kind)
  not_found: 'image not found (404)', refused: 'image refused (403 etc.)', not_image: 'broken image',
  temporary: 'download failed (timeout, network)', other: 'failed (other error)',
};
// Kinds of errors the "retry failed" picker offers; ticked by default: those that pass with time.
const RETRY = { temporary: 'timeouts, network', other: 'other errors', not_found: '404', refused: '403 etc.', not_image: 'broken images' };
const RETRY_DEFAULT = ['temporary', 'other'];

function renderRetry(ticked) {
  $('retry').querySelectorAll('label').forEach(l => l.remove());
  $('retry').insertAdjacentHTML('beforeend', Object.entries(RETRY).map(([k, label]) =>
    `<label title="${esc(NOT_USABLE[k])}"><input type="checkbox" value="${k}"${ticked.includes(k) ? ' checked' : ''}> ${esc(label)}</label>`).join(''));
}
const retryKinds = () => checkedValues($('retry'));
$('retry').addEventListener('change', savePrefs);

function badge(p) {
  if (!p.ann) return '<span class="badge none">not processed</span>';
  if (p.ann.error) return `<span class="badge bad">${esc(NOT_USABLE[p.check.reason] || 'failed')}</span>`;
  if (p.check.problem) return `<span class="badge bad">${esc(p.check.problem)}</span>`;
  return `<span class="badge" title="The text blocks cover ${p.check.text_area}% of the image">` +
         `${plural(nTexts(p), 'text block')} · ${Math.ceil(p.check.text_area)}%</span>`;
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

// "Not used: …" with how many posts each reason takes out; those of processed posts filter the cards.
function renderReasons() {
  const why = { ...state.skipped };
  for (const p of state.posts) if (p.check?.reason) why[p.check.reason] = (why[p.check.reason] || 0) + 1;
  const total = Object.values(why).reduce((a, b) => a + b, 0);
  const item = (code, label) => !why[code] ? ''
    : code in NOT_SINGLE ? `<span class="reason" title="Not processed: only posts with exactly one image are">${esc(label)} <b>${fmtInt(why[code])}</b></span>`
    : `<button type="button" class="reason ghost" data-why="${code}" title="Show these posts">${esc(label)} <b>${fmtInt(why[code])}</b></button>`;
  $('reasons').innerHTML = !total ? '' : `<span>Not used: ${plural(total, 'post')} of ${fmtInt(state.postCount)} —</span>` +
    Object.entries(NOT_SINGLE).map(([k, l]) => item(k, l)).join('') + Object.entries(NOT_USABLE).map(([k, l]) => item(k, l)).join('');
  $('show-why').innerHTML = Object.entries(NOT_USABLE).map(([k, l]) =>
    `<option value="why:${k}">${esc(l)} (${fmtInt(why[k] || 0)})</option>`).join('');
  $('show').value = state.show;
}

$('reasons').addEventListener('click', e => {
  const b = e.target.closest('[data-why]');
  if (!b) return;
  state.show = `why:${b.dataset.why}`;
  $('show').value = state.show;
  savePrefs();
  render();
});

function render() {
  state.shown = state.posts.filter(filterFor(state.show)).sort(SORTS[state.sort]);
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
  state.toProcess = state.toProcess.filter(n => datasets.some(d => d.name === n));
  $('ds-list').innerHTML = datasetChips(datasets, state.toProcess);
  $('run').disabled = !state.toProcess.length;
}

$('ds-list').addEventListener('change', () => {
  state.toProcess = checkedValues($('ds-list'));
  $('run').disabled = !state.toProcess.length;
  savePrefs();
});

let loadReq = 0;
async function loadDataset(name, { quiet = false } = {}) {
  const my = ++loadReq;
  if (!quiet) showStatus(`Loading “${name}”…`, { progress: 'busy' });
  try {
    const r = await api(`/api/annotations?name=${encodeURIComponent(name)}`);
    if (my !== loadReq) return;
    Object.assign(state, { name: r.meta.name, posts: r.posts, postCount: r.post_count, skipped: r.skipped || {} });
    $('ds-select').value = state.name;
    $('view-row').hidden = $('reasons').hidden = false;
    renderReasons();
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
  $('view-row').hidden = $('reasons').hidden = true;
  $('empty').hidden = false;
  $('empty').textContent = 'Choose a dataset to show. Process downloads the images of the ticked datasets\' posts ' +
    'that have exactly one image, and finds the text blocks on them.';
  savePrefs();
}

$('ds-select').addEventListener('change', e => e.target.value ? loadDataset(e.target.value) : clearDataset());

// ---------------------------------------------------------------- processing

function renderOrder() {
  const o = state.order;
  if (o.by !== 'random' && o.by !== 'date' && o.by !== 'outstanding' && !METRICS[o.by]) o.by = 'date';   // a reaction type that's gone
  if (!METRICS[o.metric]) o.metric = 'likes';
  $('order').value = o.by;
  $('order-metric').value = o.metric;
  $('order-n').value = o.n;
  $('order-dir').textContent = directionLabel(o.by, o.desc);
  $('order-dir').hidden = o.by === 'random';
  $('order-outstanding').hidden = o.by !== 'outstanding';
}
const setOrder = change => { Object.assign(state.order, change); renderOrder(); savePrefs(); };
$('order').addEventListener('change', e => setOrder({ by: e.target.value, desc: true }));
$('order-dir').addEventListener('click', () => setOrder({ desc: !state.order.desc }));
$('order-metric').addEventListener('change', e => setOrder({ metric: e.target.value }));
$('order-n').addEventListener('change', e => setOrder({ n: Math.max(1, Math.min(1000, parseInt(e.target.value, 10) || 10)) }));

let aborter = null;
function setRunning(on) {
  $('run').textContent = on ? 'Stop' : 'Process';
  $('run').classList.toggle('stop', on);
  for (const input of $('ds-list').querySelectorAll('input')) input.disabled = on;
  for (const input of $('retry').querySelectorAll('input')) input.disabled = on;
  for (const el of $('order-controls').querySelectorAll('select, button, input')) el.disabled = on;
}

$('run').addEventListener('click', async () => {
  if (aborter) { aborter.abort(); return; }   // the button doubles as Stop
  aborter = new AbortController();
  const names = [...state.toProcess];
  setRunning(true);
  startProgress();
  showStatus('Starting…', { progress: 'busy' });
  let result = null, failed = false;
  try {
    const res = await fetch('/api/process', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ names, redo: $('redo').checked, retry: retryKinds(), keep_images: $('keep-images').checked,
                             order: state.order }),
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
  if (names.includes(state.name)) await loadDataset(state.name, { quiet: true });
  if (result) {
    const removed = result.removed ? ` · ${plural(result.removed, 'image')} removed from disk` : '';
    const where = names.length > 1 ? ` in ${names.length} datasets` : '';
    showStatus((result.processed
      ? `Processed ${plural(result.processed, 'image')}${where}${result.failed ? `, ${fmtInt(result.failed)} failed (see “not usable”)` : ''}`
      : 'Nothing to do: every single-image post is processed. Tick “redo” to find the text again, ' +
        'or more kinds of errors to retry.') + removed, { fade: true });
  }
});

// ---------------------------------------------------------------- validation settings

function renderSettings(values) {
  $('settings-fields').innerHTML = Object.entries(state.spec).map(([k, s]) =>
    `<label title="${esc(s.help)}">${esc(s.label)} <input type="number" id="s-${k}" min="${s.min}" max="${s.max}" ` +
    `step="${s.integer ? 1 : 'any'}" value="${values[k]}" required></label>`).join('');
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
      name: state.name, process: state.toProcess, retry: retryKinds(), show: state.show, sort: state.sort, lines: state.lines,
      keepImages: $('keep-images').checked, order: state.order,
    }));
  } catch { /* storage unavailable: prefs are optional */ }
}

(async function init() {
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { /* no prefs */ }
  const why = /^why:(\w+)$/.exec(prefs.show)?.[1];
  if (FILTERS[prefs.show] || NOT_USABLE[why]) state.show = prefs.show;
  if (SORTS[prefs.sort]) state.sort = prefs.sort;
  state.lines = !!prefs.lines;
  Object.assign(state.order, prefs.order);
  renderReasons();   // the show options for each reason
  $('sort').value = state.sort;
  $('show-lines').checked = state.lines;
  $('keep-images').checked = prefs.keepImages !== false;
  state.toProcess = Array.isArray(prefs.process) ? prefs.process : prefs.name ? [prefs.name] : [];
  renderRetry(Array.isArray(prefs.retry) ? prefs.retry : RETRY_DEFAULT);
  $('keep-images').addEventListener('change', savePrefs);
  clearDataset();
  const untouched = loadReq;   // changes if the user picks a dataset before the list arrives
  try {
    const [r, { reactions }] = await Promise.all([api('/api/settings'), api('/api/reactions')]);
    buildMetrics(reactions);
    fillSortSelects($('order'), $('order-metric'), [['random', 'Random']]);
    renderOrder();
    state.spec = r.spec;
    renderSettings(r.settings);
  } catch (err) {
    showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  await refreshDatasets();
  if (prefs.name && datasets.some(d => d.name === prefs.name) && loadReq === untouched) loadDataset(prefs.name);
})();
