"""Poster: makes random memes and posts them to the VK community, postponed or right away.

    python -m poster                  → starts it and opens it in the browser
    python -m poster --no-browser

It runs on this PC at https://localhost:10888 and http://localhost:10889, and is also the page of our VK mini
app (vk.com/app54895478): inside VK it gets the key for uploading photos by itself. The key lasts 24 hours
and is saved to secret/user_token.json, so until then the page works outside VK too; the browser is opened
on whichever is needed. The key is never shown or printed. Why it takes a mini app: see vk_post.py.

The VK app's settings (dev.vk.com → Настройки → Размещение → Десктопная версия сайта → Режим разработки) have
one of the two addresses: only the app's admins get it, and it works while this runs. The browser warns about
the https one's self-signed certificate: open the address itself once and accept it, as VK's frame can't ask.
The certificate, secret/localhost.pem, is made with (Git Bash, in the project's folder):
    OPENSSL_CONF=$(cygpath -m /mingw64/etc/ssl/openssl.cnf) MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 \
        -nodes -days 825 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
        -keyout secret/key.tmp -out secret/cert.tmp &&
        cat secret/key.tmp secret/cert.tmp > secret/localhost.pem && rm secret/key.tmp secret/cert.tmp

The posting itself is in process.py, the page's settings in prefs.py.
"""
import argparse
import json
import ssl
import sys
import threading
import time
import webbrowser
from pathlib import Path

import bake
import imgutil
import memes
import vk_client
import vk_post
from poster import prefs, process
from webui.ban import BanHandler
from webui.server import Server

CERT_FILE = vk_post.SECRET / "localhost.pem"
APP_ID = 54895478
HTTPS_PORT, HTTP_PORT = 10888, 10889
# One at a time of each, whatever the number of tabs: memes can be made while others are being posted
MAKING, POSTING = threading.Lock(), threading.Lock()


class PosterServer(Server):
    _hinted = False

    def handle_error(self, request, client_address):
        """A browser drops the connection when it meets the self-signed certificate, even one it was told to
        accept: nothing to worry about, so a hint (once) and no traceback."""
        if not isinstance(sys.exception(), ssl.SSLError):
            return super().handle_error(request, client_address)
        if not self._hinted:
            self._hinted = True
            print(f"The browser didn't like the page's own certificate. That's fine if the page shows in VK; if it stays "
                  f"blank there, open https://localhost:{HTTPS_PORT}/ and accept the certificate.", flush=True)


class Handler(BanHandler):
    static_dir = Path(__file__).parent / "static"

    def end_headers(self):
        # A click here posts to the community, so only VK may show this page inside its own.
        self.send_header("Content-Security-Policy",
                         "frame-ancestors 'self' https://vk.com https://*.vk.com https://vk.ru https://*.vk.ru")
        super().end_headers()

    def get(self, path, query):
        if path == "/api/state":
            return self.send_json(200, {"spec": {group: bake.options_spec(s) for group, s in prefs.SPEC.items()},
                                        "prefs": prefs.load(), "key": key_state(), "app_id": APP_ID,
                                        "group_id": vk_post.GROUP_ID, "next_start": process.next_start(),
                                        "last_post": process.last_post})
        if path == "/api/last_postponed":
            try:
                return self.send_json(200, {"at": process.last_postponed()})
            except vk_client.VKError as e:
                return self.send_json(502, {"error": str(e)})
        if path == "/api/gaps":
            try:
                return self.send_json(200, {"gaps": process.gaps(process.check_plan({"period": int(query.get("period", ""))}).period)})
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            except vk_client.VKError as e:
                return self.send_json(502, {"error": str(e)})
        if path == "/api/memes":  # ?count, &before=<file>, &unposted=1
            try:
                return self.send_json(200, process.saved(int(query.get("count", 60)), query.get("before"),
                                                         "unposted" if query.get("unposted") == "1" else "all"))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        if path.startswith("/output/"):
            file = memes.served_image(path)
            return file is not None and self.send_file(file, cache=True)
        return False

    def post(self, path, body):
        if path == "/api/token":
            try:
                return self.send_json(200, save_token(body))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        if path == "/api/prefs":
            try:
                return self.send_json(200, prefs.save(body))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
        if path == "/api/make":
            return self.stream(self._make, body)
        if path == "/api/post":  # {"file": a meme in output/, "plan": see process.check_plan()}
            try:
                with POSTING:
                    return self.send_json(200, process.post(body.get("file"), process.check_plan(body.get("plan") or {})))
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            except vk_client.VKError as e:
                return self.send_json(502, {"error": str(e)})
        return False

    def _make(self, req: dict) -> None:
        """{"names": [datasets], "base": {bake options for base posts}, "donors": {bake options for text donors},
        "margin": {compose.MARGIN}, "count"} → "status" and "meme" lines, then "result" or "error"."""
        if not MAKING.acquire(blocking=False):
            return self.emit(type="error", message="Already making memes (in another tab?)")
        try:
            n = process.make(req.get("names"), req.get("base"), req.get("donors"), req.get("margin"), req.get("count"),
                             status=lambda text: self.emit(type="status", text=text),
                             done=lambda **meme: self.emit(type="meme", **meme))
            self.emit(type="result", memes=n)
        except (ValueError, FileNotFoundError) as e:
            self.emit(type="error", message=str(e))
        finally:
            MAKING.release()


def key_state() -> dict:
    """{"valid", "expires": unix time or 0}: what the page may know about the key."""
    key = vk_post.user_key()
    return {"valid": key is not None, "expires": key["expires"] if key else 0}


def save_token(data: dict) -> dict:
    """Try the key VK gave the page (asking VK for an address to upload a photo to) and save it if it works
    → {"error": VK's answer if it doesn't, or None, "key": key_state()}."""
    token, expires, scope = data.get("access_token"), data.get("expires") or 0, data.get("scope") or ""
    if not isinstance(token, str) or not token or not isinstance(expires, int) or not isinstance(scope, str):
        raise ValueError("Not a VK key")
    try:
        vk_client.VK(token).call("photos.getWallUploadServer", group_id=vk_post.GROUP_ID)
    except vk_client.VKError as e:
        print(f"VK gave a key that can't upload photos: {e}")
        return {"error": str(e), "key": key_state()}
    imgutil.write_bytes(vk_post.USER_KEY_FILE, json.dumps({"access_token": token, "expires": expires, "scope": scope}).encode())
    print("Got a key for uploading photos, valid until "
          + (time.strftime("%Y-%m-%d %H:%M", time.localtime(expires)) if expires else "it's revoked"))
    return {"error": None, "key": key_state()}


def main() -> None:
    sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character
    ap = argparse.ArgumentParser(prog="python -m poster")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if not CERT_FILE.is_file():
        raise SystemExit(f"No certificate {CERT_FILE}: see the top of poster/app.py for how to make it")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(CERT_FILE)
    try:  # these very ports: the VK app's settings have the address
        secure, plain = PosterServer(("127.0.0.1", HTTPS_PORT), Handler), PosterServer(("127.0.0.1", HTTP_PORT), Handler)
    except OSError as e:
        raise SystemExit(f"Can't use the ports {HTTPS_PORT} and {HTTP_PORT}: is the poster running already? ({e})") from None
    # the handshake is left to each request's thread, so a stalled one doesn't hold up the others
    secure.socket = tls.wrap_socket(secure.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=plain.serve_forever, daemon=True).start()
    here, in_vk = f"http://localhost:{HTTP_PORT}/", f"https://vk.com/app{APP_ID}"
    print(f"Memebot poster: {here}   (Ctrl+C to stop)\nIn VK, to get a new key for uploading photos: {in_vk}", flush=True)
    if not args.no_browser:
        key = vk_post.user_key()
        fresh = key and (not key["expires"] or key["expires"] > time.time() + 3600)
        threading.Timer(0.5, webbrowser.open, [here if fresh else in_vk]).start()
    try:
        secure.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
