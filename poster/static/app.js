'use strict';
// Poster page: make new memes and post them, or only show them (or some made before) and post the ones that are liked; right away
// or postponed, one after another. What's to be posted goes through a queue, so memes can be made meanwhile.
// Opened inside VK (as the page of our mini app) it first gets a key for uploading photos and hands it to the
// server on this PC, which keeps the settings too.

const inVk = new URLSearchParams(location.search).has('vk_app_id');   // VK adds it when it opens the app

const state = {
  spec: {},             // settings: group → name → {default, min, max, label, help}
  selected: [],         // dataset names ticked
  key: null,            // {valid, expires}: the key for uploading photos
  aborter: null,        // of the making going on
  // A start is a unix time, null: now, or undefined: one period after the post before it.
  start: undefined,     // of the next meme put into the queue, if it was chosen in the form
  nextStart: null,      // of the next post, as it is after the last one (a time or null)
  gaps: null,           // times of the posts missing from the group's schedule; null: not known
  lastPost: 0,          // when the last post was made
  banning: false,       // posts are being chosen to ban: nothing is posted meanwhile
  posted: 0, last: null,   // how many posts this page made; the last one: {url, publish_at}
  appId: 0, groupId: 0,
};

const now = () => Date.now() / 1000;

// ---------------------------------------------------------------- the key

// What went wrong, from the Bridge's error object. Never the request: it may have the key.
function reason(e) {
  const d = e?.error_data || {};
  return [d.error_code ?? d.error, d.error_reason, d.error_msg, d.error_description]
    .filter(x => x != null && typeof x !== 'object').join(' ') || e?.message || e?.error_type || 'unknown error';
}

function renderKey(error = '') {
  const k = state.key, link = `<a href="https://vk.com/app${state.appId}" ${NEW_TAB}>vk.com/app${state.appId}</a>`;
  $('key').classList.toggle('bad', !k?.valid);
  $('key').innerHTML = (error ? `${esc(error)}. ` : '') +
    (k?.valid ? `✓ Can upload photos${k.expires ? ` until ${fmtShort(k.expires)}` : ''}`
              : inVk ? 'No key for uploading photos: reload the page to try again'
                     : `No key for uploading photos: open this page in VK, ${link}`);
}

async function getKey() {
  if (typeof vkBridge === 'undefined') return renderKey('The VK Bridge library didn\'t load from unpkg.com');
  let key;
  try {
    await vkBridge.send('VKWebAppInit');
    key = await vkBridge.send('VKWebAppGetAuthToken', { app_id: state.appId, scope: 'photos' });
  } catch (e) {
    return renderKey(`VK gave no key: ${reason(e)}`);
  }
  try {
    const r = await api('/api/token', { method: 'POST', body: { access_token: key.access_token, expires: key.expires, scope: key.scope } });
    state.key = r.key;
    renderKey(r.error ? `VK's key can't upload photos: ${r.error}` : '');
  } catch (e) {
    renderKey(e.message);
  }
}

// ---------------------------------------------------------------- when to post

const period = () => Math.round(Number($('period').value) * 3600);   // in seconds

// When the memes in the queue will be published, as far as it's known now: times: meme → unix time (null: right
// away); then the start and the gaps left for the next one.
function forecast() {
  const times = new Map(), gaps = (state.gaps || []).filter(t => t > now());
  let next = state.nextStart;
  for (const q of queue) {
    if (q.start !== undefined) next = q.start;
    if (q.now) times.set(q, null);
    else if (q.fill && gaps.length) times.set(q, gaps.shift());
    else {
      times.set(q, Math.max(next ?? 0, now()));
      next = times.get(q) + q.period;
    }
  }
  if (state.start !== undefined) next = state.start;
  return { times, start: next > now() ? next : null, gaps };
}

// The field shows where the next meme will go; it follows the clock while that's now.
function renderStart() {
  if (document.activeElement === $('start')) return;   // being edited
  const d = new Date((forecast().start ?? now()) * 1000);   // datetime-local wants the local time as "2026-12-20T04:30"
  $('start').value = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
setInterval(renderStart, 5000);

function setStart(ts) {
  state.start = ts;
  renderForm();
}

$('start').addEventListener('input', () => setStart($('start').value ? Math.floor(new Date($('start').value) / 1000) : null));
$('start').addEventListener('blur', renderStart);
$('start-now').addEventListener('click', () => setStart(null));
$('start-last').addEventListener('click', async () => {
  $('start-last').disabled = true;
  try {
    const { at } = await api('/api/last_postponed');
    setStart(at && at + period());
    showStatus(at ? `The group's last postponed post is at ${fmtShort(at)}` : 'The group has no postponed posts: starting now', { fade: true });
  } catch (err) {
    showStatus(`Couldn't ask VK: ${err.message}`, { error: true });
  }
  renderForm();
});

// The gaps as VK has them now, to show where the posts will go; the server finds them again when it posts.
let gapsReq = 0;
async function loadGaps() {
  const req = ++gapsReq;
  state.gaps = null;
  renderForm();
  if (!$('fill').checked || !state.key?.valid || !(period() >= 60)) return;
  try {
    const { gaps } = await api(`/api/gaps?period=${period()}`);
    if (req !== gapsReq) return;   // asked again since
    state.gaps = gaps;
    renderForm();
  } catch (err) {
    if (req === gapsReq) showStatus(`Couldn't look for gaps: ${err.message}`, { error: true });
  }
}
$('fill').addEventListener('change', loadGaps);
$('period').addEventListener('change', () => { if ($('fill').checked) loadGaps(); });

// When n more memes will be published: "fills 2 gaps: …, …; then … → …"
function planText(n) {
  const { start, gaps: free } = forecast(), fill = $('fill').checked;
  const gaps = fill ? free.slice(0, n) : [], rest = n - gaps.length, parts = [];
  if (fill) {
    parts.push(!state.gaps ? 'gaps first' : !gaps.length ? 'no gaps to fill'
      : `fills ${plural(gaps.length, 'gap')}${free.length > gaps.length ? ` of ${free.length}` : ''}: ` +
        gaps.slice(0, 3).map(fmtShort).join('; ') + (gaps.length > 3 ? '; …' : ''));
  }
  if (rest) {
    const last = (start ?? now()) + (rest - 1) * period();
    parts.push(`${parts.length ? 'then ' : ''}${start ? fmtShort(start) : 'now'}${rest > 1 ? ` → ${fmtShort(last)}` : ''}`);
  }
  return parts.join(', ');
}

// ---------------------------------------------------------------- settings

let saving = Promise.resolve();   // one after another, so the last one stays
function saveSettings() {
  if (!$('form').checkValidity()) return;   // once it's right again
  const unticked = [...$('ds-list').querySelectorAll('input:not(:checked)')].map(i => i.value);   // so new datasets start ticked
  const body = { ...readSettings(state.spec), unticked };
  saving = saving.then(() => api('/api/prefs', { method: 'POST', body }))
    .catch(err => showStatus(`Couldn't save the settings: ${err.message}`, { error: true }));
}

// ---------------------------------------------------------------- the form

const queuedAs = card => queue.find(q => q.file === card.dataset.file);
const unposted = () => [...document.querySelectorAll('#cards .card:not(.posted)')].filter(c => !queuedAs(c));

function renderForm() {
  const making = !!state.aborter, atOnce = $('now').checked, n = Number($('count').value) || 0, shown = unposted().length;
  const canPost = !!state.key?.valid;
  $('start').disabled = $('start-now').disabled = $('start-last').disabled = $('period').disabled = $('fill').disabled = atOnce;
  $('run').textContent = atOnce ? `Publish ${plural(n, 'new meme')} now` : `Postpone ${plural(n, 'new meme')}`;
  $('dry').textContent = `Only show ${plural(n, 'new meme')}`;
  $('post-shown').textContent = atOnce ? `Publish ${plural(shown, 'shown meme')} now` : `Postpone ${plural(shown, 'shown meme')}`;
  $('run').disabled = !state.selected.length || !canPost;
  $('dry').disabled = !state.selected.length;
  $('post-shown').disabled = !canPost;
  $('run').hidden = $('dry').hidden = $('choose').hidden = $('post-shown').hidden = making;
  if (!shown) $('post-shown').hidden = true;
  $('stop').hidden = !making;
  for (const card of document.querySelectorAll('#cards .card:not(.posted)')) {
    const q = queuedAs(card);
    card.classList.toggle('queued', !!q);
    card.querySelector('.when').textContent = !q ? 'not posted' : q.posting ? 'posting…' : q.error ? 'couldn\'t be posted' : 'in the queue';
    for (const b of card.querySelectorAll('.acts button')) b.disabled = !!q || (!canPost && b.dataset.act !== 'remove');
  }
  $('plan').textContent = making ? '' : !state.selected.length ? 'Tick the datasets' : atOnce || !n || !(period() > 0) ? '' : planText(shown || n);
  renderStart();
}

$('form').addEventListener('input', renderForm);
$('form').addEventListener('change', saveSettings);
$('ds-list').addEventListener('change', () => { state.selected = checkedValues($('ds-list')); renderForm(); });
$('form').addEventListener('submit', e => {
  e.preventDefault();
  make(e.submitter === $('dry') ? null : planOf($('now').checked));
});
$('post-shown').addEventListener('click', () => {
  if ($('form').reportValidity()) enqueue(unposted().map(c => c.dataset.file), planOf($('now').checked));
});
$('stop').addEventListener('click', () => state.aborter?.abort());

// ---------------------------------------------------------------- the memes

function addCard(p) {
  const el = document.createElement('article');
  el.className = 'card';
  el.dataset.file = p.file;
  el.innerHTML = `<div class="card-head"><b>${p.n}</b> <span class="when">not posted</span>${p.note ? `<span class="end badge" title="It would be posted again">${esc(p.note)}</span>` : ''}</div>` +
    `<a href="${esc(p.image)}" ${NEW_TAB} title="Open full size"><img src="${esc(p.image)}" alt="the meme"></a>` +
    `<div class="card-head acts"><button type="button" data-act="now" title="Publish this meme right now (after those in the queue)">Post</button>` +
    `<button type="button" data-act="postpone" title="Postpone this meme to the Start time, which then moves on by the period; with “fill gaps”, to the first gap if there is one">Postpone</button>` +
    `<button type="button" data-act="remove" class="ghost end" title="Don't post this one: take it off the list">✕</button></div>` +
    `<div class="card-head"><ul class="sources">${p.sources.map((s, i) => `<li><a href="${safeUrl(s)}" ${NEW_TAB}>${i ? 'donor' : 'base'}</a></li>`).join('')}</ul>` +
    `<button type="button" data-act="ban" class="ghost end" ${BAN_BUTTON}>🚫 Ban…</button></div>`;
  $('cards').append(el);
}

const postedLink = p => `<a href="${safeUrl(p.url)}" ${NEW_TAB}>${p.publish_at ? `postponed to ${fmtShort(p.publish_at)}` : 'published'}</a>`;

function showPosted(file, p) {
  const card = cardOf(file);
  if (!card) return;   // other memes are shown by now
  card.classList.remove('queued');
  card.classList.add('posted');
  card.querySelector('.when').innerHTML = `✓ ${postedLink(p)}`;
  card.querySelector('.acts').remove();
}

$('cards').addEventListener('click', e => {
  const card = e.target.closest('.card'), act = e.target.closest('button')?.dataset.act;
  if (!act) return;
  if (act === 'remove') { card.remove(); renderForm(); }
  else if (act === 'ban') ban(card.dataset.file);
  else if ($('form').reportValidity()) enqueue([card.dataset.file], planOf(act === 'now'));
});

// ---------------------------------------------------------------- banning the posts of a meme

// The queue waits while the window is open: what's in it may be made of the posts being banned. Such memes aren't posted then,
// but they stay in output/.
async function ban(file) {
  state.banning = true;
  try {
    if (!await openBan({ meme: file })) return;
    const files = [...document.querySelectorAll('#cards .card:not(.posted)')].map(c => c.dataset.file).concat(queue.map(q => q.file));
    const bad = await madeOfBanned(files);
    for (const q of queue.filter(q => bad.has(q.file) && !q.posting)) dequeue(q);
    const off = [...bad].filter(f => !inQueue(f) && !cardOf(f)?.matches('.posted'));
    for (const f of off) cardOf(f)?.remove();
    if (off.length) showStatus(`Took ${plural(off.length, 'meme')} of banned posts off the page. In output/ they stay`);
  } catch (err) {
    showStatus(`Couldn't look for memes of banned posts: ${err.message}`, { error: true });
  } finally {
    state.banning = false;
    renderQueue();
    postQueue();
  }
}

// ---------------------------------------------------------------- memes made before

// Those chosen are shown as the new ones are, to be posted the same way.
const cardOf = file => document.querySelector(`#cards .card[data-file="${CSS.escape(file)}"]`);
const inQueue = file => queue.some(q => q.file === file);

const grid = memeGrid({
  list: $('picker-memes'), body: $('picker-body'), end: $('picker-more'),
  load: async (count, _, last) => {
    const query = new URLSearchParams({ count, ...(last && { before: last }), ...($('picker-unposted').checked && { unposted: 1 }) });
    const { memes, total } = await api(`/api/memes?${query}`);
    return { total, memes: memes.map(m => ({ ...m, note: postedNote(m.posted) })) };
  },
  chosen: file => !!cardOf(file) || inQueue(file),
  toggle: ({ file, sources, note }) => {
    const card = cardOf(file);
    if (inQueue(file) || card?.matches('.posted')) return;   // too late to take it off here
    if (card) card.remove();
    else addCard({ n: Math.max(0, ...[...document.querySelectorAll('#cards .card b')].map(b => Number(b.textContent))) + 1, file, image: memeUrl(file), sources, note });
  },
  changed: total => {
    $('picker-count').textContent = `${plural(total, 'meme')}, ${fmtInt(unposted().length)} chosen`;
    $('empty').hidden = !!document.querySelector('#cards .card');
    renderForm();
  },
});
const postedNote = p => !p ? '' : p.publish_at > now() ? `postponed to ${fmtShort(p.publish_at)}` : `posted ${fmtShort(p.publish_at ?? p.created_at)}`;

$('choose').addEventListener('click', () => { $('picker').hidden = false; grid.open(); });
$('picker-unposted').addEventListener('change', grid.open);
function closePicker() {
  $('picker').hidden = true;
  grid.close();
}
$('picker-close').addEventListener('click', closePicker);
$('picker').addEventListener('click', e => { if (e.target === $('picker')) closePicker(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('picker').hidden) closePicker(); });

// ---------------------------------------------------------------- the queue

// Memes to post, one at a time in this order. A meme leaves it once it's posted; one that VK refused stays first and
// holds up the others, as they'd be refused too, until it's tried again or taken off.
const queue = [];   // {file, now, period, fill, info, delay: as the form was; start: see state; posting, error}

// How the form says to post: what a meme in the queue keeps, whatever the form is changed to later.
const planOf = atOnce => ({ now: atOnce, period: period(), fill: $('fill').checked, info: $('info').checked, delay: Number($('delay').value) });

function enqueue(files, plan) {
  for (const file of files) {
    queue.push({ file, ...plan, start: plan.now ? undefined : state.start });
    if (!plan.now) state.start = undefined;   // the next one goes after this one
  }
  renderQueue();
  postQueue();
}

function dequeue(q) {
  // the start that was chosen for it goes to the one after it
  const heir = queue.slice(queue.indexOf(q) + 1).find(x => !x.now) ?? state;
  if (heir.start === undefined) heir.start = q.start;
  queue.splice(queue.indexOf(q), 1);
}

let working = false, wake = () => {};
async function postQueue() {
  wake();   // the first one may be another now
  if (working) return;
  working = true;
  while (queue.length && !queue[0].error) {
    if (state.banning) {
      await new Promise(done => { wake = done; });
      continue;
    }
    const q = queue[0], wait = state.lastPost + q.delay - now();
    if (wait > 0) {
      await new Promise(done => { wake = done; setTimeout(done, wait * 1000); });
      continue;
    }
    q.posting = true;
    if (q.start !== undefined) [state.nextStart, q.start] = [q.start, undefined];
    renderQueue();
    try {
      const { file, now: atOnce, period, fill, info } = q;
      const p = await api('/api/post', { method: 'POST', body: { file, plan: { now: atOnce, period, fill, info, start: state.nextStart } } });
      queue.shift();
      state.lastPost = now();
      state.posted++;
      state.last = p;
      if (p.gap) state.gaps = state.gaps?.filter(t => t !== p.publish_at) ?? null;
      else if (p.publish_at) state.nextStart = p.next_start;
      showPosted(file, p);
      if (!queue.length) loadGaps();
    } catch (err) {
      q.error = err.message;
      refresh().then(renderForm).catch(() => {});   // the key may have expired
    }
    q.posting = false;
    renderQueue();
  }
  working = false;
}

function renderQueue() {
  const { times } = forecast();
  $('queue-row').hidden = !queue.length && !state.posted;
  $('queue').innerHTML = queue.map((q, i) => {
    const at = times.get(q), src = esc(memeUrl(q.file));
    return `<span class="queued-meme${q.posting ? ' posting' : q.error ? ' failed' : ''}"><a href="${src}" ${NEW_TAB}><img src="${src}" alt="a meme in the queue"></a>` +
      `${q.posting ? 'posting…' : q.error ? 'failed' : at ? fmtShort(at) : 'right away'}` +
      (q.posting ? '' : `<button type="button" class="ghost" data-i="${i}" title="Don't post this one: take it off the queue">✕</button>`) + '</span>';
  }).join('');
  $('queue-retry').hidden = !queue[0]?.error;
  $('queue-clear').hidden = !queue.some(q => !q.posting);
  renderQueueNote();
  renderForm();
}

function renderQueueNote() {
  const q = queue[0], wait = q && !q.posting && !q.error ? Math.ceil(state.lastPost + q.delay - now()) : 0;
  $('queue-note').classList.toggle('error', !!q?.error);
  if (q?.error) $('queue-note').textContent = `Couldn't post: ${q.error}`;
  else $('queue-note').innerHTML = [wait > 0 && `the next one in ${wait} s`,
    state.posted && `✓ ${fmtInt(state.posted)} posted, the last one ${postedLink(state.last)}`].filter(Boolean).join(' · ');
}
setInterval(() => { if (queue.length) renderQueueNote(); }, 1000);

$('queue').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  dequeue(queue[b.dataset.i]);
  renderQueue();
  postQueue();
});
$('queue-clear').addEventListener('click', () => {
  queue.filter(q => !q.posting).forEach(dequeue);
  renderQueue();
  postQueue();
});
$('queue-retry').addEventListener('click', () => { queue[0].error = null; renderQueue(); postQueue(); });
window.addEventListener('beforeunload', e => { if (queue.length) e.preventDefault(); });   // it would be lost

// ---------------------------------------------------------------- making

// Make new memes and show them; with a plan (planOf()), put each into the queue too.
async function make(plan) {
  if (state.aborter) return;
  state.aborter = new AbortController();
  const { base, donors, both, margin, posting: { count } } = readSettings(state.spec);
  let made = 0;
  const soFar = () => count > 1 && made ? ` ${plural(made, 'meme')} of ${count} made.` : '';
  $('cards').innerHTML = '';
  $('empty').hidden = true;
  renderForm();
  showStatus('Starting…', { progress: 'busy' });
  try {
    const res = await fetch('/api/make', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: state.aborter.signal,
      body: JSON.stringify({ names: state.selected, base: { ...both, ...base }, donors: { ...both, ...donors }, margin, count }),
    });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    let finished = false;
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: made ? made / count : 'busy' });
      else if (m.type === 'meme') {
        made++;
        addCard(m);
        if (plan) enqueue([m.file], plan);
      }
      else if (m.type === 'error') throw new Error(m.message);
      else if (m.type === 'result') finished = true;
    }
    if (!finished) throw new Error('the server stopped answering');
    showStatus(`Made ${plural(made, 'meme')}${plan ? '' : ': post the ones you like'}`, { fade: !!plan });
  } catch (err) {
    if (err.name === 'AbortError') showStatus(`Stopped.${soFar()}`);
    else showStatus(`${err.message}.${soFar()}`, { error: true });
  } finally {
    state.aborter = null;
    renderForm();
  }
}

// ---------------------------------------------------------------- init

async function refresh() {
  const s = await api('/api/state');
  Object.assign(state, { spec: s.spec, key: s.key, appId: s.app_id, groupId: s.group_id });
  renderKey();
  return s;
}

(async function init() {
  let list, s;
  try {
    [{ datasets: list }, s] = await Promise.all([api('/api/datasets'), refresh()]);
  } catch (err) {
    return showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  state.selected = list.map(d => d.name).filter(n => !s.prefs.unticked.includes(n));
  $('ds-list').innerHTML = datasetChips(list, state.selected);
  fillSettings(state.spec, s.prefs);
  Object.assign(state, { nextStart: s.next_start, lastPost: s.last_post });
  renderForm();
  if (inVk) await getKey();
  loadGaps();
})();
