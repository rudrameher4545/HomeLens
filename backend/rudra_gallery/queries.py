"""Image listing / search query builder with keyset (cursor) pagination.

Person-search semantics (documented in docs/ARCHITECTURE.md):
* a person "appears" in a photo when one of its faces has a *confirmed* or *auto* assignment to them
  (suggestions awaiting review do not count);
* ``people=A,B`` (AND) - every listed person appears;
* ``only=1`` - the listed people appear and every other *significant* face (quality >= 0.35) is assigned
  to one of them; low-quality background faces are ignored, unknown significant faces disqualify;
* ``min_faces=n`` - at least n significant faces detected (known or unknown);
* ``unknown=1`` - at least one significant face without a confirmed/auto assignment.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from datetime import date

SIG_Q = 0.35
SORTS = {
    "taken": "i.taken_at",
    "added": "i.added_at",
    "name": "i.filename COLLATE NOCASE",
    "size": "i.size",
    "resolution": "(COALESCE(i.width,0)*COALESCE(i.height,0))",
}
KNOWN = "a.state IN ('confirmed','auto')"


@dataclass
class Filters:
    sort: str = "taken"
    order: str = "desc"
    folder_id: int | None = None
    dir: str | None = None
    recursive: bool = False
    favorite: bool = False
    album_id: int | None = None
    people: list[int] | None = None
    only: bool = False
    min_faces: int | None = None
    unknown: bool = False
    q: str | None = None
    date_from: float | None = None
    date_to: float | None = None
    min_width: int | None = None
    min_height: int | None = None
    ext: list[str] | None = None
    tags: list[str] | None = None
    added_days: int | None = None
    trashed: bool = False
    ids: list[int] | None = None
    kind: str | None = None  # image | video
    place: str | None = None
    smile: bool = False
    memory_day: str | None = None
    geo: tuple[float, float, float, float] | None = None


def encode_cursor(v, i) -> str:
    return base64.urlsafe_b64encode(json.dumps([v, i]).encode()).decode()


def decode_cursor(c: str):
    v, i = json.loads(base64.urlsafe_b64decode(c.encode()))
    return v, int(i)


def build_where(f: Filters) -> tuple[list[str], dict]:
    w: list[str] = ["i.status='ok'", "i.missing_since IS NULL"]
    p: dict = {}
    w.append("i.trashed_at IS NOT NULL" if f.trashed else "i.trashed_at IS NULL")
    if f.folder_id is not None:
        w.append("i.folder_id=:folder_id")
        p["folder_id"] = f.folder_id
        if f.dir is not None:
            if f.recursive and f.dir:
                w.append("(i.rel_dir=:dir OR i.rel_dir LIKE :dirlike ESCAPE '\\')")
                p["dirlike"] = _like_escape(f.dir) + "/%"
            elif not f.recursive:
                w.append("i.rel_dir=:dir")
            p["dir"] = f.dir
    if f.favorite:
        w.append("EXISTS (SELECT 1 FROM favorites fv WHERE fv.image_id=i.id)")
    if f.album_id is not None:
        w.append("EXISTS (SELECT 1 FROM album_images ai WHERE ai.image_id=i.id AND ai.album_id=:album_id)")
        p["album_id"] = f.album_id
    for n, pid in enumerate(f.people or []):
        # uncorrelated IN-set: SQLite materialises it once (a correlated EXISTS was O(images x faces))
        expression = " AND f.smile=1" if f.smile else ""
        w.append(f"""i.id IN (SELECT f.image_id FROM face_assignments a JOIN faces f ON f.id=a.face_id
                    WHERE a.person_id=:p{n} AND {KNOWN}{expression})""")
        p[f"p{n}"] = pid
    if f.smile and not f.people:
        w.append("i.id IN (SELECT f.image_id FROM faces f WHERE f.smile=1)")
    if f.place:
        w.append("""(instr(lower('|' || i.place || '|'),lower(:place))>0 OR
                   (COALESCE(i.place,'')='' AND (i.rel_dir LIKE :place_hint ESCAPE '\\' OR
                    EXISTS (SELECT 1 FROM image_tags it JOIN tags t ON t.id=it.tag_id
                            WHERE it.image_id=i.id AND t.name=:place_name))))""")
        p.update(place=f"|{f.place}|", place_hint=f"%{_like_escape(f.place)}%", place_name=f.place)
    if f.memory_day:
        w.append("""i.taken_source IN ('exif','metadata') AND
                    strftime('%m-%d', i.taken_at, 'unixepoch', 'localtime')=:memory_day AND
                    i.taken_at < :current_year""")
        p.update(memory_day=f.memory_day,
                 current_year=time.mktime(date(date.today().year, 1, 1).timetuple()))
    if f.geo:
        w.append("i.latitude>=:south AND i.longitude>=:west AND i.latitude<:north AND i.longitude<:east")
        p.update(zip(("south", "west", "north", "east"), f.geo))
    if f.only and f.people:
        plist = ",".join(f":p{n}" for n in range(len(f.people)))
        w.append(f"""NOT EXISTS (SELECT 1 FROM faces f LEFT JOIN face_assignments a ON a.face_id=f.id AND {KNOWN}
                    WHERE f.image_id=i.id AND f.quality>=:sigq AND (a.person_id IS NULL OR a.person_id NOT IN ({plist})))""")
        p["sigq"] = SIG_Q
    if f.min_faces:
        w.append("(SELECT COUNT(*) FROM faces f WHERE f.image_id=i.id AND f.quality>=:sigq) >= :minf")
        p["sigq"] = SIG_Q
        p["minf"] = f.min_faces
    if f.unknown:
        w.append(f"""EXISTS (SELECT 1 FROM faces f WHERE f.image_id=i.id AND f.quality>=:sigq AND NOT EXISTS
                    (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND {KNOWN}))""")
        p["sigq"] = SIG_Q
    if f.q:
        terms = [t for t in f.q.split() if t][:6]
        for n, t in enumerate(terms):
            w.append(f"""(i.filename LIKE :q{n} ESCAPE '\\' OR i.rel_dir LIKE :q{n} ESCAPE '\\'
                       OR EXISTS (SELECT 1 FROM image_tags it JOIN tags t ON t.id=it.tag_id WHERE it.image_id=i.id AND t.name LIKE :q{n} ESCAPE '\\')
                       OR EXISTS (SELECT 1 FROM album_images ai JOIN albums al ON al.id=ai.album_id WHERE ai.image_id=i.id AND al.name LIKE :q{n} ESCAPE '\\')
                       OR EXISTS (SELECT 1 FROM faces f JOIN face_assignments a ON a.face_id=f.id JOIN people pe ON pe.id=a.person_id
                                  WHERE f.image_id=i.id AND {KNOWN} AND pe.name LIKE :q{n} ESCAPE '\\'))""")
            p[f"q{n}"] = f"%{_like_escape(t)}%"
    if f.date_from is not None:
        w.append("i.taken_at >= :df")
        p["df"] = f.date_from
    if f.date_to is not None:
        w.append("i.taken_at < :dt")
        p["dt"] = f.date_to
    if f.min_width:
        w.append("i.width >= :mw")
        p["mw"] = f.min_width
    if f.min_height:
        w.append("i.height >= :mh")
        p["mh"] = f.min_height
    if f.ext:
        exts = []
        for n, e in enumerate(f.ext[:10]):
            e = "." + e.lower().lstrip(".")
            p[f"e{n}"] = e
            exts.append(f":e{n}")
            if e == ".jpg":
                p[f"e{n}x"] = ".jpeg"
                exts.append(f":e{n}x")
        w.append(f"i.ext IN ({','.join(exts)})")
    for n, t in enumerate(f.tags or []):
        w.append(f"EXISTS (SELECT 1 FROM image_tags it JOIN tags t ON t.id=it.tag_id WHERE it.image_id=i.id AND t.name=:t{n})")
        p[f"t{n}"] = t
    if f.added_days:
        w.append("i.added_at >= :ad")
        p["ad"] = time.time() - f.added_days * 86400
    if f.kind in ("image", "video"):
        w.append("i.media_kind=:kind")
        p["kind"] = f.kind
    if f.ids is not None:
        w.append(f"i.id IN ({','.join(str(int(x)) for x in f.ids) or 'NULL'})")
    return w, p


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


LIST_COLS = """i.id, i.width, i.height, i.taken_at, i.added_at, i.filename, i.size, i.mtime_ns, i.user_rotation,
               i.face_count, i.ext, i.folder_id, i.media_kind, i.duration,
               EXISTS (SELECT 1 FROM favorites fv WHERE fv.image_id=i.id) AS favorite"""


def list_images(db, f: Filters, cursor: str | None, limit: int) -> dict:
    if f.sort == "relevance" and f.ids:
        order = " ".join(f"WHEN {int(id_)} THEN {n}" for n, id_ in enumerate(f.ids))
        key = f"CASE i.id {order} END"
        desc = False
    else:
        key = SORTS.get(f.sort, SORTS["taken"])
        desc = f.order != "asc"
    where, params = build_where(f)
    if cursor:
        cv, cid = decode_cursor(cursor)
        op = "<" if desc else ">"
        where.append(f"({key} {op} :cv OR ({key} = :cv AND i.id {op} :cid))")
        params.update(cv=cv, cid=cid)
    direction = "DESC" if desc else "ASC"
    sql = (f"SELECT {LIST_COLS}, {key} AS sortv FROM images i WHERE {' AND '.join(where)} "
           f"ORDER BY {key} {direction}, i.id {direction} LIMIT :lim")
    params["lim"] = limit + 1
    rows = db.all(sql, **params)
    more = len(rows) > limit
    rows = rows[:limit]
    nxt = encode_cursor(rows[-1]["sortv"], rows[-1]["id"]) if more and rows else None
    return {"items": [image_summary(r) for r in rows], "next_cursor": nxt}


def count_images(db, f: Filters) -> int:
    where, params = build_where(f)
    return db.scalar(f"SELECT COUNT(*) FROM images i WHERE {' AND '.join(where)}", **params)


def image_summary(r: dict) -> dict:
    w, h = r["width"] or 1, r["height"] or 1
    if r["user_rotation"] in (90, 270):
        w, h = h, w
    return {
        "id": r["id"], "w": w, "h": h, "taken_at": r["taken_at"], "added_at": r["added_at"],
        "filename": r["filename"], "size": r["size"], "favorite": bool(r["favorite"]),
        "faces": r["face_count"], "v": f"{r['mtime_ns']}-{r['user_rotation']}", "ext": r["ext"],
        "kind": r.get("media_kind") or "image", "duration": r.get("duration"),
    }
