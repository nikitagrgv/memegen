"""Post pictures to the VK community's wall, as the community, in two steps with two keys:

    photo = vk_post.upload_photo(Path("meme.jpg").read_bytes())   # user key   → "photo<owner>_<id>"
    url = vk_post.post(photo, "text")                             # group key  → https://vk.ru/wall-<group>_<post>

or both at once: python vk_post.py meme.jpg ["text"] [--postpone HOURS]

The keys, in secret/:
    group_key.txt     the community's, doesn't expire. In the community: Управление → Работа с API → Ключи
                      доступа → Создать ключ, with the right "wall"
    user_token.json   a community admin's, with the right "photos", for 24 hours: the poster app gets it

Why two (tested 2026-12-20): a community key posts (though the docs list only user keys for wall.post), but
can't upload wall photos: photos.getWallUploadServer is error 27. A photo uploaded for messages is silently
dropped from the post, and a picture uploaded as a document is shown as a file's name. User keys with
"photos" come only from a mini app: VK ID and the old login link don't give that right to new apps.
A community key also can't edit, delete or read posts (error 27); wall.get works with the service token.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import imgutil
import vk_client

GROUP_ID = 244373391  # vk.ru/spammemes
SECRET = Path(__file__).parent / "secret"
GROUP_KEY_FILE = SECRET / "group_key.txt"
USER_KEY_FILE = SECRET / "user_token.json"

CTYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
UPLOAD_ATTEMPTS = 5


def group_client() -> vk_client.VK:
    try:
        key = GROUP_KEY_FILE.read_text("utf-8-sig").strip()  # Notepad may start the file with a BOM
    except FileNotFoundError:
        key = ""
    if not key:
        raise vk_client.VKError(None, f"No community key in {GROUP_KEY_FILE}: see the top of vk_post.py")
    return vk_client.VK(key)


def user_key() -> dict | None:
    """The saved user key {"access_token", "expires" (unix time, 0 = never), "scope"}; None if there's none
    or it has expired."""
    try:
        key = json.loads(USER_KEY_FILE.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return key if not key["expires"] or key["expires"] > time.time() else None


def user_client() -> vk_client.VK:
    key = user_key()
    if not key:
        raise vk_client.VKError(None, "No valid key for uploading photos (it lasts 24 hours): open the poster app in VK")
    return vk_client.VK(key["access_token"])


def _send(url: str, data: bytes, ext: str) -> dict:
    """POST the photo to a VK upload server as multipart form data → the server's JSON answer."""
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"meme{ext}\"\r\n"
            f"Content-Type: {CTYPES[ext]}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def upload_photo(image: bytes, vk: vk_client.VK | None = None) -> str:
    """Upload an image (jpg/png bytes) for the community's wall → its attachment id, "photo<owner>_<id>".
    Some upload servers are broken and answer every file with an error or an empty "photo" while others
    take it: then another one is asked for."""
    vk, ext = vk or user_client(), imgutil.extension(image)
    for attempt in range(UPLOAD_ATTEMPTS):
        try:
            up = _send(vk.call("photos.getWallUploadServer", group_id=GROUP_ID)["upload_url"], image, ext)
        except (OSError, ValueError) as e:  # HTTP errors, network, not JSON
            up = {"error": f"{type(e).__name__}: {e}"}
        if up.get("photo") and up["photo"] != "[]":
            break
        if attempt == UPLOAD_ATTEMPTS - 1:
            raise vk_client.VKError(None, f"VK didn't take the image {UPLOAD_ATTEMPTS} times, the last time: {up}")
        time.sleep(1)
    p = vk.call("photos.saveWallPhoto", group_id=GROUP_ID, photo=up["photo"], server=up["server"], hash=up["hash"])[0]
    return f"photo{p['owner_id']}_{p['id']}"


def post(photo: str, text: str = "", publish_at: int | None = None, vk: vk_client.VK | None = None) -> str:
    """Post an uploaded photo with the text on the community's wall → the post's address.
    publish_at: a unix time to publish it then (a postponed post, seen only by the admins until then; once
    it's published, VK gives it another number, so the address returned here stops working)."""
    # guid: if the answer gets lost and the call is repeated, VK doesn't make a second post
    params = {"owner_id": -GROUP_ID, "from_group": 1, "attachments": photo, "guid": uuid.uuid4().hex}
    if text:
        params["message"] = text
    if publish_at:
        params["publish_date"] = publish_at
    return f"https://vk.ru/wall-{GROUP_ID}_{(vk or group_client()).call('wall.post', **params)['post_id']}"


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="python vk_post.py", description="Post a picture to the community wall")
    ap.add_argument("image", type=Path)
    ap.add_argument("text", nargs="?", default="")
    ap.add_argument("--postpone", type=float, metavar="HOURS", help="publish in this many hours (a postponed post)")
    args = ap.parse_args()
    try:
        url = post(upload_photo(args.image.read_bytes()), args.text,
                   int(time.time() + args.postpone * 3600) if args.postpone else None)
    except vk_client.VKError as e:
        raise SystemExit(str(e)) from None
    print(("Postponed: " if args.postpone else "Posted: ") + url)


if __name__ == "__main__":
    main()
