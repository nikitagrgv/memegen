'use strict';
// Blacklister page: the posts that are banned, and any others found by their text, by a link or by a meme made of them;
// each can be banned or allowed again, as a base and as a text donor apart.

const PAGE = 48;
const ROLES = { base: 'base', donor: 'text donor' };
const SHOWN = { banned: 'banned', base: 'banned as base', donor: 'banned as donor', all: 'all posts' };

const state = {
  banned: { base: new Set(), donor: new Set() },   // keys of the banned posts, by what they're banned as
  sameAs: null,   // key of the post whose text the shown ones have; null: they're what the form says
  posts: [],      // shown: {key, owner_id, id, ds, src, w, h, texts, problem, same, used}
  total: 0,       // how many there are
  made: [],       // memes made of banned posts: {file, note: what the banned ones were used as}
  keep: new Set(),   // files of those not to delete
  req: 0,         // changes with every new search: answers to the ones before are ignored
  busy: false,
};

// ---------------------------------------------------------------- the lists

function setBanned(lists) {
  for (const role in ROLES) state.banned[role] = new Set(lists[role]);
  const count = { base: state.banned.base.size, donor: state.banned.donor.size, banned: new Set([...state.banned.base, ...state.banned.donor]).size };
  for (const o of $('show').options) o.textContent = SHOWN[o.value] + (o.value in count ? ` (${fmtInt(count[o.value])})` : '');
  for (const i of $('cards').querySelectorAll('[data-role]')) i.checked = state.banned[i.dataset.role].has(i.closest('.card').dataset.key);
}

// A post that's allowed again stays on the page until the next search, so a wrong click can be taken back.
$('cards').addEventListener('change', async e => {
  const { role } = e.target.dataset, card = e.target.closest('.card');
  if (!role) return;
  const { key } = card.dataset, banned = e.target.checked;
  e.target.disabled = true;
  try {
    setBanned((await api('/api/ban', { method: 'POST', body: { post: key, role, banned } })).banned);
    showStatus(banned ? `wall${key} is never a ${ROLES[role]} now` : `wall${key} may be a ${ROLES[role]} again`, { fade: true });
    loadMade();
  } catch (err) {
    e.target.checked = !banned;
    showStatus(`Couldn't change it: ${err.message}`, { error: true });
  }
  e.target.disabled = false;
});

// The lists may have been changed meanwhile: in another tab, by blacklist.py or by hand.
window.addEventListener('focus', async () => {
  try {
    const { banned } = await api('/api/banned');
    const changed = Object.keys(ROLES).some(r => banned[r].length !== state.banned[r].size || banned[r].some(k => !state.banned[r].has(k)));
    if (!changed) return;
    setBanned(banned);
    loadMade();
    if (!state.sameAs && $('show').value !== 'all') search();
  } catch { /* the next click will tell */ }
});

// ---------------------------------------------------------------- cards

const noPicture = text => `<div class="no-picture">${esc(text)}</div>`;

function card(p) {
  const el = document.createElement('article');
  el.className = 'card';
  el.dataset.key = p.key;
  el.innerHTML = '<div class="card-head">' + (p.used || []).map(u => `<span class="badge" title="${u === 'base' ? 'The meme is made on this post\'s picture'
      : 'The meme has a text of this post. The donors are numbered as the replaced text blocks, from the top'}">${esc(u)}</span>`).join('') +
    `<a href="${postUrl(p)}" ${NEW_TAB} title="Open the post in VK">wall${esc(p.key)}</a>` +
    (p.ds ? `<span class="ds" title="dataset">${esc(p.ds)}</span>` : '') +
    (p.problem ? `<span class="badge none" title="No memes are made of this post anyway, by the annotator's validation settings">not usable: ${esc(p.problem)}</span>` : '') + '</div>' +
    (p.src ? `<a href="${safeUrl(p.src)}" ${NEW_TAB} title="Open full size">${boxedImage(p.src, p.w, p.h, [])}</a>`
           : noPicture(p.ds ? 'No picture: the annotator couldn\'t get it' : 'No picture: this post isn\'t in the datasets, or isn\'t annotated')) +
    (p.texts.length ? `<ol class="texts">${p.texts.map(t => `<li>${esc(t)}</li>`).join('')}</ol>` : '') +
    '<div class="ban">Never use as ' + Object.entries(ROLES).map(([role, label]) =>
      `<label class="ds-chip"><input type="checkbox" data-role="${role}"${state.banned[role].has(p.key) ? ' checked' : ''}> ${label}</label>`).join('') +
    (p.same ? `<button type="button" class="ghost" data-act="same" title="Posts with the same text, likely the same picture. Each is banned on its own">${plural(p.same, 'more post')} with this text</button>` : '') + '</div>';
  return el;
}

function memeCard(m) {
  const el = document.createElement('article');
  el.className = 'card meme';
  el.innerHTML = `<div class="card-head"><b>The meme</b> <span>output/${esc(m.file)}</span></div>` +
    `<a href="${memeUrl(m.file)}" ${NEW_TAB} title="Open full size"><img src="${memeUrl(m.file)}" alt="the meme"></a>`;
  return el;
}

// Pictures that VK doesn't have any more ("error" events don't bubble, so it's caught on the way down).
$('cards').addEventListener('error', e => {
  if (e.target.matches('img')) e.target.closest('a').outerHTML = noPicture('The picture is gone');
}, true);

$('cards').addEventListener('click', e => {
  if (e.target.closest('button')?.dataset.act !== 'same') return;
  state.sameAs = e.target.closest('.card').dataset.key;
  search();
});

// ---------------------------------------------------------------- finding

const address = () => state.sameAs ? `/api/same?post=${encodeURIComponent(state.sameAs)}`
  : `/api/posts?${new URLSearchParams({ q: $('q').value, show: $('show').value, skip: state.posts.length, count: PAGE })}`;

// Show what the form says, or the posts with the same text as state.sameAs, from the start.
async function search() {
  state.req++;
  state.busy = false;
  state.posts = [];
  if (await load()) more();
}

// Get the next posts → whether it went well.
async function load() {
  const mine = state.req, first = !state.posts.length;
  state.busy = true;
  const slow = setTimeout(() => { if (mine === state.req) showStatus('Reading the datasets…', { progress: 'busy' }); }, 300);
  try {
    const r = await api(address());
    if (mine !== state.req) return false;
    if (first) {
      $('cards').innerHTML = '';
      scrollTo(0, 0);
      if (r.meme) $('cards').append(memeCard(r.meme));
    }
    setBanned(r.banned);
    state.posts.push(...r.posts);
    state.total = r.total;
    $('cards').append(...r.posts.map(card));
    if (first || $('bar').classList.contains('busy')) $('status').hidden = true;
    renderAround(r);
    return true;
  } catch (err) {
    if (mine === state.req) showStatus(`Couldn't get the posts: ${err.message}`, { error: true });
    return false;
  } finally {
    clearTimeout(slow);
    if (mine === state.req) state.busy = false;
  }
}

function renderAround(r) {
  const q = $('q').value.trim(), show = $('show').value;
  $('heading').hidden = !state.sameAs;
  $('heading-text').textContent = state.sameAs ? `Posts with the same text as wall${state.sameAs}` : '';
  $('count').textContent = r.meme ? `made of ${plural(r.total, 'post')}` : plural(r.total, 'post');
  $('empty').hidden = r.total > 0;
  if (r.total) return;
  $('empty').textContent = state.sameAs || q ? `No ${show === 'all' || state.sameAs ? 'posts' : `posts ${SHOWN[show]}`} with this text.`
    : show === 'all' ? 'No posts: fetch some in the collector and process them in the annotator.'
    : `No posts are ${SHOWN[show]}. Find one by the text on its picture, by a link to it, or by a meme made of it.`;
  if (show !== 'all' && !state.sameAs) {
    $('empty').insertAdjacentHTML('beforeend', `<button type="button" id="in-all">${q ? 'Look in all posts' : 'Show all posts'}</button>`);
    $('in-all').addEventListener('click', () => { $('show').value = 'all'; search(); });
  }
}

// More of them while the end of the list is near.
async function more() {
  while (!state.busy && state.posts.length < state.total && $('sentinel').getBoundingClientRect().top < innerHeight + 1000) {
    const had = state.posts.length;
    if (!await load() || state.posts.length === had) return;
  }
}
new IntersectionObserver(es => { if (es[0].isIntersecting) more(); }, { rootMargin: '1000px' }).observe($('sentinel'));

let typing = 0;
function searchForm() {
  clearTimeout(typing);
  state.sameAs = null;
  search();
}
$('q').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(searchForm, 250); });
$('show').addEventListener('change', searchForm);
$('form').addEventListener('submit', e => { e.preventDefault(); searchForm(); });
$('back').addEventListener('click', searchForm);

// ---------------------------------------------------------------- choosing a meme

const grid = memeGrid({
  list: $('picker-memes'), body: $('picker-body'), end: $('picker-more'),
  load: async (count, shown) => {
    const { files, total } = await api(`/api/memes?skip=${shown}&count=${count}`);
    return { memes: files.map(file => ({ file })), total };
  },
  chosen: () => false,
  toggle: ({ file }) => {
    closePicker();
    $('q').value = file;
    searchForm();
  },
  changed: total => { $('picker-count').textContent = plural(total, 'meme'); },
});

$('choose').addEventListener('click', () => { $('picker').hidden = false; grid.open(); });
function closePicker() {
  $('picker').hidden = true;
  grid.close();
}
$('picker-close').addEventListener('click', closePicker);
$('picker').addEventListener('click', e => { if (e.target === $('picker')) closePicker(); });
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (!$('picker').hidden) closePicker();
  if (!$('cleanup').hidden) closeCleanup();
});

// ---------------------------------------------------------------- deleting the memes made of banned posts

function setMade(memes) {
  state.made = memes.map(m => ({ file: m.file, note: `banned: ${m.banned.join(', ')}` }));
  $('made').hidden = !memes.length;
  $('made').textContent = `🗑 ${plural(memes.length, 'meme')} of banned posts…`;
}

let madeReq = 0;
async function loadMade() {
  const mine = ++madeReq;
  try {
    const { memes } = await api('/api/made');
    if (mine === madeReq) setMade(memes);
  } catch (err) {
    if (mine === madeReq) showStatus(`Couldn't look for memes of banned posts: ${err.message}`, { error: true });
  }
}

const toDelete = () => state.made.map(m => m.file).filter(f => !state.keep.has(f));
function renderDelete() {
  $('cleanup-delete').classList.remove('confirm');   // what it would delete has changed
  $('cleanup-delete').textContent = `Delete ${plural(toDelete().length, 'meme')}`;
  $('cleanup-delete').disabled = !toDelete().length;
}

const cleanup = memeGrid({
  list: $('cleanup-memes'), body: $('cleanup-body'), end: $('cleanup-more'),
  load: async (count, shown) => ({ memes: state.made.slice(shown, shown + count), total: state.made.length }),
  chosen: file => !state.keep.has(file),
  toggle: ({ file }) => {
    if (!state.keep.delete(file)) state.keep.add(file);
    renderDelete();
  },
  changed: () => {},
});

$('made').addEventListener('click', async () => {
  await loadMade();   // new ones may have been made meanwhile
  if (!state.made.length) return;
  state.keep.clear();
  $('cleanup').hidden = false;
  renderDelete();
  cleanup.open();
});
function closeCleanup() {
  $('cleanup').hidden = true;
  cleanup.close();
}
$('cleanup-close').addEventListener('click', closeCleanup);
$('cleanup').addEventListener('click', e => { if (e.target === $('cleanup')) closeCleanup(); });

$('cleanup-delete').addEventListener('click', async e => {
  const files = toDelete();
  if (!armed(e.target, `Delete ${plural(files.length, 'meme')} for good?`)) return;
  e.target.disabled = true;
  try {
    const r = await api('/api/delete_made', { method: 'POST', body: { files } });
    madeReq++;   // an answer on its way is out of date
    setMade(r.memes);
    showStatus(`Deleted ${plural(r.deleted, 'meme')}` + (r.failed ? `, couldn't delete ${fmtInt(r.failed)}: open in another program?` : ''), { error: r.failed > 0, fade: !r.failed });
  } catch (err) {
    showStatus(`Couldn't delete the memes: ${err.message}`, { error: true });
  }
  closeCleanup();
});

$('q').value = '';   // some browsers bring back what was typed before a reload
$('show').value = 'banned';
search();
loadMade();
