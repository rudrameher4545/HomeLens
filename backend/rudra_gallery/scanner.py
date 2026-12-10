"""Safe, incremental, resumable library scanner.

Rules:
* never follows symbolic links, skips hidden files/dirs and excluded folders;
* an unavailable root (e.g. unplugged SSD) marks the folder offline and leaves every record untouched;
* files that disappear while the root is online are flagged ``missing_since`` (never deleted);
* a vanished file that reappears elsewhere in the same root with the same SHA-256 is treated as a move,
  preserving faces, favourites and albums;
* only new/changed files are hashed and decoded.
"""
from __future__ import annotations

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from sqlalchemy import text

from . import imaging, video
from .config import Config
from .db import DB
from .safety import SUPPORTED_EXTS, VIDEO_EXTS, root_available, validate_image_file, validate_video_file

log = logging.getLogger(__name__)
BATCH = 32


class ScanAborted(Exception):
    pass


def iter_image_files(root: Path, excluded: list[str]):
    """Yield (rel_path, stat) for supported image and video files under root without following symlinks."""
    excl = [e.strip("/") for e in excluded if e.strip("/")]
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir
        keep = []
        for d in dirnames:
            if d.startswith(".") or d.endswith(".photoslibrary") or d in ("@eaDir", "$RECYCLE.BIN"):
                continue
            rel = os.path.join(rel_dir, d) if rel_dir else d
            if any(rel == e or rel.startswith(e + "/") or d == e for e in excl):
                continue
            if os.path.islink(os.path.join(dirpath, d)):
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            if os.path.splitext(fn)[1].lower() not in SUPPORTED_EXTS:
                continue
            full = os.path.join(dirpath, fn)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            yield (os.path.join(rel_dir, fn) if rel_dir else fn), st


def analyse_file(full: Path, cfg: Config, quality: int) -> dict:
    """Hash, read metadata, compute perceptual hash and pre-render thumbnails. Pure w.r.t. the DB."""
    if full.suffix.lower() in VIDEO_EXTS:
        return analyse_video(full)
    try:
        validate_image_file(full)
        sha = imaging.file_sha256(full)
        meta = imaging.extract_metadata(full)
        img = imaging.open_image(full, max_side=imaging.THUMB_SIZES["l"])
        ph = imaging.phash(img)
        return {"ok": True, "kind": "image", "sha256": sha, "meta": meta, "phash": ph, "img": img}
    except Exception as e:  # corrupt / unsupported files fail gracefully
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:500]}


def analyse_video(full: Path) -> dict:
    """Hash a video, read duration/size/date and grab a poster frame (ffmpeg, else OpenCV, else none)."""
    try:
        validate_video_file(full)
        sha = imaging.file_sha256(full)
        try:
            info = video.probe(full)
        except Exception as e:
            # unreadable without ffmpeg: still index it (browsers may play it), just without metadata
            log.info("video probe failed for %s: %s", full, e)
            info = {"width": None, "height": None, "duration": None, "codec": None, "taken_at": None,
                    "make": None, "model": None, "exif": {}}
        img, poster_status = video.poster(full, info["duration"])
        meta = {"width": info["width"] or (img.width if img else None),
                "height": info["height"] or (img.height if img else None), "orientation": 1,
                "taken_at": info["taken_at"], "make": info["make"], "model": info["model"], "exif": info["exif"]}
        return {"ok": True, "kind": "video", "sha256": sha, "meta": meta, "phash": None, "img": img,
                "duration": info["duration"], "codec": info["codec"], "poster_status": poster_status}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:500]}


def scan_folder(db: DB, cfg: Config, folder_id: int,
                progress: Callable[[int, int], None] | None = None,
                should_stop: Callable[[], bool] | None = None,
                workers: int = 2, quality: int = 80) -> dict:
    folder = db.one("SELECT * FROM folders WHERE id=:id", id=folder_id)
    if not folder:
        raise ValueError("folder not found")
    root = Path(folder["path"])
    now = time.time()
    if not root_available(root):
        db.exec("UPDATE folders SET status='offline', last_error=:e WHERE id=:id",
                e="Folder or drive is not available; records are kept until it reconnects.", id=folder_id)
        return {"status": "offline", "new": 0, "changed": 0, "missing": 0, "moved": 0, "errors": 0}

    excluded = json.loads(folder["excluded"] or "[]")
    existing = {r["rel_path"]: r for r in db.all(
        "SELECT id, rel_path, size, mtime_ns, sha256, missing_since FROM images WHERE folder_id=:f", f=folder_id)}

    seen: dict[str, os.stat_result] = {}
    for rel, st in iter_image_files(root, excluded):
        seen[rel] = st
        if should_stop and len(seen) % 500 == 0 and should_stop():
            raise ScanAborted()

    # Root vanished mid-walk, or came back empty while we hold records: treat as offline, touch nothing.
    if not root_available(root) or (not seen and existing):
        db.exec("UPDATE folders SET status='offline', last_error=:e WHERE id=:id",
                e="Folder appeared empty or disconnected during scan; existing records kept.", id=folder_id)
        return {"status": "offline", "new": 0, "changed": 0, "missing": 0, "moved": 0, "errors": 0}

    to_process: list[tuple[str, os.stat_result, str]] = []  # (rel, stat, kind new|changed)
    reappeared: list[int] = []
    for rel, st in seen.items():
        ex = existing.get(rel)
        if ex is None:
            to_process.append((rel, st, "new"))
        elif ex["size"] != st.st_size or ex["mtime_ns"] != st.st_mtime_ns:
            to_process.append((rel, st, "changed"))
        elif ex["missing_since"] is not None:
            reappeared.append(ex["id"])
    vanished = {rel: r for rel, r in existing.items() if rel not in seen}
    vanished_by_sha: dict[str, dict] = {}
    for r in vanished.values():
        if r["sha256"]:
            vanished_by_sha.setdefault(r["sha256"], r)

    stats = {"status": "online", "new": 0, "changed": 0, "missing": 0, "moved": 0, "errors": 0,
             "reappeared": len(reappeared), "total_seen": len(seen)}
    if reappeared:
        with db.tx() as c:
            c.execute(text(f"UPDATE images SET missing_since=NULL WHERE id IN ({','.join(map(str, reappeared))})"))

    total = len(to_process)
    done = 0
    if progress:
        progress(0, total)

    def work(item):
        rel, st, kind = item
        return item, analyse_file(root / rel, cfg, quality)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for start in range(0, total, BATCH):
            if should_stop and should_stop():
                raise ScanAborted()
            chunk = to_process[start:start + BATCH]
            results = list(pool.map(work, chunk))
            # thumbnails are written outside the DB transaction
            rows = []
            for (rel, st, kind), res in results:
                rows.append((rel, st, kind, res))
            with db.tx() as c:
                for rel, st, kind, res in rows:
                    rel_dir = os.path.dirname(rel)
                    fn = os.path.basename(rel)
                    ext = os.path.splitext(fn)[1].lower()
                    if not res["ok"]:
                        stats["errors"] += 1
                        _upsert_error(c, folder_id, rel, rel_dir, fn, ext, st, res["error"], now)
                        continue
                    meta = res["meta"]
                    taken = meta["taken_at"] or st.st_mtime
                    is_video = res["kind"] == "video"
                    taken_src = ("metadata" if is_video else "exif") if meta["taken_at"] else "mtime"
                    moved_from = vanished_by_sha.pop(res["sha256"], None) if kind == "new" else None
                    params = dict(f=folder_id, rel=rel, rd=rel_dir, fn=fn, ext=ext, size=st.st_size,
                                  mt=st.st_mtime_ns, sha=res["sha256"], ph=res["phash"], w=meta["width"],
                                  h=meta["height"], o=meta["orientation"], t=taken, ts=taken_src,
                                  mk=meta["make"], md=meta["model"], ex=json.dumps(meta["exif"]), now=now,
                                  mkind=res["kind"], dur=res.get("duration"), vc=res.get("codec"),
                                  ps=res.get("poster_status"), fs="skipped" if is_video else "pending")
                    if moved_from is not None:
                        params["id"] = moved_from["id"]
                        c.execute(text("""UPDATE images SET rel_path=:rel, rel_dir=:rd, filename=:fn, ext=:ext,
                            size=:size, mtime_ns=:mt, missing_since=NULL, updated_at=:now, status='ok', error=NULL
                            WHERE id=:id"""), params)
                        vanished.pop(moved_from["rel_path"], None)
                        image_id = moved_from["id"]
                        stats["moved"] += 1
                    elif kind == "changed":
                        prev = existing[rel]
                        same_content = prev["sha256"] == res["sha256"]
                        params["id"] = prev["id"]
                        c.execute(text("""UPDATE images SET size=:size, mtime_ns=:mt, sha256=:sha, phash=:ph,
                            width=:w, height=:h, orientation=:o, taken_at=:t, taken_source=:ts, camera_make=:mk,
                            camera_model=:md, exif_json=:ex, updated_at=:now, missing_since=NULL, status='ok',
                            error=NULL, media_kind=:mkind, duration=:dur, video_codec=:vc, poster_status=:ps
                            WHERE id=:id"""), params)
                        if not same_content:
                            # content changed: old detections are invalid
                            c.execute(text("DELETE FROM faces WHERE image_id=:id"), {"id": prev["id"]})
                            c.execute(text("DELETE FROM scene_embeddings WHERE image_id=:id"), {"id": prev["id"]})
                            c.execute(text("""UPDATE images SET face_status=:fs, face_model=NULL, place=NULL,
                                face_count=0, face_attempts=0, face_error=NULL WHERE id=:id"""),
                                      {"id": prev["id"], "fs": params["fs"]})
                        image_id = prev["id"]
                        stats["changed"] += 1
                    else:
                        r = c.execute(text("""INSERT INTO images(folder_id, rel_path, rel_dir, filename, ext, size,
                            mtime_ns, sha256, phash, width, height, orientation, taken_at, taken_source, camera_make,
                            camera_model, exif_json, added_at, updated_at, media_kind, duration, video_codec,
                            poster_status, face_status)
                            VALUES(:f,:rel,:rd,:fn,:ext,:size,:mt,:sha,:ph,:w,:h,:o,:t,:ts,:mk,:md,:ex,:now,:now,
                                   :mkind,:dur,:vc,:ps,:fs)"""),
                                      params)
                        image_id = r.lastrowid
                        stats["new"] += 1
                    res["image_id"] = image_id
            # pre-render thumbnails for the batch (from the already decoded preview)
            for rel, st, kind, res in rows:
                if res.get("ok") and res.get("image_id") and res.get("img") is not None:
                    try:
                        _render_all_thumbs(cfg, res["image_id"], st.st_mtime_ns, res["img"], quality)
                    except Exception as e:  # thumbnail failure is non-fatal; rendered lazily later
                        log.warning("thumbnail failed for %s: %s", rel, e)
                    res.pop("img", None)
            done += len(chunk)
            if progress:
                progress(done, total)

    # whatever is still vanished (and not moved) is missing - only now, with the root confirmed online
    if root_available(root):
        ids = [r["id"] for r in vanished.values() if r["missing_since"] is None]
        if ids:
            with db.tx() as c:
                for i in range(0, len(ids), 500):
                    c.execute(text(f"UPDATE images SET missing_since=:now WHERE id IN ({','.join(map(str, ids[i:i+500]))})"),
                              {"now": now})
        stats["missing"] = len(ids)
    count = db.scalar("SELECT COUNT(*) FROM images WHERE folder_id=:f AND missing_since IS NULL", f=folder_id)
    db.exec("UPDATE folders SET status='online', last_scan_at=:now, last_error=NULL, image_count=:c WHERE id=:id",
            now=time.time(), c=count, id=folder_id)
    return stats


def _upsert_error(c, folder_id, rel, rel_dir, fn, ext, st, err, now):
    c.execute(text("""INSERT INTO images(folder_id, rel_path, rel_dir, filename, ext, size, mtime_ns, taken_at,
        added_at, updated_at, status, error, face_status, media_kind)
        VALUES(:f,:rel,:rd,:fn,:ext,:size,:mt,:t,:now,:now,'error',:err,'skipped',:mkind)
        ON CONFLICT(folder_id, rel_path) DO UPDATE SET size=excluded.size, mtime_ns=excluded.mtime_ns,
        status='error', error=excluded.error, updated_at=excluded.updated_at, missing_since=NULL"""),
              dict(f=folder_id, rel=rel, rd=rel_dir, fn=fn, ext=ext, size=st.st_size, mt=st.st_mtime_ns,
                   t=st.st_mtime, now=now, err=err, mkind="video" if ext in VIDEO_EXTS else "image"))


def _render_all_thumbs(cfg: Config, image_id: int, mtime_ns: int, img, quality: int) -> None:
    for key, size in sorted(imaging.THUMB_SIZES.items(), key=lambda kv: -kv[1]):
        ver = imaging.thumb_version(size, mtime_ns, 0)
        dest = imaging.thumb_path(cfg.thumbs_dir, image_id, key, ver)
        if not dest.exists():
            imaging.render_thumbnail(None, dest, size, 0, quality, img=img)
