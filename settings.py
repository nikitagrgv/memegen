"""Settings shared by the apps and scripts. Defaults are here; changed values are kept in
data/settings.json (the annotator's Validation panel edits them).

    import settings
    cfg = settings.load()   # {"max_blocks": 4, ...}
"""
import json

from datasets import DATA_DIR

FILE = DATA_DIR / "settings.json"

# name: (default, min, max, label, help)
SPEC = {
    "max_blocks": (4, 1, 50, "Max text blocks",
                   "Posts with more text blocks than this are not used: usually a screenshot, or noise found as text"),
    "min_letters": (2, 0, 20, "Min letters",
                    "Text blocks with fewer letters than this are junk: stray digits, icons, noise"),
    "min_score": (0.5, 0.0, 1.0, "Min score",
                  "Text blocks read with a lower recognition score (0..1) than this are junk"),
    "watermark_area": (1.0, 0.0, 10.0, "Watermark area, %",
                       "Text blocks at the image's top or bottom edge smaller than this % of the image are watermarks"),
    "max_text_area": (50.0, 1.0, 100.0, "Max text area, %",
                      "Posts whose text blocks (not junk or watermarks) cover more than this % of the image are not "
                      "used: usually a screenshot or a wall of text, with little picture left"),
}


def defaults() -> dict:
    return {k: s[0] for k, s in SPEC.items()}


def load() -> dict:
    cfg = defaults()
    try:
        saved = json.loads(FILE.read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    for k, v in saved.items() if isinstance(saved, dict) else ():
        try:
            cfg[k] = check(k, v)
        except ValueError:
            pass  # unknown or bad value in the file: the default stays
    return cfg


def save(values: dict) -> dict:
    """Change some settings; raises ValueError for an unknown setting or a bad value."""
    cfg = load()
    for k, v in values.items():
        cfg[k] = check(k, v)
    changed = {k: v for k, v in cfg.items() if v != SPEC[k][0]}  # defaults aren't pinned: new ones apply
    DATA_DIR.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(changed, indent=1) + "\n", "utf-8")
    return cfg


def check(name: str, value):
    if name not in SPEC:
        raise ValueError(f"Unknown setting {name!r}")
    default, lo, hi, label, _ = SPEC[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    if isinstance(default, int) and value != int(value):
        raise ValueError(f"{label} must be a whole number")
    if not lo <= value <= hi:
        raise ValueError(f"{label} must be from {lo} to {hi}")
    return type(default)(value)
