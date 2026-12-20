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
`--port N` (not for the poster) or `--no-browser` if needed.

| App | Port | What it does |
|---|---|---|
| collector  | 8765 | Fetches a group's wall (or a period of it) into a named dataset, and shows its posts |
| annotator  | 8766 | Downloads the images of posts with exactly one image and finds the text blocks on them (boxes right around the letters), for one or more datasets at a time, in a chosen order (newest, most liked, random etc.); shows the boxes and why posts aren't used; validation settings (max text blocks, max text area etc.) |
| combinator | 8767 | Bakes the usable posts of one or more datasets into one file (options: watermarks and noise, text block area, characters per text block, text blocks per post, duplicates, debug data); then takes a base post and one text donor per text block of it from that file, by hand or 🎲, and creates the meme (option: how much margin to cut out around the donors' text). Lists the baked files, to use, download or delete |
| poster     | 10889 | Makes random memes from the chosen datasets (with the combinator's options, separate for base posts and text donors) and posts them to the VK community: postponed, one every so often (optionally into the gaps left by deleted posts first), or right away; optionally with links to the original posts. What's to be posted waits in a queue, so more memes can be made meanwhile |

The order: collect → annotate → bake & combine, or post. A baked file is all a server needs to make memes: copy it from
`baked/` and read it with `bake.Bake` (`random_meme()`, `entry()`; see bake.py).

## Banning a base

A post whose picture is no good as a base can be blacklisted, by its link or by a meme made on it:

```
.venv\Scripts\python blacklist.py http://localhost:10889/output/20261220-101500--1_23.jpg
```

Neither the poster nor the combinator takes it as a base any more; its text is still used, as a donor.
The list is `data/base_blacklist.txt`, a post per line: delete the line to allow the post again.

## Posting to the VK community

The poster needs, once: the community's key in `secret/group_key.txt` (which rights: the top of `vk_post.py`), and
our VK mini app pointed at this PC, with a certificate (the top of `poster/app.py`). Photos are uploaded with another
key, which lasts 24 hours: opened in VK, the poster gets it by itself.

A single picture can be posted with `.venv\Scripts\python vk_post.py meme.jpg "text"` (`--postpone HOURS`).

## Data

```
data/<dataset>/meta.json, posts.json   collector       (datasets.py)
data/<dataset>/annotations.json        annotator       (annotations.py)
data/<dataset>/images/                 annotator: images of usable posts, if "keep images on disk" is on
                                       (else the pages and the combinator take them from VK)
data/base_blacklist.txt                posts never to be used as a base (blacklist.py)
data/settings.json                     validation settings changed in the annotator (settings.py)
baked/<key>.bake                       combinator: posts baked for making memes (bake.py); the key is a hash
                                       of the input, so the same input is baked once
output/                                memes from the combinator and the poster, each with a .json recipe (memes.py)
output/posts.jsonl                     what the poster posted, and when it's published
data/poster.json                       when the poster's next postponed post is due
data/poster_prefs.json                 the poster's settings that differ from the defaults (poster/prefs.py)
```

The module docstrings describe the formats. Scripts can use `datasets`, `annotations`, `settings`,
`bake` and `compose` directly.

## Tests

```
.venv\Scripts\python -m unittest
```
