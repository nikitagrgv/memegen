'use strict';
// Poster page: choose the datasets, the options and when to post; make the posts. Opened inside VK (as the
// page of our mini app) it first gets a key for uploading photos and hands it to the server on this PC.

const PREFS_KEY = 'memebot.poster.prefs';
const inVk = new URLSearchParams(location.search).has('vk_app_id');   // VK adds it when it opens the app

const state = {
  spec: {},             // bake options: name → {default, min, max, label, help}
  selected: [],         // dataset names ticked
  key: null,            // {valid, expires}: the key for uploading photos
  startSet: false,      // the start was chosen; else it's now, and the field follows the clock
  lastScheduled: null,  // unix time of the last postponed post made here, if it's still ahead
  aborter: null,        // of the run going on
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

// ---------------------------------------------------------------- the form

const startTime = () => state.startSet ? Math.floor(new Date($('start').value).getTime() / 1000) : null;
const period = () => Math.round(Number($('period').value) * 3600);   // in seconds

function setStart(ts) {   // datetime-local wants the local time as "2026-12-20T04:30"
  const d = new Date(ts * 1000);
  $('start').value = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function followClock() {
  if (!state.startSet && document.activeElement !== $('start')) setStart(Date.now() / 1000);
}
setInterval(followClock, 5000);

function renderForm() {
  const running = !!state.aborter, now = $('now').checked, n = Number($('count').value) || 0;
  $('start').disabled = $('period').disabled = $('continue').disabled = now;
  $('run').textContent = now ? `Publish ${plural(n, 'post')} now` : `Create ${plural(n, 'postponed post')}`;
  $('run').disabled = !state.selected.length || !state.key?.valid;
  $('dry').disabled = !state.selected.length;
  $('run').hidden = $('dry').hidden = running;
  $('stop').hidden = !running;
  $('continue').hidden = !state.lastScheduled;
  if (state.lastScheduled) $('continue').textContent = `after the last one, ${fmtShort(state.lastScheduled)}`;
  const start = startTime(), last = (start ?? Date.now() / 1000) + (n - 1) * period();
  $('plan').textContent = running ? '' : !state.selected.length ? 'Tick the datasets'
    : now || !n || !(period() > 0) ? '' : `${start ? fmtShort(start) : 'now'}${n > 1 ? ` → ${fmtShort(last)}` : ''}`;
}

$('form').addEventListener('input', e => {
  if (e.target === $('start')) state.startSet = !!$('start').value;   // cleared: now again
  renderForm();
  savePrefs();
});
$('start').addEventListener('blur', followClock);
$('ds-list').addEventListener('change', () => { state.selected = checkedValues($('ds-list')); renderForm(); savePrefs(); });
$('continue').addEventListener('click', () => { state.startSet = true; setStart(state.lastScheduled + period()); renderForm(); });
$('form').addEventListener('submit', e => { e.preventDefault(); run(e.submitter === $('dry')); });
$('stop').addEventListener('click', () => state.aborter?.abort());

// ---------------------------------------------------------------- making the posts

function addCard(p, dry) {
  const el = document.createElement('article');
  el.className = 'card';
  const when = p.publish_at ? `${dry ? 'would be published' : 'postponed to'} ${fmtShort(p.publish_at)}` : dry ? 'not posted' : 'published';
  el.innerHTML = `<div class="card-head"><b>${p.n}</b> ${p.url ? `<a href="${safeUrl(p.url)}" ${NEW_TAB}>${esc(when)}</a>` : esc(when)}</div>` +
    `<a href="${esc(p.image)}" ${NEW_TAB} title="Open full size"><img src="${esc(p.image)}" alt="the meme"></a>` +
    `<ul class="sources">${p.sources.map((s, i) => `<li><a href="${safeUrl(s)}" ${NEW_TAB}>${i ? 'donor' : 'base'}</a></li>`).join('')}</ul>`;
  $('cards').append(el);
}

async function run(dry) {
  if (state.aborter) return;
  state.aborter = new AbortController();
  const plan = { count: Number($('count').value), now: $('now').checked, info: $('info').checked, dry,
                 ...(!$('now').checked && { start: startTime(), period: period() }) };
  let made = 0;
  const soFar = () => made ? ` ${plural(made, dry ? 'meme' : 'post')} of ${plan.count} made.` : '';
  $('cards').innerHTML = '';
  $('empty').hidden = true;
  renderForm();
  showStatus('Starting…', { progress: 'busy' });
  try {
    const res = await fetch('/api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: state.aborter.signal,
      body: JSON.stringify({ names: state.selected, options: readFields(state.spec), plan }),
    });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    let finished = false;
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: made ? made / plan.count : 'busy' });
      else if (m.type === 'post') { made++; addCard(m, dry); }
      else if (m.type === 'error') throw new Error(m.message);
      else if (m.type === 'result') finished = true;
    }
    if (!finished) throw new Error('the server stopped answering');
    showStatus(dry ? `Made ${plural(made, 'meme')}, posted nothing` : plan.now ? `Published ${plural(made, 'post')}`
      : `Created ${plural(made, 'postponed post')}`);
  } catch (err) {
    if (err.name === 'AbortError') showStatus(`Stopped.${soFar()}${dry ? '' : ' One more may still come: the one being made.'}`);
    else showStatus(`${err.message}.${soFar()}`, { error: true });
  } finally {
    state.aborter = null;
    await refresh().catch(() => {});
    renderForm();
  }
}

// ---------------------------------------------------------------- prefs & init

function savePrefs() {
  try {
    const unticked = [...$('ds-list').querySelectorAll('input:not(:checked)')].map(i => i.value);   // so new datasets start ticked
    localStorage.setItem(PREFS_KEY, JSON.stringify({ unticked, options: readFields(state.spec),
      count: $('count').value, period: $('period').value, addInfo: $('info').checked }));   // not "immediately": each time on purpose
  } catch { /* optional */ }
}

async function refresh() {
  const s = await api('/api/state');
  Object.assign(state, { spec: s.options, key: s.key, lastScheduled: s.last_scheduled, appId: s.app_id, groupId: s.group_id });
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
  if (prefs.count) $('count').value = prefs.count;
  if (prefs.period) $('period').value = prefs.period;
  $('info').checked = prefs.addInfo ?? true;
  followClock();
  renderForm();
  if (inVk) { await getKey(); renderForm(); }
})();
