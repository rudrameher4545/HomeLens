"""Offline place hints, face expressions and MobileCLIP scene embeddings."""
from __future__ import annotations

import gzip
import heapq
import json
import logging
import platform
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import ftfy
import numpy as np
import regex
from PIL import Image, ImageOps
from sqlalchemy import text

from . import imaging
from .queries import Filters, build_where
from .safety import safe_join
from .scanner import ScanAborted

ASSETS = Path(__file__).with_name("assets")
PHOTO_ROWS = """
    FROM images i JOIN folders fo ON fo.id=i.folder_id
    WHERE i.status='ok' AND i.media_kind='image' AND i.missing_since IS NULL AND i.trashed_at IS NULL
      AND fo.status='online' AND fo.enabled=1
"""
GEO = "i.latitude BETWEEN -90 AND 90 AND i.longitude BETWEEN -180 AND 180"
SCENE_PENDING = """
    i.sha256 IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM scene_embeddings se WHERE se.image_id=i.id AND se.sha256=i.sha256
    )
"""
EXPRESSIONS_PENDING = "EXISTS (SELECT 1 FROM faces f WHERE f.image_id=i.id AND f.smile IS NULL)"
log = logging.getLogger(__name__)


class ClipTokenizer:
    """OpenAI CLIP byte-pair tokenizer, specialized to MobileCLIP's 77-token input."""

    def __init__(self, path: Path):
        original = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
        remaining = [n for n in range(256) if n not in original]
        symbols = [chr(n) for n in original] + [chr(256 + n) for n in range(len(remaining))]
        self.byte_chars = dict(zip(original + remaining, symbols))
        with gzip.open(path, "rt", encoding="utf-8") as source:
            merges = [tuple(line.split()) for line in source.read().splitlines()[1:48895]]
        self.ranks = {pair: n for n, pair in enumerate(merges)}
        vocabulary = symbols + [s + "</w>" for s in symbols] + ["".join(pair) for pair in merges]
        self.ids = {s: i for i, s in enumerate(vocabulary)}
        self.pattern = regex.compile(r"'s|'t|'re|'ve|'m|'ll|'d|\p{L}+|\p{N}|[^\s\p{L}\p{N}]+")

    def encode(self, value: str) -> np.ndarray:
        ids = [49406]
        for token in self.pattern.findall(ftfy.fix_text(value).lower()):
            word = [self.byte_chars[b] for b in token.encode()]
            word[-1] += "</w>"
            while len(word) > 1:
                pairs = zip(word, word[1:])
                pair = min(pairs, key=lambda p: self.ranks.get(p, float("inf")))
                if pair not in self.ranks:
                    break
                merged = []
                i = 0
                while i < len(word):
                    if tuple(word[i:i + 2]) == pair:
                        merged.append("".join(pair))
                        i += 2
                    else:
                        merged.append(word[i])
                        i += 1
                word = merged
            ids.extend(self.ids[s] for s in word)
            if len(ids) >= 76:
                break
        tokens = np.zeros((1, 77), dtype=np.int32)
        ids = ids[:76] + [49407]
        tokens[0, :len(ids)] = ids
        return tokens


class MobileClip:
    def __init__(self, models: Path):
        self.root = models / "mobileclip-s0"
        self._image = None
        self._text = None
        self._tokenizer = None
        self._text_lock = Lock()

    def available(self) -> bool:
        return platform.system() == "Darwin" and platform.machine() == "arm64" and all(
            (self.root / p).is_file() for p in (
                "bpe.gz", *(f"mobileclip_s0_{k}.mlpackage/Data/com.apple.CoreML/weights/weight.bin"
                            for k in ("image", "text")),
            )
        )

    def _load(self, kind: str):
        from coremltools.models import MLModel
        return MLModel(str(self.root / f"mobileclip_s0_{kind}.mlpackage"))

    def load_image(self):
        if self._image is None:
            self._image = self._load("image")

    @staticmethod
    def _predict(model, **inputs) -> np.ndarray:
        v = np.asarray(model.predict(inputs)["final_emb_1"], dtype=np.float32).reshape(512)
        norm = np.linalg.norm(v)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("Invalid MobileCLIP embedding")
        return v / norm

    def image(self, img: Image.Image) -> np.ndarray:
        self.load_image()
        return self._predict(self._image, image=ImageOps.fit(img, (256, 256), Image.Resampling.BICUBIC))

    def query(self, query: str) -> np.ndarray:
        with self._text_lock:
            if self._text is None:
                self._tokenizer = ClipTokenizer(self.root / "bpe.gz")
                self._text = self._load("text")
            return self._predict(self._text, text=self._tokenizer.encode(f"a photo of {query}"))


def rank_scenes(db, vector: np.ndarray, limit: int = 120) -> list[int]:
    conditions, params = build_where(Filters(kind="image"))
    ranked = []
    with db.engine.connect() as conn:
        rows = conn.execute(text(f"""SELECT se.image_id, se.vector FROM scene_embeddings se JOIN images i
              ON i.id=se.image_id AND i.sha256=se.sha256
              WHERE se.vector IS NOT NULL AND {' AND '.join(conditions)}"""), params)
        for batch in rows.partitions(1024):
            matrix = np.frombuffer(b"".join(row.vector for row in batch), dtype="<f2").reshape(-1, 512)
            scores = np.einsum("ij,j->i", matrix, vector, dtype=np.float32)
            # shortcut: a conservative raw cosine floor, recalibrate with labeled scene queries if the model changes.
            candidates = [(float(score), row.image_id) for score, row in zip(scores, batch) if score >= 0.15]
            ranked = heapq.nlargest(limit, ranked + candidates)
    return [id_ for _, id_ in ranked]


@lru_cache(maxsize=1)
def _cities():
    with gzip.open(ASSETS / "cities.json.gz", "rt", encoding="utf-8") as src:
        rows = json.load(src)
    degrees = np.array([row[:2] for row in rows])
    lat, lon = np.deg2rad(degrees).T
    xyz = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    return degrees[:, 0], xyz, [row[2] for row in rows]


def nearby_place(latitude: float, longitude: float) -> str:
    """Nearest GeoNames city within roughly 75 km, used as an approximate place label."""
    lats, coords, names = _cities()
    start, end = np.searchsorted(lats, [latitude - 0.675, latitude + 0.675])
    if start == end:
        return ""
    lat, lon = np.deg2rad([latitude, longitude])
    point = [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]
    cosine = coords[start:end] @ point
    best = int(np.argmax(cosine))
    return "|".join(names[start + best]) if cosine[best] >= np.cos(np.deg2rad(0.675)) else ""


def _is_smiling(gray, face, scale: float, cascade) -> int:
    x1, y1, x2, y2 = [round(face[k] * scale) for k in ("x1", "y1", "x2", "y2")]
    y1 += round((y2 - y1) * 0.45)
    mouth = gray[max(0, y1):y2, max(0, x1):x2]
    if mouth.size == 0 or min(mouth.shape) < 11:
        return 0
    mouth = cv2.resize(mouth, (128, max(16, round(128 * mouth.shape[0] / mouth.shape[1]))))
    return int(len(cascade.detectMultiScale(mouth, scaleFactor=1.15, minNeighbors=15, minSize=(24, 11))) > 0)


def index_discovery(db, thumbs: Path, clip: MobileClip, stop, yield_to_browsing, progress) -> dict:
    places = 0
    while True:
        if stop():
            raise ScanAborted()
        batch = db.all(f"""SELECT i.id, i.latitude, i.longitude FROM images i
              WHERE {GEO} AND i.place IS NULL ORDER BY i.id LIMIT 128""")
        if not batch:
            break
        values = [{"id": row["id"], "place": nearby_place(row["latitude"], row["longitude"])} for row in batch]
        with db.tx() as conn:
            conn.execute(text("UPDATE images SET place=:place WHERE id=:id"), values)
        places += len(batch)

    scenes = clip.available()
    pending = f"({SCENE_PENDING})" if scenes else "0"
    where = PHOTO_ROWS + f" AND (({pending}) OR {EXPRESSIONS_PENDING})"
    total = db.scalar("SELECT COUNT(*) " + where)
    progress(0, total, 0)
    if not total:
        return {"scenes": 0, "places": places, "failed": 0}
    if scenes and db.scalar("SELECT 1 " + PHOTO_ROWS + f" AND {pending} LIMIT 1"):
        clip.load_image()
    cascade = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / "haarcascade_smile.xml"))
    indexed = done = failed = last = 0
    while batch := db.all(f"""SELECT i.id, i.rel_path, fo.path AS root, i.width, i.sha256, i.mtime_ns,
                  ({pending}) AS needs_scene {where} AND i.id>:last ORDER BY i.id LIMIT 32""", last=last):
        for row in batch:
            if stop():
                raise ScanAborted()
            yield_to_browsing()
            last = row["id"]
            vector = None
            try:
                faces = db.all("SELECT id,x1,y1,x2,y2 FROM faces WHERE image_id=:id AND smile IS NULL", id=last)
                size = "l" if faces else "m"
                version = imaging.thumb_version(imaging.THUMB_SIZES[size], row["mtime_ns"], 0)
                cached = imaging.thumb_path(thumbs, last, size, version)
                try:
                    img = imaging.open_image(cached)
                except OSError:
                    img = imaging.open_image(safe_join(row["root"], row["rel_path"]), max_side=1280)
                if faces:
                    gray = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY)
                    scale = img.width / (row["width"] or img.width)
                    values = [{"id": f["id"], "smile": _is_smiling(gray, f, scale, cascade)} for f in faces]
                    with db.tx() as conn:
                        conn.execute(text("UPDATE faces SET smile=:smile WHERE id=:id"), values)
                if row["needs_scene"]:
                    vector = clip.image(img).astype("<f2").tobytes()
                    indexed += 1
            except Exception:
                if not failed:
                    log.exception("Could not index discovery data (first failed photo)")
                failed += 1
            if row["needs_scene"]:
                db.exec("""INSERT INTO scene_embeddings(image_id,sha256,vector) VALUES(:id,:sha,:vec)
                           ON CONFLICT(image_id) DO UPDATE SET sha256=excluded.sha256, vector=excluded.vector""",
                        id=last, sha=row["sha256"], vec=vector)
            done += 1
            if done % 16 == 0:
                progress(done, total, failed)
    progress(done, total, failed)
    return {"scenes": indexed, "places": places, "failed": failed}
