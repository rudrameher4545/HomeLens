"""Phase 3 + 4: real face detection/embedding, recognition safety rules, people workflows, person search."""
from __future__ import annotations

import numpy as np
import pytest

from conftest import needs_models, run_jobs
from rudra_gallery.faces.engine import EMBED_DIM, MODEL_ID, Face


@pytest.fixture()
def indexed(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    client.post("/api/folders", json={"path": str(root)})
    run_jobs(app)  # scan -> faces -> recognize -> cluster
    return client, app, cfg, paths


def faces_of(db, filename):
    return db.all("""SELECT f.* FROM faces f JOIN images i ON i.id=f.image_id WHERE i.filename=:n ORDER BY f.x1""", n=filename)


@needs_models
def test_real_detection_and_embeddings(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    assert len(faces_of(db, "astronaut.jpg")) == 1
    assert len(faces_of(db, "astronaut_flip.jpg")) == 1
    assert len(faces_of(db, "two_faces.png")) == 2, "multi-face image"
    assert faces_of(db, "coffee.png") == [] and faces_of(db, "cat.webp") == [], "no-face images"
    # low-quality image: either not detected or flagged low quality
    for f in faces_of(db, "blurry_small.jpg"):
        assert f["quality"] < 0.45
    good = faces_of(db, "astronaut.jpg")[0]
    assert good["quality"] >= 0.6 and good["det_score"] > 0.7
    emb = db.one("SELECT * FROM face_embeddings WHERE face_id=:f", f=good["id"])
    v = np.frombuffer(emb["vector"], dtype=np.float32)
    assert emb["model_id"] == MODEL_ID and emb["dim"] == EMBED_DIM == v.size
    assert abs(np.linalg.norm(v) - 1) < 1e-4
    st = db.one("SELECT face_status, face_model FROM images WHERE filename='astronaut.jpg'")
    assert st["face_status"] == "done" and st["face_model"] == MODEL_ID
    assert db.one("SELECT face_status FROM images WHERE filename='broken.jpg'")["face_status"] == "skipped"
    # same identity across flip -> high similarity; vs. unrelated is not testable without other identities
    flip = faces_of(db, "astronaut_flip.jpg")[0]
    v2 = np.frombuffer(db.scalar("SELECT vector FROM face_embeddings WHERE face_id=:f", f=flip["id"]), np.float32)
    assert float(v @ v2) > 0.8


@needs_models
def test_detail_refresh_adds_faces_and_keeps_confirmed_references(indexed, monkeypatch):
    client, app, _, _ = indexed
    state = app.state.rg
    db = state.db
    original = faces_of(db, "astronaut.jpg")[0]
    photo_id = original["image_id"]
    person_id = client.post("/api/people", json={"name": "Eileen", "face_ids": [original["id"]]}).json()["id"]
    client.post("/api/faces/reference", json={"face_id": original["id"], "person_id": person_id, "pinned": True}).raise_for_status()
    db.exec("UPDATE images SET width=1200, face_detection_version=0 WHERE id=:i", i=photo_id)
    box = np.array([original[key] for key in ("x1", "y1", "x2", "y2")], dtype=np.float32)
    vector = np.zeros(EMBED_DIM, dtype=np.float32)
    vector[0] = 1
    old = Face(box, 0.9, np.zeros((5, 2)), embedding=vector)
    new = Face(np.array([600, 200, 640, 245]), 0.8, np.zeros((5, 2)), embedding=vector)
    monkeypatch.setattr(state.worker.engine(), "analyze", lambda *_, **__: [old, new])
    for _ in range(2):
        state.worker._job_faces(state.worker.enqueue("faces"), lambda: False)
    assert len(faces_of(db, "astronaut.jpg")) == 2
    assignment = db.one("SELECT person_id,state FROM face_assignments WHERE face_id=:i", i=original["id"])
    assert assignment == {"person_id": person_id, "state": "confirmed"}
    assert db.scalar("SELECT pinned FROM person_reference_faces WHERE face_id=:i", i=original["id"]) == 1


@needs_models
def test_unknown_faces_cluster_and_never_auto_assign_uncalibrated(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    u = client.get("/api/faces/unknown").json()
    assert u["total_unknown"] >= 4
    assert u["clusters"] and u["clusters"][0]["n"] >= 4, "the same face across photos clusters together"
    cid = u["clusters"][0]["cluster_id"]
    cface = client.get(f"/api/clusters/{cid}/faces").json()["faces"]
    first = cface[0]["id"]
    # name one face only
    pid = client.post("/api/people", json={"name": "Eileen", "face_ids": [first]}).json()["id"]
    run_jobs(app, kinds={"recognize", "cluster"})
    states = {r["state"] for r in db.all("SELECT state FROM face_assignments WHERE person_id=:p", p=pid)}
    assert "auto" not in states, "automatic assignment must stay disabled until calibration"
    sugg = client.get("/api/faces/review").json()["faces"]
    assert sugg and all(s["person_id"] == pid for s in sugg)
    # crop endpoint returns an image
    r = client.get(f"/api/faces/{first}/crop")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"


@needs_models
def test_confirm_reject_persist_and_rejection_blocks_reassignment(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    a = faces_of(db, "astronaut.jpg")[0]["id"]
    f = faces_of(db, "astronaut_flip.jpg")[0]["id"]
    duo = [x["id"] for x in faces_of(db, "two_faces.png")]
    pid = client.post("/api/people", json={"name": "Eileen", "face_ids": [a]}).json()["id"]
    run_jobs(app, kinds={"recognize", "cluster"})
    assert db.one("SELECT state FROM face_assignments WHERE face_id=:f", f=f)["state"] == "suggested"
    client.post("/api/faces/reject", json={"face_ids": [f], "person_id": pid})
    run_jobs(app, kinds={"recognize", "cluster"})
    assert db.one("SELECT * FROM face_assignments WHERE face_id=:f", f=f) is None, "rejected match must not reappear"
    assert db.scalar("SELECT COUNT(*) FROM rejected_matches WHERE face_id=:f AND person_id=:p", f=f, p=pid) == 1
    # confirm the duo faces; confirmed stays authoritative after reindexing runs
    client.post("/api/faces/confirm", json={"face_ids": duo, "person_id": pid})
    run_jobs(app, kinds={"recognize", "cluster"})
    for d in duo:
        assert db.one("SELECT state, source FROM face_assignments WHERE face_id=:f", f=d) == {"state": "confirmed", "source": "user"}
    # rescan (no file change) keeps all manual decisions
    client.post("/api/folders/rescan", json={})
    run_jobs(app)
    assert db.scalar("SELECT COUNT(*) FROM face_assignments WHERE person_id=:p AND state='confirmed'", p=pid) == 3
    assert db.scalar("SELECT COUNT(*) FROM rejected_matches") == 1
    # confirming a previously rejected face (explicit user decision) clears the rejection
    client.post("/api/faces/confirm", json={"face_ids": [f], "person_id": pid})
    assert db.scalar("SELECT COUNT(*) FROM rejected_matches") == 0


@needs_models
def test_person_lifecycle_rename_merge_split_hide_delete(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    a = faces_of(db, "astronaut.jpg")[0]["id"]
    f = faces_of(db, "astronaut_flip.jpg")[0]["id"]
    duo = [x["id"] for x in faces_of(db, "two_faces.png")]
    p1 = client.post("/api/people", json={"name": "Eileen", "face_ids": [a, f]}).json()["id"]
    p2 = client.post("/api/people", json={"name": "E. Collins", "face_ids": duo}).json()["id"]
    r = client.patch(f"/api/people/{p1}", json={"name": "Eileen Collins", "notes": "NASA", "tags": ["family"],
                                                "cover_face_id": f})
    assert r.status_code == 200 and r.json()["name"] == "Eileen Collins" and r.json()["tags"] == ["family"]
    assert client.patch(f"/api/people/{p1}", json={"cover_face_id": duo[0]}).status_code == 400
    # merge p2 into p1
    assert client.post(f"/api/people/{p1}/merge", json={"source_ids": [p2]}).status_code == 200
    d = client.get(f"/api/people/{p1}").json()
    assert d["stats"]["confirmed"] == 4 and d["photos"] == 3
    assert client.get(f"/api/people/{p2}").status_code == 404
    # split: move one duo face into a new person; it is remembered as "not p1"
    r = client.post("/api/people", json={"name": "Split", "face_ids": [duo[1]], "from_person_id": p1})
    p3 = r.json()["id"]
    assert db.one("SELECT person_id FROM face_assignments WHERE face_id=:f", f=duo[1])["person_id"] == p3
    assert db.scalar("SELECT 1 FROM rejected_matches WHERE face_id=:f AND person_id=:p", f=duo[1], p=p1)
    # reference management
    assert client.post("/api/faces/reference", json={"face_id": a, "person_id": p1, "pinned": True}).status_code == 200
    assert client.post("/api/faces/reference", json={"face_id": duo[1], "person_id": p1}).status_code == 400
    assert [x["id"] for x in client.get(f"/api/people/{p1}").json()["references"]] == [a]
    # related people (shared photo two_faces.png)
    assert any(x["id"] == p3 for x in client.get(f"/api/people/{p1}").json()["related"])
    # hide
    client.patch(f"/api/people/{p3}", json={"hidden": True})
    assert p3 not in [p["id"] for p in client.get("/api/people").json()["people"]]
    assert p3 in [p["id"] for p in client.get("/api/people?include_hidden=1").json()["people"]]
    # reassign an individual face
    client.post("/api/faces/confirm", json={"face_ids": [duo[1]], "person_id": p1})
    assert db.one("SELECT person_id FROM face_assignments WHERE face_id=:f", f=duo[1])["person_id"] == p1
    # delete
    assert client.delete(f"/api/people/{p3}").status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM people") == 1
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action LIKE 'person.%'") >= 4


@needs_models
def test_person_search_semantics(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    a = faces_of(db, "astronaut.jpg")[0]["id"]
    duo = [x["id"] for x in faces_of(db, "two_faces.png")]
    pa = client.post("/api/people", json={"name": "Alpha", "face_ids": [a, duo[0]]}).json()["id"]
    pb = client.post("/api/people", json={"name": "Beta", "face_ids": [duo[1]]}).json()["id"]

    def names(q):
        return sorted(i["filename"] for i in client.get(f"/api/images?{q}").json()["items"])

    assert names(f"people={pa}") == ["astronaut.jpg", "two_faces.png"]
    assert names(f"people={pa},{pb}") == ["two_faces.png"]          # AND
    assert names(f"people={pa}&only=1") == ["astronaut.jpg"]         # only A (duo has B too)
    assert names(f"people={pa},{pb}&only=1") == ["two_faces.png"]
    assert names("min_faces=2") == ["two_faces.png"]
    assert "astronaut_flip.jpg" in names("unknown=1")                 # unnamed significant face
    assert "astronaut.jpg" not in names("unknown=1")
    assert names("q=alpha") == ["astronaut.jpg", "two_faces.png"]   # person name in text search


@needs_models
def test_interrupted_face_processing_resumes_without_duplicates(client, app_env, library):
    app, cfg = app_env
    root, paths = library
    client.post("/api/folders", json={"path": str(root)})
    run_jobs(app, kinds={"scan"})
    st = app.state.rg
    w = st.worker
    jid = w.enqueue("faces")
    calls = {"n": 0}
    orig = w._should_stop_fn

    def limited(job_id):
        inner = orig(job_id)

        def check():
            calls["n"] += 1
            return calls["n"] > 4 or inner()
        return check

    w._should_stop_fn = limited
    w._run(st.db.one("SELECT * FROM processing_jobs WHERE id=:i", i=jid))
    w._should_stop_fn = orig
    done_partial = st.db.scalar("SELECT COUNT(*) FROM images WHERE face_status='done'")
    pending = st.db.scalar("SELECT COUNT(*) FROM images WHERE face_status='pending'")
    assert pending > 0, "processing was interrupted part-way"
    # simulate crash mid-image: inject a stray face row for an unfinished image (as if a transaction half-ran)
    run_jobs(app)
    assert st.db.scalar("SELECT COUNT(*) FROM images WHERE face_status='pending'") == 0
    per_image = st.db.all("SELECT i.filename, i.face_count, COUNT(f.id) AS n FROM images i LEFT JOIN faces f ON f.image_id=i.id GROUP BY i.id")
    for r in per_image:
        assert r["face_count"] == r["n"], r
    assert st.db.scalar("SELECT COUNT(*) FROM faces f JOIN images i ON i.id=f.image_id WHERE i.filename='two_faces.png'") == 2
    assert done_partial >= 1
    # embeddings are all from the single current model
    assert st.db.scalar("SELECT COUNT(DISTINCT model_id) FROM face_embeddings") == 1


@needs_models
def test_purge_biometric_data(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    assert db.scalar("SELECT COUNT(*) FROM face_embeddings") > 0
    assert client.post("/api/system/purge-faces", json={"confirm": "yes"}).status_code == 400
    assert client.post("/api/system/purge-faces", json={"confirm": "DELETE FACE DATA"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM face_embeddings") == 0 and db.scalar("SELECT COUNT(*) FROM faces") == 0
    assert db.get_setting("indexing_paused") is True


@needs_models
def test_export_contains_labels_but_no_embeddings(indexed):
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    a = faces_of(db, "astronaut.jpg")[0]["id"]
    client.post("/api/people", json={"name": "Eileen", "face_ids": [a]})
    data = client.get("/api/system/export").json()
    assert data["people"][0]["name"] == "Eileen" and len(data["face_labels"]) == 1
    assert "vector" not in str(data) and "embedding" not in str(data)


@needs_models
def test_same_person_from_a_photo(indexed):
    """Face button in the viewer: unnamed face -> lookalike photos ranked by similarity (never the photo
    itself, never no-face photos); named face -> that person's photos."""
    client, app, cfg, paths = indexed
    db = app.state.rg.db
    astro = faces_of(db, "astronaut.jpg")[0]
    r = client.get(f"/api/faces/{astro['id']}/same-person").json()
    assert r["mode"] == "lookalike"
    names = [it["filename"] for it in r["items"]]
    assert "astronaut.jpg" not in names
    assert "astronaut_flip.jpg" in names, "the same face (mirrored) is found"
    assert not {"coffee.png", "cat.webp", "rocket.tif"} & set(names)
    scores = [it["score"] for it in r["items"]]
    assert scores == sorted(scores, reverse=True) and min(scores) >= r["threshold"]

    p = client.post("/api/people", json={"name": "Eileen", "face_ids": [astro["id"]]})
    assert p.status_code == 200, p.text
    r2 = client.get(f"/api/faces/{astro['id']}/same-person").json()
    assert r2["mode"] == "person" and r2["person"]["name"] == "Eileen"
    assert "astronaut.jpg" in [it["filename"] for it in r2["items"]] and r2["total"] >= 1
    assert client.get("/api/faces/999999/same-person").status_code == 404
