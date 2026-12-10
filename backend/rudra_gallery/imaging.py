"""Image decoding, metadata extraction, perceptual hashing and WebP thumbnails."""
from __future__ import annotations

import hashlib
import os
import tempfile
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import ExifTags, Image, ImageOps

try:  # HEIC/HEIF support
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:  # pragma: no cover
    HEIF_AVAILABLE = False

Image.MAX_IMAGE_PIXELS = 300_000_000  # allow big panoramas but still guard decompression bombs

THUMB_SIZES = {"s": 256, "m": 512, "l": 1280}
_TAGS = {v: k for k, v in ExifTags.TAGS.items()}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def open_image(path: Path, max_side: int | None = None) -> Image.Image:
    """Open an image upright (EXIF orientation applied) in RGB. Uses JPEG draft mode when downscaling."""
    img = Image.open(path)
    if max_side and img.format == "JPEG":
        img.draft("RGB", (max_side, max_side))
    if getattr(img, "n_frames", 1) > 1:
        img.seek(0)
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (0, 0, 0))
        bg.paste(img, mask=img.split()[3])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    return img


def _parse_exif_dt(v: str | None) -> float | None:
    if not v or not isinstance(v, str):
        return None
    v = v.strip().replace("\x00", "")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            dt = datetime.strptime(v[:19], fmt)
            if 1900 < dt.year < 2100:
                return dt.timestamp()
        except ValueError:
            continue
    return None


def _clean(v):
    if isinstance(v, bytes):
        return None
    if isinstance(v, (int, float, str)):
        return v if not isinstance(v, str) else v.strip("\x00 ")[:200]
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)[:200]


def extract_metadata(path: Path) -> dict:
    """Read dimensions (upright), EXIF capture date, camera and a small EXIF summary."""
    with Image.open(path) as img:
        w, h = img.size
        exif = img.getexif()
        orientation = int(exif.get(0x0112, 1) or 1)
        if orientation in (5, 6, 7, 8):
            w, h = h, w
        sub = exif.get_ifd(0x8769) if exif else {}
        summary: dict = {}
        for tag_id, val in list(exif.items()) + list(sub.items()):
            name = ExifTags.TAGS.get(tag_id)
            if name in ("Make", "Model", "LensModel", "FNumber", "ExposureTime", "ISOSpeedRatings",
                        "FocalLength", "DateTimeOriginal", "DateTime", "Software", "ExposureBiasValue",
                        "Flash", "WhiteBalance", "FocalLengthIn35mmFilm", "LensMake"):
                cv = _clean(val)
                if cv is not None:
                    summary[name] = cv
        gps = exif.get_ifd(0x8825) if exif else {}
        if gps and 2 in gps and 4 in gps:
            try:
                def dms(t):
                    return float(t[0]) + float(t[1]) / 60 + float(t[2]) / 3600
                lat = dms(gps[2]) * (-1 if gps.get(1) == "S" else 1)
                lon = dms(gps[4]) * (-1 if gps.get(3) == "W" else 1)
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    summary["GPS"] = [round(lat, 6), round(lon, 6)]
            except Exception:
                pass
        taken = _parse_exif_dt(sub.get(0x9003)) or _parse_exif_dt(exif.get(0x0132))
        fmt = img.format
    return {
        "width": w, "height": h, "orientation": orientation,
        "taken_at": taken, "make": summary.get("Make"), "model": summary.get("Model"),
        "exif": summary, "format": fmt,
    }


def phash(img: Image.Image) -> int:
    """64-bit DCT perceptual hash (signed int64 for SQLite storage)."""
    g = np.asarray(img.convert("L").resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float32)
    d = cv2.dct(g)[:8, :8]
    med = np.median(d.flatten()[1:])
    bits = (d > med).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v - (1 << 64) if v >= (1 << 63) else v


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & 0xFFFFFFFFFFFFFFFF).count("1")


def thumb_path(thumbs_dir: Path, image_id: int, size_key: str, version: str) -> Path:
    return thumbs_dir / size_key / f"{image_id % 256:02x}" / f"{image_id}-{version}.webp"


def thumb_version(size: int, mtime_ns: int, rotation: int) -> str:
    return hashlib.blake2s(f"{size}:{mtime_ns}:{rotation}".encode(), digest_size=5).hexdigest()


def render_thumbnail(src: Path, dest: Path, max_side: int, rotation: int = 0, quality: int = 80,
                     img: Image.Image | None = None) -> Path:
    """Write a WebP thumbnail atomically (temp file + rename)."""
    if img is None:
        img = open_image(src, max_side=max_side)
    t = img.copy()
    t.thumbnail((max_side, max_side), Image.Resampling.LANCZOS, reducing_gap=2.0)
    if rotation:
        t = t.rotate(-rotation, expand=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
    os.close(fd)
    try:
        t.save(tmp, "WEBP", quality=quality, method=4)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dest


def pil_to_bgr(img: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.stat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total
