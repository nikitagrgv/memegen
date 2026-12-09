# memebot

Makes memes out of VK posts: the text blocks of one post's image are covered with text blocks cut out
of other posts' images.

## Setup

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt      (Linux/macOS: .venv/bin/pip)
```

Put the VK service token into `secret/service_token`. The text recognition model (8 MB) is
downloaded into `models/` on the annotator's first run.

## Apps

Each is a local web page; start it with its `run_*.bat` / `run_*.sh` (or `python -m <app>`), add
`--port N` or `--no-browser` if needed.

| App | Port | What it does |
|---|---|---|
| collector  | 8765 | Fetches a group's wall (or a period of it) into a named dataset, and shows its posts |
| annotator  | 8766 | Downloads the images of posts with exactly one image and finds the text blocks on them, for one or more datasets at a time; shows the boxes and why posts aren't used; validation settings (max text blocks, max text area etc.) |
| combinator | 8767 | Takes a base post and one text donor per text block of it, from one or more datasets, by hand or 🎲, and creates the meme |

The order: collect → annotate → combine.

## Data

```
data/<dataset>/meta.json, posts.json   collector       (datasets.py)
data/<dataset>/annotations.json        annotator       (annotations.py)
data/<dataset>/images/                 annotator: images of usable posts, if "keep images on disk" is on
                                       (else the pages and the combinator take them from VK)
data/settings.json                     validation settings changed in the annotator (settings.py)
output/                                memes from the combinator, each with a .json recipe
```

The module docstrings describe the formats. Scripts can use `datasets`, `annotations`, `settings`
and `compose` directly.

## Tests

```
.venv\Scripts\python -m unittest
```
