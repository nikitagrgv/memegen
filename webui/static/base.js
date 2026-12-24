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
// A note on a meme that was posted to the community, by its last post: {created_at, publish_at}, or null if there's none
const postedNote = p => !p ? '' : p.publish_at > Date.now() / 1000 ? `postponed to ${fmtShort(p.publish_at)}` : `posted ${fmtShort(p.publish_at ?? p.created_at)}`;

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

// ---------------------------------------------------------------- banning posts

// For the apps whose server is a BanHandler (webui/ban.py). A post is banned as a base and as a text donor apart: the banned
// ones are {base: Set of keys, donor: Set of keys}.
const BAN_AS = { base: 'base', donor: 'text donor' };
const bannedSets = lists => Object.fromEntries(Object.keys(BAN_AS).map(role => [role, new Set(lists[role])]));
const sameBans = (a, b) => Object.keys(BAN_AS).every(role => a[role].size === b[role].size && [...a[role]].every(k => b[role].has(k)));

const noPicture = text => `<div class="no-picture">${esc(text)}</div>`;

// A post with what it's never to be used as, to tick: {key, owner_id, id, ds: dataset, src, w, h}; and what there is of used:
// ["base", "donor 1", ...] in a meme, boxes: of its text blocks used there, texts, problem: why no memes are made of it, same:
// how many other posts have the same text. banTicks() makes the ticks work.
function banCard(p, banned) {
  const el = document.createElement('article');
  el.className = 'card';
  el.dataset.key = p.key;
  el.innerHTML = '<div class="card-head">' + (p.used || []).map(u => `<span class="badge" title="${u === 'base' ? 'The meme is made on this post\'s picture'
      : 'The meme has a text of this post. The donors are numbered as the replaced text blocks, from the top'}">${esc(u)}</span>`).join('') +
    `<a href="${postUrl(p)}" ${NEW_TAB} title="Open the post in VK">wall${esc(p.key)}</a>` +
    (p.ds ? `<span class="ds" title="dataset">${esc(p.ds)}</span>` : '') +
    (p.problem ? `<span class="badge none" title="No memes are made of this post anyway, by the annotator's validation settings">not usable: ${esc(p.problem)}</span>` : '') + '</div>' +
    (p.src ? `<a href="${safeUrl(p.src)}" ${NEW_TAB} title="Open full size">${boxedImage(p.src, p.w, p.h, (p.boxes || []).map(box => ({ box, cls: 'sel' })))}</a>`
           : noPicture(p.ds ? 'No picture: the annotator couldn\'t get it' : 'No picture: this post isn\'t in the datasets, or isn\'t annotated')) +
    (p.texts?.length ? `<ol class="texts">${p.texts.map(t => `<li>${esc(t)}</li>`).join('')}</ol>` : '') +
    '<div class="ban">Never use as ' + Object.entries(BAN_AS).map(([role, label]) =>
      `<label class="ds-chip"><input type="checkbox" data-role="${role}"${banned[role].has(p.key) ? ' checked' : ''}> ${label}</label>`).join('') +
    (p.same ? `<button type="button" class="ghost" data-act="same" title="Posts with the same text, likely the same picture. Each is banned on its own">${plural(p.same, 'more post')} with this text</button>` : '') + '</div>';
  return el;
}

function memeCard(file) {
  const el = document.createElement('article');
  el.className = 'card meme';
  el.innerHTML = `<div class="card-head"><b>The meme</b> <span>output/${esc(file)}</span></div>` +
    `<a href="${memeUrl(file)}" ${NEW_TAB} title="Open full size"><img src="${memeUrl(file)}" alt="the meme"></a>`;
  return el;
}

const tickBanned = (el, banned) => { for (const i of el.querySelectorAll('[data-role]')) i.checked = banned[i.dataset.role].has(i.closest('.card').dataset.key); };

// Ticks of the banCard()s in el ban posts and allow them again, one after another. changed(banned, text) hears of each, failed(text)
// of what went wrong. → a function that gives a promise: of when all of them are done.
function banTicks(el, changed, failed) {
  let all = Promise.resolve();
  el.addEventListener('change', e => {
    const input = e.target, { role } = input.dataset;
    if (!role) return;
    const { key } = input.closest('.card').dataset, on = input.checked;
    input.disabled = true;
    all = all.then(async () => {
      try {
        const banned = bannedSets((await api('/api/ban', { method: 'POST', body: { post: key, role, banned: on } })).banned);
        tickBanned(el, banned);
        changed(banned, on ? `wall${key} is never a ${BAN_AS[role]} now` : `wall${key} may be a ${BAN_AS[role]} again`);
      } catch (err) {
        input.checked = !on;
        failed(`Couldn't change it: ${err.message}`);
      }
      input.disabled = false;
    });
  });
  // Pictures that VK doesn't have any more ("error" events don't bubble, so it's caught on the way down).
  el.addEventListener('error', e => { if (e.target.matches('img')) e.target.closest('a').outerHTML = noPicture('The picture is gone'); }, true);
  return () => all;
}

// The lists may be changed in another app or by hand: changed(banned) hears of them each time the page is come back to.
function watchBans(changed) {
  window.addEventListener('focus', () => api('/api/banned').then(r => changed(bannedSets(r.banned))).catch(() => { /* the next click will tell */ }));
}

// Of these memes, those made of banned posts → a Set of files.
const madeOfBanned = async files => new Set((await api('/api/made_of_banned', { method: 'POST', body: { files } })).memes.map(m => m.file));

const BAN_BUTTON = 'title="Never use a post of this meme again: as a base, as a text donor, or both"';

// A window to ban the posts that a meme is made of, {meme: its file}, or these: {posts: [see banCard()]}. → once it's closed: the
// banned posts if any were changed, else null.
function openBan({ meme, posts }) {
  const el = document.createElement('div');
  el.className = 'modal';
  el.innerHTML = `<div class="modal-box"><div class="modal-head"><b>${meme ? 'Ban the posts of this meme' : 'Ban this post'}</b>` +
    '<span class="ban-note muted">Loading…</span><button type="button" class="ghost end">✕ Close</button></div><div class="modal-body"><div class="cards"></div></div></div>';
  document.body.append(el);
  const cards = el.querySelector('.cards'), note = el.querySelector('.ban-note');
  const say = (text, error = false) => { note.textContent = text; note.classList.toggle('error-text', error); };
  let before = null, after = null;
  const done = banTicks(cards, (banned, text) => { after = banned; say(text); }, text => say(text, true));

  api(meme ? `/api/made_of?meme=${encodeURIComponent(meme)}` : '/api/banned').then(r => {
    before = after = bannedSets(r.banned);
    if (meme) cards.append(memeCard(meme));
    cards.append(...(r.posts || posts).map(p => banCard(p, before)));
    say('');
  }).catch(err => say(err.message, true));

  return new Promise(closed => {
    async function close() {
      el.remove();
      document.removeEventListener('keydown', onKey);
      await done();
      closed(before && !sameBans(before, after) ? after : null);
    }
    const onKey = e => { if (e.key === 'Escape') close(); };
    document.addEventListener('keydown', onKey);
    el.addEventListener('click', e => { if (e.target === el || e.target.closest('.modal-head button')) close(); });
  });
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
