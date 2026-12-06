"""Video metadata and poster frames.

ffprobe/ffmpeg (if installed) give the most reliable results: duration, upright dimensions, capture date
and a poster frame. Without them, OpenCV's bundled decoder is tried as a fallback. If neither can read a
file, the video is still indexed (it plays in the browser as-is) and ``poster_status`` says why it has no
poster, so the UI can tell the owner to install ffmpeg.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat

log = logging.getLogger(__name__)

POSTER_MAX = 1280
_TIMEOUT = 60
# launchd / app bundles often run with a minimal PATH that misses Homebrew
_EXTRA_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")


@lru_cache(maxsize=4)
def _find(name: str) -> str | None:
    env = os.environ.get(f"RG_{name.upper()}")
    if env and os.access(env, os.X_OK):
        return env
    hit = shutil.which(name)
    if hit:
        return hit
    for d in _EXTRA_BIN_DIRS:
        p = os.path.join(d, name)
        if os.access(p, os.X_OK):
            return p
    return None


def ffmpeg_bin() -> str | None:
    return _find("ffmpeg")


def ffprobe_bin() -> str | None:
    return _find("ffprobe")


def tools_status() -> dict:
    return {"ffmpeg": bool(ffmpeg_bin()), "ffprobe": bool(ffprobe_bin())}


# ---- metadata -----------------------------------------------------------------
def _parse_dt(v: str | None) -> float | None:
    if not v or not isinstance(v, str):
        return None
    v = v.strip()
    # 2024-05-01T10:20:30.000000Z | 2024-05-01T10:20:30+0530 | 2024-05-01 10:20:30
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$", v)
    if not m:
        return None
    y, mo, d, h, mi, s, tz = m.groups()
    try:
        dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    except ValueError:
        return None
    if not 1971 <= dt.year < 2100:  # 1904/1970 are "unset" epochs written by some encoders
        return None
    if tz == "Z":
        dt = dt.replace(tzinfo=timezone.utc)
    elif tz:
        sign = 1 if tz[0] == "+" else -1
        hh, mm = int(tz[1:3]), int(tz[-2:])
        from datetime import timedelta
        dt = dt.replace(tzinfo=timezone(sign * timedelta(hours=hh, minutes=mm)))
    return dt.timestamp()  # naive = local time, like EXIF dates


def _rotation(stream: dict) -> int:
    rot = (stream.get("tags") or {}).get("rotate")
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            rot = sd["rotation"]
    try:
        return int(float(rot or 0)) % 360
    except (TypeError, ValueError):
        return 0


def probe(path: Path) -> dict:
    """Duration, upright size, codec, capture date and a small metadata summary."""
    exe = ffprobe_bin()
    if exe:
        try:
            return _probe_ffprobe(exe, path)
        except Exception as e:
            log.info("ffprobe failed for %s: %s", path, e)
    return _probe_cv2(path)


def _probe_ffprobe(exe: str, path: Path) -> dict:
    out = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, timeout=_TIMEOUT, check=True).stdout
    data = json.loads(out or b"{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    if v is None:
        raise ValueError("no video stream")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = _rotation(v)
    if rot in (90, 270):
        w, h = h, w
    dur = fmt.get("duration") or v.get("duration")
    tags = {k.lower(): val for k, val in (fmt.get("tags") or {}).items()}
    taken = (_parse_dt(tags.get("com.apple.quicktime.creationdate")) or _parse_dt(tags.get("creation_time"))
             or _parse_dt((v.get("tags") or {}).get("creation_time")))
    fps = None
    try:
        num, den = (v.get("avg_frame_rate") or "0/0").split("/")
        fps = round(int(num) / int(den), 2) if int(den) else None
    except (ValueError, ZeroDivisionError):
        pass
    summary = {k: val for k, val in {
        "Codec": v.get("codec_name"), "FrameRate": fps, "Audio": a.get("codec_name") if a else None,
        "Bitrate": int(fmt["bit_rate"]) if str(fmt.get("bit_rate") or "").isdigit() else None,
        "Make": tags.get("com.apple.quicktime.make"), "Model": tags.get("com.apple.quicktime.model"),
        "Software": tags.get("com.apple.quicktime.software") or tags.get("encoder"),
    }.items() if val not in (None, "")}
    loc = tags.get("com.apple.quicktime.location.iso6709") or tags.get("location")
    if loc:
        m = re.match(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", loc)
        if m:
            summary["GPS"] = [round(float(m.group(1)), 6), round(float(m.group(2)), 6)]
    return {"width": w or None, "height": h or None, "duration": float(dur) if dur else None,
            "codec": v.get("codec_name"), "taken_at": taken, "make": summary.get("Make"),
            "model": summary.get("Model"), "exif": summary, "has_audio": a is not None}


def _probe_cv2(path: Path) -> dict:
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError("video could not be opened (install ffmpeg for wider format support)")
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        rot = int(cap.get(getattr(cv2, "CAP_PROP_ORIENTATION_META", 48)) or 0) % 360
        if rot in (90, 270):
            w, h = h, w
        dur = frames / fps if fps > 0 and frames > 0 else None
        return {"width": w or None, "height": h or None, "duration": dur, "codec": None, "taken_at": None,
                "make": None, "model": None, "exif": {"FrameRate": round(fps, 2)} if fps else {}, "has_audio": None}
    finally:
        cap.release()


# ---- poster frames -----------------------------------------------------------------
def _good(img: Image.Image) -> bool:
    """Not a black/blank fade-in frame."""
    st = ImageStat.Stat(img.convert("L").resize((64, 64)))
    return st.mean[0] > 18 and st.stddev[0] > 10


def _candidates(duration: float | None) -> list[float]:
    if not duration or duration <= 0:
        return [0.0]
    ts = [min(1.0, duration * 0.1), duration * 0.25, duration * 0.5]
    return sorted({round(t, 3) for t in ts if t < duration})


def poster(path: Path, duration: float | None = None) -> tuple[Image.Image | None, str]:
    """Return (upright RGB poster frame, status). status: ok | no_ffmpeg | failed."""
    exe = ffmpeg_bin()
    frames: list[Image.Image] = []
    if exe:
        for t in _candidates(duration):
            img = _grab_ffmpeg(exe, path, t)
            if img is None:
                continue
            if _good(img):
                return img, "ok"
            frames.append(img)
    else:
        for t in _candidates(duration):
            img = _grab_cv2(path, t)
            if img is None:
                continue
            if _good(img):
                return img, "ok"
            frames.append(img)
    if frames:  # every candidate was dark: take the brightest one
        return max(frames, key=lambda im: ImageStat.Stat(im.convert("L")).mean[0]), "ok"
    return None, ("failed" if exe else "no_ffmpeg")


def _grab_ffmpeg(exe: str, path: Path, t: float) -> Image.Image | None:
    import io
    cmd = [exe, "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-an", "-sn",
           "-vf", f"scale='min({POSTER_MAX},iw)':'min({POSTER_MAX},ih)':force_original_aspect_ratio=decrease",
           "-f", "image2pipe", "-vcodec", "png", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=_TIMEOUT).stdout
        if not out:
            return None
        img = Image.open(io.BytesIO(out))
        img.load()
        return img.convert("RGB")
    except Exception as e:
        log.info("ffmpeg frame grab failed for %s @%.2fs: %s", path, t, e)
        return None


def _grab_cv2(path: Path, t: float) -> Image.Image | None:
    try:
        import cv2
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened():
                return None
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok or frame is None:
                return None
            img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            img.thumbnail((POSTER_MAX, POSTER_MAX))
            return img
        finally:
            cap.release()
    except Exception:
        return None


def placeholder(width: int | None, height: int | None) -> Image.Image:
    """A dark frame with a play symbol, used when no poster frame can be decoded."""
    w, h = width or 720, height or 1280
    s = 512 / max(w, h)
    w, h = max(64, int(w * s)), max(64, int(h * s))
    img = Image.new("RGB", (w, h), (28, 28, 32))
    d = ImageDraw.Draw(img)
    r = min(w, h) // 8
    cx, cy = w // 2, h // 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(150, 150, 160), width=max(2, r // 10))
    d.polygon([(cx - r // 3, cy - r // 2), (cx - r // 3, cy + r // 2), (cx + r // 2, cy)], fill=(150, 150, 160))
    return img
