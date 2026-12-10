"""Dashboard statistics, job control, settings, network/HTTPS, backup/restore, export, privacy controls."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import psutil
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .. import cert as certmod
from .. import imaging, netinfo, video
from .. import settings as S
from ..app import client_ip, get_state
from ..config import APP_NAME
from ..db import backup_sqlite, restore_sqlite
from .library import require_local

router = APIRouter(prefix="/api")
_size_cache: dict = {"t": 0, "thumbs": 0}
psutil.cpu_percent(interval=None)  # prime


def _db_size(st) -> int:
    total = 0
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(st.cfg.db_path) + suffix)
        if p.exists():
            total += p.stat().st_size
    return total


@router.get("/stats")
def stats(request: Request):
    st = get_state(request)
    db = st.db
    vis = "status='ok' AND trashed_at IS NULL AND missing_since IS NULL"
    # face-indexing progress is about photos; videos are counted separately
    img = db.one(f"""SELECT COUNT(*) AS total,
        SUM(face_status='done') AS indexed, SUM(face_status='pending') AS pending,
        SUM(face_status='pending' AND folder_id IN
            (SELECT id FROM folders WHERE enabled=1 AND status='online')) AS ready_pending,
        SUM(face_status='failed') AS failed FROM images WHERE {vis} AND media_kind='image'""")
    videos = db.scalar(f"SELECT COUNT(*) FROM images WHERE {vis} AND media_kind='video'")
    errors = db.scalar("SELECT COUNT(*) FROM images WHERE status='error' AND missing_since IS NULL")
    missing = db.scalar("SELECT COUNT(*) FROM images WHERE missing_since IS NOT NULL")
    trashed = db.scalar("SELECT COUNT(*) FROM images WHERE trashed_at IS NOT NULL")
    faces = db.one("""SELECT COUNT(*) AS total,
        SUM(CASE WHEN a.state IN ('confirmed','auto') THEN 1 ELSE 0 END) AS recognized,
        SUM(CASE WHEN a.state='confirmed' THEN 1 ELSE 0 END) AS confirmed,
        SUM(CASE WHEN a.state='auto' THEN 1 ELSE 0 END) AS auto,
        SUM(CASE WHEN a.state='suggested' THEN 1 ELSE 0 END) AS suggested
        FROM faces f LEFT JOIN face_assignments a ON a.face_id=f.id""")
    people = db.scalar("SELECT COUNT(*) FROM people")
    favorites = db.scalar("SELECT COUNT(*) FROM favorites")
    albums = db.scalar("SELECT COUNT(*) FROM albums")
    speed = st.worker.speed()
    pending = img["pending"] or 0
    ready = img["ready_pending"] or 0
    if time.time() - _size_cache["t"] > 60:
        _size_cache.update(t=time.time(), thumbs=imaging.dir_size(st.cfg.thumbs_dir))
    vm = psutil.virtual_memory()
    du = shutil.disk_usage(st.cfg.data_dir)
    proc = psutil.Process()
    jobs = db.all("SELECT * FROM processing_jobs ORDER BY id DESC LIMIT 15")
    for j in jobs:
        j["params"] = json.loads(j["params"] or "{}")
    folders = db.all("SELECT id, path, label, status, image_count, last_scan_at, last_error FROM folders")
    return {
        "images": {"total": img["total"] or 0, "indexed": img["indexed"] or 0, "pending": pending, "ready_pending": ready,
                   "failed": img["failed"] or 0, "errors": errors, "missing": missing, "trashed": trashed},
        "faces": {"total": faces["total"] or 0, "recognized": faces["recognized"] or 0,
                  "confirmed": faces["confirmed"] or 0, "auto": faces["auto"] or 0,
                  "suggested": faces["suggested"] or 0,
                  "unrecognized": (faces["total"] or 0) - (faces["recognized"] or 0)},
        "people": people, "favorites": favorites, "albums": albums,
        "videos": videos or 0, "video_tools": video.tools_status(),
        "speed_ips": round(speed, 2), "eta_s": round(ready / speed) if speed > 0 and ready else None,
        "system": {"cpu_percent": psutil.cpu_percent(interval=None), "mem_percent": vm.percent,
                   "mem_used": vm.total - vm.available, "mem_total": vm.total,
                   "process_rss": proc.memory_info().rss, "disk_free": du.free, "disk_total": du.total},
        "thumb_cache_bytes": _size_cache["thumbs"], "db_bytes": _db_size(st),
        "paused": bool(S.get(db, "indexing_paused")),
        "current_job": st.worker.current_job["id"] if st.worker.current_job else None,
        "jobs": jobs, "folders": folders, "engine": st.worker.engine_status(),
        "thresholds": S.thresholds(db), "calibration": S.get(db, "calibration"),
    }


class JobAction(BaseModel):
    action: str


@router.post("/jobs")
def job_action(body: JobAction, request: Request):
    st = get_state(request)
    db, w = st.db, st.worker
    a = body.action
    if a == "start":
        db.set_setting("indexing_paused", False)
        w.enqueue("scan")
    elif a == "pause":
        db.set_setting("indexing_paused", True)
    elif a == "resume":
        db.set_setting("indexing_paused", False)
        w.wake()
    elif a == "cancel":
        db.exec("UPDATE processing_jobs SET status='cancelled', finished_at=:t, updated_at=:t WHERE status IN ('queued','running','paused')",
                t=time.time())
        db.set_setting("indexing_paused", True)  # stop derived follow-up work too, until resumed
    elif a == "rescan":
        w.enqueue("scan")
    elif a == "reprocess_failed":
        db.exec("UPDATE images SET mtime_ns=-1 WHERE status='error'")
        db.exec("UPDATE images SET face_status='pending', face_attempts=0, face_error=NULL WHERE face_status='failed' AND media_kind='image'")
        db.exec("UPDATE images SET face_detection_version=0, face_attempts=0 WHERE face_status='done' AND face_error IS NOT NULL")
        db.exec("DELETE FROM scene_embeddings WHERE vector IS NULL")
        w.enqueue("scan")
    elif a == "rebuild_clusters":
        w.enqueue("cluster")
    elif a == "recognize":
        w.enqueue("recognize")
    elif a == "recalibrate":
        w.enqueue("calibrate")
    elif a == "clear_thumbs":
        for sub in st.cfg.thumbs_dir.iterdir():
            if sub.is_dir():
                shutil.rmtree(sub, ignore_errors=True)
        db.audit("cache.clear_thumbs", ip=client_ip(request))
    else:
        raise HTTPException(400, "unknown action")
    return {"ok": True}


@router.get("/settings")
def get_settings(request: Request):
    st = get_state(request)
    return {"settings": S.get_all(st.db), "modes": S.MODES, "network": _network(st, request)}


@router.patch("/settings")
def patch_settings(body: dict, request: Request):
    st = get_state(request)
    try:
        for k, v in body.items():
            S.validate(k, v)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with st.db.tx() as c:
        for k, v in body.items():
            st.db.set_setting(k, v, conn=c)
    if {"ai_provider", "det_input_size"} & body.keys():
        st.worker.reset_engine()
    if {"recognition_mode", "auto_assign"} & body.keys():
        st.worker.enqueue("recognize")
    st.db.audit("settings.update", None, body, ip=client_ip(request))
    return get_settings(request)


def _network(st, request: Request) -> dict:
    cfg = st.cfg
    ips = netinfo.lan_ipv4()
    scheme = "https" if cfg.https_enabled else "http"
    lan_active = cfg.host != "127.0.0.1"
    lan_urls = [f"{scheme}://{ip}:{cfg.port}" for ip in ips] if lan_active else []
    mdns_url = f"{scheme}://{cfg.mdns_name}.local:{cfg.port}" if lan_active else None
    primary = lan_urls[0] if lan_urls else None
    cert_info = certmod.cert_sans(cfg.cert_file) if cfg.cert_file and cfg.cert_file.exists() else {}
    return {
        "port": cfg.port, "lan_enabled": cfg.lan_enabled, "https_enabled": cfg.https_enabled, "lan_active": lan_active,
        "bind": cfg.host, "local_url": f"{scheme}://localhost:{cfg.port}", "lan_ips": ips, "lan_urls": lan_urls,
        "mdns_url": mdns_url, "qr_svg": netinfo.qr_svg(primary) if primary else None,
        "cert": cert_info, "ca_exists": (cfg.certs_dir / "rootCA.pem").exists(),
        "cert_covers_ip": bool(ips) and all(ip in cert_info.get("ips", []) for ip in ips[:1]),
        "blocker": None if lan_active else (
            "LAN access is off. Enable it below; it requires trusted HTTPS so photos never cross Wi-Fi unencrypted."),
    }


@router.get("/system/info")
def info(request: Request):
    st = get_state(request)
    return {"network": _network(st, request), "engine": st.worker.engine_status(),
            "data_dir": str(st.cfg.data_dir), "version": "0.1.0"}


class NetworkIn(BaseModel):
    port: int | None = None
    lan_enabled: bool | None = None
    https_enabled: bool | None = None


@router.put("/system/network")
def set_network(body: NetworkIn, request: Request):
    """Persist network settings (applied on restart). LAN requires HTTPS with a generated certificate."""
    require_local(request)
    st = get_state(request)
    cfg = st.cfg
    if body.port is not None:
        if not 1024 <= body.port <= 65535:
            raise HTTPException(400, "port must be 1024-65535")
        cfg.port = body.port
    if body.https_enabled is not None:
        if body.https_enabled and not (cfg.cert_file and cfg.cert_file.exists()):
            raise HTTPException(400, "Generate the HTTPS certificate first.")
        cfg.https_enabled = body.https_enabled
    if body.lan_enabled is not None:
        if body.lan_enabled and not cfg.https_enabled:
            raise HTTPException(400, "LAN access requires HTTPS to be enabled first.")
        cfg.lan_enabled = body.lan_enabled
    if not cfg.https_enabled:
        cfg.lan_enabled = False
    cfg.save_network()
    st.db.audit("network.update", None, body.model_dump(), ip=client_ip(request))
    return {"ok": True, "restart_required": True, "network": _network(st, request)}


@router.post("/system/https/generate")
def gen_cert(request: Request):
    require_local(request)
    st = get_state(request)
    cfg = st.cfg
    cert, key = certmod.issue_server_cert(cfg.certs_dir, netinfo.lan_ipv4(), [f"{cfg.mdns_name}.local"])
    cfg.cert_file, cfg.key_file = cert, key
    cfg.save_network()
    st.db.audit("https.generate", None, ip=client_ip(request))
    return {"ok": True, "cert": certmod.cert_sans(cert)}


@router.get("/system/https/ca.pem")
def ca_cert(request: Request):
    st = get_state(request)
    p = st.cfg.certs_dir / "rootCA.pem"
    if not p.exists():
        raise HTTPException(404, "no CA yet")
    return FileResponse(p, media_type="application/x-x509-ca-cert", filename="rootCA.pem")


def _apk(st) -> Path:
    return st.cfg.data_dir / "android" / "RudraGallery.apk"


@router.get("/system/android")
def android_app(request: Request):
    """Whether an Android app has been built on this Mac (android/build_apk.sh)."""
    p = _apk(get_state(request))
    if not p.exists():
        return {"available": False}
    s = p.stat()
    return {"available": True, "size": s.st_size, "built_at": int(s.st_mtime)}


@router.get("/system/android/RudraGallery.apk")
def android_apk(request: Request):
    st = get_state(request)
    p = _apk(st)
    if not p.exists():
        raise HTTPException(404, "The Android app has not been built yet. Run android/build_apk.sh on the Mac.")
    st.db.audit("android.download", None, ip=client_ip(request))
    return FileResponse(p, media_type="application/vnd.android.package-archive", filename="HomeLens.apk")


# ---------------------------------------------------------------- backup / restore
@router.get("/system/backups")
def backups(request: Request):
    st = get_state(request)
    out = []
    for p in sorted(st.cfg.backups_dir.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True):
        out.append({"name": p.name, "size": p.stat().st_size, "created": p.stat().st_mtime})
    return {"backups": out, "dir": str(st.cfg.backups_dir)}


@router.post("/system/backup")
def backup(request: Request):
    st = get_state(request)
    dest = backup_sqlite(st.cfg.db_path, st.cfg.backups_dir / f"gallery-{time.strftime('%Y%m%d-%H%M%S')}.db")
    st.db.audit("db.backup", dest.name, ip=client_ip(request))
    return {"ok": True, "name": dest.name}


class RestoreIn(BaseModel):
    name: str


@router.post("/system/restore")
def restore(body: RestoreIn, request: Request):
    require_local(request)
    st = get_state(request)
    if "/" in body.name or ".." in body.name or not body.name.endswith(".db"):
        raise HTTPException(400, "invalid backup name")
    src = st.cfg.backups_dir / body.name
    if not src.is_file():
        raise HTTPException(404, "backup not found")
    was_paused = S.get(st.db, "indexing_paused")
    st.db.set_setting("indexing_paused", True)
    for _ in range(100):
        if st.worker.current_job is None:
            break
        time.sleep(0.1)
    safety = backup_sqlite(st.cfg.db_path, st.cfg.backups_dir / f"pre-restore-{time.strftime('%Y%m%d-%H%M%S')}.db")
    try:
        st.engine.dispose()
        restore_sqlite(src, st.cfg.db_path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        st.engine.dispose()
    from ..db import migrate
    migrate(st.engine, st.cfg.db_path, st.cfg.backups_dir)
    st.db.set_setting("indexing_paused", bool(was_paused))
    st.db.audit("db.restore", body.name, {"safety_backup": safety.name}, ip=client_ip(request))
    st.worker.enqueue("recognize")  # derived state is rebuilt from restored records
    return {"ok": True, "safety_backup": safety.name}


@router.get("/system/export")
def export(request: Request):
    """Person labels and library metadata as JSON (no embeddings / no image data)."""
    st = get_state(request)
    db = st.db
    data = {
        "app": APP_NAME, "exported_at": time.time(),
        "people": db.all("SELECT id, name, notes, hidden, created_at FROM people"),
        "face_labels": db.all("""SELECT a.person_id, a.state, fo.path || '/' || i.rel_path AS path, i.sha256,
            f.x1, f.y1, f.x2, f.y2 FROM face_assignments a JOIN faces f ON f.id=a.face_id JOIN images i ON i.id=f.image_id
            JOIN folders fo ON fo.id=i.folder_id WHERE a.state='confirmed'"""),
        "rejections": db.all("""SELECT rm.person_id, i.sha256, f.x1, f.y1, f.x2, f.y2 FROM rejected_matches rm
            JOIN faces f ON f.id=rm.face_id JOIN images i ON i.id=f.image_id"""),
        "albums": db.all("SELECT id, name, description FROM albums"),
        "album_images": db.all("""SELECT ai.album_id, i.sha256, fo.path || '/' || i.rel_path AS path FROM album_images ai
            JOIN images i ON i.id=ai.image_id JOIN folders fo ON fo.id=i.folder_id"""),
        "favorites": [r["sha256"] for r in db.all("SELECT i.sha256 FROM favorites fv JOIN images i ON i.id=fv.image_id")],
        "tags": db.all("""SELECT t.name, i.sha256 FROM image_tags it JOIN tags t ON t.id=it.tag_id JOIN images i ON i.id=it.image_id"""),
    }
    db.audit("export.labels", ip=client_ip(request))
    return JSONResponse(data, headers={"Content-Disposition": 'attachment; filename="rudra-gallery-export.json"'})


class PurgeIn(BaseModel):
    confirm: str


@router.post("/system/purge-faces")
def purge_faces(body: PurgeIn, request: Request):
    """Delete ALL biometric data: detections, embeddings, people, labels, rejections and face crops."""
    require_local(request)
    st = get_state(request)
    if body.confirm != "DELETE FACE DATA":
        raise HTTPException(400, 'type "DELETE FACE DATA" to confirm')
    st.db.set_setting("indexing_paused", True)
    with st.db.tx() as c:
        from sqlalchemy import text
        c.execute(text("DELETE FROM faces"))
        c.execute(text("DELETE FROM people"))
        c.execute(text("UPDATE images SET face_status='pending', face_model=NULL, face_count=0, face_attempts=0 WHERE status='ok' AND media_kind='image'"))
        st.db.set_setting("calibration", None, conn=c)
        st.db.audit("privacy.purge_faces", ip=client_ip(request), conn=c)
    shutil.rmtree(st.cfg.thumbs_dir / "faces", ignore_errors=True)
    st.db.exec("VACUUM")
    return {"ok": True, "note": "Indexing paused so faces are not re-detected. Resume indexing to re-detect."}


@router.get("/audit")
def audit(request: Request, limit: int = 200):
    st = get_state(request)
    return {"entries": st.db.all("SELECT * FROM audit_log ORDER BY id DESC LIMIT :l", l=min(limit, 1000))}
