"""Phase 2 + 5: gallery API, pagination, thumbnails, viewer endpoints, authentication & request security."""
from __future__ import annotations

import pytest

from conftest import make_client, run_jobs


@pytest.fixture()
def loaded(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    r = client.post("/api/folders", json={"path": str(root)})
    assert r.status_code == 200
    run_jobs(app, kinds={"scan"})
    return client, app, cfg, paths


# ------------------------------------------------------------------ auth & security
def test_setup_only_from_loopback_and_only_once(app_env):
    app, _ = app_env
    with make_client(app, ip="192.168.1.50") as lan:
        assert lan.get("/api/auth/status").json()["setup_required"] is True
        r = lan.post("/api/auth/setup", json={"password": "correct horse battery"})
        assert r.status_code == 403
    with make_client(app) as c:
        assert c.post("/api/auth/setup", json={"password": "short"}).status_code == 400
        assert c.post("/api/auth/setup", json={"password": "correct horse battery"}).status_code == 200
        assert c.post("/api/auth/setup", json={"password": "another long password"}).status_code == 409


def test_protected_endpoints_reject_anonymous(loaded):
    client, app, cfg, paths = loaded
    img = app.state.rg.db.one("SELECT id FROM images WHERE status='ok' LIMIT 1")["id"]
    with make_client(app) as anon:
        for url in ["/api/images", f"/api/images/{img}", f"/api/images/{img}/thumb/s",
                    f"/api/images/{img}/original", "/api/people", "/api/faces/unknown", "/api/faces/1/crop",
                    "/api/stats", "/api/settings", "/api/system/export", "/api/folders", "/api/audit"]:
            assert anon.get(url).status_code == 401, url
        assert anon.post("/api/images/favorite", json={"ids": [img]}).status_code == 401


def test_csrf_origin_host_and_public_ip_checks(loaded):
    client, app, cfg, paths = loaded
    img = app.state.rg.db.one("SELECT id FROM images WHERE status='ok' LIMIT 1")["id"]
    token = client.headers.pop("x-csrf-token")
    assert client.post("/api/images/favorite", json={"ids": [img]}).status_code == 403
    client.headers["x-csrf-token"] = "wrong"
    assert client.post("/api/images/favorite", json={"ids": [img]}).status_code == 403
    client.headers["x-csrf-token"] = token
    r = client.post("/api/images/favorite", json={"ids": [img]}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.post("/api/images/favorite", json={"ids": [img]}).status_code == 200
    with make_client(app, host="evil.example") as c2:
        assert c2.get("/api/auth/status").status_code == 421  # DNS rebinding protection
    with make_client(app, ip="8.8.8.8") as pub:
        assert pub.get("/api/auth/status").status_code == 403


def test_login_logout_rate_limit_and_password_change(app_env):
    app, _ = app_env
    with make_client(app) as c:
        c.post("/api/auth/setup", json={"password": "correct horse battery"})
    with make_client(app, ip="192.168.1.77") as phone:
        assert phone.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
        r = phone.post("/api/auth/login", json={"password": "correct horse battery"})
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        phone.headers["x-csrf-token"] = r.json()["csrf"]
        assert phone.get("/api/images").status_code == 200
        r = phone.post("/api/auth/password", json={"current": "correct horse battery", "new": "a brand new passphrase"})
        assert r.status_code == 200
        phone.headers["x-csrf-token"] = r.json()["csrf"]
        assert phone.post("/api/auth/logout").status_code == 200
        assert phone.get("/api/images").status_code == 401
    with make_client(app, ip="192.168.1.78") as attacker:
        codes = [attacker.post("/api/auth/login", json={"password": f"guess{i}"}).status_code for i in range(10)]
        assert codes[:8] == [401] * 8 and codes[8:] == [429, 429]
        # even the right password is refused while rate-limited
        assert attacker.post("/api/auth/login", json={"password": "a brand new passphrase"}).status_code == 429
    st = app.state.rg
    assert st.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='auth.login_failed'") >= 9
    pw = st.db.scalar("SELECT password_hash FROM users")
    assert pw.startswith("$argon2id$")


# ------------------------------------------------------------------ gallery
@pytest.mark.parametrize("sort", ["taken", "added", "name", "size", "resolution"])
@pytest.mark.parametrize("order", ["desc", "asc"])
def test_pagination_no_skips_or_repeats(loaded, sort, order):
    client, app, cfg, paths = loaded
    full = client.get(f"/api/images?limit=500&sort={sort}&order={order}&count=1").json()
    expected = [i["id"] for i in full["items"]]
    assert full["total"] == len(expected) >= 10
    got, cursor = [], None
    while True:
        url = f"/api/images?limit=3&sort={sort}&order={order}" + (f"&cursor={cursor}" if cursor else "")
        page = client.get(url).json()
        got += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert got == expected and len(set(got)) == len(got)


def test_bad_cursor_rejected(loaded):
    client, *_ = loaded
    assert client.get("/api/images?cursor=garbage").status_code == 400


def test_thumbnails_etag_and_lazy_generation(loaded):
    client, app, cfg, paths = loaded
    img = app.state.rg.db.one("SELECT id FROM images WHERE filename='astronaut.jpg'")["id"]
    for size in ("s", "m", "l"):
        r = client.get(f"/api/images/{img}/thumb/{size}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
        assert "private" in r.headers["cache-control"]
        r2 = client.get(f"/api/images/{img}/thumb/{size}", headers={"if-none-match": r.headers["etag"]})
        assert r2.status_code == 304
    # delete cache -> regenerated on demand
    for p in cfg.thumbs_dir.rglob(f"{img}-*.webp"):
        p.unlink()
    assert client.get(f"/api/images/{img}/thumb/m").status_code == 200
    assert client.get(f"/api/images/{img}/thumb/xl").status_code == 400
    bad = app.state.rg.db.one("SELECT id FROM images WHERE status='error' LIMIT 1")["id"]
    assert client.get(f"/api/images/{bad}/thumb/s").status_code == 415  # graceful failure


def test_detail_original_download_and_heic_display(loaded):
    client, app, cfg, paths = loaded
    db = app.state.rg.db
    img = db.one("SELECT id FROM images WHERE filename='astronaut.jpg'")["id"]
    d = client.get(f"/api/images/{img}").json()
    assert d["w"] == 512 and d["filename"] == "astronaut.jpg" and d["web_safe"]
    r = client.get(f"/api/images/{img}/original")
    assert r.status_code == 200 and r.content == paths["astro"].read_bytes()
    r = client.get(f"/api/images/{img}/original?download=1")
    assert "attachment" in r.headers["content-disposition"]
    tif = db.one("SELECT id FROM images WHERE filename='rocket.tif'")["id"]
    r = client.get(f"/api/images/{tif}/original?display=1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    if "heic" in paths:
        h = db.one("SELECT id FROM images WHERE filename='coffee.heic'")["id"]
        assert client.get(f"/api/images/{h}/original?display=1").headers["content-type"] == "image/jpeg"


def test_favorites_trash_restore_rotate(loaded):
    client, app, cfg, paths = loaded
    db = app.state.rg.db
    img = db.one("SELECT id FROM images WHERE filename='coffee.png'")["id"]
    assert client.post("/api/images/favorite", json={"ids": [img], "value": True}).status_code == 200
    favs = client.get("/api/images?favorite=1").json()["items"]
    assert [i["id"] for i in favs] == [img]
    client.post("/api/images/trash", json={"ids": [img]})
    assert img not in [i["id"] for i in client.get("/api/images?limit=500").json()["items"]]
    assert img in [i["id"] for i in client.get("/api/images?trashed=1").json()["items"]]
    assert paths["coffee"].exists(), "app trash never deletes originals"
    client.post("/api/images/restore", json={"ids": [img]})
    assert img in [i["id"] for i in client.get("/api/images?limit=500").json()["items"]]
    r = client.post(f"/api/images/{img}/rotate", json={"degrees": 90}).json()
    assert r["rotation"] == 90
    assert client.get(f"/api/images/{img}/thumb/s").status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action IN ('image.trash','image.restore')") == 2


def test_search_filters_folders_albums_tags(loaded):
    client, app, cfg, paths = loaded
    db = app.state.rg.db
    fid = db.scalar("SELECT id FROM folders")
    r = client.get(f"/api/folders/{fid}/dirs").json()
    names = {c["name"]: c["count"] for c in r["children"]}
    assert names["people"] == 4 and "objects" in names
    sub = client.get(f"/api/images?folder_id={fid}&dir=people&recursive=1").json()["items"]
    assert len(sub) == 4
    assert len(client.get(f"/api/images?folder_id={fid}&dir=people").json()["items"]) == 3
    assert {i["filename"] for i in client.get("/api/images?q=coffee").json()["items"]} >= {"coffee.png", "coffee_copy.png"}
    assert all(i["ext"] == ".png" for i in client.get("/api/images?ext=png").json()["items"])
    big = client.get("/api/images?min_width=1000").json()["items"]
    assert [i["filename"] for i in big] == ["two_faces.png"]
    ids = [db.scalar("SELECT id FROM images WHERE filename='cat.webp'")]
    aid = client.post("/api/albums", json={"name": "Pets", "image_ids": ids}).json()["id"]
    assert [i["id"] for i in client.get(f"/api/images?album_id={aid}").json()["items"]] == ids
    assert client.get("/api/images?q=pets").json()["items"][0]["id"] == ids[0]
    client.post("/api/images/tags", json={"ids": ids, "add": ["whiskers"]})
    assert [i["id"] for i in client.get("/api/images?tags=whiskers").json()["items"]] == ids
    assert client.get("/api/images?added_days=1&count=1").json()["total"] >= 10
    tl = client.get("/api/timeline").json()["months"]
    assert sum(m["n"] for m in tl) == client.get("/api/images?count=1").json()["total"]
    client.patch(f"/api/albums/{aid}", json={"remove": ids, "name": "Cats"})
    assert client.get(f"/api/images?album_id={aid}").json()["items"] == []
    assert client.delete(f"/api/albums/{aid}").status_code == 200


def test_duplicates_exact_vs_similar(loaded):
    client, app, cfg, paths = loaded
    exact = client.get("/api/duplicates?kind=exact").json()["groups"]
    names = [sorted(i["filename"] for i in g["items"]) for g in exact]
    assert ["coffee.png", "coffee_copy.png"] in names
    sim = client.get("/api/duplicates?kind=similar").json()["groups"]
    sim_names = [sorted(i["filename"] for i in g["items"]) for g in sim]
    assert any("coffee_recompressed.jpg" in g for g in sim_names), sim_names
    # exact copies are not reported as "similar" pairs of each other only
    for g in sim:
        assert len({i["sha256"] for i in g["items"]}) > 1
    keep = exact[0]["suggested_keep"]
    assert keep in [i["id"] for i in exact[0]["items"]]


def test_similar_images_endpoint(loaded):
    client, app, cfg, paths = loaded
    img = app.state.rg.db.scalar("SELECT id FROM images WHERE filename='coffee.png'")
    items = client.get(f"/api/images/{img}/similar").json()["items"]
    assert items[0]["filename"] in ("coffee_copy.png", "coffee_recompressed.jpg", "coffee.heic")
    assert items[0]["distance"] <= 4


def test_backup_and_restore(loaded, tmp_path):
    client, app, cfg, paths = loaded
    db = app.state.rg.db
    name = client.post("/api/system/backup").json()["name"]
    # the backup is a consistent standalone DB
    import sqlite3
    b = sqlite3.connect(cfg.backups_dir / name)
    assert b.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    n_backup = b.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    b.close()
    client.post("/api/albums", json={"name": "after-backup"})
    assert db.scalar("SELECT COUNT(*) FROM albums") == 1
    r = client.post("/api/system/restore", json={"name": name})
    assert r.status_code == 200, r.text
    assert db.scalar("SELECT COUNT(*) FROM albums") == 0
    assert db.scalar("SELECT COUNT(*) FROM images") == n_backup
    assert client.post("/api/system/restore", json={"name": "../gallery.db"}).status_code == 400


def test_settings_validation_and_jobs(loaded):
    client, app, cfg, paths = loaded
    s = client.get("/api/settings").json()["settings"]
    assert s["recognition_mode"] == "strict" and s["auto_assign"] is False
    assert client.patch("/api/settings", json={"recognition_mode": "yolo"}).status_code == 400
    assert client.patch("/api/settings", json={"thumb_quality": 85}).status_code == 200
    assert client.patch("/api/settings", json={"calibration": {"x": 1}}).status_code == 400
    for a in ("pause", "resume", "rebuild_clusters", "rescan", "reprocess_failed", "cancel", "clear_thumbs"):
        assert client.post("/api/jobs", json={"action": a}).status_code == 200, a
    st = client.get("/api/stats").json()
    assert st["images"]["total"] >= 10 and "cpu_percent" in st["system"]
    assert client.post("/api/jobs", json={"action": "nope"}).status_code == 400


def test_network_requires_https_for_lan(loaded):
    client, app, cfg, paths = loaded
    r = client.put("/api/system/network", json={"lan_enabled": True})
    assert r.status_code == 400
    r = client.put("/api/system/network", json={"https_enabled": True})
    assert r.status_code == 400  # no cert yet
    assert client.post("/api/system/https/generate").status_code == 200
    assert client.put("/api/system/network", json={"https_enabled": True}).status_code == 200
    r = client.put("/api/system/network", json={"lan_enabled": True})
    assert r.status_code == 200 and r.json()["restart_required"]
    assert (cfg.certs_dir / "rootCA-key.pem").stat().st_mode & 0o077 == 0
    from rudra_gallery.config import load_config
    c2 = load_config()
    assert c2.host == "0.0.0.0" and c2.https_enabled


def test_this_mac_detection(monkeypatch):
    """Requests from the Mac's own interface address (e.g. via rudra-gallery.local) count as local;
    other LAN devices do not."""
    from rudra_gallery import security
    monkeypatch.setattr(security, "_own_cache", (float("inf"), frozenset({"192.168.31.41", "fe80::1"})))
    assert security.is_this_mac("127.0.0.1") and security.is_this_mac("::1")
    assert security.is_this_mac("192.168.31.41")
    assert security.is_this_mac("fe80::1%en0")
    assert not security.is_this_mac("192.168.31.50")
    assert not security.is_this_mac("8.8.8.8")
    assert not security.is_this_mac("") and not security.is_this_mac(None) and not security.is_this_mac("junk")


def test_folder_picker(client, app_env, tmp_path):
    """The picker lists sub-folder names only (no files), counts images, explains why a folder can't be
    added, and is only available on the Mac itself."""
    app, _ = app_env
    root = tmp_path / "pick"
    (root / "Trip").mkdir(parents=True)
    (root / ".hidden").mkdir()
    (root / "Lib.photoslibrary").mkdir()
    (root / "Trip" / "a.jpg").write_bytes(b"x")
    (root / "notes.txt").write_text("x")
    (root / "b.png").write_bytes(b"x")
    (root / "link").symlink_to(root / "Trip")

    places = client.get("/api/fs/places").json()["places"]
    assert places[0]["kind"] == "home"
    assert all(p["path"] != "/Volumes/Recovery" for p in places)

    r = client.get("/api/fs/browse", params={"path": str(root)}).json()
    assert r["dirs"] == ["Trip"]                    # hidden, packages and symlinks skipped
    assert r["images_here"] == 1                    # b.png only; files are counted, never listed
    assert "notes.txt" not in str(r) and "b.png" not in str(r)
    assert r["blocker"] is None and r["parent"] == str(root.resolve().parent)

    assert client.post("/api/folders", json={"path": str(root / "Trip")}).status_code == 200
    assert client.get("/api/fs/browse", params={"path": str(root / "Trip")}).json()["blocker"] == "already in your library"
    assert "overlaps" in client.get("/api/fs/browse", params={"path": str(root)}).json()["blocker"]
    assert client.get("/api/fs/browse", params={"path": "/"}).json()["blocker"]   # system root refused
    assert client.get("/api/fs/browse", params={"path": "relative/path"}).status_code == 400
    assert client.get("/api/fs/browse", params={"path": str(root / "nope")}).status_code == 404

    with make_client(app, ip="192.168.1.77") as phone:
        r = phone.post("/api/auth/login", json={"password": "correct horse battery"})
        phone.headers["x-csrf-token"] = r.json()["csrf"]
        assert phone.get("/api/fs/places").status_code == 403
        assert phone.get("/api/fs/browse", params={"path": str(root)}).status_code == 403
    with make_client(app) as anon:
        assert anon.get("/api/fs/browse", params={"path": str(root)}).status_code == 401


def test_android_app_download(client, app_env):
    """Settings offers the APK built on the Mac; signed-in users only."""
    app, cfg = app_env
    assert client.get("/api/system/android").json() == {"available": False}
    assert client.get("/api/system/android/RudraGallery.apk").status_code == 404
    apk = cfg.data_dir / "android" / "RudraGallery.apk"
    apk.parent.mkdir(parents=True, exist_ok=True)
    apk.write_bytes(b"PK\x03\x04fake-apk")
    info = client.get("/api/system/android").json()
    assert info["available"] and info["size"] == 12
    r = client.get("/api/system/android/RudraGallery.apk")
    assert r.status_code == 200 and r.content == b"PK\x03\x04fake-apk"
    assert r.headers["content-type"] == "application/vnd.android.package-archive"
    with make_client(app) as anon:
        assert anon.get("/api/system/android").status_code == 401
        assert anon.get("/api/system/android/RudraGallery.apk").status_code == 401
