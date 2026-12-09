"""Telling failures to get an image apart: which pass with time (worth trying again) and which don't."""
import http.client
import unittest
import urllib.error
from unittest import mock

import imgutil


def http_error(code, url="https://vk/x.jpg"):
    e = urllib.error.HTTPError(url, code, "x", None, None)
    e.close()  # nothing to read from it
    return e


class ErrorKind(unittest.TestCase):
    def test_kinds(self):
        for e, kind in ((http_error(404), "not_found"), (http_error(410), "not_found"), (http_error(403), "refused"),
                        (http_error(400), "refused"), (http_error(500), "temporary"), (http_error(429), "temporary"),
                        (http_error(408), "temporary"), (TimeoutError("timed out"), "temporary"),
                        (urllib.error.URLError("reset"), "temporary"), (ConnectionResetError(), "temporary"),
                        (http.client.IncompleteRead(b""), "temporary"), (imgutil.NotAnImage("x"), "not_image"),
                        (RuntimeError("bug"), "other")):
            with self.subTest(e=e):
                self.assertEqual(imgutil.error_kind(e), kind)
                self.assertIn(kind, imgutil.ERROR_KINDS)

    def test_bad_bytes_are_not_an_image(self):
        with self.assertRaises(imgutil.NotAnImage):
            imgutil.decode(b"<html>not found</html>")
        with self.assertRaises(ValueError):  # what callers catch
            imgutil.extension(b"<html>")


class Download(unittest.TestCase):
    def attempts(self, error):
        with mock.patch("urllib.request.urlopen", side_effect=error) as urlopen, mock.patch("time.sleep"):
            with self.assertRaises(type(error)):
                imgutil.download("https://vk/x.jpg")
        return urlopen.call_count

    def test_404_is_not_tried_again(self):
        self.assertEqual(self.attempts(http_error(404)), 1)

    def test_timeouts_and_server_errors_are(self):
        self.assertEqual(self.attempts(TimeoutError("timed out")), 3)
        self.assertEqual(self.attempts(http_error(503)), 3)


if __name__ == "__main__":
    unittest.main()
