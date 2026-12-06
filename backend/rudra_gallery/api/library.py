"""Folders, albums and duplicate review."""
from __future__ import annotations

import json
import time
from collections import defaultdict

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from .. import security
from ..app import client_ip, get_state
from ..queries import LIST_COLS, image_summary
from ..safety import UnsafePathError, is_within, root_available, validate_library_root

router = APIRouter(prefix="/api")


def require_local(request: Request) -> None:
    ip = client_ip(request)
    if not (security.is_this_mac(ip)):
        raise HTTPException(403, "This action is only available on the Mac itself (open the app on the Mac).")


# ---------------------------------------------------------------- folders
@router.get("/folders")
def folders(request: Request):
    st = get_state(request)
    rows = st.db.all("SELECT * FROM folders ORDER BY label COLLATE NOCASE")
    for r in rows:
        r["excluded"] = json.loads(r["excluded"])
        r["available"] = root_available(__import__("pathlib").Path(r["path"]))
    return {"folders": rows, "can_edit": security.is_this_mac(client_ip(request))}


class FolderIn(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    excluded: list[str] = []
    label: str | None = None


@router.post("/folders")
def add_folder(body: FolderIn, request: Request):
    require_local(request)
    st = get_state(request)
    try:
        real = validate_library_root(body.path, st.cfg.data_dir)
    except UnsafePathError as e:
        raise HTTPException(400, str(e))
    from pathlib import Path
    for f in st.db.all("SELECT path FROM folders"):
        if is_within(real, Path(f["path"])) or is_within(Path(f["path"]), real):
            raise HTTPException(409, f"overlaps an existing library folder: {f['path']}")
    with st.db.tx() as c:
        r = c.execute(text("INSERT INTO folders(path,label,excluded,created_at) VALUES(:p,:l,:e,:t)"),
                      {"p": str(real), "l": (body.label or real.name)[:120], "e": json.dumps(body.excluded), "t": time.time()})
        fid = r.lastrowid
        st.db.audit("folder.add", str(real), ip=client_ip(request), conn=c)
    st.worker.enqueue("scan", {"folder_ids": [fid]}, dedupe=False)
    return {"id": fid, "path": str(real)}


# ---------------------------------------------------------------- folder picker (Mac only)
_BROWSE_MAX_DIRS = 500
_COUNT_MAX_ENTRIES = 5000


def _check_addable(real, st) -> str | None:
    """Why `real` cannot be added as a library root, or None if it can."""
    from pathlib import Path
    try:
        validate_library_root(str(real), st.cfg.data_dir)
    except UnsafePathError as e:
        return str(e)
    for f in st.db.all("SELECT path FROM folders"):
        fp = Path(f["path"])
        if real == fp:
            return "already in your library"
        if is_within(real, fp) or is_within(fp, real):
            return f"overlaps a library folder ({fp.name})"
    return None


@router.get("/fs/places")
def fs_places(request: Request):
    """Starting points for the folder picker: common home folders and connected drives."""
    import os
    from pathlib import Path
    require_local(request)
    home = Path.home()
    places = [{"name": n, "path": str(home / n), "kind": "folder"}
              for n in ("Pictures", "Desktop", "Documents", "Downloads", "Movies") if (home / n).is_dir()]
    places.insert(0, {"name": "Home", "path": str(home), "kind": "home"})
    vols = Path("/Volumes")
    if vols.is_dir():
        for v in sorted(vols.iterdir(), key=lambda x: x.name.lower()):
            if v.name.startswith(".") or v.name.startswith("com.apple") or v.name == "Recovery":
                continue
            if v.is_symlink() or not os.path.ismount(v):   # skip the boot-volume alias
                continue
            places.append({"name": v.name, "path": str(v), "kind": "drive"})
    return {"places": places}


@router.get("/fs/browse")
def fs_browse(request: Request, path: str):
    """List the sub-folders of `path` (names only, no files) and count images directly inside it."""
    import os
    from pathlib import Path
    from ..safety import SUPPORTED_EXTS
    require_local(request)
    st = get_state(request)
    if "\x00" in path or not os.path.isabs(os.path.expanduser(path)):
        raise HTTPException(400, "path must be absolute")
    real = Path(os.path.realpath(os.path.expanduser(path)))
    if not real.is_dir():
        raise HTTPException(404, "folder not found (is the drive connected?)")
    dirs, images, scanned, truncated = [], 0, 0, False
    try:
        with os.scandir(real) as it:
            for e in it:
                scanned += 1
                if scanned > _COUNT_MAX_ENTRIES:
                    truncated = True
                    break
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir():
                        if not e.name.endswith((".photoslibrary", ".app", ".bundle")):
                            dirs.append(e.name)
                    elif os.path.splitext(e.name)[1].lower() in SUPPORTED_EXTS:
                        images += 1
                except OSError:
                    continue
    except PermissionError:
        raise HTTPException(403, "macOS denied access to this folder (System Settings > Privacy & Security > Full Disk Access)")
    dirs.sort(key=str.lower)
    parent = str(real.parent) if real.parent != real else None
    return {"path": str(real), "name": real.name or str(real), "parent": parent,
            "dirs": dirs[:_BROWSE_MAX_DIRS], "more_dirs": max(0, len(dirs) - _BROWSE_MAX_DIRS),
            "images_here": images, "count_truncated": truncated,
            "blocker": _check_addable(real, st)}


class FolderPatch(BaseModel):
    excluded: list[str] | None = None
    enabled: bool | None = None
    label: str | None = None


@router.patch("/folders/{fid}")
def patch_folder(fid: int, body: FolderPatch, request: Request):
    require_local(request)
    st = get_state(request)
    if body.excluded is not None:
        st.db.exec("UPDATE folders SET excluded=:e WHERE id=:i", e=json.dumps([x.strip() for x in body.excluded if x.strip()]), i=fid)
    if body.enabled is not None:
        st.db.exec("UPDATE folders SET enabled=:e WHERE id=:i", e=int(body.enabled), i=fid)
    if body.label:
        st.db.exec("UPDATE folders SET label=:l WHERE id=:i", l=body.label[:120], i=fid)
    return {"ok": True}


@router.delete("/folders/{fid}")
def remove_folder(fid: int, request: Request):
    """Stop tracking a folder: removes its records (faces, labels on its images). Files are NOT touched."""
    require_local(request)
    st = get_state(request)
    f = st.db.one("SELECT * FROM folders WHERE id=:i", i=fid)
    if not f:
        raise HTTPException(404)
    with st.db.tx() as c:
        c.execute(text("DELETE FROM folders WHERE id=:i"), {"i": fid})
        st.db.audit("folder.remove", f["path"], ip=client_ip(request), conn=c)
    return {"ok": True}


class RescanIn(BaseModel):
    folder_ids: list[int] | None = None


@router.post("/folders/rescan")
def rescan(body: RescanIn, request: Request):
    st = get_state(request)
    jid = st.worker.enqueue("scan", {"folder_ids": body.folder_ids} if body.folder_ids else {}, dedupe=not body.folder_ids)
    return {"job_id": jid}


@router.get("/folders/{fid}/dirs")
def dirs(fid: int, request: Request, dir: str = ""):
    """Immediate sub-directories of `dir` within a library folder, with recursive photo counts."""
    st = get_state(request)
    like = dir.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%" if dir else "%"
    rows = st.db.all("""SELECT rel_dir, COUNT(*) AS n, MAX(id) AS sample FROM images WHERE folder_id=:f AND status='ok'
                        AND trashed_at IS NULL AND missing_since IS NULL AND (rel_dir=:d OR rel_dir LIKE :l ESCAPE '\\')
                        GROUP BY rel_dir""", f=fid, d=dir, l=like)
    children: dict[str, dict] = {}
    here = 0
    for r in rows:
        if r["rel_dir"] == dir:
            here = r["n"]
            continue
        rest = r["rel_dir"][len(dir) + 1:] if dir else r["rel_dir"]
        name = rest.split("/")[0]
        c = children.setdefault(name, {"name": name, "path": f"{dir}/{name}" if dir else name, "count": 0, "sample": r["sample"]})
        c["count"] += r["n"]
    return {"dir": dir, "count_here": here, "children": sorted(children.values(), key=lambda c: c["name"].lower())}


# ---------------------------------------------------------------- albums
class AlbumIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    image_ids: list[int] = []


@router.get("/albums")
def albums(request: Request):
    st = get_state(request)
    rows = st.db.all("""SELECT al.*, COUNT(ai.image_id) AS n,
          COALESCE(al.cover_image_id, (SELECT ai2.image_id FROM album_images ai2 JOIN images i ON i.id=ai2.image_id
             WHERE ai2.album_id=al.id AND i.trashed_at IS NULL ORDER BY ai2.added_at DESC LIMIT 1)) AS cover
        FROM albums al LEFT JOIN album_images ai ON ai.album_id=al.id GROUP BY al.id ORDER BY al.updated_at DESC""")
    return {"albums": rows}


@router.post("/albums")
def create_album(body: AlbumIn, request: Request):
    st = get_state(request)
    now = time.time()
    with st.db.tx() as c:
        r = c.execute(text("INSERT INTO albums(name, description, created_at, updated_at) VALUES(:n,:d,:t,:t)"),
                      {"n": body.name.strip(), "d": body.description, "t": now})
        aid = r.lastrowid
        for i in body.image_ids:
            c.execute(text("INSERT OR IGNORE INTO album_images(album_id, image_id, added_at) SELECT :a, id, :t FROM images WHERE id=:i"),
                      {"a": aid, "i": i, "t": now})
    return {"id": aid}


@router.get("/albums/{aid}")
def album(aid: int, request: Request):
    st = get_state(request)
    a = st.db.one("SELECT al.*, (SELECT COUNT(*) FROM album_images WHERE album_id=al.id) AS n FROM albums al WHERE id=:i", i=aid)
    if not a:
        raise HTTPException(404)
    return a


class AlbumPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    cover_image_id: int | None = None
    add: list[int] = []
    remove: list[int] = []


@router.patch("/albums/{aid}")
def patch_album(aid: int, body: AlbumPatch, request: Request):
    st = get_state(request)
    if not st.db.scalar("SELECT 1 FROM albums WHERE id=:i", i=aid):
        raise HTTPException(404)
    now = time.time()
    with st.db.tx() as c:
        if body.name is not None:
            c.execute(text("UPDATE albums SET name=:n WHERE id=:i"), {"n": body.name.strip(), "i": aid})
        if body.description is not None:
            c.execute(text("UPDATE albums SET description=:d WHERE id=:i"), {"d": body.description[:2000], "i": aid})
        if body.cover_image_id is not None:
            c.execute(text("UPDATE albums SET cover_image_id=:c WHERE id=:i"), {"c": body.cover_image_id, "i": aid})
        for i in body.add:
            c.execute(text("INSERT OR IGNORE INTO album_images(album_id, image_id, added_at) SELECT :a, id, :t FROM images WHERE id=:i"),
                      {"a": aid, "i": i, "t": now})
        for i in body.remove:
            c.execute(text("DELETE FROM album_images WHERE album_id=:a AND image_id=:i"), {"a": aid, "i": i})
        c.execute(text("UPDATE albums SET updated_at=:t WHERE id=:i"), {"t": now, "i": aid})
    return {"ok": True}


@router.delete("/albums/{aid}")
def delete_album(aid: int, request: Request):
    st = get_state(request)
    st.db.exec("DELETE FROM albums WHERE id=:i", i=aid)
    st.db.audit("album.delete", str(aid), ip=client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- duplicates
def _chunks(h: int) -> list[tuple[int, int]]:
    u = h & 0xFFFFFFFFFFFFFFFF
    widths = [13, 13, 13, 13, 12]
    out, shift = [], 0
    for n, w in enumerate(widths):
        out.append((n, (u >> shift) & ((1 << w) - 1)))
        shift += w
    return out


def similar_groups(rows: list[dict], max_dist: int = 4) -> list[list[int]]:
    """Group images whose 64-bit pHash differs by <= max_dist bits (<=4 guaranteed found via 5-way
    multi-index hashing: two hashes within 4 bits must agree exactly on at least one of 5 chunks)."""
    from ..imaging import hamming
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for idx, r in enumerate(rows):
        for key in _chunks(r["phash"]):
            buckets[key].append(idx)
    parent = list(range(len(rows)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for members in buckets.values():
        if len(members) < 2 or len(members) > 2000:
            continue
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                if find(i) == find(j):
                    continue
                if rows[i]["sha256"] != rows[j]["sha256"] and hamming(rows[i]["phash"], rows[j]["phash"]) <= max_dist:
                    parent[find(i)] = find(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)
    return [g for g in groups.values() if len(g) > 1]


def _best(items: list[dict]) -> int:
    return max(items, key=lambda r: ((r["w"] or 0) * (r["h"] or 0), r["size"], -r["taken_at"]))["id"]


@router.get("/duplicates")
def duplicates(request: Request, kind: str = "exact", limit: int = 200):
    st = get_state(request)
    base = "i.status='ok' AND i.trashed_at IS NULL AND i.missing_since IS NULL"
    if kind == "exact":
        shas = st.db.all(f"""SELECT sha256 FROM images i WHERE {base} AND sha256 IS NOT NULL
                             GROUP BY sha256 HAVING COUNT(*) > 1 LIMIT :l""", l=limit)
        groups_ids = []
        for s in shas:
            groups_ids.append([r["id"] for r in st.db.all(f"SELECT id FROM images i WHERE {base} AND sha256=:s", s=s["sha256"])])
    elif kind == "similar":
        rows = st.db.all(f"SELECT id, phash, sha256 FROM images i WHERE {base} AND phash IS NOT NULL")
        groups_ids = [[rows[i]["id"] for i in g] for g in similar_groups(rows)][:limit]
    else:
        raise HTTPException(400, "kind must be exact or similar")
    out = []
    for ids in groups_ids:
        rows = st.db.all(f"""SELECT {LIST_COLS}, fo.path || '/' || i.rel_path AS path, i.sha256 FROM images i
                             JOIN folders fo ON fo.id=i.folder_id WHERE i.id IN ({','.join(map(str, ids))})""")
        items = [{**image_summary(r), "path": r["path"], "sha256": r["sha256"]} for r in rows]
        out.append({"items": items, "suggested_keep": _best(items)})
    return {"kind": kind, "groups": out}
