"""Which text blocks of a post's image are watermarks: the name of a group or an author put on the picture.

Such a block is no good for memes: neither replaced on a base post nor taken from a donor. Baking leaves
them out (bake.py, the "skip_watermarks" option), and with them the posts that have no other text.

This goes by the text. The annotator's own "watermark" kind (annotations.block_kind) goes by size and
place: small text at the image's top or bottom edge; those blocks never get here.
"""

VERSION = 1  # raise it when is_watermark() changes: the bakes made with the old one aren't used any more


def is_watermark(block: dict, entry: dict) -> bool:
    """block: a text block of the entry (annotations.py); the entry has the image's size and other blocks."""
    return "@" in block["text"]
