from __future__ import annotations

import io
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from .. import imaging
from ..app import client_ip, get_state
from ..safety import root_available, safe_join

router = APIRouter(prefix="/api")
KNOWN = "('confirmed','auto')"


def _recompute(st) -> None:
    """Manual corrections change the reference library: re-score unconfirmed faces in the background."""
    st.worker.enqueue("recognize")


# ---------------------------------------------------------------- people
@router.get("/people")
def people(request: Request, include_hidden: int = 0):
    st = get_state(request)
    rows = st.db.all(f"""
        SELECT p.id, p.name, p.hidden, p.cover_face_id, p.notes, p.created_at,
          (SELECT COUNT(DISTINCT f.image_id) FROM face_assignments a JOIN faces f ON f.id=a.face_id
             JOIN images i ON i.id=f.image_id
             WHERE a.person_id=p.id AND a.state IN {KNOWN} AND i.trashed_at IS NULL AND i.missing_since IS NULL) AS photos,
          (SELECT COUNT(*) FROM face_assignments a WHERE a.person_id=p.id AND a.state='confirmed') AS confirmed,
          (SELECT COUNT(*) FROM face_assignments a WHERE a.person_id=p.id AND a.state='auto') AS auto,
          (SELECT COUNT(*) FROM face_assignments a WHERE a.person_id=p.id AND a.state='suggested') AS suggested,
          (SELECT a.face_id FROM face_assignments a JOIN faces f ON f.id=a.face_id WHERE a.person_id=p.id
             AND a.state='confirmed' ORDER BY f.quality DESC LIMIT 1) AS best_face
        FROM people p {'' if include_hidden else 'WHERE p.hidden=0'}
        ORDER BY photos DESC, p.name COLLATE NOCASE""")
    for r in rows:
        r["cover"] = r["cover_face_id"] or r["best_face"]
        r["review"] = "pending" if r["suggested"] else "ok"
    return {"people": rows}


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    face_ids: list[int] = []
    from_person_id: int | None = None   # for split: faces are moved out of this person


@router.post("/people")
def create_person(body: PersonIn, request: Request):
    st = get_state(request)
    now = time.time()
    with st.db.tx() as c:
        r = c.execute(text("INSERT INTO people(name, created_at, updated_at) VALUES(:n,:t,:t)"),
                      {"n": body.name.strip(), "t": now})
        pid = r.lastrowid
        _confirm(c, body.face_ids, pid, now)
        if body.from_person_id:
            for fid in body.face_ids:
                c.execute(text("INSERT OR IGNORE INTO rejected_matches(face_id, person_id, created_at) VALUES(:f,:p,:t)"),
                          {"f": fid, "p": body.from_person_id, "t": now})
                c.execute(text("DELETE FROM person_reference_faces WHERE face_id=:f AND person_id=:p"),
                          {"f": fid, "p": body.from_person_id})
        st.db.audit("person.create", str(pid), {"name": body.name, "faces": len(body.face_ids)},
                    ip=client_ip(request), conn=c)
    _recompute(st)
    return {"id": pid}


def _confirm(c, face_ids: list[int], pid: int, now: float) -> None:
    for fid in face_ids:
        c.execute(text("""INSERT INTO face_assignments(face_id, person_id, state, score, margin, source, updated_at)
            SELECT id, :p, 'confirmed', NULL, NULL, 'user', :t FROM faces WHERE id=:f
            ON CONFLICT(face_id) DO UPDATE SET person_id=excluded.person_id, state='confirmed', score=NULL,
            margin=NULL, source='user', updated_at=excluded.updated_at"""), {"f": fid, "p": pid, "t": now})
        c.execute(text("DELETE FROM rejected_matches WHERE face_id=:f AND person_id=:p"), {"f": fid, "p": pid})
        # a face can only be a reference for the person it is confirmed as
        c.execute(text("DELETE FROM person_reference_faces WHERE face_id=:f AND person_id!=:p"), {"f": fid, "p": pid})


def _person(st, pid: int) -> dict:
    p = st.db.one("SELECT * FROM people WHERE id=:i", i=pid)
    if not p:
        raise HTTPException(404, "person not found")
    return p


@router.get("/people/{pid}")
def person_detail(pid: int, request: Request):
    st = get_state(request)
    p = _person(st, pid)
    counts = {r["state"]: r["n"] for r in st.db.all(
        "SELECT state, COUNT(*) AS n FROM face_assignments WHERE person_id=:p GROUP BY state", p=pid)}
    photos = st.db.scalar(f"""SELECT COUNT(DISTINCT f.image_id) FROM face_assignments a JOIN faces f ON f.id=a.face_id
        JOIN images i ON i.id=f.image_id WHERE a.person_id=:p AND a.state IN {KNOWN}
        AND i.trashed_at IS NULL AND i.missing_since IS NULL""", p=pid)
    refs = st.db.all("""SELECT f.id, f.quality, r.pinned, f.image_id FROM person_reference_faces r
                        JOIN faces f ON f.id=r.face_id WHERE r.person_id=:p ORDER BY r.pinned DESC, f.quality DESC""", p=pid)
    auto_refs = st.db.all("""SELECT f.id, f.quality, f.image_id FROM face_assignments a JOIN faces f ON f.id=a.face_id
        WHERE a.person_id=:p AND a.state='confirmed' AND f.quality >= 0.4
        AND f.id NOT IN (SELECT face_id FROM person_reference_faces WHERE person_id=:p)
        ORDER BY f.quality DESC LIMIT 30""", p=pid)
    related = st.db.all(f"""
        SELECT p2.id, p2.name, COUNT(DISTINCT f2.image_id) AS shared,
          (SELECT a3.face_id FROM face_assignments a3 JOIN faces f3 ON f3.id=a3.face_id WHERE a3.person_id=p2.id
             AND a3.state='confirmed' ORDER BY f3.quality DESC LIMIT 1) AS cover
        FROM face_assignments a JOIN faces f ON f.id=a.face_id
        JOIN faces f2 ON f2.image_id=f.image_id AND f2.id != f.id
        JOIN face_assignments a2 ON a2.face_id=f2.id AND a2.state IN {KNOWN} AND a2.person_id != :p
        JOIN people p2 ON p2.id=a2.person_id AND p2.hidden=0
        WHERE a.person_id=:p AND a.state IN {KNOWN}
        GROUP BY p2.id ORDER BY shared DESC LIMIT 12""", p=pid)
    dates = st.db.one(f"""SELECT MIN(i.taken_at) AS first, MAX(i.taken_at) AS last FROM face_assignments a
        JOIN faces f ON f.id=a.face_id JOIN images i ON i.id=f.image_id WHERE a.person_id=:p AND a.state IN {KNOWN}""", p=pid)
    rejected = st.db.scalar("SELECT COUNT(*) FROM rejected_matches WHERE person_id=:p", p=pid)
    tags = [t["name"] for t in st.db.all("""SELECT t.name FROM person_tags pt JOIN tags t ON t.id=pt.tag_id
                                           WHERE pt.person_id=:p ORDER BY t.name""", p=pid)]
    best = st.db.scalar("""SELECT a.face_id FROM face_assignments a JOIN faces f ON f.id=a.face_id
                           WHERE a.person_id=:p AND a.state='confirmed' ORDER BY f.quality DESC LIMIT 1""", p=pid)
    return {**p, "cover": p["cover_face_id"] or best, "photos": photos,
            "stats": {"confirmed": counts.get("confirmed", 0), "auto": counts.get("auto", 0),
                      "suggested": counts.get("suggested", 0), "rejected": rejected},
            "references": refs, "reference_candidates": auto_refs, "related": related,
            "first": dates["first"] if dates else None, "last": dates["last"] if dates else None, "tags": tags}


class PersonPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=5000)
    hidden: bool | None = None
    cover_face_id: int | None = None
    tags: list[str] | None = None


@router.patch("/people/{pid}")
def update_person(pid: int, body: PersonPatch, request: Request):
    st = get_state(request)
    _person(st, pid)
    with st.db.tx() as c:
        if body.name is not None:
            c.execute(text("UPDATE people SET name=:n WHERE id=:i"), {"n": body.name.strip(), "i": pid})
        if body.notes is not None:
            c.execute(text("UPDATE people SET notes=:n WHERE id=:i"), {"n": body.notes, "i": pid})
        if body.hidden is not None:
            c.execute(text("UPDATE people SET hidden=:h WHERE id=:i"), {"h": int(body.hidden), "i": pid})
        if body.cover_face_id is not None:
            ok = c.execute(text("SELECT 1 FROM face_assignments WHERE face_id=:f AND person_id=:p AND state='confirmed'"),
                           {"f": body.cover_face_id, "p": pid}).scalar()
            if not ok:
                raise HTTPException(400, "cover must be a confirmed face of this person")
            c.execute(text("UPDATE people SET cover_face_id=:f WHERE id=:i"), {"f": body.cover_face_id, "i": pid})
        if body.tags is not None:
            c.execute(text("DELETE FROM person_tags WHERE person_id=:p"), {"p": pid})
            for t in body.tags:
                t = t.strip()[:60]
                if t:
                    c.execute(text("INSERT OR IGNORE INTO tags(name) VALUES(:n)"), {"n": t})
                    c.execute(text("INSERT OR IGNORE INTO person_tags(person_id, tag_id) SELECT :p, id FROM tags WHERE name=:n"),
                              {"p": pid, "n": t})
        c.execute(text("UPDATE people SET updated_at=:t WHERE id=:i"), {"t": time.time(), "i": pid})
    return person_detail(pid, request)


@router.delete("/people/{pid}")
def delete_person(pid: int, request: Request):
    """Deletes the profile, its assignments, references and rejection memory. Photos are untouched."""
    st = get_state(request)
    p = _person(st, pid)
    with st.db.tx() as c:
        c.execute(text("DELETE FROM people WHERE id=:i"), {"i": pid})
        st.db.audit("person.delete", str(pid), {"name": p["name"]}, ip=client_ip(request), conn=c)
    _recompute(st)
    return {"ok": True}


class MergeIn(BaseModel):
    source_ids: list[int] = Field(min_length=1)


@router.post("/people/{pid}/merge")
def merge(pid: int, body: MergeIn, request: Request):
    """Merge source people into pid. Confirmations win over rejections that the merge makes contradictory."""
    st = get_state(request)
    _person(st, pid)
    now = time.time()
    with st.db.tx() as c:
        for sid in body.source_ids:
            if sid == pid:
                continue
            if not c.execute(text("SELECT 1 FROM people WHERE id=:i"), {"i": sid}).scalar():
                raise HTTPException(404, f"person {sid} not found")
            c.execute(text("UPDATE face_assignments SET person_id=:p, updated_at=:t WHERE person_id=:s"),
                      {"p": pid, "s": sid, "t": now})
            c.execute(text("INSERT OR IGNORE INTO person_reference_faces(person_id, face_id, pinned, added_at) "
                           "SELECT :p, face_id, pinned, added_at FROM person_reference_faces WHERE person_id=:s"),
                      {"p": pid, "s": sid})
            c.execute(text("INSERT OR IGNORE INTO rejected_matches(face_id, person_id, created_at) "
                           "SELECT face_id, :p, created_at FROM rejected_matches WHERE person_id=:s"), {"p": pid, "s": sid})
            c.execute(text("INSERT OR IGNORE INTO person_tags(person_id, tag_id) SELECT :p, tag_id FROM person_tags WHERE person_id=:s"),
                      {"p": pid, "s": sid})
            c.execute(text("DELETE FROM people WHERE id=:s"), {"s": sid})
        # drop rejections contradicting a confirmation of the merged identity
        c.execute(text("""DELETE FROM rejected_matches WHERE person_id=:p AND face_id IN
                          (SELECT face_id FROM face_assignments WHERE person_id=:p AND state='confirmed')"""), {"p": pid})
        st.db.audit("person.merge", str(pid), {"sources": body.source_ids}, ip=client_ip(request), conn=c)
    _recompute(st)
    return {"ok": True}


@router.get("/people/{pid}/faces")
def person_faces(pid: int, request: Request, state: str = "confirmed", offset: int = 0,
                 limit: int = Query(200, le=1000)):
    st = get_state(request)
    states = {"confirmed": "('confirmed')", "auto": "('auto')", "suggested": "('suggested')",
              "known": KNOWN}.get(state)
    if not states:
        raise HTTPException(400, "bad state")
    rows = st.db.all(f"""SELECT f.id, f.image_id, f.quality, f.det_score, a.state, a.score, a.margin,
            EXISTS (SELECT 1 FROM person_reference_faces r WHERE r.face_id=f.id AND r.person_id=:p) AS is_ref
        FROM face_assignments a JOIN faces f ON f.id=a.face_id JOIN images i ON i.id=f.image_id
        WHERE a.person_id=:p AND a.state IN {states} AND i.trashed_at IS NULL
        ORDER BY {'a.score DESC' if state == 'suggested' else 'i.taken_at DESC'}, f.id DESC
        LIMIT :l OFFSET :o""", p=pid, l=limit, o=offset)
    return {"faces": rows}


# ---------------------------------------------------------------- faces
class FacesIn(BaseModel):
    face_ids: list[int] = Field(min_length=1, max_length=5000)
    person_id: int | None = None


@router.post("/faces/confirm")
def confirm(body: FacesIn, request: Request):
    st = get_state(request)
    if body.person_id is None:
        raise HTTPException(400, "person_id required")
    _person(st, body.person_id)
    with st.db.tx() as c:
        _confirm(c, body.face_ids, body.person_id, time.time())
    _recompute(st)
    return {"ok": True}


@router.post("/faces/reject")
def reject(body: FacesIn, request: Request):
    """Record "this face is NOT this person" permanently; it becomes a hard negative."""
    st = get_state(request)
    if body.person_id is None:
        raise HTTPException(400, "person_id required")
    now = time.time()
    with st.db.tx() as c:
        for fid in body.face_ids:
            c.execute(text("INSERT OR IGNORE INTO rejected_matches(face_id, person_id, created_at) SELECT id, :p, :t FROM faces WHERE id=:f"),
                      {"f": fid, "p": body.person_id, "t": now})
            c.execute(text("DELETE FROM face_assignments WHERE face_id=:f AND person_id=:p"), {"f": fid, "p": body.person_id})
            c.execute(text("DELETE FROM person_reference_faces WHERE face_id=:f AND person_id=:p"), {"f": fid, "p": body.person_id})
            c.execute(text("UPDATE people SET cover_face_id=NULL WHERE id=:p AND cover_face_id=:f"), {"f": fid, "p": body.person_id})
    _recompute(st)
    return {"ok": True}


@router.post("/faces/unassign")
def unassign(body: FacesIn, request: Request):
    st = get_state(request)
    ids = ",".join(str(int(i)) for i in body.face_ids)
    with st.db.tx() as c:
        c.execute(text(f"DELETE FROM face_assignments WHERE face_id IN ({ids})"))
        c.execute(text(f"DELETE FROM person_reference_faces WHERE face_id IN ({ids})"))
    _recompute(st)
    return {"ok": True}


class RefIn(BaseModel):
    face_id: int
    person_id: int
    on: bool = True
    pinned: bool = False


@router.post("/faces/reference")
def reference(body: RefIn, request: Request):
    """Explicitly add/remove a reference face. Only confirmed faces can be references."""
    st = get_state(request)
    with st.db.tx() as c:
        if body.on:
            ok = c.execute(text("SELECT 1 FROM face_assignments WHERE face_id=:f AND person_id=:p AND state='confirmed'"),
                           {"f": body.face_id, "p": body.person_id}).scalar()
            if not ok:
                raise HTTPException(400, "confirm the face as this person first")
            c.execute(text("""INSERT INTO person_reference_faces(person_id, face_id, pinned, added_at) VALUES(:p,:f,:pin,:t)
                ON CONFLICT(person_id, face_id) DO UPDATE SET pinned=excluded.pinned"""),
                      {"p": body.person_id, "f": body.face_id, "pin": int(body.pinned), "t": time.time()})
        else:
            c.execute(text("DELETE FROM person_reference_faces WHERE face_id=:f AND person_id=:p"),
                      {"f": body.face_id, "p": body.person_id})
    _recompute(st)
    return {"ok": True}


@router.get("/faces/review")
def review(request: Request, limit: int = Query(300, le=2000)):
    """Suggested matches awaiting confirmation, best first, grouped client-side by person."""
    st = get_state(request)
    rows = st.db.all("""SELECT f.id, f.image_id, f.quality, a.person_id, a.score, a.margin, p.name AS person_name
        FROM face_assignments a JOIN faces f ON f.id=a.face_id JOIN people p ON p.id=a.person_id
        JOIN images i ON i.id=f.image_id WHERE a.state='suggested' AND i.trashed_at IS NULL AND p.hidden=0
        ORDER BY a.score DESC LIMIT :l""", l=limit)
    return {"faces": rows}


@router.get("/faces/unknown")
def unknown(request: Request, min_quality: float = 0.35, limit: int = Query(200, le=1000), offset: int = 0):
    """Unrecognised faces: clusters (largest first) and unclustered singles."""
    st = get_state(request)
    clusters = st.db.all(f"""SELECT f.cluster_id, COUNT(*) AS n, MAX(f.quality) AS q,
            (SELECT f2.id FROM faces f2 WHERE f2.cluster_id=f.cluster_id ORDER BY f2.quality DESC LIMIT 1) AS cover
        FROM faces f JOIN images i ON i.id=f.image_id
        WHERE f.cluster_id IS NOT NULL AND i.trashed_at IS NULL AND NOT EXISTS
          (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state IN {KNOWN})
        GROUP BY f.cluster_id ORDER BY n DESC LIMIT :l OFFSET :o""", l=limit, o=offset)
    singles = st.db.all(f"""SELECT f.id, f.image_id, f.quality FROM faces f JOIN images i ON i.id=f.image_id
        WHERE f.cluster_id IS NULL AND f.quality >= :q AND i.trashed_at IS NULL AND NOT EXISTS
          (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state IN {KNOWN})
        ORDER BY f.quality DESC LIMIT :l""", q=min_quality, l=limit)
    total = st.db.scalar(f"""SELECT COUNT(*) FROM faces f JOIN images i ON i.id=f.image_id WHERE i.trashed_at IS NULL
        AND NOT EXISTS (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state IN {KNOWN})""")
    low = st.db.scalar(f"""SELECT COUNT(*) FROM faces f WHERE f.quality < :q AND NOT EXISTS
        (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state IN {KNOWN})""", q=min_quality)
    return {"clusters": clusters, "singles": singles, "total_unknown": total, "low_quality": low}


@router.get("/clusters/{cid}/faces")
def cluster_faces(cid: int, request: Request):
    st = get_state(request)
    rows = st.db.all(f"""SELECT f.id, f.image_id, f.quality FROM faces f WHERE f.cluster_id=:c AND NOT EXISTS
        (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state IN {KNOWN}) ORDER BY f.quality DESC""", c=cid)
    return {"faces": rows}


@router.get("/faces/{face_id}/crop")
def face_crop(face_id: int, request: Request):
    st = get_state(request)
    f = st.db.one("""SELECT f.*, i.rel_path, i.mtime_ns, i.width, i.height, fo.path AS root FROM faces f
                     JOIN images i ON i.id=f.image_id JOIN folders fo ON fo.id=i.folder_id WHERE f.id=:i""", i=face_id)
    if not f:
        raise HTTPException(404)
    etag = f'"f{face_id}-{f["mtime_ns"]}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    dest = st.cfg.thumbs_dir / "faces" / f"{face_id % 256:02x}" / f"{face_id}-{f['mtime_ns']}.webp"
    if not dest.exists():
        src = _crop_source(st, f)
        img, scale = src
        w, h = f["x2"] - f["x1"], f["y2"] - f["y1"]
        cx, cy = (f["x1"] + f["x2"]) / 2, (f["y1"] + f["y2"]) / 2
        side = max(w, h) * 1.5
        box = [(cx - side / 2) * scale, (cy - side / 2) * scale, (cx + side / 2) * scale, (cy + side / 2) * scale]
        crop = img.crop(tuple(int(round(v)) for v in box)).resize((224, 224))
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        crop.save(tmp, "WEBP", quality=85)
        tmp.replace(dest)
    return FileResponse(dest, media_type="image/webp", headers=headers)


def _crop_source(st, f):
    """Prefer the original (sharpest); fall back to the cached 1280px preview when the drive is offline."""
    root = Path(f["root"])
    if root_available(root):
        try:
            p = safe_join(root, f["rel_path"])
            img = imaging.open_image(p, max_side=2560)
            return img, img.width / (f["width"] or img.width)
        except Exception:
            pass
    for cand in sorted((st.cfg.thumbs_dir / "l" / f"{f['image_id'] % 256:02x}").glob(f"{f['image_id']}-*.webp")):
        from PIL import Image
        img = Image.open(cand).convert("RGB")
        return img, img.width / (f["width"] or img.width)
    raise HTTPException(503, "original unavailable and no cached preview")


# ---------------------------------------------------------------- "same person" from a photo
_emb_cache: dict = {"key": None, "ids": None, "img": None, "mat": None}


def _all_embeddings(st):
    """All current-model face embeddings with their image ids, cached until faces are added or removed."""
    import numpy as np
    from ..faces.engine import EMBED_DIM, MODEL_ID
    key = tuple(st.db.one("""SELECT COUNT(*) AS n, COALESCE(MAX(face_id),0) AS m, COALESCE(SUM(face_id),0) AS s
        FROM face_embeddings WHERE model_id=:m""", m=MODEL_ID).values())
    if _emb_cache["key"] != key:
        rows = st.db.all("""SELECT f.id, f.image_id, e.vector FROM faces f JOIN face_embeddings e ON e.face_id=f.id
            WHERE e.model_id=:m AND e.dim=:d""", m=MODEL_ID, d=EMBED_DIM)
        _emb_cache.update(
            key=key,
            ids=np.array([r["id"] for r in rows], np.int64),
            img=np.array([r["image_id"] for r in rows], np.int64),
            mat=np.vstack([np.frombuffer(r["vector"], np.float32) for r in rows]) if rows else np.zeros((0, EMBED_DIM), np.float32),
        )
    return _emb_cache["ids"], _emb_cache["img"], _emb_cache["mat"]


@router.get("/faces/{face_id}/same-person")
def same_person(face_id: int, request: Request, limit: int = Query(120, ge=1, le=500)):
    """Photos of the person whose face this is.
    Named face (confirmed/auto): that person's photos. Unnamed face: photos with a face that looks like it,
    ranked by face similarity (only matches at or above the review-suggestion threshold)."""
    import numpy as np
    from .. import settings as S
    from ..queries import LIST_COLS, image_summary
    st = get_state(request)
    face = st.db.one(f"""SELECT f.id, f.image_id, a.person_id, p.name AS person_name FROM faces f
        LEFT JOIN face_assignments a ON a.face_id=f.id AND a.state IN {KNOWN}
        LEFT JOIN people p ON p.id=a.person_id WHERE f.id=:f""", f=face_id)
    if not face:
        raise HTTPException(404, "face not found")
    vis = "i.status='ok' AND i.trashed_at IS NULL AND i.missing_since IS NULL"
    if face["person_id"]:
        where = f"""{vis} AND i.id IN (SELECT f.image_id FROM face_assignments a JOIN faces f ON f.id=a.face_id
                     WHERE a.person_id=:p AND a.state IN {KNOWN})"""
        total = st.db.scalar(f"SELECT COUNT(*) FROM images i WHERE {where}", p=face["person_id"])
        rows = st.db.all(f"SELECT {LIST_COLS} FROM images i WHERE {where} ORDER BY i.taken_at DESC, i.id DESC LIMIT :l",
                         p=face["person_id"], l=limit)
        return {"mode": "person", "person": {"id": face["person_id"], "name": face["person_name"]},
                "total": total, "items": [image_summary(r) for r in rows]}

    ids, img, mat = _all_embeddings(st)
    pos = np.nonzero(ids == face_id)[0]
    if not len(pos):
        return {"mode": "lookalike", "total": 0, "items": [], "threshold": None}
    sims = mat @ mat[pos[0]]
    threshold = float(S.thresholds(st.db)["suggest"])
    keep = (sims >= threshold) & (img != face["image_id"])
    best: dict[int, float] = {}
    for i_id, s in zip(img[keep].tolist(), sims[keep].tolist()):
        if s > best.get(i_id, -1.0):
            best[i_id] = s
    ranked = sorted(best.items(), key=lambda kv: -kv[1])
    if not ranked:
        return {"mode": "lookalike", "total": 0, "items": [], "threshold": round(threshold, 3)}
    score = dict(ranked)
    cand = [i for i, _ in ranked[: limit * 2]]
    rows = st.db.all(f"SELECT {LIST_COLS} FROM images i WHERE {vis} AND i.id IN ({','.join(map(str, cand))})")
    items = sorted((dict(image_summary(r), score=round(score[r["id"]], 3)) for r in rows), key=lambda x: -x["score"])
    return {"mode": "lookalike", "total": len(ranked), "items": items[:limit], "threshold": round(threshold, 3)}
