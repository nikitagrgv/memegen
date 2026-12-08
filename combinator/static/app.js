'use strict';
// Combinator page: choose a base post and text donors (by hand or by dice) and create the meme.

const PREFS_KEY = 'memebot.combinator.prefs';
const PICK_BATCH = 24;

const state = {
  selected: [],       // dataset names the pool is taken from
  pool: [],           // their usable posts: {ds, key, image, w, h, blocks, kinds, texts, …}
  byRef: new Map(),   // "dataset/key" → post
  base: null,         // ref of the base post
  keep: new Set(),    // base text blocks (block ids) kept as they are
  donors: new Map(),  // base block id → {ref, block}: the donor post and its block that replace it
};

const refOf = p => `${p.ds}/${p.key}`;
const rnd = arr => arr[Math.floor(Math.random() * arr.length)];
const replaced = () => { const b = state.byRef.get(state.base); return b ? b.texts.filter(i => !state.keep.has(i)) : []; };
const multiDs = () => state.selected.length > 1;

// An image with its boxes, sized so that it is at most maxVh of the window's height.
const fitted = (p, blocks, maxVh) =>
  `<div style="width:min(100%, calc(${maxVh}vh * ${(p.w / p.h).toFixed(4)})); margin: 0 auto">` +
  boxedImage(p.src, p.w, p.h, blocks) + '</div>';

const postHead = (p, extra = '') =>
  `<div class="card-head">${extra}` +
  (multiDs() ? `<span class="src" title="dataset">${esc(p.ds)}</span>` : '') +
  `<a href="${postUrl(p)}" ${NEW_TAB} title="Open the post in VK">${fmtDay(p.date)}</a><span>♥ ${fmtInt(p.likes)}</span></div>`;

// ---------------------------------------------------------------- choosing

const aspect = box => Math.max(1, box[2] - box[0]) / Math.max(1, box[3] - box[1]);
const FIT_SHARE = 0.15, FIT_MIN = 10;   // dice among the best-fitting 15% of the text blocks (at least 10)

// A random donor for base block `bi`, not one of the `taken` posts. A donor block is pasted scaled to
// fit, so one of a very different shape leaves much of the base block bare: prefer similar shapes.
function randomDonor(taken, bi) {
  const want = aspect(state.byRef.get(state.base).blocks[bi].box);
  const options = taken => {
    const out = [];
    for (const p of state.pool) {
      if (refOf(p) === state.base || taken.has(refOf(p))) continue;
      for (const j of p.texts) out.push({ p, j, misfit: Math.abs(Math.log(aspect(p.blocks[j].box) / want)) });
    }
    return out;
  };
  let all = options(taken);
  if (!all.length) all = options(new Set());   // tiny pool: posts may repeat
  if (!all.length) all = state.pool.flatMap(p => p.texts.map(j => ({ p, j, misfit: 0 })));   // only the base itself
  all.sort((a, b) => a.misfit - b.misfit);
  const pick = rnd(all.slice(0, Math.max(FIT_MIN, Math.ceil(all.length * FIT_SHARE))));
  taken.add(refOf(pick.p));
  return { ref: refOf(pick.p), block: pick.j };
}

// Every replaced base block gets a donor: random where it has none (or one that left the pool).
// Donors of kept blocks stay remembered, so replacing the block again brings its donor back.
function syncDonors() {
  const blocks = replaced();
  for (const [i, d] of state.donors) if (!state.byRef.has(d.ref) || d.ref === state.base) state.donors.delete(i);
  const taken = new Set(blocks.filter(i => state.donors.has(i)).map(i => state.donors.get(i).ref));
  for (const i of blocks) if (!state.donors.has(i)) state.donors.set(i, randomDonor(taken, i));
}

function setBase(ref) {
  state.base = ref;
  state.keep.clear();
  state.donors.clear();   // the blocks of another base are other blocks
  syncDonors();
  renderWork();
}

const randomAll = () => setBase(refOf(rnd(state.pool)));

function randomDonors() {
  state.donors.clear();
  syncDonors();
  renderWork();
}

// ---------------------------------------------------------------- rendering

function renderWork() {
  const base = state.byRef.get(state.base);
  $('work').hidden = !base;
  $('create').disabled = $('random').disabled = !base;
  $('generate').disabled = !state.pool.length;
  if (!base) return;
  const slots = replaced();
  const blocks = base.blocks.map((b, i) => {
    const k = base.kinds[i], slot = slots.indexOf(i);
    if (k !== 'text') return { box: b.box, cls: k, label: k === 'junk' ? 'junk' : 'wm', title: b.text };
    return slot >= 0
      ? { box: b.box, cls: 'sel pick', label: slot + 1, title: `Replaced by donor ${slot + 1}. Click to keep it.\n${b.text}` }
      : { box: b.box, cls: 'text off pick', label: 'keep', title: `Kept as it is. Click to replace it.\n${b.text}` };
  });
  $('base').innerHTML = postHead(base) + fitted(base, blocks, 62);

  $('donor-count').textContent = `(${slots.length})`;
  $('donors').innerHTML = '';
  slots.forEach((bi, n) => {
    const d = state.donors.get(bi), p = state.byRef.get(d.ref);
    const el = document.createElement('article');
    el.className = 'card';
    el.dataset.block = bi;
    const dBlocks = p.blocks.map((b, i) => p.kinds[i] !== 'text' ? null
      : { i, box: b.box, cls: i === d.block ? 'sel' : 'text pick', label: i === d.block ? n + 1 : '', title: b.text })
      .filter(Boolean);
    el.innerHTML = postHead(p, `<span class="slot">→ ${n + 1}</span>`) + fitted(p, dBlocks, 40) +
      `<ol class="texts"><li class="sel">${esc(p.blocks[d.block].text)}</li></ol>` +
      `<div class="card-head"><button type="button" data-act="random" title="Random donor">🎲</button>` +
      `<button type="button" data-act="pick">Choose…</button></div>`;
    $('donors').append(el);
  });
  if (!slots.length) $('donors').innerHTML = '<p class="hint">Every text block of the base is kept: click one to replace it.</p>';
  $('create').disabled = !slots.length;
}

// Base: click a text block to keep it or replace it.
$('base').addEventListener('click', e => {
  const box = e.target.closest('.box.pick');
  if (!box) return;
  const i = Number(box.dataset.i);
  if (state.keep.has(i)) state.keep.delete(i); else state.keep.add(i);
  syncDonors();
  renderWork();
});

// Donor cards: pick another of its text blocks, or another post.
$('donors').addEventListener('click', e => {
  const card = e.target.closest('.card');
  if (!card) return;
  const bi = Number(card.dataset.block);
  const act = e.target.closest('button')?.dataset.act;
  if (act === 'random') {
    const taken = new Set(replaced().map(i => state.donors.get(i).ref));   // includes this one: get a different post
    state.donors.set(bi, randomDonor(taken, bi));
    renderWork();
  } else if (act === 'pick') {
    openPicker(bi);
  } else {
    const box = e.target.closest('.box.pick');
    if (box) { state.donors.get(bi).block = Number(box.dataset.i); renderWork(); }
  }
});

$('random').addEventListener('click', randomAll);
$('base-random').addEventListener('click', () => {
  const others = state.pool.filter(p => refOf(p) !== state.base);
  setBase(refOf(rnd(others.length ? others : state.pool)));
});
$('donors-random').addEventListener('click', randomDonors);
$('base-pick').addEventListener('click', () => openPicker('base'));

// ---------------------------------------------------------------- picker

const picker = { target: null, list: [], rendered: 0 };

function openPicker(target) {
  picker.target = target;
  $('picker-title').textContent = target === 'base' ? 'Choose the base post' : `Choose text donor ${replaced().indexOf(target) + 1}`;
  const sel = $('picker-ds');
  sel.innerHTML = '';
  sel.append(new Option('all chosen', ''));
  for (const name of state.selected) sel.append(new Option(name, name));
  sel.parentElement.hidden = !multiDs();
  $('picker').hidden = false;
  renderPicker();
}

function closePicker() { $('picker').hidden = true; $('picker-cards').innerHTML = ''; }

function renderPicker() {
  const ds = $('picker-ds').value, sort = $('picker-sort').value;
  picker.list = state.pool.filter(p => (!ds || p.ds === ds) && (picker.target === 'base' || refOf(p) !== state.base));
  if (sort === 'likes') picker.list.sort((a, b) => (b.likes ?? 0) - (a.likes ?? 0));
  else if (sort === 'date') picker.list.sort((a, b) => b.date - a.date);
  else picker.list.sort(() => Math.random() - 0.5);
  $('picker-count').textContent = plural(picker.list.length, 'post');
  $('picker-cards').innerHTML = '';
  $('picker-body').scrollTop = 0;
  picker.rendered = 0;
  renderMorePicks();
}

function renderMorePicks() {
  const end = Math.min(picker.rendered + PICK_BATCH, picker.list.length);
  for (let i = picker.rendered; i < end; i++) {
    const p = picker.list[i];
    const el = document.createElement('article');
    el.className = 'card';
    el.dataset.ref = refOf(p);
    let n = 0;
    const blocks = p.blocks.map((b, j) => ({ box: b.box, cls: p.kinds[j], label: p.kinds[j] === 'text' ? ++n : '', title: b.text }));
    el.innerHTML = postHead(p, `<span class="badge">${plural(p.texts.length, 'text block')}</span>`) + fitted(p, blocks, 45);
    $('picker-cards').append(el);
  }
  picker.rendered = end;
}
new IntersectionObserver(es => { if (es[0].isIntersecting && !$('picker').hidden) renderMorePicks(); },
  { root: $('picker-body'), rootMargin: '800px' }).observe($('picker-sentinel'));

$('picker-cards').addEventListener('click', e => {
  const card = e.target.closest('.card');
  if (!card) return;
  const p = state.byRef.get(card.dataset.ref);
  if (picker.target === 'base') setBase(card.dataset.ref);
  else { state.donors.set(picker.target, { ref: card.dataset.ref, block: rnd(p.texts) }); renderWork(); }
  closePicker();
});
$('picker-ds').addEventListener('change', renderPicker);
$('picker-sort').addEventListener('change', renderPicker);
$('picker-close').addEventListener('click', closePicker);
$('picker').addEventListener('click', e => { if (e.target === $('picker')) closePicker(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closePicker(); });

// ---------------------------------------------------------------- create

let creating = false;
async function createMeme() {
  if (creating) return;
  creating = true;
  const ref = r => { const p = state.byRef.get(r); return { ds: p.ds, key: p.key }; };
  $('create').disabled = $('generate').disabled = true;
  showStatus('Creating…', { progress: 'busy' });
  try {
    const r = await api('/api/create', { method: 'POST', body: {
      base: ref(state.base), blocks: replaced(),
      donors: replaced().map(i => state.donors.get(i)).map(d => ({ ...ref(d.ref), block: d.block })),
    } });
    $('result').innerHTML = `<a href="${esc(r.url)}" ${NEW_TAB} title="Open full size"><img src="${esc(r.url)}" alt="the meme"></a>`;
    $('result-info').textContent = `saved to output/${r.file}`;
    showStatus(`Created output/${r.file}`, { fade: true });
  } catch (err) {
    showStatus(`Couldn't create: ${err.message}`, { error: true });
  } finally {
    creating = false;
    $('create').disabled = !replaced().length;
    $('generate').disabled = !state.pool.length;
  }
}

$('create').addEventListener('click', createMeme);
$('generate').addEventListener('click', () => { randomAll(); createMeme(); });

// ---------------------------------------------------------------- datasets & pool

let poolReq = 0;
async function loadPool() {
  const my = ++poolReq;
  savePrefs();
  if (!state.selected.length) {
    Object.assign(state, { pool: [], byRef: new Map(), base: null });
    state.donors.clear();
    $('pool-info').textContent = '';
    showEmpty('Tick one or more datasets: their posts make the pool for the base and the text donors.');
    return renderWork();
  }
  showStatus('Loading posts…', { progress: 'busy' });
  try {
    const r = await api(`/api/pool?names=${state.selected.map(encodeURIComponent).join(',')}`);
    if (my !== poolReq) return;
    state.pool = r.posts;
    state.byRef = new Map(r.posts.map(p => [refOf(p), p]));
    const st = Object.values(r.datasets);
    const annotated = st.reduce((s, x) => s + x.annotated, 0);
    $('pool-info').textContent = `${plural(state.pool.length, 'usable post')} (1–${r.settings.max_blocks} text blocks) of ` +
      `${fmtInt(annotated)} annotated`;
    $('status').hidden = true;
    if (!state.pool.length) {
      showEmpty(annotated ? 'None of the annotated posts is usable: see why in the annotator.'
                          : 'These datasets aren\'t annotated yet: process them in the annotator first.');
      state.base = null;
      return renderWork();
    }
    $('empty').hidden = true;
    // keep the current choice where its posts are still in the pool (syncDonors drops the others)
    if (state.byRef.has(state.base)) { syncDonors(); renderWork(); } else randomAll();
  } catch (err) {
    if (my === poolReq) showStatus(`Couldn't load the posts: ${err.message}`, { error: true });
  }
}

function showEmpty(text) {
  $('empty').hidden = false;
  $('empty').textContent = text;
}

function renderDatasetList(list) {
  $('ds-list').innerHTML = list.length ? list.map(d =>
    `<label class="ds-chip" title="${esc(datasetLabel(d))}"><input type="checkbox" value="${esc(d.name)}"` +
    `${state.selected.includes(d.name) ? ' checked' : ''}> ${esc(d.name)} <small>${fmtInt(d.post_count)}</small></label>`).join('')
    : '<span class="muted">No datasets yet: fetch one in the collector.</span>';
}

$('ds-list').addEventListener('change', () => {
  state.selected = [...$('ds-list').querySelectorAll('input:checked')].map(i => i.value);
  loadPool();
});

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try { localStorage.setItem(PREFS_KEY, JSON.stringify({ selected: state.selected })); } catch { /* optional */ }
}

(async function init() {
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { /* no prefs */ }
  let list = [];
  try {
    list = (await api('/api/datasets')).datasets;
  } catch (err) {
    showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  state.selected = (prefs.selected || []).filter(n => list.some(d => d.name === n));
  renderDatasetList(list);
  loadPool();
})();
