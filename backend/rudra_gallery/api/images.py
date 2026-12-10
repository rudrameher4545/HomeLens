from __future__ import annotations

import io
import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageEnhance
from pydantic import BaseModel, Field

from .. import imaging, video
from .. import settings as S
from ..app import client_ip, get_state
from ..queries import LIST_COLS, Filters, build_where, count_images, image_summary, list_images
from ..safety import MIME_BY_EXT, STREAM_MIME_BY_EXT, UnsafePathError, root_available, safe_join

router = APIRouter(prefix="/api")
_thumb_sem = threading.BoundedSemaphore(3)
WEB_SAFE = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}


def parse_filters(request: Request) -> Filters:
    q = request.query_params

    def ints(name):
        v = q.get(name)
        return [int(x) for x in v.split(",") if x.strip().lstrip("-").isdigit()] if v else None

    def num(name, cast=float):
        v = q.get(name)
        try:
            return cast(v) if v not in (None, "") else None
        except ValueError:
            raise HTTPException(400, f"invalid {name}")

    memory_day = q.get("memory_day")
    if memory_day is not None:
        from datetime import date
        try:
            date.fromisoformat(f"2000-{memory_day}")
        except ValueError:
            raise HTTPException(400, "Invalid memory date") from None
    return Filters(
        sort=q.get("sort", "taken"), order=q.get("order", "desc"),
        folder_id=num("folder_id", int), dir=q.get("dir"), recursive=q.get("recursive") == "1",
        favorite=q.get("favorite") == "1", album_id=num("album_id", int), people=ints("people"),
        only=q.get("only") == "1", min_faces=num("min_faces", int), unknown=q.get("unknown") == "1",
        q=(q.get("q") or "").strip()[:200] or None, date_from=num("date_from"), date_to=num("date_to"),
        min_width=num("min_width", int), min_height=num("min_height", int),
        ext=[e for e in (q.get("ext") or "").split(",") if e] or None,
        tags=[t for t in (q.get("tags") or "").split(",") if t] or None,
        added_days=num("added_days", int), trashed=q.get("trashed") == "1",
        kind=q.get("kind") if q.get("kind") in ("image", "video") else None,
        ids=(ints("ids") or [])[:200] if "ids" in q else None,
        place=(q.get("place") or "").strip()[:120] or None,
        smile=q.get("smile") == "1", memory_day=memory_day, geo=parse_bounds(q.get("geo")),
    )


def parse_bounds(value: str | None) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    try:
        south, west, north, east = map(float, value.split(","))
        if -90 <= south < north <= 90.000001 and -180 <= west < east <= 180.000001:
            return south, west, north, east
    except ValueError:
        pass
    raise HTTPException(400, "Invalid map bounds")


@router.get("/images")
def images(request: Request, cursor: str | None = None, limit: int = Query(120, ge=1, le=500)):
    st = get_state(request)
    f = parse_filters(request)
    try:
        res = list_images(st.db, f, cursor, limit)
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(400, "invalid cursor")
    if not cursor and request.query_params.get("count") == "1":
        res["total"] = count_images(st.db, f)
    return res


@router.get("/timeline")
def timeline(request: Request):
    """Photo counts per month for the timeline scrubber (local time)."""
    st = get_state(request)
    f = parse_filters(request)
    from ..queries import build_where
    where, params = build_where(f)
    rows = st.db.all(f"""SELECT strftime('%Y-%m', i.taken_at, 'unixepoch', 'localtime') AS ym, COUNT(*) AS n
                         FROM images i WHERE {' AND '.join(where)} GROUP BY ym ORDER BY ym DESC""", **params)
    return {"months": rows}


def _image_row(st, image_id: int) -> dict:
    r = st.db.one("""SELECT i.*, fo.path AS root, fo.status AS folder_status, fo.label AS folder_label
                     FROM images i JOIN folders fo ON fo.id=i.folder_id WHERE i.id=:i""", i=image_id)
    if not r:
        raise HTTPException(404, "image not found")
    return r


def _original_path(r: dict) -> Path:
    root = Path(r["root"])
    if not root_available(root):
        raise HTTPException(503, "The folder or drive holding this original is not connected.")
    try:
        p = safe_join(root, r["rel_path"])
    except UnsafePathError as e:
        raise HTTPException(403, str(e))
    if not p.is_file():
        raise HTTPException(404, "original file not found")
    return p


@router.get("/images/{image_id}")
def image_detail(image_id: int, request: Request):
    st = get_state(request)
    r = _image_row(st, image_id)
    faces = st.db.all("""SELECT f.id, f.x1, f.y1, f.x2, f.y2, f.quality, f.det_score, f.yaw, f.size_px, f.cluster_id,
                                a.person_id, a.state, a.score, p.name AS person_name
                         FROM faces f LEFT JOIN face_assignments a ON a.face_id=f.id
                         LEFT JOIN people p ON p.id=a.person_id WHERE f.image_id=:i ORDER BY f.x1""", i=image_id)
    albums = st.db.all("""SELECT al.id, al.name FROM album_images ai JOIN albums al ON al.id=ai.album_id
                          WHERE ai.image_id=:i""", i=image_id)
    tags = [t["name"] for t in st.db.all("""SELECT t.name FROM image_tags it JOIN tags t ON t.id=it.tag_id
                                            WHERE it.image_id=:i ORDER BY t.name""", i=image_id)]
    fav = bool(st.db.scalar("SELECT 1 FROM favorites WHERE image_id=:i", i=image_id))
    w, h = r["width"] or 1, r["height"] or 1
    return {
        "id": r["id"], "filename": r["filename"], "folder": r["folder_label"], "folder_id": r["folder_id"],
        "rel_path": r["rel_path"], "path": str(Path(r["root"]) / r["rel_path"]), "rel_dir": r["rel_dir"],
        "size": r["size"], "w": w, "h": h, "ext": r["ext"], "taken_at": r["taken_at"],
        "taken_source": r["taken_source"], "added_at": r["added_at"], "camera_make": r["camera_make"],
        "camera_model": r["camera_model"], "exif": json.loads(r["exif_json"] or "{}"), "sha256": r["sha256"],
        "favorite": fav, "rotation": r["user_rotation"], "trashed": r["trashed_at"] is not None,
        "face_status": r["face_status"], "face_error": r["face_error"], "online": r["folder_status"] == "online",
        "v": f"{r['mtime_ns']}-{r['user_rotation']}", "web_safe": r["ext"] in WEB_SAFE,
        "faces": [{**f, "box": [f["x1"] / w, f["y1"] / h, f["x2"] / w, f["y2"] / h]} for f in faces],
        "albums": albums, "tags": tags,
        "kind": r["media_kind"], "duration": r["duration"], "video_codec": r["video_codec"],
        "poster_status": r["poster_status"],
    }


@router.get("/images/{image_id}/thumb/{size}")
def thumb(image_id: int, size: str, request: Request):
    st = get_state(request)
    if size not in imaging.THUMB_SIZES:
        raise HTTPException(400, "size must be s, m or l")
    r = st.db.one("""SELECT i.id, i.mtime_ns, i.user_rotation, i.rel_path, i.status, i.media_kind, i.duration,
                            i.width, i.height, i.poster_status, fo.path AS root
                     FROM images i JOIN folders fo ON fo.id=i.folder_id WHERE i.id=:i""", i=image_id)
    if not r:
        raise HTTPException(404)
    px = imaging.THUMB_SIZES[size]
    ver = imaging.thumb_version(px, r["mtime_ns"], r["user_rotation"])
    etag = f'"{ver}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    dest = imaging.thumb_path(st.cfg.thumbs_dir, image_id, size, ver)
    if not dest.exists() and r["media_kind"] == "video":
        return _video_thumb(st, r, dest, px, headers)
    if not dest.exists():
        if r["status"] != "ok":
            raise HTTPException(415, "image could not be decoded")
        src = _original_path({**r})
        with _thumb_sem:
            if not dest.exists():
                try:
                    imaging.render_thumbnail(src, dest, px, r["user_rotation"], S.get(st.db, "thumb_quality"))
                except Exception as e:
                    raise HTTPException(415, f"thumbnail failed: {type(e).__name__}")
    return FileResponse(dest, media_type="image/webp", headers=headers)


@router.get("/images/{image_id}/original")
def original(image_id: int, request: Request, download: int = 0, display: int = 0):
    st = get_state(request)
    r = _image_row(st, image_id)
    p = _original_path(r)
    headers = {"Cache-Control": "private, max-age=3600", "ETag": f'"{r["mtime_ns"]}"'}
    if download:
        st.db.audit("image.download", str(image_id), ip=client_ip(request))
        return FileResponse(p, media_type=MIME_BY_EXT.get(r["ext"], "application/octet-stream"),
                            filename=r["filename"], headers=headers)
    if display and r["media_kind"] == "image" and r["ext"] not in WEB_SAFE:
        # HEIC/TIFF are not displayable in most browsers: convert to full-resolution JPEG on the fly.
        with _thumb_sem:
            img = imaging.open_image(p)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=92)
        return Response(buf.getvalue(), media_type="image/jpeg", headers=headers)
    return FileResponse(p, media_type=MIME_BY_EXT.get(r["ext"], "application/octet-stream"), headers=headers)


class LocalEdit(BaseModel):
    brightness: float = Field(default=1, ge=0.5, le=1.5)
    contrast: float = Field(default=1, ge=0.5, le=1.5)
    saturation: float = Field(default=1, ge=0, le=2)
    rotation: Literal[0, 90, 180, 270] = 0


@router.post("/images/{image_id}/edited-copy")
def edited_copy(image_id: int, body: LocalEdit, request: Request):
    row = _image_row(get_state(request), image_id)
    if row["media_kind"] != "image" or row["status"] != "ok":
        raise HTTPException(415, "This item could not be edited as a photo")
    source = _original_path(row)
    with _thumb_sem:
        try:
            img = imaging.open_image(source, max_side=4096)
            # shortcut: cap exported copies at 4096 px to bound memory, revisit for full-size exports.
            img.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
            rotation = (row["user_rotation"] + body.rotation) % 360
            if rotation:
                img = img.rotate(-rotation, expand=True)
            for enhance, factor in ((ImageEnhance.Brightness, body.brightness),
                                    (ImageEnhance.Contrast, body.contrast),
                                    (ImageEnhance.Color, body.saturation)):
                if factor != 1:
                    img = enhance(img).enhance(factor)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=92)
        except (OSError, ValueError, Image.DecompressionBombError):
            raise HTTPException(415, "This photo could not be decoded") from None
    return Response(buf.getvalue(), media_type="image/jpeg",
                    headers={"Content-Disposition": f'attachment; filename="photo-{image_id}-edited.jpg"'})


@router.post("/images/{image_id}/chatgpt-mac")
def chatgpt_mac(image_id: int, request: Request):
    """'Edit with ChatGPT' on the Mac itself: put the photo on the Mac clipboard and bring the ChatGPT
    app forward (or chatgpt.com), so one Cmd+V attaches it. Browsers can't reliably write images to the
    clipboard after an async fetch, so the server does it. Only for requests from this Mac."""
    import shutil
    import subprocess
    from .. import security
    if os.environ.get("RG_CHATGPT_EXPORT") != "1":
        raise HTTPException(403, "ChatGPT photo export is disabled on the Mac")
    if not security.is_this_mac(client_ip(request)):
        raise HTTPException(403, "Only available on the Mac itself")
    st = get_state(request)
    r = _image_row(st, image_id)
    if r["media_kind"] != "image":
        raise HTTPException(415, "not a photo")
    p = _original_path(r)
    out = st.cfg.data_dir / "tmp" / "chatgpt.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    with _thumb_sem:
        img = imaging.open_image(p, max_side=2560)          # keeps the upload well under ChatGPT's limit
        img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB").save(out, "PNG", optimize=False)
    if not shutil.which("osascript"):
        raise HTTPException(501, "osascript not available")
    script = f'set the clipboard to (read (POSIX file "{out}") as «class PNGf»)'
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise HTTPException(500, f"couldn't copy the photo: {res.stderr.strip()[:200]}")
    app = Path("/Applications/ChatGPT.app").exists()
    subprocess.run(["open", "-a", "ChatGPT"] if app else ["open", "https://chatgpt.com/"], timeout=20)
    st.db.audit("image.chatgpt", str(image_id), ip=client_ip(request))
    return {"ok": True, "app": app}


def _video_thumb(st, r: dict, dest: Path, px: int, headers: dict) -> Response:
    """Poster thumbnail for a video: grab a frame (cached like photo thumbnails) or a placeholder."""
    if r["status"] != "ok":
        raise HTTPException(415, "video could not be read")
    retry = r["poster_status"] == "ok" or (r["poster_status"] == "no_ffmpeg" and video.ffmpeg_bin())
    if retry:
        src = _original_path({**r})
        with _thumb_sem:
            if not dest.exists():
                img, status = video.poster(src, r["duration"])
                if img is not None:
                    imaging.render_thumbnail(None, dest, px, 0, S.get(st.db, "thumb_quality"), img=img)
                if status != r["poster_status"]:
                    st.db.exec("UPDATE images SET poster_status=:s WHERE id=:i", s=status, i=r["id"])
        if dest.exists():
            return FileResponse(dest, media_type="image/webp", headers=headers)
    # no decodable frame (ffmpeg missing or unreadable codec): a neutral placeholder, never cached
    buf = io.BytesIO()
    video.placeholder(r["width"], r["height"]).save(buf, "WEBP", quality=70)
    return Response(buf.getvalue(), media_type="image/webp", headers={"Cache-Control": "no-cache"})


@router.get("/images/{image_id}/stream")
def stream(image_id: int, request: Request):
    """Play a video in a <video> element. FileResponse answers Range requests (206 Partial Content), so the
    player can seek and the Android WebView can start playback before the whole file is downloaded."""
    st = get_state(request)
    r = _image_row(st, image_id)
    if r["media_kind"] != "video":
        raise HTTPException(415, "not a video")
    p = _original_path(r)
    return FileResponse(p, media_type=STREAM_MIME_BY_EXT.get(r["ext"], "video/mp4"),
                        headers={"Cache-Control": "private, max-age=3600"})


@router.get("/reels")
def reels(request: Request, cursor: str | None = None, limit: int = Query(12, ge=1, le=100),
          shuffle: int = 0, seed: int | None = None):
    """Videos for the Reels feed: newest first (keyset paginated), or shuffled with a stable seed so
    pages never repeat a video. Accepts the same filters as /api/images (favorite, folder_id, people...)."""
    st = get_state(request)
    f = parse_filters(request)
    f.kind = "video"
    meta = {"tools": video.tools_status()}
    if not shuffle:
        f.sort, f.order = "taken", "desc"
        try:
            res = list_images(st.db, f, cursor, limit)
        except (ValueError, json.JSONDecodeError):
            raise HTTPException(400, "invalid cursor")
        if not cursor:
            res["total"] = count_images(st.db, f)
        return {**res, **meta}
    seed = seed if seed is not None else random.randrange(1 << 30)
    where, params = build_where(f)
    ids = [x["id"] for x in st.db.all(f"SELECT i.id FROM images i WHERE {' AND '.join(where)} ORDER BY i.id", **params)]
    random.Random(seed).shuffle(ids)
    if cursor and not cursor.isdigit():
        raise HTTPException(400, "invalid cursor")
    off = int(cursor or 0)
    page = ids[off:off + limit]
    got = {x["id"]: x for x in st.db.all(f"SELECT {LIST_COLS} FROM images i WHERE i.id IN ({','.join(map(str, page)) or 'NULL'})")}
    items = [image_summary(got[i]) for i in page if i in got]
    nxt = str(off + limit) if off + limit < len(ids) else None
    out = {"items": items, "next_cursor": nxt, "seed": seed, **meta}
    if not cursor:
        out["total"] = len(ids)
    return out


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


class FavIn(IdsIn):
    value: bool = True


@router.post("/images/favorite")
def favorite(body: FavIn, request: Request):
    st = get_state(request)
    from sqlalchemy import text
    with st.db.tx() as c:
        for i in body.ids:
            if body.value:
                c.execute(text("INSERT OR IGNORE INTO favorites(image_id, created_at) SELECT id, :t FROM images WHERE id=:i"),
                          {"i": i, "t": time.time()})
            else:
                c.execute(text("DELETE FROM favorites WHERE image_id=:i"), {"i": i})
    return {"ok": True}


@router.post("/images/trash")
def trash(body: IdsIn, request: Request):
    """Application trash: hides images; originals on disk are never touched."""
    st = get_state(request)
    ids = ",".join(str(int(i)) for i in body.ids)
    st.db.exec(f"UPDATE images SET trashed_at=:t WHERE id IN ({ids}) AND trashed_at IS NULL", t=time.time())
    st.db.audit("image.trash", ids[:2000], {"count": len(body.ids)}, ip=client_ip(request))
    return {"ok": True}


@router.post("/images/restore")
def restore(body: IdsIn, request: Request):
    st = get_state(request)
    ids = ",".join(str(int(i)) for i in body.ids)
    st.db.exec(f"UPDATE images SET trashed_at=NULL WHERE id IN ({ids})")
    st.db.audit("image.restore", ids[:2000], {"count": len(body.ids)}, ip=client_ip(request))
    return {"ok": True}


class RotateIn(BaseModel):
    degrees: int


@router.post("/images/{image_id}/rotate")
def rotate(image_id: int, body: RotateIn, request: Request):
    """Display rotation stored in the DB; the original file is not modified."""
    st = get_state(request)
    if body.degrees % 90:
        raise HTTPException(400, "rotation must be a multiple of 90")
    r = _image_row(st, image_id)
    if r["media_kind"] != "image":
        raise HTTPException(400, "videos cannot be rotated")
    new = (r["user_rotation"] + body.degrees) % 360
    st.db.exec("UPDATE images SET user_rotation=:r WHERE id=:i", r=new, i=image_id)
    return {"rotation": new, "v": f"{r['mtime_ns']}-{new}"}


@router.get("/images/{image_id}/similar")
def similar(image_id: int, request: Request, limit: int = Query(60, le=200)):
    """Visually similar images by perceptual-hash Hamming distance (exact computation over the library)."""
    st = get_state(request)
    r = _image_row(st, image_id)
    if r["phash"] is None:
        return {"items": []}
    rows = st.db.all("""SELECT id, phash FROM images WHERE phash IS NOT NULL AND id != :i AND status='ok'
                        AND trashed_at IS NULL AND missing_since IS NULL""", i=image_id)
    if not rows:
        return {"items": []}
    ids = np.array([x["id"] for x in rows])
    hashes = np.array([x["phash"] for x in rows], dtype=np.int64).view(np.uint64)
    target = np.array([r["phash"]], dtype=np.int64).view(np.uint64)[0]
    dist = np.bitwise_count(hashes ^ target)
    order = np.argsort(dist, kind="stable")[:limit]
    order = [k for k in order if dist[k] <= 22]
    if not order:
        return {"items": []}
    from ..queries import LIST_COLS, image_summary
    sel = [int(ids[k]) for k in order]
    got = {x["id"]: x for x in st.db.all(f"SELECT {LIST_COLS} FROM images i WHERE i.id IN ({','.join(map(str, sel))})")}
    return {"items": [{**image_summary(got[i]), "distance": int(dist[k])} for i, k in zip(sel, order) if i in got]}


class TagsIn(IdsIn):
    add: list[str] = []
    remove: list[str] = []


@router.post("/images/tags")
def edit_tags(body: TagsIn, request: Request):
    st = get_state(request)
    from sqlalchemy import text
    with st.db.tx() as c:
        for name in body.add:
            name = name.strip()[:60]
            if not name:
                continue
            c.execute(text("INSERT OR IGNORE INTO tags(name) VALUES(:n)"), {"n": name})
            tid = c.execute(text("SELECT id FROM tags WHERE name=:n"), {"n": name}).scalar()
            for i in body.ids:
                c.execute(text("INSERT OR IGNORE INTO image_tags(image_id, tag_id) SELECT id, :t FROM images WHERE id=:i"),
                          {"i": i, "t": tid})
        for name in body.remove:
            tid = c.execute(text("SELECT id FROM tags WHERE name=:n"), {"n": name}).scalar()
            if tid:
                for i in body.ids:
                    c.execute(text("DELETE FROM image_tags WHERE image_id=:i AND tag_id=:t"), {"i": i, "t": tid})
    return {"ok": True}


@router.get("/tags")
def tags(request: Request):
    st = get_state(request)
    return {"tags": st.db.all("""SELECT t.id, t.name, COUNT(it.image_id) AS n FROM tags t
                                 LEFT JOIN image_tags it ON it.tag_id=t.id GROUP BY t.id ORDER BY t.name""")}
