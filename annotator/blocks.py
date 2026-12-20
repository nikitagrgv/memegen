"""Grouping text lines into text blocks.

The detector finds text *lines*. A caption written in several lines must be one block, since a meme
replaces it as a whole, so lines are merged when they look like one paragraph (similar letter size,
overlapping horizontally, a small vertical gap) or like pieces of one line (side by side, a small gap).
Merging is transitive: a paragraph of any number of lines becomes one block.
Tuned on real memes, see tests/test_blocks.py, with the detector's own boxes: they're fitted to the letters
(tighten.py) after the grouping, as "все" would then be a much lower line than "Трёх".
"""
from statistics import mean

MAX_HEIGHT_RATIO = 1.6  # lines of one block have similar letter height
MAX_LINE_GAP = 0.6      # vertical gap between the lines of a paragraph, in line heights
MAX_WORD_GAP = 1.2      # horizontal gap between pieces of one line, in line heights


def same_block(a: list, b: list) -> bool:
    """Are two line boxes [x0, y0, x1, y1] parts of one text block?"""
    ha, hb = a[3] - a[1], b[3] - b[1]
    h = min(ha, hb)
    if h <= 0 or max(ha, hb) > MAX_HEIGHT_RATIO * h:
        return False
    v_gap = max(a[1], b[1]) - min(a[3], b[3])  # negative when they overlap vertically
    h_gap = max(a[0], b[0]) - min(a[2], b[2])  # negative when they overlap horizontally
    if h_gap < 0 and v_gap <= MAX_LINE_GAP * h:
        return True  # lines of one paragraph
    return v_gap < -0.5 * h and h_gap <= MAX_WORD_GAP * h  # pieces of one line


def group_lines(lines: list[dict]) -> list[dict]:
    """lines: [{"box": [x0, y0, x1, y1], "text", "score"}] → blocks, top to bottom:
    [{"box": union of its lines, "lines": [line indices, reading order], "text", "score": mean}]"""
    parent = list(range(len(lines)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if same_block(lines[i]["box"], lines[j]["box"]):
                parent[root(i)] = root(j)

    groups: dict[int, list[int]] = {}
    for i in range(len(lines)):
        groups.setdefault(root(i), []).append(i)

    blocks = []
    for ids in groups.values():
        rows = _rows(lines, ids)
        blocks.append({
            "box": _union([lines[i]["box"] for i in ids]),
            "lines": [i for row in rows for i in row],
            "text": "\n".join(" ".join(t for i in row if (t := lines[i].get("text", ""))) for row in rows).strip(),
            "score": round(mean(lines[i].get("score", 0.0) for i in ids), 3),
        })
    return sorted(blocks, key=lambda b: (b["box"][1], b["box"][0]))


def fit(blocks: list[dict], lines: list[dict]) -> None:
    """Set the blocks' boxes to the union of their lines' boxes again, after those have changed, and sort
    the blocks by them."""
    for b in blocks:
        b["box"] = _union([lines[i]["box"] for i in b["lines"]])
    blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))


def _union(boxes: list) -> list:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _rows(lines: list[dict], ids: list[int]) -> list[list[int]]:
    """The block's lines in reading order: rows top to bottom, pieces of a row left to right."""
    rows: list[list[int]] = []
    for i in sorted(ids, key=lambda i: lines[i]["box"][1]):
        b = lines[i]["box"]
        last = lines[rows[-1][0]]["box"] if rows else None
        if last and min(b[3], last[3]) - max(b[1], last[1]) > 0.5 * min(b[3] - b[1], last[3] - last[1]):
            rows[-1].append(i)  # overlaps the row above by more than half a line: same row
        else:
            rows.append([i])
    return [sorted(r, key=lambda i: lines[i]["box"][0]) for r in rows]
