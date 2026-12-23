"""Making the video: memes one after another under a caption that stays, each with its sound and its transition.

    render([{"file": "20261220-...jpg", "sound": "bruh-1a2b3c4d", "effect": "spin"}, ...], "my caption", VIDEO defaults)

The memes are files in output/ (memes.py); a sound is one of sounds.library(), or None; an effect one of effects.EFFECTS,
or None for a random one (the first meme's isn't used: nothing comes before it). The video is output/shorts/<time>.mp4,
1080×1920, H.264 and AAC, what TikTok, Shorts and Reels take as it is; a .json next to it tells what went in.

A meme stays for as long as its sound lasts, but between min_seconds and max_seconds: a longer sound is faded out. The
sound starts in the middle of the transition to its meme:

    meme 1 ───────┐ transition ┌─────────────── meme 2 ───────────────┐ transition ┌───── meme 3
    sound 1 ──────┘      │ sound 2 ───────────────────────────────────┘      │ sound 3 ───

The frames are drawn here and given to ffmpeg, which comes with the imageio-ffmpeg package.
"""
from __future__ import annotations

import contextlib
import json
import random
import re
import subprocess
import tempfile
import time
import wave
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import bake
import imgutil
import memes
from shorts import sfx, sounds
from shorts.effects import EFFECTS
from shorts.sfx import RATE

W, H, FPS = 1080, 1920, 30
MAX_MEMES = 60
# What TikTok draws over a video: tabs at the top, the description and the sound at the bottom
TOP, BOTTOM, SIDE = 170, 360, 40
CAPTION_SIDE, CAPTION_MAX = 70, 420  # the caption's margin; a caption higher than this is made smaller
FADE = 0.25   # seconds: the end of a sound that's cut
BOUNCE = 0.06  # how much bigger a meme gets when its sound is the loudest

# name: (default, min, max, label, help), as bake.OPTIONS
VIDEO = {
    "caption_size": (72, 20, 200, "Caption size, px", "The height of the caption's font; the video is 1080 px wide. A long caption is made smaller"),
    "min_seconds": (2.5, 0.5, 60.0, "Min seconds per meme", "A meme stays for as long as its sound lasts, but not less than this: there should be time to read it"),
    "max_seconds": (6.0, 0.5, 60.0, "Max seconds per meme", "A meme stays for as long as its sound lasts, but not more than this: a longer sound is faded out"),
    "transition": (0.5, 0.1, 3.0, "Transition, s", "How long a transition takes. Some take a bit longer than this, as they look better so"),
    "volume": (100, 0, 200, "Meme sounds, %", "The volume of the memes' sounds"),
    "fx_volume": (40, 0, 200, "Transition sounds, %", "The volume of the transitions' own sounds: whooshes, glitches etc. 0: none"),
    "bounce": (True, None, None, "Bounce to the sound", "A meme gets a bit bigger with every loud moment of its sound"),
}


def folder() -> Path:
    return memes.OUTPUT / "shorts"


def check_video(values: dict | None) -> dict:
    """All the VIDEO options, defaults for those not given; ValueError for an unknown one or a bad value."""
    if not isinstance(values or {}, dict):
        raise ValueError("Bad video settings")
    out = {k: s[0] for k, s in VIDEO.items()} | {k: bake.check_value(VIDEO, k, v) for k, v in (values or {}).items()}
    if out["min_seconds"] > out["max_seconds"]:
        raise ValueError("Min seconds per meme is more than max seconds per meme")
    return out


@dataclass
class Clip:
    """A meme in the video; the times are in frames."""
    image: np.ndarray
    sound: np.ndarray | None  # samples
    effect: str
    first: int = 0            # where the transition to it begins
    turn: int = 0             # how long that takes: 0 for the first meme
    hold: int = 0             # from the middle of the transition to the start of the next one
    pulse: np.ndarray = field(default_factory=lambda: np.zeros(1))  # how loud the sound is at each frame, 0..1

    @property
    def cut(self) -> int:
        return self.first + self.turn // 2

    @property
    def end(self) -> int:
        return self.cut + self.hold


def render(items, caption: str = "", video: dict | None = None, status=lambda text: None,
           progress=lambda done, total: None) -> dict:
    """→ {"file", "url" (as the app serves it), "seconds", "size" (bytes), "created_at"}. progress(done, total) hears how
    many frames are done. ValueError for bad input."""
    video = check_video(video)
    if not isinstance(caption, str):
        raise ValueError("The caption must be a text")
    status("Reading the memes and the sounds…")
    items = _check_items(items)
    clips = timeline([Clip(imgutil.read_image(memes.OUTPUT / i["file"]), sounds.load(i["sound"]) if i["sound"] else None, i["effect"])
                      for i in items], video)
    total = clips[-1].end
    folder().mkdir(parents=True, exist_ok=True)
    stem = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while (folder() / f"{stem}.mp4").exists():
        n += 1
        stem = f"{stem.split('~')[0]}~{n}"
    out = folder() / f"{stem}.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "audio.wav"
        write_wav(audio, mix(clips, video))
        _encode(frames(clips, caption, video), total, audio, Path(tmp) / "log.txt", out, progress)
    recipe = {"created_at": int(time.time()), "seconds": round(total / FPS, 2), "caption": caption, "video": video, "memes": items}
    out.with_suffix(".json").write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", "utf-8")
    sounds.mark_used({i["sound"] for i in items if i["sound"]})
    print(f"Created output/shorts/{out.name}: {len(clips)} memes, {total / FPS:.1f} s")
    return _info(out)


def _check_items(items) -> list[dict]:
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise ValueError("Choose the memes for the video")
    if len(items) > MAX_MEMES:
        raise ValueError(f"A video takes up to {MAX_MEMES} memes")
    out = []
    for i in items:
        file, sound, name = i.get("file"), i.get("sound"), i.get("effect") or random.choice(list(EFFECTS))
        path = memes.served_image(f"/output/{file}")
        if not path or not path.is_file():
            raise ValueError(f"There is no meme {file} in output/")
        if name not in EFFECTS:
            raise ValueError(f"Unknown transition {name!r}")
        if sound is not None and not isinstance(sound, str):
            raise ValueError("Bad sound")
        out.append({"file": file, "sound": sound, "effect": name})
    return out


def timeline(clips: list[Clip], video: dict) -> list[Clip]:
    """Sets when each clip begins and how long it stays. The page counts the video's length the same way (app.js)."""
    at = 0
    for i, c in enumerate(clips):
        c.first = at
        c.turn = 2 * max(1, round(video["transition"] * EFFECTS[c.effect].stretch * FPS / 2)) if i else 0
        seconds = len(c.sound) / RATE if c.sound is not None else 0
        c.hold = round(min(max(seconds, video["min_seconds"]), video["max_seconds"]) * FPS)
        if c.sound is not None:
            c.sound = _cut(c.sound, c.hold * RATE // FPS)
            c.pulse = loudness(c.sound)
        at = c.end
    return clips


def _cut(samples: np.ndarray, most: int) -> np.ndarray:
    if len(samples) <= most:
        return samples
    out, n = samples[:most].copy(), min(most, round(FADE * RATE))
    out[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None]
    return out


def videos(count: int = 12) -> list[dict]:
    """The last videos made, the newest first."""
    files = sorted(folder().glob("*.mp4"), reverse=True) if folder().is_dir() else []
    return [_info(f) for f in files[:count] if f.with_suffix(".json").is_file()]


def _info(path: Path) -> dict:
    recipe = json.loads(path.with_suffix(".json").read_text("utf-8"))
    return {"file": path.name, "url": f"/output/shorts/{path.name}", "seconds": recipe["seconds"], "size": path.stat().st_size,
            "created_at": recipe["created_at"], "memes": len(recipe["memes"]), "caption": recipe["caption"]}


def served_video(path: str) -> Path | None:
    """The video at the app's address /output/shorts/<file>.mp4; None if it isn't such an address."""
    m = re.fullmatch(r"/output/shorts/([\d~-]+\.mp4)", path)
    return folder() / m[1] if m else None


# ---------------------------------------------------------------- sound

def mix(clips: list[Clip], video: dict) -> np.ndarray:
    """The whole video's sound, n × 2."""
    out = np.zeros((clips[-1].end * RATE // FPS, 2), np.float32)

    def add(samples, frame, volume):
        start = frame * RATE // FPS
        part = samples[:len(out) - start]
        out[start:start + len(part)] += part * (volume / 100)

    for c in clips:
        if c.sound is not None:
            add(c.sound, c.cut, video["volume"])
        if c.turn and video["fx_volume"]:
            add(sfx.make(EFFECTS[c.effect].sound, c.turn / FPS)[:, None] * 0.7, c.first, video["fx_volume"])
    return sounds.limit(out)


def loudness(samples: np.ndarray) -> np.ndarray:
    """How loud it is at each frame of the video, 0..1: up at once, down slowly."""
    n = RATE // FPS
    padded = np.pad(samples, ((0, -len(samples) % n), (0, 0))).reshape(-1, n * 2)
    levels = np.sqrt(np.mean(padded ** 2, axis=1))
    levels = np.clip((levels / max(levels.max(), 1e-6) - 0.3) / 0.7, 0, 1)
    now, out = 0.0, []
    for v in levels:
        now = max(v, now * 0.8)
        out.append(now)
    return np.array(out)


def write_wav(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


# ---------------------------------------------------------------- picture

def frames(clips: list[Clip], caption: str, video: dict) -> Iterator[np.ndarray]:
    """The video, frame by frame."""
    text = draw_caption(caption, video["caption_size"])
    top = TOP + (text.shape[0] + 40 if text is not None else 0)
    before = None
    for c in clips:
        scene, draw = Scene(c.image, top), EFFECTS[c.effect].make(random.Random())
        for f in range(c.first, c.end):
            beat = f - c.cut
            size = 1 + BOUNCE * float(c.pulse[beat]) if video["bounce"] and 0 <= beat < len(c.pulse) else 1.0
            frame = scene.frame(size)
            if f - c.first < c.turn:
                frame = draw(before, frame, (f - c.first + 1) / (c.turn + 1))
            yield frame if text is None else _put_caption(frame, text)
        before = scene.frame()


class Scene:
    """A meme in the middle of the free part of the frame, on itself blurred."""

    def __init__(self, image: np.ndarray, top: int):
        h, w = image.shape[:2]
        s = min((W - 2 * SIDE) / w, (H - BOTTOM - top) / h)
        self.image, self.center = image, (W / 2, (top + H - BOTTOM) / 2)
        self.size = w * s, h * s
        self.back = self._back()
        self.still = None

    def _back(self) -> np.ndarray:
        h, w = self.image.shape[:2]
        sw, sh = W // 8, H // 8  # it's blurred: made small, then scaled up
        s = max(sw / w, sh / h)
        small = cv2.resize(self.image, (max(sw, round(w * s)), max(sh, round(h * s))), interpolation=cv2.INTER_AREA)
        y, x = (small.shape[0] - sh) // 2, (small.shape[1] - sw) // 2
        small = cv2.GaussianBlur(small[y:y + sh, x:x + sw], (0, 0), 5) * 0.45
        shadow = np.zeros((sh, sw), np.float32)
        x0, y0, x1, y1 = (round(v / 8) for v in self._box(1))
        shadow[max(0, y0):y1, max(0, x0):x1] = 0.6
        small *= 1 - cv2.GaussianBlur(shadow, (0, 0), 3)[:, :, None]
        return cv2.resize(small.astype(np.uint8), (W, H), interpolation=cv2.INTER_CUBIC)

    def _box(self, size: float) -> tuple[int, int, int, int]:
        (cx, cy), (w, h) = self.center, (self.size[0] * size, self.size[1] * size)
        return round(cx - w / 2), round(cy - h / 2), round(cx + w / 2), round(cy + h / 2)

    def frame(self, size: float = 1.0) -> np.ndarray:
        """The frame with the meme this much bigger. Not to be changed: it may be given again."""
        if size == 1 and self.still is not None:
            return self.still
        x0, y0, x1, y1 = self._box(size)
        shrinks = x1 - x0 < self.image.shape[1]
        big = cv2.resize(self.image, (max(1, x1 - x0), max(1, y1 - y0)), interpolation=cv2.INTER_AREA if shrinks else cv2.INTER_CUBIC)
        out = self.back.copy()
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        out[cy0:cy1, cx0:cx1] = big[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        if size == 1:
            self.still = out
        return out


FONTS = ("seguibl.ttf", "ariblk.ttf", "Arial Black.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")
EMOJI_FONTS = ("seguiemj.ttf",)  # those of macOS and Linux only have pictures of some sizes, Pillow can't scale them
_EMOJI = re.compile("([\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF]+)")
_JOINERS = re.compile("[\u200D\uFE0F\U0001F3FB-\U0001F3FF]")  # Pillow draws combined emoji apart, and these as boxes


def _font(names, size: int):
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return None


def draw_caption(text: str, size: int) -> np.ndarray | None:
    """White letters with a black outline, wrapped and centered → an RGBA picture as wide as the video; None if there's
    no text. Made smaller if it's higher than CAPTION_MAX, or if a word is wider than the video: down to 60%, then the
    word is broken."""
    text = _JOINERS.sub("", text).strip()
    if not text:
        return None
    most, smallest = W - 2 * CAPTION_SIDE, 0.6 * size
    while True:
        font = _font(FONTS, size) or ImageFont.load_default(size)
        emoji = _font(EMOJI_FONTS, size) or font
        parts = lambda line: [(p, emoji if _EMOJI.fullmatch(p) else font) for p in _EMOJI.split(line) if p]
        width = lambda line: sum(f.getlength(p) for p, f in parts(line))
        lines = _wrap(text, width, most)
        step = round(size * 1.22)
        broken = size > smallest and any(width(word) > most for word in text.split())
        if size <= 20 or (len(lines) * step <= CAPTION_MAX and not broken):
            break
        size = max(20, round(size * 0.93))
    edge = max(2, round(size * 0.09))
    img = Image.new("RGBA", (W, len(lines) * step + 2 * edge))
    d = ImageDraw.Draw(img)
    for outline in (True, False):  # all the outlines first: they don't cover the letters next to them
        for i, line in enumerate(lines):
            x, y = (W - width(line)) / 2, edge + i * step + round(size * 0.95)
            for part, f in parts(line):
                if f is font:
                    d.text((x, y), part, font=f, fill="black" if outline else "white", anchor="ls",
                           stroke_width=edge if outline else 0, stroke_fill="black")
                elif not outline:
                    d.text((x, y), part, font=f, anchor="ls", embedded_color=True)
                x += f.getlength(part)
    return np.array(img)


def _wrap(text: str, width, most: float) -> list[str]:
    out = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            while width(word) > most:  # takes a line of its own, or more
                n = next(n for n in range(len(word), 0, -1) if n == 1 or width(word[:n]) <= most)
                out += [line] * bool(line) + [word[:n]]
                line, word = "", word[n:]
            if line and width(f"{line} {word}") > most:
                out.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        out.append(line)
    return out


def _put_caption(frame: np.ndarray, text: np.ndarray) -> np.ndarray:
    """A copy of the frame with the caption (RGBA) on it."""
    out = frame.copy()
    part = out[TOP:TOP + text.shape[0]]
    alpha = cv2.merge([text[:, :, 3]] * 3)
    over = cv2.cvtColor(text, cv2.COLOR_RGBA2BGR)
    part[:] = cv2.add(cv2.multiply(part, 255 - alpha, scale=1 / 255), cv2.multiply(over, alpha, scale=1 / 255))
    return out


# ---------------------------------------------------------------- ffmpeg

def _encode(pictures: Iterator[np.ndarray], total: int, audio: Path, log: Path, out: Path, progress) -> None:
    part = out.with_name(out.name + ".part")
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-v", "error",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", str(audio),
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,setparams=color_primaries=bt709:color_trc=bt709", "-pix_fmt", "yuv420p",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", "-f", "mp4", str(part)]
    with open(log, "w+b") as errors:
        ffmpeg = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
        done = False
        try:
            for n, frame in enumerate(pictures, 1):
                try:
                    ffmpeg.stdin.write(frame.data)
                except OSError:
                    break  # ffmpeg is gone: its log says why
                if n % 15 == 0 or n == total:
                    progress(n, total)
            with contextlib.suppress(OSError):
                ffmpeg.stdin.close()
            done = ffmpeg.wait() == 0
        finally:
            if ffmpeg.poll() is None:  # stopped halfway, e.g. the page was closed
                ffmpeg.kill()
                ffmpeg.wait()
            with contextlib.suppress(OSError):
                ffmpeg.stdin.close()
            if not done:
                part.unlink(missing_ok=True)
        if not done:
            errors.seek(0)
            raise ValueError(f"ffmpeg couldn't make the video: {errors.read().decode('utf-8', 'replace').strip()[-500:]}")
    part.replace(out)
