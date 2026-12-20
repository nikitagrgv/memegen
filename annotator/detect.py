"""Finding text on an image: where it is (boxes) and what it says.

RapidOCR (PP-OCR models on onnxruntime) finds the text lines with its bundled detector, and reads them
with its East-Slavic recognizer (the bundled recognizer can't read Cyrillic). Every detected line is
kept, even one read as nothing (RapidOCR's own pipeline drops those); validation decides later
(annotations.check). blocks.group_lines() then joins the lines of each caption into one block, and at last
the boxes are fitted to the letters, with no margin (tighten.py).
"""
import hashlib
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

import numpy as np

from annotator.blocks import fit, group_lines
from annotator.tighten import tighten

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
REC_MODEL = {
    "file": "eslav_PP-OCRv5_rec_mobile.onnx",
    "url": "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/eslav_PP-OCRv5_rec_mobile.onnx",
    "sha256": "08705d6721849b1347d26187f15a5e362c431963a2a62bfff4feac578c489aab",
}
INFO = {"det": "rapidocr PP-OCRv6_det_small (bundled)", "rec": REC_MODEL["file"]}
MIN_LINE_PX = 6  # thinner "lines" are noise


def model_path() -> Path:
    return MODELS_DIR / REC_MODEL["file"]


def ensure_model(status=None) -> Path:
    """The recognition model, downloaded into models/ on first use and checked against its SHA-256."""
    path = model_path()
    if path.is_file():
        return path
    if status:
        status("Downloading the text recognition model (8 MB, only once)…")
    MODELS_DIR.mkdir(exist_ok=True)
    url, tmp = REC_MODEL["url"], path.with_name(path.name + ".part")
    try:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "memebot"})
            with urllib.request.urlopen(req, timeout=120) as r:
                tmp.write_bytes(r.read())
        except OSError:
            # Some networks reset Python's TLS connection to ModelScope while curl's gets through.
            curl = shutil.which("curl")
            if not curl:
                raise
            done = subprocess.run([curl, "-sSfL", "--max-time", "600", "-o", str(tmp), url], capture_output=True, text=True)
            if done.returncode:
                raise RuntimeError(f"Couldn't download {url}: {done.stderr.strip()}. "
                                   f"Download it by hand into {MODELS_DIR}") from None
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != REC_MODEL["sha256"]:
            raise RuntimeError(f"The downloaded {REC_MODEL['file']} is damaged (checksum mismatch)")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


class Detector:
    """Works on one image at a time: to detect in parallel, give each thread its own (see process.py)."""

    def __init__(self, status=None, threads: int | None = None):
        """threads: CPU threads it uses for one image; None: ONNX Runtime's default, one per core."""
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        from rapidocr.utils.process_img import get_rotate_crop_image

        self._crop = get_rotate_crop_image
        self.engine = RapidOCR(params={
            "Global.log_level": "error",  # not a warning for every image without text
            "Global.use_cls": False,  # meme text is never upside down: the classifier only adds mistakes
            "Rec.lang_type": LangRec.ESLAV,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.model_path": str(ensure_model(status)),
            **({"EngineConfig.onnxruntime.intra_op_num_threads": threads} if threads else {}),
        })

    def __call__(self, img: np.ndarray) -> dict:
        """BGR image → {"lines": [...], "blocks": [...], "fitted": True}, as in annotations.py."""
        h, w = img.shape[:2]
        det = self.engine(img, use_det=True, use_cls=False, use_rec=False)
        lines, crops = [], []
        for quad in [] if getattr(det, "boxes", None) is None else det.boxes:
            quad = np.asarray(quad, np.float32)
            x0, y0 = np.floor(quad.min(0)).astype(int)
            x1, y1 = np.ceil(quad.max(0)).astype(int)
            box = [max(0, int(x0)), max(0, int(y0)), min(w, int(x1)), min(h, int(y1))]
            if box[2] - box[0] < MIN_LINE_PX or box[3] - box[1] < MIN_LINE_PX:
                continue
            lines.append({"box": box, "text": "", "score": 0.0})
            crops.append(self._crop(img, quad.copy()))
        if crops:
            rec = self.engine.recognize_txt(crops)
            for line, text, score in zip(lines, rec.txts, rec.scores):
                line["text"], line["score"] = text.strip(), round(float(score), 3)
        return fit_boxes(img, {"lines": lines, "blocks": group_lines(lines)})


def fit_boxes(img: np.ndarray, found: dict) -> dict:
    """{"lines", "blocks"} with the detector's loose boxes → the same with boxes fitted to the letters."""
    lines = [{**line, "box": tighten(img, line["box"])} for line in found["lines"]]
    blocks = [dict(b) for b in found["blocks"]]
    fit(blocks, lines)
    return {**found, "lines": lines, "blocks": blocks, "fitted": True}
