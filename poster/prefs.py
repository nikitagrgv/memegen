"""What the poster's page is set to, kept between runs in data/poster_prefs.json. Here and not in the browser: the page
has several addresses (in VK, http, https), and a browser keeps what it saves for each of them apart.

    p = prefs.load()   # {"base": {"max_blocks": 3, ...}, "donors": {...}, ..., "unticked": [datasets]}

Datasets are kept as those not ticked, so new ones start ticked. The start isn't here: it moves on by itself, see
process.next_start(). Neither is "post immediately": that's to be ticked on purpose each time.
"""
from __future__ import annotations

import json

import bake
import compose
import datasets
import imgutil
from poster import process

# Bake options that base posts and text donors have each their own of: name → the poster's default
BASE = {"min_blocks": 1, "max_blocks": 3, "min_chars": 3, "max_chars": 40, "min_area": 0.2, "max_area": 80.0}
DONORS = {**BASE, "max_blocks": 4}


def _options(defaults: dict) -> dict:
    return {k: (default, *bake.OPTIONS[k][1:]) for k, default in defaults.items()}


# group → name → (default, min, max, label, help), as bake.OPTIONS
SPEC = {
    "base": _options(BASE),
    "donors": _options(DONORS),
    "both": {k: s for k, s in bake.OPTIONS.items() if k not in BASE},
    "margin": compose.MARGIN,
    "posting": {
        "count": (10, 1, process.MAX_POSTS, "New memes", "How many random memes to make in one go"),
        "period": (0.25, 0.05, 8760.0, "Post every, h", "Time from one post to the next"),
        "delay": (0.0, 0.0, 3600.0, "Delay between posts, s",
                  "Wait at least this long between making posts, postponed or not, so VK doesn't take it for spam. "
                  "It doesn't change when postponed posts are published"),
        "fill": (True, None, None, "Fill gaps",
                 "Put postponed posts into the gaps in the group's schedule first, where posts were deleted: between "
                 "neighbor posts about two periods (“Post every”) apart or more. The rest go from the Start on"),
        "info": (True, None, None, "Add info",
                 "The post's text: links to the original posts, the base first, then the text donors"),
    },
}


def load() -> dict:
    try:
        saved = json.loads(_file().read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    out = {group: {k: s[0] for k, s in spec.items()} for group, spec in SPEC.items()}
    for group, spec in SPEC.items():
        values = saved.get(group)
        for k, v in values.items() if isinstance(values, dict) else ():
            try:
                out[group][k] = bake.check_value(spec, k, v)
            except ValueError:
                pass  # unknown or bad value in the file: the default stays
    unticked = saved.get("unticked")
    out["unticked"] = [n for n in unticked if isinstance(n, str)] if isinstance(unticked, list) else []
    return out


def save(values: dict) -> dict:
    """Keep these, as load() gives them, in place of what was kept; what isn't given becomes the default.
    ValueError for anything unknown or bad: then nothing is saved."""
    if not isinstance(values, dict) or not set(values) <= {*SPEC, "unticked"}:
        raise ValueError(f"The settings are {', '.join(SPEC)} and unticked")
    unticked = values.get("unticked", [])
    if not isinstance(unticked, list) or not all(isinstance(n, str) for n in unticked):
        raise ValueError("unticked must be a list of datasets")
    changed = {"unticked": unticked}
    for group, spec in SPEC.items():
        given = values.get(group, {})
        if not isinstance(given, dict):
            raise ValueError(f"{group} must have settings by name")
        checked = {k: bake.check_value(spec, k, v) for k, v in given.items()}
        changed[group] = {k: v for k, v in checked.items() if v != spec[k][0]}  # defaults aren't pinned: new ones apply
    datasets.DATA_DIR.mkdir(exist_ok=True)
    imgutil.write_bytes(_file(), (json.dumps(changed, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return load()


def _file():
    return datasets.DATA_DIR / "poster_prefs.json"
