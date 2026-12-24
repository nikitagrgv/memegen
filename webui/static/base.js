'use strict';
// Page code shared by the apps; loaded before each app's own app.js.

const VK = 'https://vk.com';
const NEW_TAB = 'target="_blank" rel="noopener noreferrer"';
const $ = id => document.getElementById(id);
const isNum = v => typeof v === 'number' && !Number.isNaN(v);

// ---------------------------------------------------------------- formatting

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const safeUrl = u => /^https?:\/\//i.test(u || '') || /^\/files\//.test(u || '') ? esc(u) : '#';
const fmtInt = n => isNum(n) ? Math.round(n).toLocaleString('en-US') : '—';
const fmtDate = ts => new Date(ts * 1000).toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
const fmtShort = ts => {   // "Nov 13, 22:35", with the year only if it's not this year
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) });
};
const fmtDay = ts => new Date(ts * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
const fmtSecs = s => s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
const plural = (n, word) => `${fmtInt(n)} ${word}${n === 1 ? '' : 's'}`;
const postUrl = p => `${VK}/wall${p.owner_id}_${p.id}`;

// "Jan 1, 2024 — Dec 31, 2024" for a period {since, until} (until is exclusive); '' for the whole wall
function fmtPeriod(period) {
  const { since, until } = period || {};
  if (since == null && until == null) return '';
  return `${since != null ? fmtDay(since) : 'start'} — ${until != null ? fmtDay(until - 1) : 'now'}`;
}

// ---------------------------------------------------------------- server calls

// JSON API call; throws an Error with the server's message on failure.
async function api(url, { method = 'GET', body, signal } = {}) {
  const res = await fetch(url, {
    method, signal,
    ...(body !== undefined && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `server returned ${res.status}`);
  return res.json();
}

// Lines of an NDJSON response (progress messages, then a result).
async function* ndjson(res) {
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = '', from = 0;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let i;
    while ((i = buf.indexOf('\n', from)) >= 0) {
      const line = buf.slice(0, i);
      buf = buf.slice(i + 1);
      from = 0;
      if (line.trim()) yield JSON.parse(line);
    }
    from = buf.length;   // a big result line arrives in many chunks: don't rescan it
  }
  if (buf.trim()) yield JSON.parse(buf);
}

// URL of a file inside a dataset folder, e.g. fileUrl('memes', 'images/-1_2.jpg')
const fileUrl = (dataset, rel) => `/files/${encodeURIComponent(dataset)}/${rel.split('/').map(encodeURIComponent).join('/')}`;

// ---------------------------------------------------------------- datasets dropdown

const datasetLabel = d => {
  const g = d.group?.name && d.group.name !== d.name ? ` — ${d.group.name}` : '';
  return `${d.name}${g} · ${fmtInt(d.post_count)} posts · ${fmtDay(d.fetched_at)}`;
};

function fillDatasetSelect(sel, list, current, empty = 'no datasets yet: fetch one in the collector') {
  sel.innerHTML = '';
  sel.append(new Option(list.length ? '— choose a dataset —' : empty, ''));
  for (const d of list) sel.append(new Option(datasetLabel(d), d.name));
  sel.value = current || '';
}

// Several datasets to pick: a checkbox chip for each (put into a .ds-list); selected: names that are ticked.
// The ticked ones: checkedValues(container).
function datasetChips(list, selected) {
  return list.length ? list.map(d =>
    `<label class="ds-chip" title="${esc(datasetLabel(d))}"><input type="checkbox" value="${esc(d.name)}"` +
    `${selected.includes(d.name) ? ' checked' : ''}> ${esc(d.name)} <small>${fmtInt(d.post_count)}</small></label>`).join('')
    : '<span class="muted">No datasets yet: fetch one in the collector.</span>';
}
// Values of the ticked checkboxes inside el.
const checkedValues = el => [...el.querySelectorAll('input:checked')].map(i => i.value);

// ---------------------------------------------------------------- what posts are sorted by

// The keys are those of ordering.py, which sorts posts on the server.
// VK omits the "reactions" field when a post has none, so missing rx means "no reactions" (if likes are known).
const rxOf = p => p.rx || (p.likes == null ? null : {});

const COUNTS = {
  likes:    { label: 'Likes',    get: p => p.likes },   // VK's like counter = total of all reactions
  comments: { label: 'Comments', get: p => p.comments },
  reposts:  { label: 'Reposts',  get: p => p.reposts },
  views:    { label: 'Views',    get: p => p.views ?? null },
};
const RATIOS = [
  ['likes', 'views', 'Likes per view'],
  ['comments', 'views', 'Comments per view'],
  ['reposts', 'views', 'Reposts per view'],
  ['comments', 'likes', 'Comments per like'],
  ['reposts', 'likes', 'Reposts per like'],
];

let METRICS = {};   // key -> { label, kind: 'count' | 'ratio', group, get(post) -> number | null }

function buildMetrics(reactionTypes) {
  METRICS = {};
  for (const [k, m] of Object.entries(COUNTS)) METRICS[k] = { ...m, kind: 'count', group: 'Counts' };
  for (const [a, b, label] of RATIOS) {
    METRICS[`${a}/${b}`] = {
      label, kind: 'ratio', group: 'Ratios',
      get: p => { const x = COUNTS[a].get(p), y = COUNTS[b].get(p); return x == null || !y ? null : x / y; },
    };
  }
  for (const [id, r] of Object.entries(reactionTypes || {})) {
    if (id === '0') continue;   // the plain ♥ Like is ~all of the likes counter, so sorting by it adds nothing
    METRICS[`rx:${id}`] = { label: `“${r.title}” reactions`, kind: 'count', group: 'Reaction types',
                            get: p => { const rx = rxOf(p); return rx && (rx[id] || 0); } };
  }
}

// Fills a select with all there is to sort posts by, and another with the metrics "outstanding" can compare.
// Call buildMetrics() first. extra: more options to put after the date, [[key, label]].
function fillSortSelects(sort, metric, extra = []) {
  sort.innerHTML = metric.innerHTML = '';
  for (const [k, label] of [['date', 'Date'], ...extra]) sort.append(new Option(label, k));
  const groups = {};
  for (const [k, m] of Object.entries(METRICS)) (groups[m.group] ||= []).push(new Option(m.label, k));
  for (const [label, opts] of Object.entries(groups)) {
    const og = document.createElement('optgroup');
    og.label = label;
    og.append(...opts);
    sort.append(og);
    metric.append(og.cloneNode(true));
  }
  const special = document.createElement('optgroup');
  special.label = 'Special';
  special.append(new Option('Outstanding', 'outstanding'));
  sort.append(special);
}
const directionLabel = (key, desc) => key === 'date' ? (desc ? '↓ newest first' : '↑ oldest first')
  : desc ? '↓ highest first' : '↑ lowest first';

// ---------------------------------------------------------------- a form of options

// Fields for options the server describes: spec is name → {default, min, max, label, help, integer}; an on/off
// option (default true or false) is a checkbox, the others are numbers.
function optionFields(spec, values) {
  return Object.entries(spec).map(([k, s]) => typeof s.default === 'boolean'
    ? `<label class="check" title="${esc(s.help)}"><input type="checkbox" id="o-${k}"${values[k] ? ' checked' : ''}> ${esc(s.label)}</label>`
    : `<label title="${esc(s.help)}">${esc(s.label)} <input type="number" id="o-${k}" min="${s.min}" max="${s.max}" ` +
      `step="${s.integer ? 1 : 'any'}" value="${esc(values[k])}" required></label>`).join('');
}
const readFields = spec => Object.fromEntries(Object.entries(spec).map(([k, s]) =>
  [k, typeof s.default === 'boolean' ? $(`o-${k}`).checked : Number($(`o-${k}`).value)]));
// Values to start with: the saved ones (of options that still exist), defaults for the others.
const optionValues = (spec, saved) => Object.fromEntries(Object.entries(spec).map(([k, s]) => [k, saved?.[k] ?? s.default]));

// Settings in groups, with their fields written in the page: <input data-set="group.name">. spec is group → name → what the
// server says of it, as above; values are group → name → value.
const settingFields = spec => [...document.querySelectorAll('[data-set]')].map(el => {
  const [group, name] = el.dataset.set.split('.');
  return { el, group, name, spec: spec[group][name] };
});

function fillSettings(spec, values) {
  for (const { el, group, name, spec: s } of settingFields(spec)) {
    const value = values[group][name];
    if (el.type === 'checkbox') el.checked = value;
    else Object.assign(el, { min: s.min, max: s.max, step: s.integer ? 1 : 'any', required: true, value, ariaLabel: s.label });
    const row = el.closest('.opt, .check'), help = el.type === 'checkbox' ? s.help : `${s.label}: ${s.help}`;
    row.title = row.title ? `${row.title}\n\n${help}` : help;
  }
}

function readSettings(spec) {
  const out = {};
  for (const { el, group, name } of settingFields(spec)) (out[group] ||= {})[name] = el.type === 'checkbox' ? el.checked : Number(el.value);
  return out;
}

// ---------------------------------------------------------------- choosing among the memes made before

const memeUrl = file => `/output/${encodeURIComponent(file)}`;

// The memes in output/, the newest first, in a grid to choose from; more are loaded as it's scrolled.
//   list, body, end: the grid, what it's scrolled in, and an element after the grid
//   load(count, shown, last) → {memes: [{file, note?, ...}], total}: the next ones after `last`, the file of the last one shown
//   chosen(file) → whether it's marked; toggle(meme): mark it, or not any more, if that's possible; changed(total) is called after
// Shift+click makes all from the one clicked before the same as that one. → {open(), close(), mark()}
function memeGrid({ list, body, end, load, chosen, toggle, changed }) {
  const COUNT = 60, AHEAD = 600;
  let memes = [], total = 0, run = 0, busy = false, all = true, last = -1;

  const mark = () => { for (const b of list.querySelectorAll('[data-i]')) b.classList.toggle('on', chosen(memes[b.dataset.i].file)); };
  const near = () => end.getBoundingClientRect().top < body.getBoundingClientRect().bottom + AHEAD;

  async function more() {
    const mine = run;
    if (busy || all) return;
    busy = true;
    try {
      do {
        const r = await load(COUNT, memes.length, memes.at(-1)?.file);
        if (mine !== run) return;   // closed, or opened again
        list.insertAdjacentHTML('beforeend', r.memes.map((m, i) => `<div class="pick"><button type="button" data-i="${memes.length + i}">` +
          `<img src="${memeUrl(m.file)}" loading="lazy" alt="a meme">${m.note ? `<span class="pick-note">${esc(m.note)}</span>` : ''}</button>` +
          `<a href="${memeUrl(m.file)}" ${NEW_TAB} title="Open full size">⤢</a></div>`).join(''));
        memes.push(...r.memes);
        total = r.total;
        all = r.memes.length < COUNT;
        mark();
        changed(total);
      } while (!all && near());
    } catch (err) {
      if (mine !== run) return;
      all = true;
      list.insertAdjacentHTML('beforeend', `<p class="error-text">${esc(err.message)}</p>`);
    } finally {
      if (mine === run) busy = false;
    }
  }

  list.addEventListener('click', e => {
    const i = Number(e.target.closest('[data-i]')?.dataset.i ?? NaN);
    if (!memes[i]) return;
    if (e.shiftKey && memes[last]) {
      const want = chosen(memes[last].file), step = i > last ? 1 : -1;
      for (let k = last + step; k !== i + step; k += step) if (chosen(memes[k].file) !== want) toggle(memes[k]);
    } else toggle(memes[i]);
    last = i;
    mark();
    changed(total);
  });
  list.addEventListener('mousedown', e => { if (e.shiftKey) e.preventDefault(); });   // no text selection
  new IntersectionObserver(es => { if (es[0].isIntersecting) more(); }, { root: body, rootMargin: `${AHEAD}px` }).observe(end);

  function close() {
    run++;
    [memes, total, busy, all, last] = [[], 0, false, true, -1];
    list.innerHTML = '';
  }
  function open() {
    close();
    all = false;
    body.scrollTop = 0;
    more();
  }
  return { open, close, mark };
}

// ---------------------------------------------------------------- buttons that delete

// Deleting needs two clicks: the first one only arms the button for a few seconds.
function armed(btn, text) {
  if (btn.classList.contains('confirm')) return true;
  btn.classList.add('confirm');
  const was = btn.textContent;
  btn.textContent = text;
  setTimeout(() => {
    if (!btn.classList.contains('confirm')) return;   // disarmed meanwhile, and it may say something else now
    btn.classList.remove('confirm');
    btn.textContent = was;
  }, 4000);
  return false;
}

// ---------------------------------------------------------------- status line & progress bar

const statusHooks = [];   // called after every status change
let statusTimer = 0;
function showStatus(text, { progress = null, error = false, fade = false } = {}) {
  clearTimeout(statusTimer);
  if (fade) statusTimer = setTimeout(() => { $('status').hidden = true; }, 4000);   // success notes go away
  $('status').hidden = false;
  $('status').classList.toggle('error', error);
  $('status-text').textContent = text;
  const bar = $('bar');
  bar.hidden = progress === null;   // no bar once loading is finished
  bar.classList.toggle('busy', progress === 'busy');
  $('bar-fill').style.width = typeof progress === 'number' ? `${(progress * 100).toFixed(1)}%` : '';
  statusHooks.forEach(f => f());
}

let progressStart = 0;
const startProgress = () => { progressStart = Date.now(); };
function showProgress(done, total, what = 'Fetched', unit = 'posts') {
  const frac = total ? done / total : 1;
  const elapsed = (Date.now() - progressStart) / 1000;
  const eta = frac > 0.03 && frac < 1 ? ` · ~${fmtSecs(elapsed / frac - elapsed)} left` : '';
  showStatus(`${what} ${fmtInt(done)} / ${fmtInt(total)} ${unit} · ${Math.floor(frac * 100)}%${eta}`, { progress: Math.min(frac, 0.999) });
}

// ---------------------------------------------------------------- image with text boxes

// An image with its text blocks drawn over it. blocks: [{box: [x0, y0, x1, y1], cls, label, title}]
// in image pixels (w × h); boxes are placed in % so the image can be shown at any size.
function boxedImage(src, w, h, blocks, { cls = '', title = '' } = {}) {
  const pct = (v, of) => `${(v / of * 100).toFixed(3)}%`;
  const boxes = blocks.map((b, i) => {
    const [x0, y0, x1, y1] = b.box;
    return `<div class="box ${b.cls || ''}" data-i="${b.i ?? i}" title="${esc(b.title || '')}" ` +
           `style="left:${pct(x0, w)};top:${pct(y0, h)};width:${pct(x1 - x0, w)};height:${pct(y1 - y0, h)}">` +
           (b.label != null ? `<span>${esc(b.label)}</span>` : '') + '</div>';
  }).join('');
  return `<div class="boxed ${cls}" title="${esc(title)}" style="aspect-ratio:${w}/${h}">` +
         `<img src="${safeUrl(src)}" loading="lazy" referrerpolicy="no-referrer" alt="">${boxes}</div>`;
}
