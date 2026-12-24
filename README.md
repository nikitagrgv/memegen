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
| poster     | 10889 | Makes random memes from the chosen datasets (with the combinator's options, separate for base posts and text donors) and posts them to the VK community: postponed, one every so often (optionally into the gaps left by deleted posts first), or right away; optionally with links to the original posts. What's to be posted waits in a queue, so more memes can be made meanwhile. Memes made before (in any of the apps) can be looked through and posted too: with “Choose existing…”, say after the page was closed too early |
| shorts     | 8768 | Makes vertical videos (TikTok, Shorts, Reels) of memes, new or made before: a text on top, each meme with a funny sound and a transition, random or chosen. Of the memes made before, it can show only those posted to the VK community, with the postponed ones or without. Fetches the sounds from web pages and keeps them; gets fresh ones when asked |
| blacklister | 8769 | Bans posts that are no good for memes, as a base and as a text donor apart, and allows them again. Shows the banned ones, and finds others by the text on the picture, by a link, or by a meme made of them |

The order: collect → annotate → bake & combine, or post, or make shorts. A baked file is all a server needs to make memes: copy it from
`baked/` and read it with `bake.Bake` (`random_meme()`, `entry()`; see bake.py).

## Banning posts

A post that's no good for memes can be banned as a base, as a text donor, or as both: these are two separate lists. One banned
only as a base still gives away its text. No app uses it as what it's banned as from the next meme on. Memes already
made of it stay in `output/` until you delete them: the blacklister has a button for that, which shows them first.

In the blacklister, find the post and tick what it's never to be used as: by the text on its picture (choose “all posts”), by its
link, or by a meme made of it (its address, or “Choose a meme…”), which shows the base and the donors. The banned posts are what it
shows at first, so one banned as a base can be found there and banned as a donor too. The same picture in another post isn't
banned with it: if there are posts with the same text, the card has a button to see them.

The combinator, the poster and the shorts have a button for it too, 🚫 at a meme: it shows the posts the meme is made of, with the
same ticks. Memes of the banned posts are then taken off the poster's page and its queue (which waits while the window is open),
or out of the video; the combinator takes other posts instead of those in use.

Or without the apps:

```
.venv\Scripts\python blacklist.py http://localhost:10889/output/20261220-101500--1_23.jpg     (its base; --donor, --remove)
```

The lists are `data/base_blacklist.txt` and `data/donor_blacklist.txt`, a post per line, and can be edited by hand.

## Posting to the VK community

The poster needs, once: the community's key in `secret/group_key.txt` (which rights: the top of `vk_post.py`), and
our VK mini app pointed at this PC, with a certificate (the top of `poster/app.py`). Photos are uploaded with another
key, which lasts 24 hours: opened in VK, the poster gets it by itself.

A single picture can be posted with `.venv\Scripts\python vk_post.py meme.jpg "text"` (`--postpone HOURS`).

## Shorts

The videos are 1080×1920 MP4 (H.264, AAC), in `output/shorts/`. ffmpeg comes with the Python packages. The transitions and their
whooshes are drawn and synthesized by the app itself (`shorts/effects/`, `shorts/sfx.py`), so there's nothing to download; a
new one is a function of a few lines.

The sounds come from the pages listed in the app, by default the most popular ones of all time on
myinstants.com, for the US and Russia. soundinstants.com only lets browsers in, so
the app can't fetch from it: download the sounds you like there by hand and put them into `sounds/own/`. Any audio files work.

What the new memes are made of (datasets, base, donors) is as set in the poster, until it's changed in the shorts app.

## Data

```
data/<dataset>/meta.json, posts.json   collector       (datasets.py)
data/<dataset>/annotations.json        annotator       (annotations.py)
data/<dataset>/images/                 annotator: images of usable posts, if "keep images on disk" is on
                                       (else the pages and the combinator take them from VK)
data/base_blacklist.txt                posts never to be used as a base (blacklist.py)
data/donor_blacklist.txt               posts never to be used as a text donor
data/settings.json                     validation settings changed in the annotator (settings.py)
baked/<key>.bake                       combinator: posts baked for making memes (bake.py); the key is a hash
                                       of the input, so the same input is baked once
output/                                memes from the combinator and the poster, each with a .json recipe (memes.py)
output/posts.jsonl                     what the poster posted, and when it's published
data/poster.json                       when the poster's next postponed post is due
data/poster_prefs.json                 the poster's settings that differ from the defaults (poster/prefs.py)
data/shorts_prefs.json                 the same for the shorts (shorts/prefs.py)
output/shorts/                         videos, each with a .json: what's in it (shorts/render.py)
sounds/index.json, files/              the sounds fetched for the shorts (shorts/sounds.py); delete to start over
sounds/own/                            your own sounds for them
```

The module docstrings describe the formats. Scripts can use `datasets`, `annotations`, `settings`,
`bake` and `compose` directly.

## Tests

```
.venv\Scripts\python -m unittest
```
