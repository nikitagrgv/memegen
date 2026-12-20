"""Which text blocks of a post's image are watermarks: the name of a group or an author put on the picture; and which
are noise: the likes and dates of a screenshot.

Such a block is no good for memes: neither replaced on a base post nor taken from a donor. Baking leaves
them out (bake.py, the "skip_watermarks" option), and with them the posts that have no other text.

Both go by the text. The annotator's own "watermark" kind (annotations.block_kind) goes by size and
place: small text at the image's top or bottom edge; those blocks never get here. Neither do those with hardly any
letters, its "junk", like "4,3K".
"""
import re

VERSION = 2  # raise it when what's found here changes: the bakes made with the old one aren't used any more

# The text recognition mixes up letters that look the same: "ТГК:" may have a Latin T and K, or a Greek Γ
_ALIKE = str.maketrans("ткγ", "tkг")
MARKS = tuple(m.casefold().translate(_ALIKE) for m in ("@", "ТГ:", "ТГК:", "vk.ru", "vk.com"))

_LETTER = r"[^\W\d_]"
_NOISE = re.compile(rf"(?=.*\d)(?:[\d\s.,]|(?<!{_LETTER}){_LETTER}(?!{_LETTER}))+", re.DOTALL)


def is_watermark(block: dict, entry: dict) -> bool:
    """block: a text block of the entry (annotations.py); the entry has the image's size and other blocks."""
    text = block["text"].casefold().translate(_ALIKE)
    return any(m in text for m in MARKS)


def is_noise(block: dict) -> bool:
    """Nothing but numbers, commas, dots and single letters, like "54 4,4K 51,2K" or "1 д.". Without any number
    it's no noise: "R.I.P", or a word written with spaces or downwards."""
    return _NOISE.fullmatch(block["text"]) is not None
