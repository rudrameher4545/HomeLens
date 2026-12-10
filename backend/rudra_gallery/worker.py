"""Single background worker with persistent, resumable jobs.

Jobs live in ``processing_jobs``; per-image progress lives on the image rows (``face_status``), so
work is idempotent and resumes after restarts. Interactive browsing gets priority: the worker backs
off while API requests are active and under memory pressure.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from pathlib import Path

import psutil
from sqlalchemy import text

from . import imaging, scanner
from . import settings as S
from .config import Config
from .db import DB
from .discovery import MobileClip, index_discovery

log = logging.getLogger(__name__)

PRIORITY = {"scan": 0, "faces": 1, "recognize": 2, "cluster": 3, "calibrate": 4, "discover": 5}
MAX_FACE_ATTEMPTS = 3


def _same_box(candidate, previous) -> bool:
    x1, y1, x2, y2 = candidate
    a1, b1, a2, b2 = previous
    intersection = max(0, min(x2, a2) - max(x1, a1)) * max(0, min(y2, b2) - max(y1, b1))
    smaller = min((x2 - x1) * (y2 - y1), (a2 - a1) * (b2 - b1))
    return smaller > 0 and intersection >= 0.60 * smaller


class Activity:
    last_request = 0.0


class Worker:
    def __init__(self, db: DB, cfg: Config):
        self.db = db
        self.cfg = cfg
        self.clip = MobileClip(cfg.models_dir)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._engine = None
        self._engine_error: str | None = None
        self.current_job: dict | None = None
        self.rate = deque(maxlen=50)  # timestamps of processed images
        self.last_auto_scan = 0.0

    # ---- lifecycle -------------------------------------------------------
    def start(self) -> None:
        with self.db.tx() as c:  # resume interrupted jobs
            c.execute(text("UPDATE processing_jobs SET status='queued' WHERE status='running'"))
        if self.engine_status()["models_present"]:
            self.enqueue("faces")
        self.enqueue("discover")
        self._thread = threading.Thread(target=self._loop, name="rg-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def wake(self) -> None:
        self._wake.set()

    # ---- engine ------------------------------------------------------------
    def engine(self):
        if self._engine is None:
            from .faces.engine import FaceEngine
            prov = S.get(self.db, "ai_provider")
            prov = "coreml" if prov == "auto" else prov
            try:
                self._engine = FaceEngine(self.cfg.models_dir, prov, threads=4,
                                          detector_size=S.get(self.db, "det_input_size"))
                self._engine_error = None
            except Exception as e:
                self._engine_error = str(e)
                raise
        return self._engine

    def reset_engine(self) -> None:
        self._engine = None

    def engine_status(self) -> dict:
        from .faces.engine import DETECTOR_FILE, EMBEDDER_FILE, MODEL_ID
        present = (self.cfg.models_dir / DETECTOR_FILE).exists() and (self.cfg.models_dir / EMBEDDER_FILE).exists()
        return {"models_present": present, "loaded": self._engine is not None,
                "providers": self._engine.providers if self._engine else None,
                "model_id": MODEL_ID, "error": self._engine_error}

    # ---- job API -------------------------------------------------------------
    def enqueue(self, kind: str, params: dict | None = None, dedupe: bool = True) -> int:
        with self.db.tx() as c:
            if dedupe:
                r = c.execute(text("SELECT id FROM processing_jobs WHERE kind=:k AND status IN ('queued','paused')"),
                              {"k": kind}).fetchone()
                if r:
                    self._wake.set()
                    return r[0]
            now = time.time()
            r = c.execute(text("""INSERT INTO processing_jobs(kind,status,params,created_at,updated_at)
                                  VALUES(:k,'queued',:p,:t,:t)"""), {"k": kind, "p": json.dumps(params or {}), "t": now})
            jid = r.lastrowid
        self._wake.set()
        return jid

    def _job_status(self, jid: int) -> str:
        return self.db.scalar("SELECT status FROM processing_jobs WHERE id=:i", i=jid)

    def _should_stop_fn(self, jid: int):
        last = [0.0, False]

        def check() -> bool:
            if self._stop.is_set():
                return True
            now = time.time()
            if now - last[0] > 0.5:
                last[0] = now
                st = self._job_status(jid)
                last[1] = st != "running" or bool(S.get(self.db, "indexing_paused"))
            return last[1]
        return check

    def _progress(self, jid: int, done: int, total: int, failed: int | None = None) -> None:
        sql = "UPDATE processing_jobs SET done=:d, total=:t, updated_at=:u"
        if failed is not None:
            sql += ", failed=:f"
        self.db.exec(sql + " WHERE id=:i", d=done, t=total, u=time.time(), f=failed, i=jid)

    # ---- main loop -----------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._maybe_auto_scan()
                job = None if S.get(self.db, "indexing_paused") else self._next_job()
                if job is None:
                    self._wake.wait(5)
                    self._wake.clear()
                    continue
                self._run(job)
            except Exception:  # keep the worker alive
                log.exception("worker loop error")
                time.sleep(2)

    def _maybe_auto_scan(self) -> None:
        interval = S.get(self.db, "scan_interval_min") * 60
        if interval <= 0 or time.time() - self.last_auto_scan < interval:
            return
        self.last_auto_scan = time.time()
        if self.db.scalar("SELECT COUNT(*) FROM folders WHERE enabled=1"):
            self.enqueue("scan", {"auto": True})

    def _next_job(self) -> dict | None:
        jobs = self.db.all("SELECT * FROM processing_jobs WHERE status='queued'")
        if not jobs:
            # derived follow-up work
            pending = self.db.scalar(
                """SELECT COUNT(*) FROM images i JOIN folders fo ON fo.id=i.folder_id WHERE i.face_status='pending'
                   AND i.status='ok' AND i.media_kind='image' AND i.trashed_at IS NULL AND i.missing_since IS NULL
                   AND fo.status='online' AND fo.enabled=1""")
            if pending and self.engine_status()["models_present"]:
                self.enqueue("faces")
                return self._next_job()
            return None
        jobs.sort(key=lambda j: (PRIORITY.get(j["kind"], 9), j["id"]))
        return jobs[0]

    def _run(self, job: dict) -> None:
        jid = job["id"]
        self.db.exec("UPDATE processing_jobs SET status='running', started_at=COALESCE(started_at,:t), updated_at=:t, error=NULL WHERE id=:i",
                     t=time.time(), i=jid)
        self.current_job = job
        stop = self._should_stop_fn(jid)
        try:
            kind = job["kind"]
            params = json.loads(job["params"] or "{}")
            if kind == "scan":
                result = self._job_scan(jid, params, stop)
            elif kind == "faces":
                result = self._job_faces(jid, stop)
            elif kind == "discover":
                result = index_discovery(self.db, self.cfg.thumbs_dir, self.clip, stop, self._yield_to_browsing,
                                         lambda done, total, failed: self._progress(jid, done, total, failed))
            elif kind == "recognize":
                from .faces.recognition import run_recognition
                result = run_recognition(self.db, should_stop=stop)
            elif kind == "cluster":
                from .faces.recognition import cluster_unknown
                result = cluster_unknown(self.db, should_stop=stop)
                if result.get("aborted"):
                    raise scanner.ScanAborted()
            elif kind == "calibrate":
                from .faces.recognition import calibrate
                result = calibrate(self.db)
                if result.get("ok"):
                    self.db.set_setting("calibration", result)
            else:
                raise ValueError(f"unknown job kind {kind}")
            st = self._job_status(jid)
            if st == "running":
                if stop() and S.get(self.db, "indexing_paused"):
                    self.db.exec("UPDATE processing_jobs SET status='queued', updated_at=:t WHERE id=:i", t=time.time(), i=jid)
                else:
                    self.db.exec("""UPDATE processing_jobs SET status='done', finished_at=:t, updated_at=:t,
                                    params=:p WHERE id=:i""",
                                 t=time.time(), p=json.dumps({**params, "result": result}, default=str), i=jid)
                    self._follow_up(kind, result)
        except scanner.ScanAborted:
            if self._job_status(jid) == "running":
                self.db.exec("UPDATE processing_jobs SET status='queued' WHERE id=:i", i=jid)
        except Exception as e:
            log.exception("job %s failed", jid)
            self.db.exec("UPDATE processing_jobs SET status='failed', error=:e, finished_at=:t, updated_at=:t WHERE id=:i",
                         e=f"{type(e).__name__}: {e}"[:1000], t=time.time(), i=jid)
        finally:
            self.current_job = None

    def _follow_up(self, kind: str, result) -> None:
        if kind == "scan":
            self.enqueue("faces")
            self.enqueue("discover")
        elif kind == "faces" and result and result.get("processed"):
            self.enqueue("recognize")
            self.enqueue("discover")
        elif kind == "recognize":
            self.enqueue("cluster")

    # ---- jobs ------------------------------------------------------------------
    def _job_scan(self, jid: int, params: dict, stop) -> dict:
        folder_ids = params.get("folder_ids") or [r["id"] for r in self.db.all("SELECT id FROM folders WHERE enabled=1")]
        s = S.get_all(self.db)
        results = {}
        for n, fid in enumerate(folder_ids):
            res = scanner.scan_folder(self.db, self.cfg, fid,
                                      progress=lambda d, t, n=n: self._progress(jid, d, t),
                                      should_stop=stop, workers=s["max_workers"], quality=s["thumb_quality"])
            results[str(fid)] = res
        self._enforce_cache_limit()
        return results

    def _job_faces(self, jid: int, stop) -> dict:
        from .faces.engine import EMBED_DIM, MODEL_ID, PREPROCESS_VERSION, face_to_row
        engine = self.engine()
        s = S.get_all(self.db)
        base = """FROM images i JOIN folders fo ON fo.id=i.folder_id WHERE i.status='ok'
                  AND i.media_kind='image' AND i.trashed_at IS NULL AND i.missing_since IS NULL
                  AND fo.status='online' AND fo.enabled=1 AND
                  (i.face_status='pending' OR (:adaptive AND i.face_status='done' AND i.face_detection_version<:version
                     AND (i.width>=:min_px OR i.height>=:min_px)))"""
        filters = {"adaptive": s["det_input_size"] == 640, "version": S.FACE_DETECTION_VERSION,
                   "min_px": S.FACE_DETAIL_MIN_SIDE}
        total = self.db.scalar("SELECT COUNT(*) " + base, **filters)
        done = failed = 0
        processed = 0
        self._progress(jid, 0, total, 0)
        while not stop():
            batch = self.db.all("SELECT i.id, i.rel_path, i.width, i.face_status, i.face_attempts, fo.path AS root " +
                                base + " ORDER BY i.id LIMIT 16", **filters)
            if not batch:
                break
            for im in batch:
                if stop():
                    break
                self._yield_to_browsing()
                refresh = im["face_status"] == "done"
                try:
                    from .safety import safe_join
                    p = safe_join(im["root"], im["rel_path"])
                    img = imaging.open_image(p, max_side=1920)
                    scale = (im["width"] or img.width) / img.width
                    faces = engine.analyze(imaging.pil_to_bgr(img), scale_to_original=scale,
                                           det_thresh=s["det_threshold"], input_size=s["det_input_size"],
                                           min_face_px=s["min_face_px"])
                    now = time.time()
                    with self.db.tx() as c:
                        if refresh:
                            # Preserve face IDs, assignments, reference pins and rejection history.
                            known = c.execute(text("SELECT x1,y1,x2,y2 FROM faces WHERE image_id=:i"),
                                              {"i": im["id"]}).fetchall()
                            faces = [f for f in faces if not any(_same_box(f.bbox, box) for box in known)]
                        else:
                            c.execute(text("DELETE FROM faces WHERE image_id=:i"), {"i": im["id"]})
                        for f in faces:
                            row = face_to_row(f)
                            r = c.execute(text("""INSERT INTO faces(image_id, model_id, x1,y1,x2,y2, det_score,
                                landmarks, quality, blur, yaw, roll, size_px, created_at)
                                VALUES(:img,:m,:x1,:y1,:x2,:y2,:det_score,:landmarks,:quality,:blur,:yaw,:roll,:size_px,:t)"""),
                                          {**row, "img": im["id"], "m": MODEL_ID, "t": now})
                            c.execute(text("""INSERT INTO face_embeddings(face_id, model_id, preprocess, dim, vector)
                                VALUES(:f,:m,:p,:d,:v)"""), {"f": r.lastrowid, "m": MODEL_ID, "p": PREPROCESS_VERSION,
                                                              "d": EMBED_DIM, "v": f.embedding.astype("float32").tobytes()})
                        c.execute(text("""UPDATE images SET face_status='done', face_model=:m,
                            face_count=(SELECT COUNT(*) FROM faces WHERE image_id=:i),
                            face_detection_version=:v, face_error=NULL, face_attempts=0 WHERE id=:i"""),
                                  {"m": MODEL_ID, "v": S.FACE_DETECTION_VERSION, "i": im["id"]})
                    processed += 1
                    self.rate.append(time.time())
                except Exception as e:
                    failed += 1
                    att = im["face_attempts"] + 1
                    self.db.exec("""UPDATE images SET face_attempts=:a, face_error=:e,
                                    face_detection_version=CASE WHEN :refresh THEN :v ELSE face_detection_version END,
                                    face_status=CASE WHEN NOT :refresh AND :a>=:mx THEN 'failed' ELSE face_status END
                                    WHERE id=:i""",
                                 a=att, e=f"{type(e).__name__}: {e}"[:500], mx=MAX_FACE_ATTEMPTS, i=im["id"],
                                 refresh=refresh, v=S.FACE_DETECTION_VERSION)
                    if not refresh and att < MAX_FACE_ATTEMPTS:
                        # leave pending but avoid hot-looping on the same file in this run
                        time.sleep(0.05)
                done += 1
                if done % 4 == 0:
                    self._progress(jid, done, max(total, done), failed)
            # files failing repeatedly in one run: stop when nothing progressed
            if processed == 0 and failed >= len(batch) * MAX_FACE_ATTEMPTS:
                break
        self._progress(jid, done, max(total, done), failed)
        return {"processed": processed, "failed": failed}

    def _yield_to_browsing(self) -> None:
        # browsing requests take priority over background inference
        for _ in range(40):
            busy = time.time() - Activity.last_request < 0.3
            mem = psutil.virtual_memory().percent > 92
            if not busy and not mem:
                return
            time.sleep(0.05)

    def speed(self) -> float:
        """Images per second over the recent window (measured, not estimated)."""
        if len(self.rate) < 2:
            return 0.0
        span = self.rate[-1] - self.rate[0]
        if time.time() - self.rate[-1] > 30 or span <= 0:
            return 0.0
        return (len(self.rate) - 1) / span

    def _enforce_cache_limit(self) -> None:
        """LRU-ish eviction of thumbnails (oldest access time first) above the configured limit."""
        limit = S.get(self.db, "cache_limit_mb") * 1024 * 1024
        files = []
        total = 0
        for p in Path(self.cfg.thumbs_dir).rglob("*.webp"):
            try:
                st = p.stat()
            except OSError:
                continue
            files.append((st.st_atime, st.st_size, p))
            total += st.st_size
        if total <= limit:
            return
        files.sort()
        for _, size, p in files:
            if total <= limit * 0.9:
                break
            try:
                p.unlink()
                total -= size
            except OSError:
                pass
