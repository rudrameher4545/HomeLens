"""Phase 1: file safety, scanning, incremental sync, SSD disconnect/reconnect."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from conftest import file_hashes, run_jobs
from rudra_gallery import safety
from rudra_gallery.scanner import scan_folder


def add_folder(client, path, excluded=None):
    r = client.post("/api/folders", json={"path": str(path), "excluded": excluded or []})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def images_by_name(db):
    return {r["filename"]: r for r in db.all("SELECT * FROM images")}


# ------------------------------------------------------------------ safety
def test_safe_join_rejects_traversal_and_symlinks(tmp_path):
    root = tmp_path / "lib"
    root.mkdir()
    (root / "a.jpg").write_bytes(b"x")
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"x")
    (root / "link.jpg").symlink_to(outside)
    (root / "sub").mkdir()
    (root / "dirlink").symlink_to(tmp_path)
    assert safety.safe_join(root, "a.jpg") == root / "a.jpg"
    for bad in ["../outside.jpg", "/etc/passwd", "sub/../../outside.jpg", "", "a\x00.jpg"]:
        with pytest.raises(safety.UnsafePathError):
            safety.safe_join(root, bad)
    with pytest.raises(safety.UnsafePathError):
        safety.safe_join(root, "link.jpg")
    with pytest.raises(safety.UnsafePathError):
        safety.safe_join(root, "dirlink/outside.jpg")


def test_library_root_validation(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for bad in ["/", "/System", "/usr", str(Path.home()), "relative/path", str(tmp_path / "nope"), "/Users", "/Volumes"]:
        with pytest.raises(safety.UnsafePathError):
            safety.validate_library_root(bad, data)
    with pytest.raises(safety.UnsafePathError):
        safety.validate_library_root(str(tmp_path), data)  # overlaps data dir
    ok = tmp_path / "pics"
    ok.mkdir()
    assert safety.validate_library_root(str(ok), data) == ok.resolve()


def test_magic_sniffing(tmp_path):
    p = tmp_path / "x.jpg"
    p.write_text("hello")
    with pytest.raises(safety.UnsafePathError):
        safety.validate_image_file(p)
    q = tmp_path / "y.exe"
    q.write_bytes(b"\xff\xd8\xff")
    with pytest.raises(safety.UnsafePathError):
        safety.validate_image_file(q)


# ------------------------------------------------------------------ scanning
def test_scan_imports_fixture_and_is_idempotent(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    before = file_hashes(root)
    fid = add_folder(client, root, excluded=["private"])
    run_jobs(app, kinds={"scan"})
    db = app.state.rg.db
    imgs = images_by_name(db)
    assert "secret.jpg" not in imgs, "hidden directories must be skipped"
    assert "excluded.jpg" not in imgs, "excluded folders must be skipped"
    for k in ("astro", "astro_flip", "duo", "blurry", "coffee", "cat", "tiff", "dupe", "similar"):
        assert paths[k].name in imgs and imgs[paths[k].name]["status"] == "ok", k
    if "heic" in paths:
        assert imgs["coffee.heic"]["status"] == "ok"
    assert imgs["broken.jpg"]["status"] == "error"
    assert imgs["notes.png"]["status"] == "error"
    a = imgs["astronaut.jpg"]
    assert (a["width"], a["height"]) == (512, 512) and a["sha256"] and a["phash"] is not None
    n = db.scalar("SELECT COUNT(*) FROM images")
    # thumbnails pre-rendered for all three sizes
    assert len(list(cfg.thumbs_dir.rglob("*.webp"))) >= 3 * (n - 2)

    stats = scan_folder(db, cfg, fid)
    assert stats["new"] == 0 and stats["changed"] == 0
    assert db.scalar("SELECT COUNT(*) FROM images") == n
    assert file_hashes(root) == before, "originals must never be modified"


def test_changed_moved_missing_and_reappeared(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    fid = add_folder(client, root)
    run_jobs(app, kinds={"scan"})
    db = app.state.rg.db
    astro_id = images_by_name(db)["astronaut.jpg"]["id"]
    db.exec("INSERT INTO favorites(image_id, created_at) VALUES(:i, 0)", i=astro_id)

    # modify coffee.png content
    from PIL import Image
    Image.open(paths["coffee"]).rotate(90).save(paths["coffee"])
    os.utime(paths["coffee"], (time.time() + 5, time.time() + 5))
    # move astronaut.jpg into another directory
    new_loc = root / "objects" / "moved_astro.jpg"
    os.rename(paths["astro"], new_loc)
    # delete the cat
    os.remove(paths["cat"])
    s = scan_folder(db, cfg, fid)
    assert s["changed"] == 1 and s["moved"] == 1 and s["missing"] == 1, s
    moved = db.one("SELECT * FROM images WHERE id=:i", i=astro_id)
    assert moved["rel_path"] == "objects/moved_astro.jpg", "move must keep the same record"
    assert db.scalar("SELECT 1 FROM favorites WHERE image_id=:i", i=astro_id), "favourite survives move"
    cat = db.one("SELECT * FROM images WHERE filename='cat.webp'")
    assert cat["missing_since"] is not None, "missing file is flagged, not deleted"

    # cat comes back
    from conftest import _skimage
    _skimage("chelsea").save(paths["cat"], quality=85)
    s = scan_folder(db, cfg, fid)
    assert db.one("SELECT missing_since FROM images WHERE filename='cat.webp'")["missing_since"] is None
    assert db.scalar("SELECT COUNT(*) FROM images WHERE filename='cat.webp'") == 1


def test_ssd_disconnect_preserves_records_and_resumes(client, app_env, library, tmp_path):
    """Simulate an external drive disappearing by moving the root away, then restoring it."""
    app, cfg = app_env
    root, paths = library
    fid = add_folder(client, root)
    run_jobs(app, kinds={"scan"})
    db = app.state.rg.db
    n = db.scalar("SELECT COUNT(*) FROM images WHERE missing_since IS NULL")
    offline = tmp_path / "unplugged"
    os.rename(root, offline)
    s = scan_folder(db, cfg, fid)
    assert s["status"] == "offline"
    assert db.one("SELECT status FROM folders WHERE id=:i", i=fid)["status"] == "offline"
    assert db.scalar("SELECT COUNT(*) FROM images WHERE missing_since IS NULL") == n, "no record may be marked missing"
    # an empty mount point (drive gone but directory remains) must also count as offline
    root.mkdir()
    s = scan_folder(db, cfg, fid)
    assert s["status"] == "offline"
    assert db.scalar("SELECT COUNT(*) FROM images WHERE missing_since IS NULL") == n
    root.rmdir()
    # reconnect
    os.rename(offline, root)
    (root / "people" / "new_after_reconnect.jpg").write_bytes(paths["astro"].read_bytes() + b"")
    s = scan_folder(db, cfg, fid)
    assert s["status"] == "online" and s["new"] == 1
    assert db.one("SELECT status FROM folders WHERE id=:i", i=fid)["status"] == "online"


def test_symlinks_are_not_followed(client, app_env, library, tmp_path):
    app, cfg = app_env
    root, paths = library
    outside = tmp_path / "outside"
    outside.mkdir()
    paths["astro"].parent.joinpath("x").write_bytes(b"")  # noise file without extension, ignored
    (outside / "leak.jpg").write_bytes(paths["astro"].read_bytes())
    (root / "linkdir").symlink_to(outside)
    (root / "linkfile.jpg").symlink_to(outside / "leak.jpg")
    add_folder(client, root)
    run_jobs(app, kinds={"scan"})
    names = images_by_name(app.state.rg.db)
    assert "leak.jpg" not in names and "linkfile.jpg" not in names


def test_overlapping_and_remote_folder_add_rejected(client, app_env, library):
    app, _ = app_env
    root, _ = library
    add_folder(client, root)
    r = client.post("/api/folders", json={"path": str(root / "people")})
    assert r.status_code == 409
    from conftest import make_client
    with make_client(app, ip="192.168.1.20") as lan:
        lan.cookies.update(client.cookies)
        lan.headers["x-csrf-token"] = client.headers["x-csrf-token"]
        r = lan.post("/api/folders", json={"path": str(root / "objects")})
        assert r.status_code == 403, "library folders can only be added from the Mac itself"


def test_interrupted_scan_resumes_without_duplicates(client, app_env, library, monkeypatch):
    app, cfg = app_env
    import rudra_gallery.scanner as sc
    monkeypatch.setattr(sc, "BATCH", 2)
    root, _ = library
    fid = add_folder(client, root)
    db = app.state.rg.db
    from rudra_gallery.scanner import ScanAborted
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 3   # abort after a few batches

    with pytest.raises(ScanAborted):
        scan_folder(db, cfg, fid, should_stop=stop)
    partial = db.scalar("SELECT COUNT(*) FROM images")
    assert 0 < partial < 14
    scan_folder(db, cfg, fid)
    scan_folder(db, cfg, fid)
    dup = db.scalar("SELECT COUNT(*) FROM (SELECT rel_path FROM images GROUP BY folder_id, rel_path HAVING COUNT(*)>1)")
    assert dup == 0
