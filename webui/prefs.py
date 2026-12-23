"""What an app's page is set to, kept between runs in data/<file>. Here and not in the browser: a page may have several
addresses, and a browser keeps what it saves for each of them apart.

    PREFS = Prefs("my_prefs.json", {"group": {"name": (default, min, max, label, help)}}, {"unticked": ([], check_names)})
    p = PREFS.load()    # {"group": {"name": ...}, "unticked": [...]}

The settings are in groups, described as bake.OPTIONS are; extras are those that aren't numbers or on/off: name →
(default, check), where check(value) returns the value to keep or raises ValueError.
"""
from __future__ import annotations

import copy
import json

import bake
import datasets
import imgutil


class Prefs:
    def __init__(self, file: str, spec: dict, extras: dict):
        self.name, self.spec, self.extras = file, spec, extras

    @property
    def file(self):
        return datasets.DATA_DIR / self.name

    def load(self) -> dict:
        try:
            saved = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        out = {group: {k: s[0] for k, s in spec.items()} for group, spec in self.spec.items()}
        for group, spec in self.spec.items():
            values = saved.get(group)
            for k, v in values.items() if isinstance(values, dict) else ():
                try:
                    out[group][k] = bake.check_value(spec, k, v)
                except ValueError:
                    pass  # unknown or bad value in the file: the default stays
        for name, (default, check) in self.extras.items():
            try:
                out[name] = check(saved[name])
            except (KeyError, ValueError):
                out[name] = copy.copy(default)
        return out

    def save(self, values: dict) -> dict:
        """Keep these, as load() gives them, in place of what was kept; what isn't given becomes the default.
        ValueError for anything unknown or bad: then nothing is saved."""
        if not isinstance(values, dict) or not set(values) <= {*self.spec, *self.extras}:
            raise ValueError(f"The settings are {', '.join([*self.spec, *self.extras])}")
        # defaults aren't pinned: new ones apply
        extras = {name: check(values.get(name, default)) for name, (default, check) in self.extras.items()}
        changed = {name: v for name, v in extras.items() if v != self.extras[name][0]}
        for group, spec in self.spec.items():
            given = values.get(group, {})
            if not isinstance(given, dict):
                raise ValueError(f"{group} must have settings by name")
            checked = {k: bake.check_value(spec, k, v) for k, v in given.items()}
            changed[group] = {k: v for k, v in checked.items() if v != spec[k][0]}
        datasets.DATA_DIR.mkdir(exist_ok=True)
        imgutil.write_bytes(self.file, (json.dumps(changed, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        return self.load()


def check_unticked(names) -> list[str]:
    """Datasets are kept as those not ticked, so new ones start ticked."""
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("unticked must be a list of datasets")
    return names
