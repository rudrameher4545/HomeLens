#!/usr/bin/env python3
"""Measure real latency of a running server, plus a synthetic large-library query benchmark.

  benchmark.py http  --url http://localhost:8080 --password-file FILE   # live server, real images
  benchmark.py scale --rows 100000                                      # synthetic metadata rows (no images)
  benchmark.py files PHOTO_DIR                                         # real files, temporary database and cache
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def pct(xs, p):
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1)))))
    return xs[k]


def summary(name, ms):
    return {"name": name, "n": len(ms), "p50_ms": round(pct(ms, 50), 2), "p95_ms": round(pct(ms, 95), 2),
            "max_ms": round(max(ms), 2), "mean_ms": round(statistics.mean(ms), 2)}


def bench_http(url: str, password: str) -> list[dict]:
    import httpx
    c = httpx.Client(base_url=url, timeout=60, verify=os.environ.get("RG_CA", True))
    r = c.post("/api/auth/login", json={"password": password})
    r.raise_for_status()
    out = []

    def timed(path, n=1, **kw):
        ts = []
        for _ in range(n):
            t = time.perf_counter()
            resp = c.get(path, **kw)
            if resp.status_code >= 400:
                resp.raise_for_status()
            ts.append((time.perf_counter() - t) * 1000)
        return ts, resp

    ts, first = timed("/api/images?limit=200&count=1", 30)
    out.append(summary("GET /api/images (first page, 200 items, with count)", ts))
    cur = first.json()["next_cursor"]
    ts = []
    while cur:
        t = time.perf_counter()
        p = c.get(f"/api/images?limit=200&cursor={cur}").json()
        ts.append((time.perf_counter() - t) * 1000)
        cur = p["next_cursor"]
    if ts:
        out.append(summary("GET /api/images (cursor pages)", ts))
    ids = [i["id"] for i in first.json()["items"]][:120]
    for name, path in [("GET /api/people", "/api/people"), ("GET /api/stats", "/api/stats"),
                       ("GET /api/timeline", "/api/timeline"), ("GET /api/images/{id} detail", f"/api/images/{ids[0]}")]:
        out.append(summary(name, timed(path, 30)[0]))
    # thumbnails: warm (on-disk cache, no browser cache) and 304 revalidation
    warm = [timed(f"/api/images/{i}/thumb/m")[0][0] for i in ids]
    out.append(summary("GET thumb 512px (server disk cache, no browser cache)", warm))
    etag = c.get(f"/api/images/{ids[0]}/thumb/m").headers["etag"]
    out.append(summary("GET thumb 512px conditional -> 304", timed(f"/api/images/{ids[0]}/thumb/m", 50, headers={"if-none-match": etag})[0]))
    # cold: delete cached medium thumbs for a sample and time regeneration from the original
    data_dir = Path(os.environ.get("RG_DATA_DIR", Path.home() / "Library/Application Support/RudraGalleryAI"))
    cold_ids = ids[-20:]
    for i in cold_ids:
        for p in (data_dir / "thumbs" / "m" / f"{i % 256:02x}").glob(f"{i}-*.webp"):
            p.unlink()
    out.append(summary("GET thumb 512px COLD (decode original + encode WebP)", [timed(f"/api/images/{i}/thumb/m")[0][0] for i in cold_ids]))
    out.append(summary("GET thumb 1280px preview (cached)", [timed(f"/api/images/{i}/thumb/l")[0][0] for i in ids[:40]]))
    return out


def bench_scale(rows: int) -> list[dict]:
    import numpy as np
    from rudra_gallery.db import DB, make_engine, migrate
    from rudra_gallery.discovery import rank_scenes
    from rudra_gallery.queries import Filters, count_images, list_images
    from sqlalchemy import text
    td = Path(tempfile.mkdtemp())
    eng = make_engine(td / "g.db")
    migrate(eng, td / "g.db")
    db = DB(eng)
    rnd = random.Random(1)
    t0 = time.perf_counter()
    with db.tx() as c:
        c.execute(text("INSERT INTO folders(id,path,label,created_at) VALUES(1,'/synthetic','s',0)"))
        c.execute(text("INSERT INTO people(id,name,created_at,updated_at) VALUES(1,'A',0,0),(2,'B',0,0)"))
        batch = []
        for i in range(1, rows + 1):
            batch.append({"i": i, "p": f"d{i % 500}/IMG_{i}.jpg", "d": f"d{i % 500}", "f": f"IMG_{i}.jpg",
                          "s": rnd.randint(100_000, 9_000_000), "t": 1.6e9 + rnd.random() * 2e8,
                          "w": rnd.choice([4032, 3024, 1920]), "h": rnd.choice([3024, 4032, 1080])})
            if len(batch) == 5000:
                c.execute(text("""INSERT INTO images(id,folder_id,rel_path,rel_dir,filename,ext,size,mtime_ns,taken_at,
                    added_at,updated_at,width,height,face_status) VALUES(:i,1,:p,:d,:f,'.jpg',:s,1,:t,:t,:t,:w,:h,'done')"""), batch)
                batch = []
        if batch:
            c.execute(text("""INSERT INTO images(id,folder_id,rel_path,rel_dir,filename,ext,size,mtime_ns,taken_at,
                added_at,updated_at,width,height,face_status) VALUES(:i,1,:p,:d,:f,'.jpg',:s,1,:t,:t,:t,:w,:h,'done')"""), batch)
        # ~1 face per 3 images, ~half assigned to person 1 or 2
        faces = [{"id": k, "img": rnd.randint(1, rows), "q": rnd.random()} for k in range(1, rows // 3)]
        c.execute(text("""INSERT INTO faces(id,image_id,model_id,x1,y1,x2,y2,det_score,landmarks,quality,blur,yaw,roll,size_px,created_at)
            VALUES(:id,:img,'m',0,0,1,1,0.9,'[]',:q,100,0,0,100,0)"""), faces)
        c.execute(text("""INSERT INTO face_assignments(face_id,person_id,state,source,updated_at)
            SELECT id, 1 + (id % 2), 'confirmed', 'user', 0 FROM faces WHERE id % 4 < 2"""))
    load_s = time.perf_counter() - t0
    out = [{"name": f"synthetic insert of {rows} images + {rows//3} faces", "seconds": round(load_s, 2)}]

    def time_fn(name, fn, n=20):
        ts = []
        for _ in range(n):
            t = time.perf_counter()
            fn()
            ts.append((time.perf_counter() - t) * 1000)
        out.append(summary(name, ts))

    first = list_images(db, Filters(), None, 200)
    time_fn("list first page (taken desc)", lambda: list_images(db, Filters(), None, 200))
    deep = first["next_cursor"]
    for _ in range(200):
        deep = list_images(db, Filters(), deep, 200)["next_cursor"]
    time_fn("list page 200 deep (cursor)", lambda: list_images(db, Filters(), deep, 200))
    time_fn("list sort=name", lambda: list_images(db, Filters(sort="name", order="asc"), None, 200))
    time_fn("count all", lambda: count_images(db, Filters()), 5)
    time_fn("person A", lambda: list_images(db, Filters(people=[1]), None, 200), 10)
    time_fn("person A AND B", lambda: list_images(db, Filters(people=[1, 2]), None, 200), 10)
    time_fn("text search 'IMG_99'", lambda: list_images(db, Filters(q="IMG_99"), None, 200), 10)
    time_fn("folder dir browse", lambda: list_images(db, Filters(folder_id=1, dir="d42"), None, 200), 10)
    with db.tx() as c:
        c.execute(text("""UPDATE images SET taken_source='exif',
                         exif_json='{"GPS":[15.49,73.83]}' WHERE id % 10=0"""))
        c.execute(text("UPDATE images SET sha256='synthetic'"))
        rng = np.random.default_rng(42)
        for start in range(1, rows + 1, 1000):
            end = min(rows + 1, start + 1000)
            vectors = rng.standard_normal((end - start, 512), dtype=np.float32).astype("<f2")
            c.execute(text("INSERT INTO scene_embeddings VALUES(:i,'synthetic',:v)"),
                      [{"i": i, "v": v.tobytes()} for i, v in zip(range(start, end), vectors)])
    time_fn("GPS box, 10% geotagged", lambda: list_images(db, Filters(geo=(15, 73, 16, 74)), None, 200))
    time_fn("on this day, 10% with capture date", lambda: count_images(db, Filters(memory_day="12-09")))
    query = rng.standard_normal(512, dtype=np.float32)
    time_fn("scene rank (512d synthetic vectors, top 120)", lambda: rank_scenes(db, query), 10)
    out.append({"name": "db size MB", "value": round((td / "g.db").stat().st_size / 1e6, 1)})
    eng.dispose()
    import shutil
    shutil.rmtree(td)
    return out


def bench_files(root: Path) -> list[dict]:
    from rudra_gallery.config import load_config
    from rudra_gallery.db import DB, make_engine, migrate
    from rudra_gallery.discovery import index_discovery, rank_scenes
    from rudra_gallery.scanner import scan_folder
    from rudra_gallery.worker import Worker

    root = root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("PHOTO_DIR must be a directory")
    out = []
    with tempfile.TemporaryDirectory(prefix="rudra-gallery-bench-") as temp:
        cfg = load_config(data_dir=Path(temp))
        cfg.ensure_dirs()
        engine = make_engine(cfg.db_path)
        try:
            migrate(engine, cfg.db_path)
            db = DB(engine)
            db.exec("INSERT INTO folders(id,path,label,created_at) VALUES(1,:path,'benchmark',0)", path=str(root))
            worker = Worker(db, cfg)
            t = time.perf_counter()
            scanned = scan_folder(db, cfg, 1)
            out.append({"name": "scan (SHA-256, metadata, thumbnails)", "seconds": round(time.perf_counter() - t, 3), **scanned})
            if worker.engine_status()["models_present"]:
                jid = worker.enqueue("faces")
                t = time.perf_counter()
                result = worker._job_faces(jid, lambda: False)
                out.append({"name": "face detection and embedding", "seconds": round(time.perf_counter() - t, 3), **result})
            t = time.perf_counter()
            result = index_discovery(db, cfg.thumbs_dir, worker.clip, lambda: False, lambda: None, lambda *_: None)
            out.append({"name": "MobileCLIP, place and expression indexing", "seconds": round(time.perf_counter() - t, 3), **result})
            if result["scenes"]:
                rank_scenes(db, worker.clip.query("cat"))
                times = []
                for query in ("sunset", "birthday cake", "dog", "coffee", "cat") * 4:
                    t = time.perf_counter()
                    rank_scenes(db, worker.clip.query(query))
                    times.append((time.perf_counter() - t) * 1000)
                out.append(summary("warm scene search (Core ML text + vector rank)", times))
        finally:
            engine.dispose()
    return out


def env_info():
    import psutil
    return {"machine": platform.machine(), "macos": platform.mac_ver()[0], "python": platform.python_version(),
            "cpu": os.popen("sysctl -n machdep.cpu.brand_string").read().strip(), "ram_gb": round(psutil.virtual_memory().total / 2**30)}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("http")
    h.add_argument("--url", default="http://localhost:8080")
    h.add_argument("--password-file", required=True)
    s = sub.add_parser("scale")
    s.add_argument("--rows", type=int, default=100_000)
    f = sub.add_parser("files")
    f.add_argument("directory", type=Path)
    a = ap.parse_args()
    if a.cmd == "http":
        res = bench_http(a.url, Path(a.password_file).read_text().strip())
    elif a.cmd == "files":
        res = bench_files(a.directory)
    else:
        res = bench_scale(a.rows)
    print(json.dumps({"env": env_info(), "results": res}, indent=1))


if __name__ == "__main__":
    main()
