'use strict';
// Combinator page: bake the posts of some datasets into one file, then choose a base post and text donors
// from it (by hand or by dice) and create the meme.

const PREFS_KEY = 'memebot.combinator.prefs';
const PICK_BATCH = 24;

const state = {
  datasets: [],       // all datasets (meta)
  selected: [],       // dataset names ticked for the next bake
  spec: {},           // bake options: name → {default, min, max, label, help}
  marginSpec: {},     // the margin around the donors' text when a meme is made: the same
  bakes: [],          // the bakes kept in baked/ (their info, newest first)
  bake: null,         // info of the bake the pool is from
  pool: [],           // its posts: {i, ds, key, owner_id, id, src, w, h, blocks: [{box, text}], date, likes,
                      // no_base, no_donor: blacklisted as that}
  byRef: new Map(),   // post number in the bake → post
  base: null,         // the base post's number
  keep: new Set(),    // base text blocks (block ids) kept as they are
  result: null,       // file of the meme just made
  donors: new Map(),  // base block id → {ref, block}: the donor post and its block that replace it
};

const refOf = p => p.i;
const rnd = arr => arr[Math.floor(Math.random() * arr.length)];
const blockIds = p => p.blocks.map((_, i) => i);   // every block of a baked post is a text block
const replaced = () => { const b = state.byRef.get(state.base); return b ? blockIds(b).filter(i => !state.keep.has(i)) : []; };
const bases = () => state.pool.filter(p => !p.no_base);
const donors = () => state.pool.filter(p => !p.no_donor);
const canMake = () => bases().length > 0 && donors().length > 0;
const multiDs = () => (state.bake?.datasets.length ?? 0) > 1;
const withText = (title, b) => b.text ? `${title}\n${b.text}` : title;
const fmtSize = n => n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`;

// An image with its boxes, sized so that it is at most maxVh of the window's height.
const fitted = (p, blocks, maxVh) =>
  `<div style="width:min(100%, calc(${maxVh}vh * ${(p.w / p.h).toFixed(4)})); margin: 0 auto">` +
  boxedImage(p.src, p.w, p.h, blocks) + '</div>';

// Date and likes only come with debug data.
const postHead = (p, extra = '') =>
  `<div class="card-head">${extra}` +
  (multiDs() ? `<span class="src" title="dataset">${esc(p.ds)}</span>` : '') +
  `<a href="${postUrl(p)}" ${NEW_TAB} title="Open the post in VK">${p.date != null ? fmtDay(p.date) : esc(`wall${p.key}`)}</a>` +
  (p.likes != null ? `<span>♥ ${fmtInt(p.likes)}</span>` : '') + '</div>';

// ---------------------------------------------------------------- choosing

const aspect = box => Math.max(1, box[2] - box[0]) / Math.max(1, box[3] - box[1]);
const FIT_SHARE = 0.15, FIT_MIN = 10;   // dice among the best-fitting 15% of the text blocks (at least 10); as in bake.py

// A random donor for base block `bi`, not one of the `taken` posts. A donor block is pasted scaled to
// fit, so one of a very different shape leaves much of the base block bare: prefer similar shapes.
// Bake.random_donor() in bake.py picks the same way, for a server.
function randomDonor(taken, bi) {
  const want = aspect(state.byRef.get(state.base).blocks[bi].box);
  const pool = donors();
  const options = taken => {
    const out = [];
    for (const p of pool) {
      if (refOf(p) === state.base || taken.has(refOf(p))) continue;
      for (const j of blockIds(p)) out.push({ p, j, misfit: Math.abs(Math.log(aspect(p.blocks[j].box) / want)) });
    }
    return out;
  };
  let all = options(taken);
  if (!all.length) all = options(new Set());   // tiny pool: posts may repeat
  if (!all.length) all = pool.flatMap(p => blockIds(p).map(j => ({ p, j, misfit: 0 })));   // only the base itself
  all.sort((a, b) => a.misfit - b.misfit);
  const pick = rnd(all.slice(0, Math.max(FIT_MIN, Math.ceil(all.length * FIT_SHARE))));
  taken.add(refOf(pick.p));
  return { ref: refOf(pick.p), block: pick.j };
}

// Every replaced base block gets a donor: random where it has none.
// Donors of kept blocks stay remembered, so replacing the block again brings its donor back.
function syncDonors() {
  const blocks = replaced();
  for (const [i, d] of state.donors) if (state.byRef.get(d.ref)?.no_donor !== false || d.ref === state.base) state.donors.delete(i);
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

function randomAll() {
  const ok = canMake();
  setBase(ok ? refOf(rnd(bases())) : null);
  if (!ok) showStatus(`Every post of the bake is blacklisted as a ${bases().length ? 'donor' : 'base'}`, { error: true });
}

function randomDonors() {
  state.donors.clear();
  syncDonors();
  renderWork();
}

// ---------------------------------------------------------------- banning posts

// The posts of the pool that are banned now aren't offered any more; if some are in use, others are taken by dice.
function setBanned(banned) {
  let changed = false;
  for (const p of state.pool) {
    const now = { no_base: banned.base.has(p.key), no_donor: banned.donor.has(p.key) };
    changed ||= now.no_base !== p.no_base || now.no_donor !== p.no_donor;
    Object.assign(p, now);
  }
  if (!changed) return;
  const base = state.byRef.get(state.base);
  if (!base || base.no_base || !canMake()) return randomAll();
  syncDonors();
  renderWork();
}
watchBans(setBanned);

async function ban(what) {
  const banned = await openBan(what);
  if (banned) setBanned(banned);
}
$('base-ban').addEventListener('click', () => {
  const p = state.byRef.get(state.base);
  ban({ posts: [{ ...p, used: ['base'], boxes: replaced().map(i => p.blocks[i].box) }] });
});
$('result-ban').addEventListener('click', () => ban({ meme: state.result }));

// ---------------------------------------------------------------- rendering

function renderWork() {
  const base = state.byRef.get(state.base);
  $('work').hidden = !base;
  $('create').disabled = $('random').disabled = !base;
  $('generate').disabled = !canMake();
  if (!base) return;
  const slots = replaced();
  const blocks = base.blocks.map((b, i) => {
    const slot = slots.indexOf(i);
    return slot >= 0
      ? { box: b.box, cls: 'sel pick', label: slot + 1, title: withText(`Replaced by donor ${slot + 1}. Click to keep it.`, b) }
      : { box: b.box, cls: 'text off pick', label: 'keep', title: withText('Kept as it is. Click to replace it.', b) };
  });
  $('base').innerHTML = postHead(base) + fitted(base, blocks, 62);

  $('donor-count').textContent = `(${slots.length})`;
  $('donors').innerHTML = '';
  slots.forEach((bi, n) => {
    const d = state.donors.get(bi), p = state.byRef.get(d.ref);
    const el = document.createElement('article');
    el.className = 'card';
    el.dataset.block = bi;
    const dBlocks = p.blocks.map((b, i) =>
      ({ i, box: b.box, cls: i === d.block ? 'sel' : 'text pick', label: i === d.block ? n + 1 : '', title: b.text || '' }));
    const text = p.blocks[d.block].text;
    el.innerHTML = postHead(p, `<span class="slot">→ ${n + 1}</span>`) + fitted(p, dBlocks, 40) +
      (text != null ? `<ol class="texts"><li class="sel">${esc(text)}</li></ol>` : '') +
      `<div class="card-head"><button type="button" data-act="random" title="Random donor">🎲</button>` +
      `<button type="button" data-act="pick">Choose…</button>` +
      `<button type="button" data-act="ban" class="end" title="Never use this post again: as a base, as a text donor, or both">🚫 Ban…</button></div>`;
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
  } else if (act === 'ban') {
    const { ref, block } = state.donors.get(bi), p = state.byRef.get(ref);
    ban({ posts: [{ ...p, used: [`donor ${replaced().indexOf(bi) + 1}`], boxes: [p.blocks[block].box] }] });
  } else {
    const box = e.target.closest('.box.pick');
    if (box) { state.donors.get(bi).block = Number(box.dataset.i); renderWork(); }
  }
});

$('random').addEventListener('click', randomAll);
$('base-random').addEventListener('click', () => {
  const others = bases().filter(p => refOf(p) !== state.base);
  if (others.length) setBase(refOf(rnd(others)));
  else randomAll();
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
  sel.append(new Option('all', ''));
  for (const d of state.bake.datasets) sel.append(new Option(d.name, d.name));
  sel.parentElement.hidden = !multiDs();
  // likes and dates are only in bakes with debug data
  const sort = $('picker-sort');
  for (const o of sort.options) o.disabled = o.value !== 'random' && !state.bake.debug;
  if (sort.selectedOptions[0]?.disabled) sort.value = 'random';
  sort.title = state.bake.debug ? '' : 'Likes and dates are only in bakes with debug data';
  $('picker').hidden = false;
  renderPicker();
}

function closePicker() { $('picker').hidden = true; $('picker-cards').innerHTML = ''; }

function renderPicker() {
  const ds = $('picker-ds').value, sort = $('picker-sort').value;
  picker.list = state.pool.filter(p => (!ds || p.ds === ds) && (picker.target === 'base' ? !p.no_base : !p.no_donor && refOf(p) !== state.base));
  if (sort === 'likes') picker.list.sort((a, b) => (b.likes ?? 0) - (a.likes ?? 0));
  else if (sort === 'date') picker.list.sort((a, b) => (b.date ?? 0) - (a.date ?? 0));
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
    const blocks = p.blocks.map((b, j) => ({ box: b.box, cls: 'text', label: j + 1, title: b.text || '' }));
    el.innerHTML = postHead(p, `<span class="badge">${plural(p.blocks.length, 'text block')}</span>`) + fitted(p, blocks, 45);
    $('picker-cards').append(el);
  }
  picker.rendered = end;
}
new IntersectionObserver(es => { if (es[0].isIntersecting && !$('picker').hidden) renderMorePicks(); },
  { root: $('picker-body'), rootMargin: '800px' }).observe($('picker-sentinel'));

$('picker-cards').addEventListener('click', e => {
  const card = e.target.closest('.card');
  if (!card) return;
  const ref = Number(card.dataset.ref), p = state.byRef.get(ref);
  if (picker.target === 'base') setBase(ref);
  else { state.donors.set(picker.target, { ref, block: rnd(blockIds(p)) }); renderWork(); }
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
  if (creating || !state.bake) return;
  creating = true;
  $('create').disabled = $('generate').disabled = true;
  showStatus('Creating…', { progress: 'busy' });
  try {
    const r = await api('/api/create', { method: 'POST', body: {
      bake: state.bake.key, base: state.base, blocks: replaced(),
      donors: replaced().map(i => state.donors.get(i)).map(d => ({ post: d.ref, block: d.block })),
      margin: readFields(state.marginSpec),
    } });
    $('result').innerHTML = `<a href="${esc(r.url)}" ${NEW_TAB} title="Open full size"><img src="${esc(r.url)}" alt="the meme"></a>`;
    $('result-info').textContent = `saved to output/${r.file}`;
    state.result = r.file;
    $('result-ban').hidden = false;
    showStatus(`Created output/${r.file}`, { fade: true });
  } catch (err) {
    showStatus(`Couldn't create: ${err.message}`, { error: true });
  } finally {
    creating = false;
    $('create').disabled = !replaced().length;
    $('generate').disabled = !canMake();
  }
}

$('create').addEventListener('click', createMeme);
$('margin').addEventListener('input', savePrefs);
$('margin').addEventListener('submit', e => { e.preventDefault(); if (!$('create').disabled) createMeme(); });   // Enter in a field
$('generate').addEventListener('click', () => { randomAll(); createMeme(); });

// ---------------------------------------------------------------- bake options

const renderOptions = values => { $('options').innerHTML = optionFields(state.spec, values); };
const readOptions = () => readFields(state.spec);

const sameSet = (a, b) => a.length === b.length && a.every(x => b.includes(x));

// Whether the ticked datasets and the options are those of the bake in use.
function sameAsBake() {
  const b = state.bake;
  if (!b) return false;
  const o = readOptions();
  return sameSet(b.datasets.map(d => d.name), state.selected) && Object.keys(state.spec).every(k => o[k] === b.options[k]);
}

let baking = false;
function renderBakeState() {
  const same = sameAsBake();
  $('bake').disabled = baking || !state.selected.length;
  $('bake').classList.toggle('primary', !same);
  $('bake-hint').textContent = state.bake && !same && state.selected.length ? 'changed: Bake to make memes from these' : '';
  const b = state.bake, kept = b && state.bakes.find(x => x.key === b.key);
  $('pool-info').innerHTML = b
    ? `${esc(b.file)}: ${plural(b.posts, 'post')}, ${plural(b.blocks, 'text block')}` +
      (kept?.outdated ? ' <span class="badge bad" title="The datasets\' files or the validation settings changed since it was baked: Bake again">outdated</span>' : '')
    : '';
}

$('bake-form').addEventListener('input', () => { renderBakeState(); savePrefs(); });
$('bake-form').addEventListener('submit', e => { e.preventDefault(); bakeNow(); });

async function bakeNow() {
  if (baking || !state.selected.length) return;
  baking = true;
  renderBakeState();
  showStatus('Baking…', { progress: 'busy' });
  try {
    const res = await fetch('/api/bake', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ names: state.selected, options: readOptions() }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `server returned ${res.status}`);
    let result = null;
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: 'busy' });
      else if (m.type === 'error') throw new Error(m.message);
      else if (m.type === 'result') result = m.bake;
    }
    if (!result) throw new Error('the server sent no result');
    await refreshBakes();
    if (await usePool(result.key)) {
      showStatus(result.cached ? `Already baked: ${result.file}, nothing changed since`
        : `Baked ${result.file}: ${plural(result.posts, 'post')}, ${fmtSize(result.size)}`, { fade: true });
    }
  } catch (err) {
    showStatus(`Couldn't bake: ${err.message}`, { error: true });
  } finally {
    baking = false;
    renderBakeState();
  }
}

// ---------------------------------------------------------------- the pool: a bake's posts

let poolReq = 0;
// Make memes from this bake; adopt: also tick its datasets and set its options. → whether it loaded.
async function usePool(key, { adopt = false } = {}) {
  const my = ++poolReq;
  showStatus('Loading the bake…', { progress: 'busy' });
  try {
    const r = await api(`/api/pool?bake=${encodeURIComponent(key)}`);
    if (my !== poolReq) return false;
    Object.assign(state, { bake: r.bake, pool: r.posts, byRef: new Map(r.posts.map(p => [refOf(p), p])), base: null });
    state.donors.clear();
    if (adopt) {
      state.selected = r.bake.datasets.map(d => d.name).filter(n => state.datasets.some(d => d.name === n));
      renderDatasetList(state.datasets);
      renderOptions(r.bake.options);
    }
    savePrefs();
    $('status').hidden = true;
    $('empty').hidden = true;
    $('result').innerHTML = $('result-info').textContent = '';
    $('result-ban').hidden = true;
    renderBakes();
    renderBakeState();
    randomAll();
    return true;
  } catch (err) {
    if (my === poolReq) showStatus(`Couldn't load the bake: ${err.message}`, { error: true });
    return false;
  }
}

function clearPool() {
  poolReq++;
  Object.assign(state, { bake: null, pool: [], byRef: new Map(), base: null });
  state.donors.clear();
  savePrefs();
  showEmpty();
  renderWork();
  renderBakeState();
}

function showEmpty() {
  $('empty').hidden = false;
  $('empty').textContent = 'Tick the datasets, set the options and press Bake: the usable posts are baked into one file ' +
    '(everything a server needs to make memes), and the memes here are made from it. Or use a baked file from 📦 Baked files.';
}

function renderDatasetList(list) {
  $('ds-list').innerHTML = datasetChips(list, state.selected);
}

$('ds-list').addEventListener('change', () => {
  state.selected = checkedValues($('ds-list'));
  savePrefs();
  renderBakeState();
});

// ---------------------------------------------------------------- baked files

async function refreshBakes() {
  const r = await api('/api/bakes');
  state.bakes = r.bakes;
  state.spec = r.options;
  state.marginSpec = r.margin;
  $('bakes-dir').textContent = `${r.dir}/`;
  renderBakes();
}

const optionsText = o => [(o.min_area > 0 || o.max_area < 100) && `area ${o.min_area}–${o.max_area}%`, `characters ${o.min_chars}–${o.max_chars}`, `blocks ${o.min_blocks}–${o.max_blocks}`,
  o.skip_watermarks ? 'no watermarks or noise' : 'with watermarks and noise', o.skip_duplicates ? 'no duplicates' : 'with duplicates', o.debug && 'debug data'].filter(Boolean).join(' · ');

const skippedText = b => `${fmtInt(b.usable)} usable posts, left out: ` +
  `${fmtInt(b.skipped.chars)} by characters, ${fmtInt(b.skipped.blocks)} by text blocks, ` +
  `${fmtInt(b.skipped.watermarks ?? 0)} with only watermarks or noise, ${fmtInt(b.skipped.area ?? 0)} by area, ${fmtInt(b.skipped.duplicates)} duplicates, ${fmtInt(b.skipped.unfit)} unfit\n` +
  b.datasets.map(d => `${d.name}: ${fmtInt(d.baked)} of ${fmtInt(d.usable)}`).join('\n');

// Outdated bakes are never found again (baking now makes a new one); the one in use stays.
const outdatedKeys = () => state.bakes.filter(b => (b.outdated || b.error) && b.key !== state.bake?.key).map(b => b.key);

function renderBakes() {
  $('bakes-toggle').textContent = `📦 Baked files (${state.bakes.length})`;
  const old = outdatedKeys();
  $('bakes-outdated').hidden = !old.length;
  $('bakes-outdated').textContent = `Delete outdated (${old.length})`;
  $('bakes-outdated').classList.remove('confirm');
  if (!state.bakes.length) {
    $('bakes-table').innerHTML = '<tr><td class="muted">Nothing baked yet.</td></tr>';
    return;
  }
  $('bakes-table').innerHTML =
    '<tr><th>File</th><th>Datasets</th><th>Options</th><th class="num">Posts</th><th class="num">Size</th><th>Baked</th><th></th><th></th></tr>' +
    state.bakes.map(b => {
      const inUse = b.key === state.bake?.key;
      const file = `<a href="/baked/${encodeURIComponent(b.file)}" download title="Download"><code>${esc(b.file)}</code></a>`;
      const del = `<button type="button" class="danger" data-act="del">Delete</button>`;
      if (b.error) return `<tr data-key="${esc(b.key)}"><td>${file}</td><td colspan="6" class="error-text">${esc(b.error)}</td><td class="acts">${del}</td></tr>`;
      return `<tr data-key="${esc(b.key)}" class="${inUse ? 'current' : ''}"><td>${file}</td>` +
        `<td>${esc(b.datasets.map(d => d.name).join(', '))}</td><td>${esc(optionsText(b.options))}</td>` +
        `<td class="num" title="${esc(skippedText(b))}">${fmtInt(b.posts)}</td><td class="num">${fmtSize(b.size)}</td>` +
        `<td>${fmtShort(b.created_at)}</td>` +
        `<td>${inUse ? '<span class="badge">in use</span> ' : ''}` +
        (b.outdated ? '<span class="badge bad" title="The datasets\' files or the validation settings changed since it was baked">outdated</span>' : '') +
        `</td><td class="acts"><button type="button" data-act="use"${inUse ? ' disabled' : ''}>Use</button> ${del}</td></tr>`;
    }).join('');
}

async function deleteBakes(keys) {
  try {
    const r = await api(`/api/bake?keys=${keys.map(encodeURIComponent).join(',')}`, { method: 'DELETE' });
    if (r.deleted.includes(state.bake?.key)) clearPool();
    showStatus(`Deleted ${plural(r.deleted.length, 'baked file')}`, { fade: true });
  } catch (err) {
    showStatus(`Couldn't delete: ${err.message}`, { error: true });
  }
  await refreshBakes().catch(err => showStatus(err.message, { error: true }));
  renderBakeState();
}

$('bakes-table').addEventListener('click', e => {
  const btn = e.target.closest('button'), key = e.target.closest('tr')?.dataset.key;
  if (!btn || !key) return;
  if (btn.dataset.act === 'use') usePool(key, { adopt: true });
  else if (btn.dataset.act === 'del' && armed(btn, 'Delete?')) deleteBakes([key]);
});

$('bakes-outdated').addEventListener('click', e => {
  if (armed(e.target, `Delete ${plural(outdatedKeys().length, 'file')}?`)) deleteBakes(outdatedKeys());
});

$('bakes-toggle').addEventListener('click', () => {
  const open = $('bakes').hidden;
  $('bakes').hidden = !open;
  $('bakes-toggle').setAttribute('aria-expanded', String(open));
  if (open) refreshBakes().catch(err => showStatus(err.message, { error: true }));   // outdated may have changed
  savePrefs();
});

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({
      selected: state.selected, options: $('options').children.length ? readOptions() : undefined,
      margin: $('margin').children.length ? readFields(state.marginSpec) : undefined,
      bake: state.bake?.key, bakesOpen: !$('bakes').hidden,
    }));
  } catch { /* optional */ }
}

(async function init() {
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { /* no prefs */ }
  try {
    const [ds] = await Promise.all([api('/api/datasets'), refreshBakes()]);
    state.datasets = ds.datasets;
  } catch (err) {
    showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  state.selected = (prefs.selected || []).filter(n => state.datasets.some(d => d.name === n));
  renderDatasetList(state.datasets);
  renderOptions(optionValues(state.spec, prefs.options));
  $('margin').innerHTML = optionFields(state.marginSpec, optionValues(state.marginSpec, prefs.margin));
  $('bakes').hidden = !prefs.bakesOpen;
  $('bakes-toggle').setAttribute('aria-expanded', String(!!prefs.bakesOpen));
  renderBakeState();
  if (prefs.bake && state.bakes.some(b => b.key === prefs.bake && !b.error)) usePool(prefs.bake);
  else showEmpty();
})();
