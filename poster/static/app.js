'use strict';
// Poster page: make new memes and post them, or only show them and post the ones that are liked; right away
// or postponed, one after another. Opened inside VK (as the page of our mini app) it first gets a key for
// uploading photos and hands it to the server on this PC.

const PREFS_KEY = 'memebot.poster.prefs';
const inVk = new URLSearchParams(location.search).has('vk_app_id');   // VK adds it when it opens the app

const state = {
  spec: {},             // bake options: name → {default, min, max, label, help}
  marginSpec: {},       // the margin around the donors' text: the same
  selected: [],         // dataset names ticked
  key: null,            // {valid, expires}: the key for uploading photos
  startSet: false,      // the start is a time ahead; else it's now, and the field follows the clock
  aborter: null,        // of the run going on
  gaps: null,           // times of the posts missing from the group's schedule; null: not known
  nextStart: null,      // unix time saved by the server: one period after the last post postponed here
  appId: 0, groupId: 0,
};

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

const startTime = () => state.startSet ? Math.floor(new Date($('start').value).getTime() / 1000) : null;   // null: now
const period = () => Math.round(Number($('period').value) * 3600);   // in seconds

function showStart(ts) {   // datetime-local wants the local time as "2026-12-20T04:30"
  const d = new Date(ts * 1000);
  $('start').value = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

// Start at this time, or now if it has passed (or there's none).
function setStart(ts) {
  state.startSet = !!ts && ts > Date.now() / 1000;
  showStart(state.startSet ? ts : Date.now() / 1000);
  renderForm();
}

// The start follows the clock while it's "now", and becomes "now" when its time passes.
function followClock() {
  if (document.activeElement === $('start')) return;   // being edited
  if (!state.startSet || !(startTime() > Date.now() / 1000)) setStart(null);
}
setInterval(followClock, 5000);

$('start').addEventListener('input', () => { state.startSet = !!$('start').value; renderForm(); });
$('start').addEventListener('blur', followClock);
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

// When n posts will be published: "fills 2 gaps: …, …; then … → …"
function planText(n) {
  const gaps = $('fill').checked ? (state.gaps || []).slice(0, n) : [], rest = n - gaps.length, parts = [];
  if ($('fill').checked) {
    parts.push(!state.gaps ? 'gaps first' : !gaps.length ? 'no gaps to fill'
      : `fills ${plural(gaps.length, 'gap')}${state.gaps.length > gaps.length ? ` of ${state.gaps.length}` : ''}: ` +
        gaps.slice(0, 3).map(fmtShort).join('; ') + (gaps.length > 3 ? '; …' : ''));
  }
  if (rest) {
    const last = (startTime() ?? Date.now() / 1000) + (rest - 1) * period();
    parts.push(`${parts.length ? 'then ' : ''}${state.startSet ? fmtShort(startTime()) : 'now'}${rest > 1 ? ` → ${fmtShort(last)}` : ''}`);
  }
  return parts.join(', ');
}

// ---------------------------------------------------------------- the form

const unposted = () => [...document.querySelectorAll('.card[data-file]:not(.posted)')];

function renderForm() {
  const running = !!state.aborter, now = $('now').checked, n = Number($('count').value) || 0, shown = unposted().length;
  const canPost = !!state.key?.valid;
  $('start').disabled = $('start-now').disabled = $('start-last').disabled = $('period').disabled = $('fill').disabled = now;
  $('run').textContent = now ? `Publish ${plural(n, 'new meme')} now` : `Postpone ${plural(n, 'new meme')}`;
  $('dry').textContent = `Only show ${plural(n, 'new meme')}`;
  $('post-shown').textContent = now ? `Publish ${plural(shown, 'shown meme')} now` : `Postpone ${plural(shown, 'shown meme')}`;
  $('run').disabled = !state.selected.length || !canPost;
  $('dry').disabled = !state.selected.length;
  $('post-shown').disabled = !canPost;
  $('run').hidden = $('dry').hidden = running;
  $('post-shown').hidden = running || !shown;
  $('stop').hidden = !running;
  for (const b of document.querySelectorAll('.card button')) b.disabled = running || (!canPost && b.dataset.act !== 'remove');
  $('plan').textContent = running ? '' : !state.selected.length ? 'Tick the datasets' : now || !n || !(period() > 0) ? '' : planText(shown || n);
}

$('form').addEventListener('input', () => { renderForm(); savePrefs(); });
$('ds-list').addEventListener('change', () => { state.selected = checkedValues($('ds-list')); renderForm(); savePrefs(); });
$('form').addEventListener('submit', e => {
  e.preventDefault();
  const dry = e.submitter === $('dry');
  $('cards').innerHTML = '';
  run({ names: state.selected, options: readFields(state.spec), margin: readFields(state.marginSpec) }, { dry });
});
$('post-shown').addEventListener('click', () => {
  if ($('form').reportValidity()) run({ files: unposted().map(c => c.dataset.file) });
});
$('stop').addEventListener('click', () => state.aborter?.abort());

// ---------------------------------------------------------------- the memes

function addCard(p) {
  const el = document.createElement('article');
  el.className = 'card';
  el.dataset.file = p.file;
  el.innerHTML = `<div class="card-head"><b>${p.n}</b> <span class="when">not posted</span></div>` +
    `<a href="${esc(p.image)}" ${NEW_TAB} title="Open full size"><img src="${esc(p.image)}" alt="the meme"></a>` +
    `<div class="card-head acts"><button type="button" data-act="now" title="Publish this meme right now">Post</button>` +
    `<button type="button" data-act="postpone" title="Postpone this meme to the Start time, which then moves on by the period; with “fill gaps”, to the first gap if there is one">Postpone</button>` +
    `<button type="button" data-act="remove" class="ghost end" title="Don't post this one: take it off the list">✕</button></div>` +
    `<ul class="sources">${p.sources.map((s, i) => `<li><a href="${safeUrl(s)}" ${NEW_TAB}>${i ? 'donor' : 'base'}</a></li>`).join('')}</ul>`;
  $('cards').append(el);
  return el;
}

function showPosted(card, p) {
  card.classList.add('posted');
  card.querySelector('.when').innerHTML = `<a href="${safeUrl(p.url)}" ${NEW_TAB}>✓ ${p.publish_at ? `postponed to ${fmtShort(p.publish_at)}` : 'published'}</a>`;
  card.querySelector('.acts').remove();
}

$('cards').addEventListener('click', e => {
  const card = e.target.closest('.card'), act = e.target.closest('button')?.dataset.act;
  if (!act || state.aborter) return;
  if (act === 'remove') { card.remove(); renderForm(); }
  else if ($('form').reportValidity()) run({ files: [card.dataset.file] }, { now: act === 'now' });
});

// ---------------------------------------------------------------- making and posting

// what: {names, options} to make new memes, or {files} to post shown ones.
async function run(what, { dry = false, now = $('now').checked } = {}) {
  if (state.aborter) return;
  state.aborter = new AbortController();
  const plan = { count: Number($('count').value), now, fill: $('fill').checked, info: $('info').checked, dry, start: startTime(), period: period(),
                 delay: Number($('delay').value) };
  const total = what.files?.length ?? plan.count;
  let made = 0;
  const unit = dry ? 'meme' : 'post', soFar = () => total > 1 && made ? ` ${plural(made, unit)} of ${total} made.` : '';
  $('empty').hidden = true;
  renderForm();
  showStatus('Starting…', { progress: 'busy' });
  try {
    const res = await fetch('/api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: state.aborter.signal,
      body: JSON.stringify({ ...what, plan }),
    });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    let finished = false;
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: made ? made / total : 'busy' });
      else if (m.type === 'post') {
        made++;
        const card = document.querySelector(`.card[data-file="${CSS.escape(m.file)}"]`) || addCard(m);
        if (m.url) showPosted(card, m);
        if (m.gap) state.gaps = state.gaps?.filter(t => t !== m.publish_at) ?? null;
        else if (m.publish_at) setStart(m.next_start);
        renderForm();
      }
      else if (m.type === 'error') throw new Error(m.message);
      else if (m.type === 'result') finished = true;
    }
    if (!finished) throw new Error('the server stopped answering');
    showStatus(dry ? `Made ${plural(made, 'meme')}: post the ones you like` : now ? `Published ${plural(made, 'post')}`
      : `Created ${plural(made, 'postponed post')}`);
  } catch (err) {
    if (err.name === 'AbortError') showStatus(`Stopped.${soFar()}${dry ? '' : ' One more may still come: the one being posted.'}`);
    else showStatus(`${err.message}.${soFar()}`, { error: true });
  } finally {
    state.aborter = null;
    await refresh().catch(() => {});
    if (dry) renderForm();
    else loadGaps();
  }
}

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try {
    const unticked = [...$('ds-list').querySelectorAll('input:not(:checked)')].map(i => i.value);   // so new datasets start ticked
    localStorage.setItem(PREFS_KEY, JSON.stringify({ unticked, options: readFields(state.spec),
      margin: readFields(state.marginSpec), fill: $('fill').checked,
      count: $('count').value, period: $('period').value, delay: $('delay').value, addInfo: $('info').checked }));   // not "immediately": each time on purpose
  } catch { /* optional */ }
}

async function refresh() {
  const s = await api('/api/state');
  Object.assign(state, { spec: s.options, marginSpec: s.margin, key: s.key, nextStart: s.next_start, appId: s.app_id, groupId: s.group_id });
  $('count').max = s.max_posts;
  renderKey();
}

(async function init() {
  let prefs = {}, list = [];
  try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY)) || {}; } catch { /* no prefs */ }
  try {
    const [ds] = await Promise.all([api('/api/datasets'), refresh()]);
    list = ds.datasets;
  } catch (err) {
    return showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  state.selected = list.map(d => d.name).filter(n => !prefs.unticked?.includes(n));
  $('ds-list').innerHTML = datasetChips(list, state.selected);
  $('options').innerHTML = optionFields(state.spec, optionValues(state.spec, prefs.options));
  $('margin').innerHTML = optionFields(state.marginSpec, optionValues(state.marginSpec, prefs.margin));
  if (prefs.count) $('count').value = prefs.count;
  if (prefs.period) $('period').value = prefs.period;
  if (prefs.delay) $('delay').value = prefs.delay;
  $('info').checked = prefs.addInfo ?? true;
  $('fill').checked = !!prefs.fill;
  setStart(state.nextStart);
  if (inVk) await getKey();
  loadGaps();
})();
