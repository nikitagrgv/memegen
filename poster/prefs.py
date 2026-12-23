"""What the poster's page is set to, kept between runs in data/poster_prefs.json (webui/prefs.py).

    p = prefs.load()   # {"base": {"max_blocks": 3, ...}, "donors": {...}, ..., "unticked": [datasets]}

Datasets are kept as those not ticked, so new ones start ticked. The start isn't here: it moves on by itself, see
process.next_start(). Neither is "post immediately": that's to be ticked on purpose each time.
"""
from __future__ import annotations

import bake
import compose
from poster import process
from webui.prefs import Prefs, check_unticked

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

_prefs = Prefs("poster_prefs.json", SPEC, {"unticked": ([], check_unticked)})
load, save = _prefs.load, _prefs.save
