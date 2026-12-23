"""The funny sounds that go with the memes: fetched from the web pages that list them, and kept in sounds/.

    refresh(["https://www.myinstants.com/en/best_of_all_time/us/"], 40)   # 40 sounds that weren't here before
    for s in library(): print(s["id"], s["title"], s["seconds"])
    samples = load(s["id"])     # ready to be mixed: no silence around it, about as loud as the others

A source is any page with links to .mp3 files; its next pages are at ?page=2 and so on, as on myinstants.com. A site that
only lets browsers in (soundinstants.com) can't be a source: save its sounds by hand into sounds/own/, any audio files put
there are used too.

    sounds/index.json       what's known about each sound:
        id          made of the address, or of the name of a file in own/
        title, url  url is None for a file in own/
        file        the file in sounds/; None if the sound was thrown away: it isn't fetched again
        seconds     how long it is, without the silence around it
        added       unix time
        used        how many videos have it
    sounds/files/           the fetched ones
    sounds/own/             yours
"""
from __future__ import annotations

import hashlib
import html
import http.client
import itertools
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import imageio_ffmpeg
import numpy as np

import imgutil
from shorts.sfx import RATE

DIR = Path(__file__).parent.parent / "sounds"
MAX_NEW = 300       # sounds to fetch in one go
MAX_PAGES = 40      # of a source to look through in one go
MAX_SECONDS = 120   # of a sound to read
AUDIO = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".opus"}
LOUDNESS = 0.16     # what the sounds are brought to: the RMS of their loud parts
MAX_GAIN = 8.0

_lock = threading.RLock()  # for the index


# ---------------------------------------------------------------- the library

def library() -> list[dict]:
    """The sounds there are, the newest first. New files in own/ are added, those deleted are dropped."""
    with _lock:
        index = _read()
        known, found = {s["file"] for s in index if s["file"]}, []
        for path in sorted((DIR / "own").glob("*")) if (DIR / "own").is_dir() else ():
            file = f"own/{path.name}"
            if path.suffix.lower() in AUDIO and file not in known:
                try:
                    seconds = len(_trim(decode(path))) / RATE
                except ValueError as e:
                    print(f"Can't use sounds/{file}: {e}")
                    continue
                found.append({"id": _id(path.stem, file), "title": path.stem, "url": None, "file": file,
                              "seconds": round(seconds, 2), "added": int(time.time()), "used": 0})
        kept = [s for s in index if s["file"] is None or (DIR / s["file"]).is_file()]
        if found or len(kept) != len(index):
            _write(kept + found)
        return sorted((s for s in kept + found if s["file"]), key=lambda s: -s["added"])


def path_of(sound_id) -> Path | None:
    with _lock:
        return next((DIR / s["file"] for s in _read() if s["id"] == sound_id and s["file"]), None)


def remove(sound_id: str) -> bool:
    """Throw a sound away: it isn't fetched again. False if there's no such sound. One's own file is left where it is
    and has to be deleted by hand, or it's back (ValueError)."""
    with _lock:
        index = _read()
        s = next((s for s in index if s["id"] == sound_id and s["file"]), None)
        if not s:
            return False
        if not s["url"]:
            raise ValueError(f"It's your own file: delete sounds/{s['file']} yourself")
        _throw_away(s)
        _write(index)
        return True


def mark_used(ids) -> None:
    with _lock:
        index = _read()
        for s in index:
            s["used"] += s["id"] in ids
        _write(index)


def _throw_away(s: dict) -> None:
    (DIR / s["file"]).unlink(missing_ok=True)
    s["file"] = None


def _read() -> list[dict]:
    try:
        return json.loads((DIR / "index.json").read_text("utf-8"))
    except FileNotFoundError:
        return []


def _write(index: list[dict]) -> None:
    DIR.mkdir(exist_ok=True)
    text = "[\n" + ",\n".join(json.dumps(s, ensure_ascii=False) for s in index) + "\n]\n"
    imgutil.write_bytes(DIR / "index.json", text.encode("utf-8"))


def _id(name: str, unique: str) -> str:
    return f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'sound'}-{hashlib.sha1(unique.encode()).hexdigest()[:8]}"


# ---------------------------------------------------------------- fetching

def check_sources(sources) -> list[str]:
    if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
        raise ValueError("The sound sources must be a list of web pages")
    sources = list(dict.fromkeys(s.strip() for s in sources if s.strip()))
    for s in sources:
        url = urllib.parse.urlsplit(s)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError(f"Not a web page's address: {s}")
    return sources


def refresh(sources: list[str], count: int, replace: bool = False, status=lambda text: None,
            progress=lambda done, total: None) -> dict:
    """Fetch this many sounds that were never here before, looking through the first page of
    each source, then the second... replace: throw away the older fetched ones, once there are new ones.
    → {"added": how many, "problems": [what went wrong with the sources]}."""
    sources = check_sources(sources)
    if not sources:
        raise ValueError("No pages to get sounds from: add one to the sources")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_NEW:
        raise ValueError(f"Number of sounds must be a whole number from 1 to {MAX_NEW}")
    with _lock:
        old = _read()
    new, problems = _find(sources, count, {s["url"] for s in old}, status)
    status(f"Downloading {len(new)} sounds…")
    added = []
    pool = ThreadPoolExecutor(4)
    try:
        for i, sound in enumerate(pool.map(_download, new.items()), 1):
            if sound:
                added.append(sound)
            progress(i, len(new))
    finally:  # those that came are kept, even if the page was closed meanwhile
        pool.shutdown(cancel_futures=True)
        with _lock:
            index = _read()
            if replace and added:
                for s in index:
                    if s["url"] and s["file"]:
                        _throw_away(s)
            _write(index + added)
    if len(new) < count and not problems:
        problems.append(f"The sources have only {len(new)} sounds that weren't here before: add more pages to them")
    print(f"Fetched {len(added)} sounds")
    return {"added": len(added), "problems": problems}


def _find(sources: list[str], count: int, known: set, status) -> tuple[dict[str, str], list[str]]:
    """→ {address: title} of up to count sounds that aren't known, and what went wrong. Page by page, taking the sounds
    of the sources' pages in turns, so that every source gets its share."""
    new, problems, last = {}, [], dict.fromkeys(sources)  # last: what a source's last page had
    for page in range(1, MAX_PAGES + 1):
        for source in list(last):
            status(f"Looking for new sounds: page {page} of {urllib.parse.urlsplit(source).hostname}, {len(new)} of {count} found")
            sounds = {}
            try:
                sounds = page_sounds(imgutil.download(_page(source, page)).decode("utf-8", "replace"), source)
                if not sounds and page == 1:
                    problems.append(f"No sounds on {source}")
            except (OSError, http.client.HTTPException) as e:
                if not (page > 1 and isinstance(e, urllib.error.HTTPError) and e.code == 404):  # that's just after the last page
                    problems.append(_problem(source, e))
            if sounds and sounds != last[source]:
                last[source] = sounds
            else:
                del last[source]  # no more pages; a site that has none gives the same one again
        for turn in itertools.zip_longest(*(sounds.items() for sounds in last.values())):
            for url, title in filter(None, turn):
                if url not in known and len(new) < count:
                    new.setdefault(url, title)
        if len(new) >= count or not last:
            break
    return new, problems


def _problem(source: str, e: Exception) -> str:
    host = urllib.parse.urlsplit(source).hostname
    if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 429):
        return f"{host} doesn't let programs in (HTTP {e.code}): save its sounds by hand into sounds/own/"
    return f"Couldn't open {source}: {e}"


def _page(source: str, n: int) -> str:
    """The address of a source's page n; what's not allowed in an address is escaped."""
    url = urllib.parse.urlsplit(source)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(url.query) if k != "page"] + ([("page", n)] if n > 1 else [])
    return urllib.parse.urlunsplit((url.scheme, url.netloc, urllib.parse.quote(url.path, safe="/%"), urllib.parse.urlencode(query), ""))


def page_sounds(text: str, address: str) -> dict[str, str]:
    """The sounds on a web page → {address of the .mp3: title}. On myinstants.com a sound's button has its file and its
    name in the site's links, play('/media/sounds/x.mp3', 'loader-1', 'x-1'), and such a link its title; elsewhere the
    title is the file's name."""
    titles = {m[1]: m[2] for m in re.finditer(r'href="[^"]*/instant/([^"/]+)/"[^>]*class="instant-link[^>]*>([^<]*)<', text)}
    names = {m[1]: m[2] for m in re.finditer(r"play\('([^']+)',\s*'[^']*',\s*'([^']+)'", text)}
    out = {}
    for m in re.finditer(r"""["']([^"'<>\s]+\.mp3)["']""", text):
        url = urllib.parse.urlsplit(urllib.parse.urljoin(address, html.unescape(m[1])))
        if url.scheme in ("http", "https"):
            title = titles.get(names.get(m[1])) or re.sub(r"[-_\s]+", " ", urllib.parse.unquote(Path(url.path).stem))
            quoted = urllib.parse.urlunsplit(url._replace(path=urllib.parse.quote(url.path, safe="/%")))
            out.setdefault(quoted, html.unescape(title).strip())
    return out


def _download(sound: tuple[str, str]) -> dict | None:
    url, title = sound
    sound_id = _id(Path(urllib.parse.urlsplit(url).path).stem, url)
    file = f"files/{sound_id}.mp3"
    try:
        data = imgutil.download(url)
        (DIR / "files").mkdir(parents=True, exist_ok=True)
        imgutil.write_bytes(DIR / file, data)
        seconds = len(_trim(decode(DIR / file))) / RATE
    except (OSError, ValueError, http.client.HTTPException) as e:
        print(f"Skipped the sound {title!r}: {e}")
        (DIR / file).unlink(missing_ok=True)
        return None
    return {"id": sound_id, "title": title, "url": url, "file": file, "seconds": round(seconds, 2), "added": int(time.time()), "used": 0}


# ---------------------------------------------------------------- samples

def load(sound_id: str) -> np.ndarray:
    """The sound's samples (n × 2, at RATE) without the silence around it and about as loud as any other: some of them
    are recorded very quiet, others are bass boosted. ValueError if there's no such sound."""
    path = path_of(sound_id)
    if not path or not path.is_file():
        raise ValueError(f"There is no sound {sound_id!r}: choose another")
    samples = _trim(decode(path))
    n = RATE // 20
    pieces = np.sqrt(np.mean(samples[:max(1, len(samples) // n) * n].reshape(-1, min(n, len(samples)) * 2) ** 2, axis=1))
    loud = float(np.sqrt(np.mean(pieces[pieces >= pieces.max() / 4] ** 2)))
    return limit(samples * min(MAX_GAIN, LOUDNESS / max(loud, 1e-6)))


def limit(samples: np.ndarray, knee: float = 0.7, top: float = 0.97) -> np.ndarray:
    """Peaks over the knee are bent, so that nothing gets over the top and clips."""
    size = np.abs(samples)
    bent = knee + (top - knee) * np.tanh((size - knee) / (top - knee))
    return np.where(size <= knee, samples, np.sign(samples) * bent).astype(np.float32)


def decode(path: Path) -> np.ndarray:
    """A sound file's samples, n × 2, at RATE; ValueError if it isn't one. The files come from the web: ffmpeg may only
    take them for plain audio files, not for playlists that lead elsewhere."""
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-protocol_whitelist", "file", "-format_whitelist",
                        "mp3,wav,ogg,aac,flac,mov", "-t", str(MAX_SECONDS), "-i", str(path), "-vn", "-f", "f32le", "-ac", "2",
                        "-ar", str(RATE), "-"], stdin=subprocess.DEVNULL, capture_output=True)
    samples = np.frombuffer(r.stdout[:len(r.stdout) // 8 * 8], np.float32).reshape(-1, 2)
    if not len(samples):
        raise ValueError(f"it can't be read as audio ({r.stderr.decode('utf-8', 'replace').strip()[-200:] or 'it is empty'})")
    return samples


def _trim(samples: np.ndarray) -> np.ndarray:
    """Without the silence at the start and at the end; ValueError if there's nothing else."""
    size = np.abs(samples).max(axis=1)
    loud = np.flatnonzero(size > max(0.001, size.max() * 0.02))
    if not len(loud):
        raise ValueError("it's silent")
    return samples[max(0, loud[0] - RATE // 200):loud[-1] + RATE // 20]
