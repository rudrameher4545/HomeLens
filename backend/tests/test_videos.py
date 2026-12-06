"""Videos / Reels: indexing (duration, size, date, poster), face-pipeline skipping, Range streaming, reels feed."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import make_client, run_jobs

HAVE_FFMPEG = bool(shutil.which("ffmpeg") or Path("/opt/homebrew/bin/ffmpeg").exists())
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg not installed")


def _ffmpeg() -> str:
    return shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def make_video(dest: Path, w=160, h=90, seconds=2, created="2021-06-05T10:20:30Z", fade=False) -> Path:
    vf = "fade=in:0:30" if fade else "null"
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=15:duration={seconds}",
                    "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
                    "-metadata", f"creation_time={created}", "-movflags", "+faststart", str(dest)],
                   check=True, capture_output=True)
    return dest


@pytest.fixture()
def videos(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    vdir = root / "videos"
    vdir.mkdir()
    out = {
        "land": make_video(vdir / "landscape.mp4", created="2021-06-05T10:20:30Z"),
        "port": make_video(vdir / "portrait.mov", w=90, h=160, seconds=3, created="2023-01-02T03:04:05Z", fade=True),
    }
    out["fake"] = vdir / "fake.mp4"
    out["fake"].write_text("not a video at all")
    assert client.post("/api/folders", json={"path": str(root)}).status_code == 200
    run_jobs(app, kinds={"scan"})
    db = app.state.rg.db
    ids = {k: db.scalar("SELECT id FROM images WHERE filename=:f", f=p.name) for k, p in out.items()}
    return client, app, ids, out


@needs_ffmpeg
def test_videos_are_indexed_with_metadata_and_poster(videos):
    client, app, ids, paths = videos
    db = app.state.rg.db
    land = db.one("SELECT * FROM images WHERE id=:i", i=ids["land"])
    assert land["media_kind"] == "video" and land["status"] == "ok"
    assert land["width"] == 160 and land["height"] == 90
    assert abs(land["duration"] - 2.0) < 0.2
    assert land["video_codec"] == "h264" and land["poster_status"] == "ok"
    assert land["taken_source"] == "metadata"
    port = db.one("SELECT * FROM images WHERE id=:i", i=ids["port"])
    assert port["taken_at"] > land["taken_at"]
    assert (port["width"], port["height"]) == (90, 160)
    # videos never enter the face pipeline
    assert {land["face_status"], port["face_status"]} == {"skipped"}
    # a .mp4 that is not a video is recorded as an error, not crashed on
    fake = db.one("SELECT * FROM images WHERE id=:i", i=ids["fake"])
    assert fake["status"] == "error" and fake["media_kind"] == "video"
    # poster thumbnail
    r = client.get(f"/api/images/{ids['land']}/thumb/m")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    d = client.get(f"/api/images/{ids['land']}").json()
    assert d["kind"] == "video" and d["duration"] > 1.5 and d["poster_status"] == "ok"
    # stats count photos for face progress, videos separately
    s = client.get("/api/stats").json()
    assert s["videos"] == 2


@needs_ffmpeg
def test_faces_job_never_picks_videos(videos):
    client, app, ids, paths = videos
    db = app.state.rg.db
    db.exec("UPDATE images SET face_status='failed' WHERE media_kind='video'")  # e.g. from an older build
    assert client.post("/api/jobs", json={"action": "reprocess_failed"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM images WHERE media_kind='video' AND face_status='pending'") == 0
    # even a stray pending video is invisible to the faces job
    db.exec("UPDATE images SET face_status='pending' WHERE media_kind='video'")
    db.exec("UPDATE images SET face_status='done' WHERE media_kind='image'")
    db.exec("DELETE FROM processing_jobs")
    assert app.state.rg.worker._next_job() is None


@needs_ffmpeg
def test_poster_skips_black_fade_in(videos):
    from PIL import Image, ImageStat
    from rudra_gallery import video
    img, status = video.poster(paths := videos[3]["port"], 3.0)
    assert status == "ok" and img is not None
    assert ImageStat.Stat(img.convert("L")).mean[0] > 18
    assert isinstance(img, Image.Image) and img.height > img.width  # upright portrait
    assert paths.exists()


@needs_ffmpeg
def test_stream_supports_range_requests(videos):
    client, app, ids, paths = videos
    vid = ids["land"]
    size = paths["land"].stat().st_size
    r = client.get(f"/api/images/{vid}/stream")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    assert r.headers["accept-ranges"] == "bytes" and len(r.content) == size
    r = client.get(f"/api/images/{vid}/stream", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert r.headers["content-range"] == f"bytes 0-99/{size}"
    assert r.content == paths["land"].read_bytes()[:100]
    r = client.get(f"/api/images/{vid}/stream", headers={"Range": "bytes=-50"})
    assert r.status_code == 206 and r.content == paths["land"].read_bytes()[-50:]
    r = client.get(f"/api/images/{vid}/stream", headers={"Range": f"bytes={size + 10}-"})
    assert r.status_code == 416
    # .mov is served as an MP4-family type browsers accept
    r = client.get(f"/api/images/{ids['port']}/stream", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"
    # photos are not streamed; anonymous clients are refused
    photo = app.state.rg.db.scalar("SELECT id FROM images WHERE media_kind='image' AND status='ok' LIMIT 1")
    assert client.get(f"/api/images/{photo}/stream").status_code == 415
    with make_client(app) as anon:
        assert anon.get(f"/api/images/{vid}/stream").status_code == 401


@needs_ffmpeg
def test_stream_refuses_offline_drive(videos, tmp_path):
    client, app, ids, paths = videos
    root = paths["land"].parent.parent
    moved = tmp_path / "away"
    root.rename(moved)
    try:
        assert client.get(f"/api/images/{ids['land']}/stream").status_code == 503
    finally:
        moved.rename(root)


@needs_ffmpeg
def test_reels_feed_newest_first_paginated_and_shuffled(videos):
    client, app, ids, paths = videos
    r = client.get("/api/reels?limit=1").json()
    assert r["total"] == 2 and [i["id"] for i in r["items"]] == [ids["port"]]
    assert r["items"][0]["kind"] == "video" and r["items"][0]["duration"] > 2
    assert r["tools"]["ffmpeg"] is True
    r2 = client.get(f"/api/reels?limit=1&cursor={r['next_cursor']}").json()
    assert [i["id"] for i in r2["items"]] == [ids["land"]] and r2["next_cursor"] is None
    s1 = client.get("/api/reels?shuffle=1&limit=1&seed=7").json()
    s2 = client.get(f"/api/reels?shuffle=1&limit=1&seed=7&cursor={s1['next_cursor']}").json()
    assert {s1["items"][0]["id"], s2["items"][0]["id"]} == {ids["land"], ids["port"]}
    # kind filter on the main listing; photos still listed
    vids = client.get("/api/images?kind=video").json()["items"]
    assert {i["id"] for i in vids} == {ids["land"], ids["port"]}
    assert all(i["kind"] == "image" for i in client.get("/api/images?kind=image").json()["items"])
    # trashed videos leave the feed
    client.post("/api/images/trash", json={"ids": [ids["port"]]})
    assert [i["id"] for i in client.get("/api/reels").json()["items"]] == [ids["land"]]


@needs_ffmpeg
def test_without_ffmpeg_videos_still_index_with_clear_status(tmp_path, monkeypatch):
    from rudra_gallery import scanner, video
    p = make_video(tmp_path / "clip.mp4")
    monkeypatch.setattr(video, "_find", lambda name: None)
    monkeypatch.setattr(video, "_grab_cv2", lambda path, t: None)
    res = scanner.analyse_video(p)
    assert res["ok"] and res["kind"] == "video"
    assert res["poster_status"] == "no_ffmpeg" and res["img"] is None


def test_migration_keeps_existing_rows(tmp_path):
    import sqlite3
    from rudra_gallery import db as dbm
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(dbm.MIGRATIONS[0])
    con.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    con.execute("INSERT INTO schema_version VALUES (1)")
    con.execute("INSERT INTO folders(path,label,created_at) VALUES('/x','x',0)")
    con.execute("""INSERT INTO images(folder_id, rel_path, rel_dir, filename, ext, size, mtime_ns, taken_at, added_at,
                   updated_at) VALUES(1,'a.jpg','','a.jpg','.jpg',1,1,0,0,0)""")
    con.commit()
    con.close()
    eng = dbm.make_engine(path)
    assert dbm.migrate(eng, path, tmp_path / "backups") == dbm.SCHEMA_VERSION
    row = dbm.DB(eng).one("SELECT filename, media_kind, duration FROM images")
    assert row == {"filename": "a.jpg", "media_kind": "image", "duration": None}
    assert list((tmp_path / "backups").glob("pre-migrate-v1-*.db"))
    eng.dispose()
