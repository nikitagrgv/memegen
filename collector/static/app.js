'use strict';

const VK = 'https://vk.com';
const BATCH = 30;                       // posts rendered per infinite-scroll step
const NEW_TAB = 'target="_blank" rel="noopener noreferrer"';
const PREFS_KEY = 'memebot.collector.prefs';
const EMPTY_HINT = 'Choose a dataset above, or fetch a new one from a VK group.';
const $ = id => document.getElementById(id);

// ---------------------------------------------------------------- metrics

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

const isNum = v => typeof v === 'number' && !Number.isNaN(v);

// Each post's value divided by the mean value of N posts before and N after it (in time order).
function outstanding(posts, get, n) {
  const byTime = [...posts].sort((a, b) => a.date - b.date || a.id - b.id);
  const vals = byTime.map(get);
  const scores = new Map(), means = new Map();
  for (let i = 0; i < byTime.length; i++) {
    let sum = 0, cnt = 0;
    for (let j = Math.max(0, i - n), end = Math.min(byTime.length - 1, i + n); j <= end; j++) {
      if (j !== i && isNum(vals[j])) { sum += vals[j]; cnt++; }
    }
    if (!cnt) continue;
    const mean = sum / cnt, v = vals[i];
    means.set(byTime[i], mean);
    if (!isNum(v)) continue;
    scores.set(byTime[i], mean > 0 ? v / mean : v > 0 ? Infinity : null);
  }
  return { scores, means };
}

// ---------------------------------------------------------------- state & sorting

// Defaults: sort by outstanding likes, hiding posts under 10 likes (so posts with 1-2 likes among
// 0-like neighbours don't flood the top with huge or infinite scores).
const state = {
  data: null, sorted: [], rendered: 0, sort: 'outstanding', desc: true, oMetric: 'likes', oN: 10, means: null,
  // threshold filter: hide posts whose value of `metric` is below the value remembered for that metric
  th: { on: true, metric: 'likes', values: { likes: '10' } },
  collapsed: false,
};

// "date", "outstanding" and every METRICS key can be sorted by and used as a threshold
const isKnownKey = k => k === 'date' || k === 'outstanding' || !!METRICS[k];
const keyLabel = k => k === 'date' ? 'Date' : k === 'outstanding' ? 'Outstanding' : METRICS[k]?.label ?? k;
const thUnit = k => k === 'outstanding' ? '×' : METRICS[k]?.kind === 'ratio' ? '%' : '';

// Parsed minimum for the threshold metric, or null when the threshold is off, empty or invalid.
function thresholdMin() {
  const { on, metric, values } = state.th;
  const raw = String(values[metric] ?? '').trim();
  if (!on || !raw || !isKnownKey(metric)) return null;
  if (metric === 'date') {
    const t = Date.parse(`${raw}T00:00:00`);   // local midnight: "posts since this day"
    return Number.isNaN(t) ? null : t / 1000;
  }
  const n = Number(raw.replace(',', '.'));
  if (!Number.isFinite(n)) return null;
  return METRICS[metric]?.kind === 'ratio' ? n / 100 : n;   // ratios are entered in %
}

function resort() {
  const posts = state.data.posts;
  const min = thresholdMin();
  // Outstanding always uses ALL posts as neighbours; the threshold only hides posts afterwards.
  const out = state.sort === 'outstanding' || (min != null && state.th.metric === 'outstanding')
    ? outstanding(posts, METRICS[state.oMetric].get, state.oN) : null;
  state.means = out?.means;
  const valueOf = k => k === 'date' ? p => p.date
                     : k === 'outstanding' ? p => out.scores.get(p) ?? null
                     : METRICS[k].get;
  const score = valueOf(state.sort);
  const thValue = min == null ? null : valueOf(state.th.metric);
  const sign = state.desc ? -1 : 1;

  state.sorted = [];
  for (const p of posts) {
    if (thValue) { const v = thValue(p); if (!isNum(v) || v < min) continue; }
    state.sorted.push({ p, s: score(p) });
  }
  state.sorted.sort((a, b) => {
    const x = a.s, y = b.s;
    if (!isNum(x) || !isNum(y)) return isNum(x) ? -1 : isNum(y) ? 1 : b.p.date - a.p.date;  // no value → last
    if (x === y) return b.p.date - a.p.date;
    return x < y ? -sign : sign;
  });
  $('posts').innerHTML = '';
  state.rendered = 0;
  updateSortUI();
  window.scrollTo({ top: 0 });
  renderMore();
}

// ---------------------------------------------------------------- formatting

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const safeUrl = u => /^https?:\/\//i.test(u || '') ? esc(u) : '#';
const fmtInt = n => isNum(n) ? Math.round(n).toLocaleString('en-US') : '—';
const fmtPct = v => { const x = v * 100; return (x < 10 ? x.toFixed(2) : x.toFixed(1)) + '%'; };
const fmtDate = ts => new Date(ts * 1000).toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
const fmtShort = ts => {   // "Nov 13, 22:35", with the year only if it's not this year
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) });
};
const fmtDay = ts => new Date(ts * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
const fmtDur = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
const fmtSecs = s => s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;

function fmtMetric(key, v) {
  if (!isNum(v)) return '—';
  if (METRICS[key].kind === 'ratio') return fmtPct(v);
  return Number.isInteger(v) ? fmtInt(v) : v.toFixed(1);
}

const URL_RE = /(https?:\/\/[^\s<>"'|[\]]*[^\s<>"'|[\].,:;!?)])/g;
function formatText(t) {
  return t.split(URL_RE).map((part, i) => i % 2
    ? `<a href="${esc(part)}" ${NEW_TAB}>${esc(part)}</a>`
    : esc(part).replace(/\[((?:id|club|public)\d+)\|([^\]]+)\]/g, (_, id, name) => `<a href="${VK}/${id}" ${NEW_TAB}>${name}</a>`)
  ).join('');
}

// ---------------------------------------------------------------- rendering

function textBlock(t) {
  if (!t) return '';
  const long = t.length > 700 || t.split('\n').length > 10;
  return `<div class="text${long ? ' clamped' : ''}">${formatText(t)}</div>` +
         (long ? '<button class="more" type="button">Show more</button>' : '');
}

const ICONS = { link: '🔗', audio: '♪', poll: '📊', doc: '📄', album: '🖼', article: '📰', video: '▶', photo: '🖼' };

// ratio: the item's aspect ratio inside a justified row (omitted for a lone image)
function mediaItem(a, single, ratio) {
  const href = a.t === 'photo' ? (a.full || a.thumb) : a.url;
  const src = single && a.t === 'photo' ? (a.full || a.thumb) : a.thumb;   // a lone photo is shown big
  const size = a.w && a.h ? ` width="${a.w}" height="${a.h}"` : '';
  // flex-grow ×100: flexbox only hands out a fraction of free space when the grows sum to < 1
  const style = ratio ? ` style="flex: ${(ratio * 100).toFixed(2)} 1 0; aspect-ratio: ${ratio.toFixed(4)}"` : '';
  const label = a.t === 'video' ? `▶ ${a.duration ? fmtDur(a.duration) : 'video'}`
              : a.t === 'doc' ? esc((a.ext || 'doc').toUpperCase()) : '';
  return `<a class="m" href="${safeUrl(href)}" ${NEW_TAB} title="${esc(a.title || '')}"${style}>` +
         `<img src="${safeUrl(src)}"${size} loading="lazy" referrerpolicy="no-referrer" alt="">` +
         (label ? `<span class="overlay">${label}</span>` : '') + '</a>';
}

function chip(a) {
  const votes = a.t === 'poll' && a.votes != null ? ` · ${fmtInt(a.votes)} votes` : '';
  const label = `${ICONS[a.t] || '📎'} ${esc(a.title || a.t)}${votes}`;
  const href = a.url || a.full;
  return href ? `<a class="chip" href="${safeUrl(href)}" ${NEW_TAB}>${label}</a>` : `<span class="chip">${label}</span>`;
}

const aspect = a => a.w && a.h ? a.w / a.h : a.t === 'video' ? 16 / 9 : 1;

// Several images go into justified rows: every image keeps its aspect ratio (never cropped) and
// all images in a row get the same height (row height = card width / sum of aspect ratios).
// A row is closed once the sum reaches ROW_FULL (≈450px tall in a 900px card); an image that would
// push it past ROW_MAX starts a new row instead, so a very wide image can't squash a portrait next
// to it. Rows are capped at 560px by CSS, so a lone portrait is shown whole with side margins.
const ROW_FULL = 2.0, ROW_MAX = 3.2;
function mediaBlock(media) {
  if (media.length === 1) return `<div class="media n1">${mediaItem(media[0], true)}</div>`;
  const rows = [];
  let row = [], sum = 0;
  for (const a of media) {
    const r = aspect(a);
    if (row.length && sum + r > ROW_MAX) { rows.push(row); row = []; sum = 0; }
    row.push(a);
    sum += r;
    if (sum >= ROW_FULL) { rows.push(row); row = []; sum = 0; }
  }
  if (row.length) rows.push(row);
  return `<div class="media">${rows.map(r => `<div class="mrow">${r.map(a => mediaItem(a, false, aspect(a))).join('')}</div>`).join('')}</div>`;
}

function attsBlock(atts) {
  if (!atts || !atts.length) return '';
  const media = atts.filter(a => a.thumb && ['photo', 'video', 'doc'].includes(a.t));
  const rest = atts.filter(a => !media.includes(a));
  return (media.length ? mediaBlock(media) : '') +
         (rest.length ? `<div class="chips">${rest.map(chip).join('')}</div>` : '');
}

function repostBlock(r) {
  const url = `${VK}/wall${r.owner_id}_${r.id}`;
  return `<div class="repost"><a class="muted" href="${url}" ${NEW_TAB}>↪ repost of wall${r.owner_id}_${r.id}</a>` +
         textBlock(r.text) + attsBlock(r.atts) + '</div>';
}

function statsBlock(p) {
  const types = state.data.reactions || {};
  const rx = p.rx ? Object.entries(p.rx).filter(([id, c]) => id !== '0' && c > 0).map(([id, c]) => {
    const t = types[id];
    // if VK's icon fails to load, show the reaction's name instead of an empty gap
    const icon = t?.icon ? `<img src="${safeUrl(t.icon)}" alt="${esc(t.title)}" referrerpolicy="no-referrer" onerror="this.replaceWith(this.alt)">` : esc(t?.title || '•');
    return `<span class="rx" title="${esc(t?.title || `reaction ${id}`)}">${icon} ${fmtInt(c)}</span>`;
  }).join('') : '';
  return `<span title="Likes (all reactions)">♥ ${fmtInt(p.likes)}</span>${rx}` +
         `<span title="Comments">💬 ${fmtInt(p.comments)}</span>` +
         `<span title="Reposts">↻ ${fmtInt(p.reposts)}</span>` +
         `<span title="Views">👁 ${fmtInt(p.views)}</span>`;
}

function scoreBadge(p, s) {
  if (state.sort === 'date') return '';
  if (state.sort === 'outstanding') {
    const m = state.oMetric;
    const txt = !isNum(s) ? '—' : s === Infinity ? '∞' : s.toFixed(2);
    return `<span class="score">×${txt} <small>${fmtMetric(m, METRICS[m].get(p))} vs avg ${fmtMetric(m, state.means.get(p))}</small></span>`;
  }
  return `<span class="score">${esc(METRICS[state.sort].label)}: ${fmtMetric(state.sort, s)}</span>`;
}

// One-line summary shown while a post is collapsed.
function previewText(p) {
  const text = (p.text || p.repost?.text || '').replace(/\s+/g, ' ').trim().slice(0, 200);
  const atts = [...p.atts, ...(p.repost?.atts || [])];
  const photos = atts.filter(a => a.t === 'photo').length;
  const media = photos ? `${photos} photo${photos > 1 ? 's' : ''}` : atts.length ? `${atts.length} attachment${atts.length > 1 ? 's' : ''}` : '';
  return [text, media && `[${media}]`].filter(Boolean).join(' ') || '(empty post)';
}

const collapsedPosts = new Set();   // ids of posts the user collapsed; survives re-sorting

function renderPost({ p, s }, rank) {
  const url = `${VK}/wall${p.owner_id}_${p.id}`;
  const collapsed = collapsedPosts.has(p.id);
  const el = document.createElement('article');
  el.className = collapsed ? 'post collapsed' : 'post';
  el.dataset.id = p.id;
  el.innerHTML = `
    <div class="post-head">
      <button class="toggle" type="button" title="${collapsed ? 'Expand' : 'Collapse'} post">${collapsed ? '▸' : '▾'}</button>
      <span class="rank">#${rank}</span>
      <a class="date" href="${url}" ${NEW_TAB}>${fmtDate(p.date)}</a>
      ${p.pinned ? '<span class="tag">pinned</span>' : ''}
      ${scoreBadge(p, s)}
      <a class="open" href="${url}" ${NEW_TAB}>Open in VK ↗</a>
    </div>
    <div class="post-preview">${esc(previewText(p))}</div>
    <div class="post-body">
      ${textBlock(p.text)}
      ${attsBlock(p.atts)}
      ${p.repost ? repostBlock(p.repost) : ''}
    </div>
    <div class="stats">${statsBlock(p)}<button class="toggle bottom" type="button" title="Collapse post">▴ collapse</button></div>`;
  return el;
}

function togglePost(post) {
  const id = Number(post.dataset.id);
  const collapsed = post.classList.toggle('collapsed');
  if (collapsed) collapsedPosts.add(id); else collapsedPosts.delete(id);
  const head = post.querySelector('.post-head .toggle');
  head.textContent = collapsed ? '▸' : '▾';
  head.title = `${collapsed ? 'Expand' : 'Collapse'} post`;
  // Collapsing from the bottom of a tall post leaves its header above the screen: bring it back.
  const menu = document.querySelector('.topbar').offsetHeight;
  const top = post.getBoundingClientRect().top;
  if (top < menu) window.scrollBy(0, top - menu - 8);
}

function renderMore() {
  const end = Math.min(state.rendered + BATCH, state.sorted.length);
  if (state.rendered >= end) return;
  const frag = document.createDocumentFragment();
  for (let i = state.rendered; i < end; i++) frag.appendChild(renderPost(state.sorted[i], i + 1));
  $('posts').appendChild(frag);
  state.rendered = end;
  // On tall windows the sentinel can stay visible, which doesn't re-trigger the observer.
  requestAnimationFrame(() => { if ($('sentinel').getBoundingClientRect().top < innerHeight + 1200) renderMore(); });
}

new IntersectionObserver(es => { if (es[0].isIntersecting) renderMore(); }, { rootMargin: '1200px' }).observe($('sentinel'));

$('posts').addEventListener('click', e => {
  const toggle = e.target.closest('.toggle');
  if (toggle) return togglePost(toggle.closest('.post'));
  const btn = e.target.closest('.more');
  if (!btn) return;
  const text = btn.previousElementSibling;
  text.classList.toggle('clamped');
  btn.textContent = text.classList.contains('clamped') ? 'Show more' : 'Show less';
});

function renderGroup(m) {
  const g = m.group || {}, posts = m.posts;
  const link = g.screen_name ? `${VK}/${g.screen_name}` : null;
  let range = '';
  if (posts.length) {
    let lo = Infinity, hi = -Infinity;
    for (const p of posts) { lo = Math.min(lo, p.date); hi = Math.max(hi, p.date); }
    range = `${fmtDay(lo)} — ${fmtDay(hi)}`;
  }
  const meta = [g.members != null ? `${fmtInt(g.members)} members` : '', `${fmtInt(posts.length)} posts`, range].filter(Boolean);
  $('group-info').innerHTML =
    (g.photo ? `<img src="${safeUrl(g.photo)}" alt="" referrerpolicy="no-referrer">` : '') +
    `<div><div class="name">${link ? `<a href="${safeUrl(link)}" ${NEW_TAB}>${esc(g.name)}</a>` : esc(g.name || '')}</div>` +
    `<div class="muted">${meta.join(' · ')}</div>` +
    `<div class="muted" title="${esc(`data/${m.name}/ · fetched from ${m.source}`)}">dataset “${esc(m.name)}” · fetched ${fmtDate(m.fetched_at)}</div></div>`;
  $('group-info').hidden = false;
}

// ---------------------------------------------------------------- sort controls

function buildSortSelects() {
  const sort = $('sort'), om = $('o-metric');
  sort.innerHTML = '';
  om.innerHTML = '';
  sort.append(new Option('Date', 'date'));
  const groups = {};
  for (const [k, m] of Object.entries(METRICS)) (groups[m.group] ||= []).push(new Option(m.label, k));
  for (const [label, opts] of Object.entries(groups)) {
    const og = document.createElement('optgroup');
    og.label = label;
    og.append(...opts);
    sort.append(og);
    om.append(og.cloneNode(true));
  }
  const special = document.createElement('optgroup');
  special.label = 'Special';
  special.append(new Option('Outstanding', 'outstanding'));
  sort.append(special);
  $('th-metric').innerHTML = sort.innerHTML;   // the threshold can use every sort option

  if (!isKnownKey(state.sort)) state.sort = 'date';
  if (!METRICS[state.oMetric]) state.oMetric = 'likes';
  if (!isKnownKey(state.th.metric)) state.th.metric = 'likes';
  sort.value = state.sort;
  om.value = state.oMetric;
  $('o-n').value = state.oN;
}

function updateSortUI() {
  const date = state.sort === 'date';
  const usesOut = state.sort === 'outstanding' || (state.th.on && state.th.metric === 'outstanding');
  $('dir').textContent = state.desc ? (date ? '↓ newest first' : '↓ highest first') : (date ? '↑ oldest first' : '↑ lowest first');
  $('outstanding-opts').hidden = !usesOut;

  const missing = state.sorted.filter(x => !isNum(x.s)).length;
  const why = state.sort === 'outstanding'
    ? "can't be scored (no value, or 0 vs a neighbour average of 0)"
    : 'have no value here (old posts have no view count; ratios can divide by 0)';
  if (METRICS[state.oMetric]) {
    const m = METRICS[state.oMetric].label.toLowerCase();
    $('o-info').title = `Outstanding = the post's ${m} ÷ the mean ${m} of the ${state.oN} posts before and ` +
      `${state.oN} after it (by time).\nNeighbours always come from all posts, whatever the threshold hides.`;
  }

  if (state.data) {
    const shown = state.sorted.length, total = state.data.posts.length;
    state.countText = shown === total ? `${fmtInt(total)} posts` : `showing ${fmtInt(shown)} of ${fmtInt(total)} posts`;
    const noValue = missing && !date;
    $('count').textContent = state.countText + (noValue ? ` · ${fmtInt(missing)} without a value (at the end)` : '');
    $('count').title = noValue ? `${fmtInt(missing)} posts ${why} and are listed last.` : '';
    $('empty').hidden = shown > 0;
    $('empty').textContent = total ? 'No posts pass the threshold.' : 'This wall has no posts.';
  }
  updateThresholdUI();
  updateMini();
}

function updateThresholdUI() {
  const { on, metric, values } = state.th;
  const inp = $('th-value');
  const type = metric === 'date' ? 'date' : 'number';
  if (inp.type !== type) inp.type = type;
  if (document.activeElement !== inp) inp.value = values[metric] ?? '';   // don't fight the user's typing
  $('th-on').checked = on;
  if ($('th-metric').value !== metric) $('th-metric').value = metric;
  $('th-unit').textContent = thUnit(metric);
  $('threshold').classList.toggle('off', !on);
}

$('th-on').addEventListener('change', e => { state.th.on = e.target.checked; savePrefs(); resort(); });
$('th-metric').addEventListener('change', e => {
  state.th.metric = e.target.value;   // its remembered value is loaded by updateThresholdUI
  savePrefs();
  if (state.th.on) resort(); else updateSortUI();
});
let thTimer = 0;
$('th-value').addEventListener('input', e => {
  state.th.values[state.th.metric] = e.target.value;
  if (e.target.value.trim()) state.th.on = true;   // typing a threshold switches it on
  savePrefs();
  clearTimeout(thTimer);
  thTimer = setTimeout(resort, 250);
});

// ---------------------------------------------------------------- hideable menu

function updateMini() {
  if (!state.collapsed) return;
  const parts = [];
  if (state.data) {
    parts.push(`“${state.data.name}”`);
    const sortName = state.sort === 'outstanding' ? `Outstanding (${METRICS[state.oMetric].label.toLowerCase()})` : keyLabel(state.sort);
    parts.push(`${sortName} ${state.desc ? '↓' : '↑'}`);
    if (thresholdMin() != null) parts.push(`${keyLabel(state.th.metric)} ≥ ${state.th.values[state.th.metric]}${thUnit(state.th.metric)}`);
    parts.push(state.countText);
  }
  if (aborter) parts.push($('status-text').textContent);   // fetch in progress
  $('mini-summary').textContent = parts.join('  ·  ');
}

function setCollapsed(on) {
  state.collapsed = on;
  document.querySelector('.topbar').classList.toggle('collapsed', on);
  const btn = $('menu-toggle');
  btn.textContent = on ? '▾ Menu' : '▴ Menu';   // same width either way: the button never shifts
  btn.title = on ? 'Show the menu' : 'Hide the menu to see more posts';
  btn.setAttribute('aria-expanded', String(!on));
  updateMini();
}
$('menu-toggle').addEventListener('click', () => setCollapsed(!state.collapsed));

$('sort').addEventListener('change', e => { state.sort = e.target.value; state.desc = true; savePrefs(); resort(); });
$('dir').addEventListener('click', () => { state.desc = !state.desc; resort(); });
$('o-metric').addEventListener('change', e => { state.oMetric = e.target.value; savePrefs(); resort(); });
$('o-n').addEventListener('change', e => {
  state.oN = Math.max(1, Math.min(1000, parseInt(e.target.value, 10) || 10));
  e.target.value = state.oN;
  savePrefs();
  resort();
});

// ---------------------------------------------------------------- status & progress bar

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
  updateMini();
}

let fetchStart = 0;
function showProgress({ done, total }) {
  const frac = total ? done / total : 1;
  const elapsed = (Date.now() - fetchStart) / 1000;
  const eta = frac > 0.03 && frac < 1 ? ` · ~${fmtSecs(elapsed / frac - elapsed)} left` : '';
  showStatus(`Fetched ${fmtInt(done)} / ${fmtInt(total)} posts · ${Math.floor(frac * 100)}%${eta}`, { progress: Math.min(frac, 0.999) });
}

// ---------------------------------------------------------------- fetching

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
    from = buf.length;   // the big result line arrives in many chunks: don't rescan it
  }
  if (buf.trim()) yield JSON.parse(buf);
}

// Shows a dataset: meta from data/<name>/meta.json (plus "name"), posts from posts.json.
function showData(meta, posts) {
  state.data = { ...meta, posts };
  collapsedPosts.clear();   // post ids are only unique within one wall
  buildMetrics(meta.reactions);
  buildSortSelects();
  renderGroup(state.data);
  $('sort-controls').hidden = false;
  $('filter-row').hidden = false;
  renderDatasetSelect();
  resort();
  savePrefs();   // remembers the dataset to show on the next visit
}

function clearData() {
  Object.assign(state, { data: null, sorted: [], rendered: 0 });
  $('posts').innerHTML = '';
  $('group-info').hidden = true;
  $('sort-controls').hidden = true;
  $('filter-row').hidden = true;
  $('empty').hidden = false;
  $('empty').textContent = EMPTY_HINT;
  renderDatasetSelect();
  updateMini();
}

let aborter = null;
function setRunning(on) {
  $('run').textContent = on ? 'Stop' : 'Fetch';
  $('run').classList.toggle('stop', on);
}

$('fetch-form').addEventListener('submit', async e => {
  e.preventDefault();
  if (aborter) { aborter.abort(); return; }   // the Fetch button doubles as Stop
  const name = $('ds-name').value.trim();
  const bad = nameProblem(name);
  if (bad) { showStatus(bad, { error: true }); $('ds-name').focus(); return; }
  savePrefs();
  aborter = new AbortController();
  setRunning(true);
  fetchStart = Date.now();
  showStatus('Starting…', { progress: 'busy' });
  try {
    const res = await fetch('/api/fetch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group: $('group').value, token: $('token').value, name }),
      signal: aborter.signal,
    });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: 'busy' });
      else if (m.type === 'progress') showProgress(m);
      else if (m.type === 'error') showStatus(m.message, { error: true });
      else if (m.type === 'result') {
        loadReq++;   // a dataset load still in flight must not replace what was just fetched
        showData(m.meta, m.posts);
        showStatus(`Fetched ${fmtInt(m.posts.length)} posts in ${fmtSecs(m.meta.fetch_seconds)}, saved as “${m.meta.name}”`, { fade: true });
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') showStatus('Stopped. Nothing was saved.');
    else showStatus(`Error: ${err.message}`, { error: true });
  } finally {
    aborter = null;
    setRunning(false);
    refreshDatasets();   // a successful fetch just saved a dataset
  }
});

// ---------------------------------------------------------------- datasets

let datasets = [];   // meta of every saved dataset (without posts), from /api/datasets

const dsUrl = name => `/api/dataset?name=${encodeURIComponent(name)}`;
// Names are case-insensitive, like folder names on Windows.
const findDataset = name => { const k = name.trim().toLowerCase(); return datasets.find(d => d.name.toLowerCase() === k); };

async function refreshDatasets() {
  try {
    const res = await fetch('/api/datasets');
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    datasets = (await res.json()).datasets;
  } catch (err) {
    showStatus(`Couldn't list the datasets: ${err.message}`, { error: true });
  }
  renderDatasetSelect();
  updateNameHint();
}

function renderDatasetSelect() {
  const sel = $('ds-select'), current = state.data?.name ?? '';
  sel.innerHTML = '';
  sel.append(new Option(datasets.length ? '— choose a dataset —' : 'no datasets yet: fetch one below', ''));
  for (const d of datasets) {
    const g = d.group?.name && d.group.name !== d.name ? ` — ${d.group.name}` : '';
    sel.append(new Option(`${d.name}${g} · ${fmtInt(d.post_count)} posts · ${fmtDay(d.fetched_at)}`, d.name));
  }
  sel.value = current;
  $('ds-del').disabled = !current;
}

let loadReq = 0;
async function loadDataset(name) {
  const my = ++loadReq;   // only the latest choice is shown
  showStatus(`Loading “${name}”…`, { progress: 'busy' });
  try {
    const res = await fetch(dsUrl(name));
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `server returned ${res.status}`);
    const { meta, posts } = await res.json();
    if (my !== loadReq) return;
    showData(meta, posts);
    showStatus(`Loaded “${meta.name}”: ${fmtInt(posts.length)} posts, fetched ${fmtShort(meta.fetched_at)}`, { fade: true });
  } catch (err) {
    if (my !== loadReq) return;
    showStatus(`Couldn't load “${name}”: ${err.message}`, { error: true });
    renderDatasetSelect();   // back to what is actually shown
  }
}

$('ds-select').addEventListener('change', e => {
  disarmDelete();
  if (e.target.value) loadDataset(e.target.value);
  else { loadReq++; clearData(); savePrefs(); }
});

// Delete needs two clicks: the first one only arms the button for a few seconds.
let delTimer = 0;
function disarmDelete() {
  clearTimeout(delTimer);
  $('ds-del').classList.remove('confirm');
  $('ds-del').textContent = 'Delete';
}

$('ds-del').addEventListener('click', async () => {
  const btn = $('ds-del'), name = state.data?.name;
  if (!name) return;
  if (!btn.classList.contains('confirm')) {
    btn.classList.add('confirm');
    btn.textContent = `Delete “${name}”?`;
    delTimer = setTimeout(disarmDelete, 4000);
    return;
  }
  disarmDelete();
  btn.disabled = true;
  try {
    const res = await fetch(dsUrl(name), { method: 'DELETE' });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `server returned ${res.status}`);
    if (state.data?.name === name) clearData();
    savePrefs();
    showStatus(`Deleted dataset “${name}”`, { fade: true });
  } catch (err) {
    showStatus(`Couldn't delete “${name}”: ${err.message}`, { error: true });
  }
  refreshDatasets();
});
$('ds-del').addEventListener('blur', disarmDelete);

// ---------------------------------------------------------------- dataset name for a fetch

// Mirrors datasets.check_name() on the server, which has the final word.
const NAME_RE = /^[\p{L}\p{N}][\p{L}\p{N}_ .-]*$/u;
function nameProblem(name) {
  if (!name) return 'Enter a dataset name to save the posts under';
  if (name.length > 64) return 'Dataset name is longer than 64 characters';
  if (!NAME_RE.test(name) || name.endsWith('.')) return 'Bad dataset name: use letters, digits, spaces and - _ . and start with a letter or digit';
  return null;
}

// "https://vk.com/yaznayumir?w=wall-1_2" → "yaznayumir", "club123" / "-123" / "wall-123_45" → "club123"
function nameFromLink(link) {
  let s = link.trim().replace(/^[a-z][a-z0-9+.-]*:\/\//i, '')
    .replace(/^(?:(?:www|m|new)\.)?(?:vk\.com|vk\.ru|vkontakte\.ru)(?=\/|$)/i, '');
  s = s.replace(/^\/+/, '').split(/[/?#\s]/)[0].replace(/^@/, '');
  const id = s.match(/^(?:wall)?-(\d+)(?:_\d+)?$/i) || s.match(/^(\d+)$/);
  return (id ? `club${id[1]}` : s).toLowerCase();
}

let nameTouched = false;   // the user typed a name of their own: stop deriving it from the group link

function updateNameHint() {
  const name = $('ds-name').value.trim();
  const bad = name && nameProblem(name);
  const old = !bad && name && findDataset(name);
  const field = $('name-field');
  field.classList.toggle('bad', !!bad);
  field.classList.toggle('warn', !!old);
  $('name-hint').textContent = bad ? '· bad name' : old ? '· replaces the existing dataset' : name ? '· new dataset' : '';
  field.title = bad || (old ? `Fetching replaces “${old.name}”: ${fmtInt(old.post_count)} posts fetched ${fmtDate(old.fetched_at)}` : '');
}

$('group').addEventListener('input', () => {
  if (nameTouched) return;
  $('ds-name').value = nameFromLink($('group').value);
  updateNameHint();
});
$('ds-name').addEventListener('input', () => {
  nameTouched = $('ds-name').value.trim() !== '';   // emptied: derive it from the link again
  updateNameHint();
});

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({
      group: $('group').value, name: nameTouched ? $('ds-name').value : '', dataset: state.data?.name ?? '',
      oMetric: state.oMetric, oN: state.oN,
      th: state.th,   // includes the remembered threshold value of every metric
    }));
  } catch { /* storage unavailable: prefs are optional */ }
}

function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { return {}; }
}

(async function init() {
  const prefs = loadPrefs();
  $('group').value = prefs.group ?? '';
  nameTouched = !!prefs.name;
  $('ds-name').value = prefs.name || nameFromLink($('group').value);
  if (prefs.oMetric) state.oMetric = prefs.oMetric;
  if (prefs.oN) state.oN = prefs.oN;
  if (prefs.th) state.th = { on: !!prefs.th.on, metric: prefs.th.metric || 'likes', values: prefs.th.values || {} };
  $('group').addEventListener('change', savePrefs);
  $('ds-name').addEventListener('change', savePrefs);
  clearData();
  updateSortUI();
  updateNameHint();
  fetch('/api/config').then(r => r.json()).then(cfg => {
    $('token').placeholder = cfg.has_file_token ? 'using secret/service_token' : 'paste a service token';
    $('token').required = !cfg.has_file_token;
  }).catch(() => { /* server not reachable: refreshDatasets reports it */ });
  await refreshDatasets();
  const last = prefs.dataset && findDataset(prefs.dataset);
  if (last && !state.data && !loadReq) loadDataset(last.name);   // show what was open last time
})();
