"""What the page of the shorts app is set to, kept in data/shorts_prefs.json (webui/prefs.py).

    p = prefs.load()   # {"video": {...}, "sounds": {...}, "making": {...}, "base": {...}, ..., "caption": "...", ...}

What the new memes are made of (datasets, base, donors etc.) is as in the poster: until it's changed here, it's what the
poster is set to.
"""
from __future__ import annotations

from poster import prefs as poster_prefs
from shorts import render, sounds
from webui.prefs import Prefs, check_unticked

CAPTION = "i created a meme bot, what he's cooking:"
# The most viewed sounds of all time, the most popular first: the world's classics and the Russian ones. The site has such a
# list for every country, the last part of the address; /ru/index/<country>/ is what's trending there now.
SOURCES = ["https://www.myinstants.com/en/best_of_all_time/us/", "https://www.myinstants.com/ru/best_of_all_time/ru/"]
MEME_GROUPS = ("base", "donors", "both", "margin")  # of the poster's settings


def check_caption(text) -> str:
    if not isinstance(text, str) or len(text) > 1000:
        raise ValueError("The caption must be a text of up to 1000 characters")
    return text


# group → name → (default, min, max, label, help), as bake.OPTIONS
SPEC = {
    "video": render.VIDEO,
    "sounds": {
        "count": (40, 1, sounds.MAX_NEW, "New sounds", "How many sounds to fetch in one go. Only those that were never here before: when a "
                                                       "source's first page has none left, the next ones are looked through"),
        "replace": (False, None, None, "Replace the old ones", "Throw away the sounds fetched before, once there are new ones. Your own ones "
                                                               "(sounds/own) stay"),
        "min_length": (0.2, 0.0, 120.0, "Min length, s", "Shorter sounds aren't picked by dice; you can still choose them by hand"),
        "max_length": (20.0, 0.1, 120.0, "Max length, s", "Longer sounds aren't picked by dice; you can still choose them by hand"),
    },
    "making": {"count": (5, 1, render.MAX_MEMES, "New memes", "How many random memes to make in one go")},
    **{group: poster_prefs.SPEC[group] for group in MEME_GROUPS},
}

_prefs = Prefs("shorts_prefs.json", SPEC, {"unticked": ([], check_unticked), "caption": (CAPTION, check_caption),
                                           "sources": (SOURCES, sounds.check_sources)})
save = _prefs.save


def load() -> dict:
    out = _prefs.load()
    if not _prefs.file.is_file():
        poster = poster_prefs.load()
        out |= {k: poster[k] for k in (*MEME_GROUPS, "unticked")}
    return out
