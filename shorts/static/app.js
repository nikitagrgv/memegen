'use strict';
// Shorts page: put memes into the video (new ones, or those made before), each with a sound and a transition, chosen by
// dice or by hand, and have the server make the video.

const state = {
  spec: {},       // settings: group → name → {default, min, max, label, help}
  selected: [],   // dataset names ticked
  sounds: [],     // {id, title, seconds, used, url}, the newest first
  effects: {},    // transitions: name → {label, group, stretch}
  fps: 30,
  videos: [],     // {file, url, seconds, size, created_at, memes, caption}, the newest first
  fresh: null,    // file of the video just made
  items: [],      // the memes in the video: {file, sound: id or null, effect: name}
  aborter: null,  // of the job going on
};

const rnd = list => list[Math.floor(Math.random() * list.length)];
const soundOf = id => state.sounds.find(s => s.id === id);
const fmtSize = bytes => `${(bytes / 1e6).toFixed(1)} MB`;

// ---------------------------------------------------------------- dice

// A sound of the length set for random ones, not in the video yet, of those used the least in videos before. While
// there are such: else any.
function randomSound(not = null) {
  const { min_length: min, max_length: max } = readSettings(state.spec).sounds;
  const inVideo = new Set(state.items.map(i => i.sound)), others = state.sounds.filter(s => s.id !== not);
  const fit = others.filter(s => s.seconds >= min && s.seconds <= max), fresh = fit.filter(s => !inVideo.has(s.id));
  const from = [fresh, fit, others, state.sounds].find(l => l.length) || [];
  const least = Math.min(...from.map(s => s.used));
  return rnd(from.filter(s => s.used === least))?.id ?? null;
}

function randomEffect(not = null) {
  const names = Object.keys(state.effects), inVideo = new Set(state.items.map(i => i.effect));
  const fresh = names.filter(n => !inVideo.has(n));
  return rnd(fresh.length ? fresh : names.filter(n => n !== not));
}

function addMeme(file) {
  state.items.push({ file, sound: randomSound(), effect: randomEffect() });
}

function rollAll(key, roll) {
  for (const i of state.items) i[key] = null;
  for (const i of state.items) i[key] = roll();
}

$('dice').addEventListener('click', e => {
  const what = e.target.closest('button')?.dataset.dice;
  if (what === 'sounds') rollAll('sound', randomSound);
  else if (what === 'effects') rollAll('effect', randomEffect);
  else if (what === 'order') state.items = state.items.map(i => [Math.random(), i]).sort((a, b) => a[0] - b[0]).map(x => x[1]);
  else if (what === 'clear') state.items = [];
  else return;
  renderItems();
});

// ---------------------------------------------------------------- the memes in the video

// How long the video will be, in seconds: as timeline() in render.py counts it.
function videoLength() {
  const { min_seconds: min, max_seconds: max, transition } = readSettings(state.spec).video;
  return state.items.reduce((sum, item, i) => {
    const hold = Math.round(Math.min(Math.max(soundOf(item.sound)?.seconds ?? 0, min), max) * state.fps);
    const half = i ? Math.max(1, Math.round(transition * state.effects[item.effect].stretch * state.fps / 2)) : 0;
    return sum + (hold + half) / state.fps;
  }, 0);
}

function renderItems() {
  const effects = Object.entries(state.effects), groups = [...new Set(effects.map(([, e]) => e.group))];
  $('cards').innerHTML = state.items.map((item, i) => {
    const s = soundOf(item.sound);
    return `<article class="card" data-i="${i}">` +
      `<div class="card-head"><b>${i + 1}</b>` +
      `<span class="end"><button type="button" class="ghost" data-act="left" title="Earlier"${i ? '' : ' disabled'}>←</button> ` +
      `<button type="button" class="ghost" data-act="right" title="Later"${i < state.items.length - 1 ? '' : ' disabled'}>→</button> ` +
      `<button type="button" class="ghost" data-act="ban" ${BAN_BUTTON}>🚫</button> ` +
      `<button type="button" class="ghost" data-act="remove" title="Take it out of the video">✕</button></span></div>` +
      `<a href="${memeUrl(item.file)}" ${NEW_TAB} title="Open full size"><img src="${memeUrl(item.file)}" alt="the meme"></a>` +
      `<div class="line"><button type="button" data-act="play" title="Listen"${s ? ` data-sound="${esc(s.id)}"` : ' disabled'}>${s && s.id === playing ? '■' : '▶'}</button>` +
      `<button type="button" class="name${s ? '' : ' none'}" data-act="sound" title="${s ? `${esc(s.title)} · ${s.seconds} s. ` : ''}Choose another sound">${s ? esc(s.title) : 'no sound'}</button>` +
      `<button type="button" data-act="roll-sound" title="Another random sound">🎲</button></div>` +
      `<div class="line">` + (i ? `<select data-act="effect" title="The transition to this meme" aria-label="Transition">` +
        groups.map(g => `<optgroup label="${esc(g)}">` + effects.filter(([, e]) => e.group === g).map(([k, e]) =>
          `<option value="${k}"${k === item.effect ? ' selected' : ''}>${esc(e.label)}</option>`).join('') + '</optgroup>').join('') + `</select>` +
        `<button type="button" data-act="roll-effect" title="Another random transition">🎲</button>` : '<span class="muted">the video starts with it</span>') +
      `</div></article>`;
  }).join('');
  $('empty').hidden = !!state.items.length;
  $('dice').hidden = !state.items.length;
  localStorage.setItem('shorts.items', JSON.stringify(state.items));   // so reloading the page doesn't lose them
  renderForm();
}

$('cards').addEventListener('click', e => {
  const act = e.target.closest('button')?.dataset.act, i = Number(e.target.closest('.card')?.dataset.i), item = state.items[i];
  if (!act || !item) return;
  if (act === 'play') return play(item.sound);
  if (act === 'sound') return openSounds(item);
  if (act === 'ban') return ban(item.file);
  if (act === 'left' || act === 'right') {
    const j = act === 'left' ? i - 1 : i + 1;
    [state.items[i], state.items[j]] = [state.items[j], state.items[i]];
  }
  else if (act === 'remove') state.items.splice(i, 1);
  else if (act === 'roll-sound') { item.sound = randomSound(item.sound); play(item.sound, true); }
  else if (act === 'roll-effect') item.effect = randomEffect(item.effect);
  renderItems();
});
$('cards').addEventListener('change', e => {
  if (e.target.dataset.act !== 'effect') return;
  state.items[e.target.closest('.card').dataset.i].effect = e.target.value;
  renderItems();
});

// Ban posts of this meme; the memes made of banned ones aren't for the video then, but they stay in output/.
async function ban(file) {
  try {
    if (!await openBan({ meme: file })) return;
    const bad = await madeOfBanned(state.items.map(i => i.file)), had = state.items.length;
    state.items = state.items.filter(i => !bad.has(i.file));
    renderItems();
    if (state.items.length < had) showStatus(`Took ${plural(had - state.items.length, 'meme')} of banned posts out of the video. In output/ they stay`);
  } catch (err) {
    showStatus(`Couldn't look for memes of banned posts: ${err.message}`, { error: true });
  }
}

// ---------------------------------------------------------------- listening

const audio = new Audio();
let playing = null;   // id of the sound being played

function play(id, restart = false) {
  audio.pause();
  if (!id || (playing === id && !restart)) return showPlaying(null);
  audio.src = `/sound/${encodeURIComponent(id)}`;
  showPlaying(id);
  audio.play().catch(err => {
    if (err.name === 'AbortError') return;   // another one was started
    showPlaying(null);
    showStatus(`Couldn't play the sound: ${err.message}`, { error: true });
  });
}
function showPlaying(id) {
  playing = id;
  for (const b of document.querySelectorAll('[data-act=play]')) b.textContent = id && b.dataset.sound === id ? '■' : '▶';
}
audio.addEventListener('ended', () => showPlaying(null));

// ---------------------------------------------------------------- choosing memes and sounds

const picker = { kind: '', item: null };

function openPicker(kind, title, item = null) {
  Object.assign(picker, { kind, item });
  $('picker-title').textContent = title;
  $('picker-search').hidden = kind !== 'sounds';
  $('picker-search').value = '';
  $('picker-which').hidden = kind !== 'memes';
  $('picker-count').textContent = '';
  $('picker-list').hidden = kind !== 'sounds';
  $('picker-memes').hidden = kind !== 'memes';
  $('picker').hidden = false;
  $('picker-body').scrollTop = 0;
}
function closePicker() {
  if ($('picker').hidden) return;
  $('picker').hidden = true;
  $('picker-list').innerHTML = '';
  grid.close();
  play(null);
  renderItems();
}

const grid = memeGrid({
  list: $('picker-memes'), body: $('picker-body'), end: $('picker-more'),
  load: async (count, _, last) => {
    const query = new URLSearchParams({ count, only: $('picker-only').value, ...(last && { before: last }) });
    const { memes, total } = await api(`/api/memes?${query}`);
    return { total, memes: memes.map(m => ({ file: m.file, note: postedNote(m.posted) })) };
  },
  chosen: file => state.items.some(i => i.file === file),
  toggle: ({ file }) => {
    const i = state.items.findIndex(x => x.file === file);
    if (i < 0) addMeme(file);
    else state.items.splice(i, 1);
  },
  changed: total => { $('picker-count').textContent = `${plural(total, 'meme')}, ${fmtInt(state.items.length)} in the video`; },
});
$('choose').addEventListener('click', () => {
  openPicker('memes', 'Click the memes to put into the video (with Shift: all up to the one clicked before)');
  grid.open();
});
$('picker-only').addEventListener('change', grid.open);

function openSounds(item = null) {
  openPicker('sounds', item ? `Choose a sound for meme ${state.items.indexOf(item) + 1}` : 'All the sounds', item);
  listSounds();
}
function listSounds() {
  const words = $('picker-search').value.toLowerCase().split(/\s+/).filter(Boolean);
  const found = state.sounds.filter(s => words.every(w => s.title.toLowerCase().includes(w)));
  $('picker-count').textContent = plural(found.length, 'sound');
  $('picker-list').innerHTML = (picker.item ? `<div class="line"><button type="button" data-act="use" data-sound="">Use</button><span class="name">no sound</span></div>` : '') +
    found.map(s => `<div class="line"><button type="button" data-act="play" data-sound="${esc(s.id)}" title="Listen">${s.id === playing ? '■' : '▶'}</button>` +
      (picker.item ? `<button type="button" data-act="use" data-sound="${esc(s.id)}">Use</button>` : '') +
      `<span class="name" title="${esc(s.title)}">${esc(s.title)}</span><span class="muted">${s.seconds} s</span>` +
      `<span class="muted" title="How many videos have it">${s.used ? `used ${s.used}×` : 'not used'}</span>` +
      (s.url ? `<button type="button" class="ghost" data-act="ban" data-sound="${esc(s.id)}" title="Throw it away: it won't be fetched again">✕</button>`
             : '<span class="muted" title="Your own file, in sounds/own">own</span>') + '</div>').join('');
}
$('browse').addEventListener('click', () => openSounds());
$('picker-search').addEventListener('input', listSounds);

$('picker-list').addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b) return;
  const { act, sound } = b.dataset;
  if (act === 'play') play(sound);
  else if (act === 'use') { picker.item.sound = sound || null; closePicker(); }
  else if (act === 'ban') {
    b.disabled = true;
    try {
      await api(`/api/sound?id=${encodeURIComponent(sound)}`, { method: 'DELETE' });
      if (playing === sound) play(null);
      setSounds(state.sounds.filter(s => s.id !== sound));
      b.closest('.line').remove();
    } catch (err) {
      $('picker-count').textContent = err.message;
    }
  }
});
$('picker-close').addEventListener('click', closePicker);
$('picker').addEventListener('click', e => { if (e.target === $('picker')) closePicker(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closePicker(); });

// The sounds there are now; memes whose sound is gone get another.
function setSounds(list) {
  state.sounds = list;
  for (const i of state.items) if (i.sound && !soundOf(i.sound)) i.sound = randomSound();
  renderItems();
}

// ---------------------------------------------------------------- the form

const sources = () => $('sources').value.split('\n').map(s => s.trim()).filter(Boolean);

function renderForm() {
  const busy = !!state.aborter, n = Number($('count').value) || 0, items = state.items.length;
  const unused = state.sounds.filter(s => !s.used).length;
  $('render').hidden = $('make').hidden = $('choose').hidden = busy;
  $('stop').hidden = !busy;
  $('render').disabled = !items;
  $('make').disabled = !state.selected.length || !n;
  $('make').textContent = `Add ${plural(n, 'new meme')}`;
  $('fetch').disabled = busy || !sources().length;
  $('browse').disabled = !state.sounds.length;
  $('sound-count').textContent = state.sounds.length ? `${fmtInt(state.sounds.length)}, ${fmtInt(unused)} not used yet` : 'none yet: get some';
  $('plan').textContent = busy || !items || !$('form').checkValidity() ? '' : `${plural(items, 'meme')}, ${fmtSecs(videoLength())}`;
}

let saving = Promise.resolve();   // one after another, so the last one stays
function saveSettings() {
  if (!$('form').checkValidity()) return;   // once it's right again
  const unticked = [...$('ds-list').querySelectorAll('input:not(:checked)')].map(i => i.value);   // so new datasets start ticked
  const body = { ...readSettings(state.spec), unticked, caption: $('caption').value, sources: sources() };
  saving = saving.then(() => api('/api/prefs', { method: 'POST', body }))
    .catch(err => showStatus(`Couldn't save the settings: ${err.message}`, { error: true }));
}
$('form').addEventListener('input', renderForm);
$('form').addEventListener('change', saveSettings);
$('form').addEventListener('submit', e => e.preventDefault());
$('ds-list').addEventListener('change', () => { state.selected = checkedValues($('ds-list')); renderForm(); });

// ---------------------------------------------------------------- jobs

// Has the server do something that takes a while; on(message) hears of what's made on the way. → the "result", or null if
// it was stopped or went wrong: that's shown.
async function job(url, body, on = () => {}) {
  if (state.aborter || !$('form').reportValidity()) return null;
  state.aborter = new AbortController();
  renderForm();
  showStatus('Starting…', { progress: 'busy' });
  try {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: state.aborter.signal, body: JSON.stringify(body) });
    if (!res.ok) throw new Error(`server returned ${res.status}`);
    for await (const m of ndjson(res)) {
      if (m.type === 'status') showStatus(m.text, { progress: 'busy' });
      else if (m.type === 'error') throw new Error(m.message);
      else if (m.type === 'result') return m;
      else on(m);
    }
    throw new Error('the server stopped answering');
  } catch (err) {
    if (err.name === 'AbortError') showStatus('Stopped');
    else showStatus(err.message, { error: true });
    return null;
  } finally {
    state.aborter = null;
    renderForm();
  }
}
$('stop').addEventListener('click', () => state.aborter?.abort());

$('make').addEventListener('click', async () => {
  const { base, donors, both, margin, making: { count } } = readSettings(state.spec);
  const r = await job('/api/make', { names: state.selected, base: { ...both, ...base }, donors: { ...both, ...donors }, margin, count }, m => {
    if (m.type !== 'meme') return;
    addMeme(m.file);
    renderItems();
  });
  if (r) showStatus(`Added ${plural(r.memes, 'meme')}`, { fade: true });
});

$('fetch').addEventListener('click', async () => {
  const { count, replace } = readSettings(state.spec).sounds;
  startProgress();
  const r = await job('/api/sounds', { sources: sources(), count, replace }, m => showProgress(m.done, m.total, 'Got', 'sounds'));
  if (!r) {   // those that came before it was stopped are kept, once the last downloads are finished
    setTimeout(() => api('/api/state').then(s => setSounds(s.sounds)).catch(() => {}), 2000);
    return;
  }
  const had = state.sounds.length;
  setSounds(r.sounds);
  if (!had) for (const i of state.items) i.sound ??= randomSound();   // the memes were waiting for sounds
  renderItems();
  showStatus([`Got ${plural(r.added, 'new sound')}`, ...r.problems].join('. '), { error: !!r.problems.length, fade: !r.problems.length });
});

$('render').addEventListener('click', async () => {
  startProgress();
  const r = await job('/api/render', { memes: state.items, caption: $('caption').value, video: readSettings(state.spec).video },
    m => showProgress(m.done, m.total, 'Drawn', 'frames'));
  if (!r) return;
  state.videos.unshift(r.video);
  state.fresh = r.video.file;
  renderVideos();
  setSounds(r.sounds);   // how much they were used
  showStatus(`Created output/shorts/${r.video.file}`);
  $('videos').scrollIntoView({ behavior: 'smooth', block: 'center' });
});

// ---------------------------------------------------------------- the videos made

function renderVideos() {
  $('videos').hidden = !state.videos.length;
  $('video-cards').innerHTML = state.videos.map(v =>
    `<article class="video-card${v.file === state.fresh ? ' new' : ''}"><video src="${esc(v.url)}#t=0.1" controls loop preload="metadata" title="${esc(v.caption)}"></video>` +
    `<span>${fmtShort(v.created_at)} · ${plural(v.memes, 'meme')}<br>${fmtSecs(v.seconds)} · ${fmtSize(v.size)} · <a href="${esc(v.url)}" download="${esc(v.file)}">Download</a></span></article>`).join('');
}

// ---------------------------------------------------------------- init

function savedItems() {
  try {
    const list = JSON.parse(localStorage.getItem('shorts.items')) || [];
    return list.filter(i => i.file).map(i => ({ file: i.file, sound: soundOf(i.sound) ? i.sound : null, effect: state.effects[i.effect] ? i.effect : randomEffect() }));
  } catch {
    return [];
  }
}

(async function init() {
  let list, s;
  try {
    [{ datasets: list }, s] = await Promise.all([api('/api/datasets'), api('/api/state')]);
  } catch (err) {
    return showStatus(`Server not reachable: ${err.message}`, { error: true });
  }
  Object.assign(state, { spec: s.spec, sounds: s.sounds, effects: s.effects, fps: s.fps, videos: s.videos });
  state.selected = list.map(d => d.name).filter(n => !s.prefs.unticked.includes(n));
  $('ds-list').innerHTML = datasetChips(list, state.selected);
  fillSettings(state.spec, s.prefs);
  $('caption').value = s.prefs.caption;
  $('sources').value = s.prefs.sources.join('\n');
  state.items = savedItems();
  renderVideos();
  renderItems();
})();
