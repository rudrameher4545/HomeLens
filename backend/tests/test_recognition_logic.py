"""Recognition decision rules and calibration, using synthetic unit vectors.

These tests check LOGIC (margins, thresholds, negatives, calibration maths) - they say nothing about
real-world accuracy, which must be measured with scripts/evaluate_recognition.py on labelled photos.
"""
from __future__ import annotations

import time

import numpy as np

from rudra_gallery import settings as S
from rudra_gallery.faces.recognition import calibrate, decide, run_recognition, cluster_unknown

TH = {"accept": 0.55, "margin": 0.10, "suggest": 0.40, "min_quality": 0.45, "auto_enabled": True}


def test_decide_rules():
    def no_neg(_person_id):
        return -1.0

    assert decide(np.array([0.70, 0.30]), [1, 2], set(), 0.8, no_neg, TH)[:2] == ("auto", 1)
    # small margin between two people -> only a suggestion
    assert decide(np.array([0.70, 0.65]), [1, 2], set(), 0.8, no_neg, TH)[0] == "suggested"
    # low quality face -> suggestion only
    assert decide(np.array([0.70, 0.10]), [1, 2], set(), 0.2, no_neg, TH)[0] == "suggested"
    # below suggest threshold -> unknown
    assert decide(np.array([0.35, 0.10]), [1, 2], set(), 0.8, no_neg, TH)[0] is None
    # rejected for person 1 -> considers person 2 only
    st, pid, *_ = decide(np.array([0.70, 0.50]), [1, 2], {1}, 0.8, no_neg, TH)
    assert pid == 2 and st == "suggested"
    # closer to a hard negative than to references -> unknown
    assert decide(np.array([0.70, 0.10]), [1, 2], set(), 0.8, lambda p: 0.75, TH)[0] is None
    # auto disabled -> suggestion
    assert decide(np.array([0.90, 0.10]), [1, 2], set(), 0.9, no_neg, {**TH, "auto_enabled": False})[0] == "suggested"


def _unit(v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def _seed(db, vectors_by_person: dict[str, list[np.ndarray]], unknown: list[np.ndarray]):
    now = time.time()
    with db.tx() as c:
        from sqlalchemy import text
        c.execute(text("INSERT INTO folders(id,path,label,created_at) VALUES(1,'/x','x',0)"))
        ids = {}
        n = 0
        for name, vecs in list(vectors_by_person.items()) + [("?", unknown)]:
            pid = None
            if name != "?":
                pid = c.execute(text("INSERT INTO people(name,created_at,updated_at) VALUES(:n,0,0)"), {"n": name}).lastrowid
            for v in vecs:
                n += 1
                c.execute(text("""INSERT INTO images(id,folder_id,rel_path,rel_dir,filename,ext,size,mtime_ns,taken_at,added_at,updated_at)
                                  VALUES(:i,1,:p,'',:p,'.jpg',1,1,0,0,0)"""), {"i": n, "p": f"{n}.jpg"})
                fid = c.execute(text("""INSERT INTO faces(image_id,model_id,x1,y1,x2,y2,det_score,landmarks,quality,blur,yaw,roll,size_px,created_at)
                    VALUES(:i,:m,0,0,10,10,0.9,'[]',0.8,100,0,0,100,0)"""), {"i": n, "m": "scrfd10g+arcface-w600k-r50"}).lastrowid
                c.execute(text("INSERT INTO face_embeddings(face_id,model_id,preprocess,dim,vector) VALUES(:f,:m,'p',512,:v)"),
                          {"f": fid, "m": "scrfd10g+arcface-w600k-r50", "v": v.astype(np.float32).tobytes()})
                if pid:
                    c.execute(text("INSERT INTO face_assignments(face_id,person_id,state,source,updated_at) VALUES(:f,:p,'confirmed','user',:t)"),
                              {"f": fid, "p": pid, "t": now})
                ids.setdefault(name, []).append(fid)
    return ids


def _identity(rng, center, n, noise):
    return [_unit(center + rng.normal(0, noise, 512)) for _ in range(n)]


def test_recognition_and_calibration_end_to_end(app_env):
    app, cfg = app_env
    db = app.state.rg.db
    rng = np.random.default_rng(0)
    ca, cb = rng.normal(size=512), rng.normal(size=512)
    ids = _seed(db, {"A": _identity(rng, ca, 6, 0.9), "B": _identity(rng, cb, 6, 0.9)},
                _identity(rng, ca, 3, 0.9) + [_unit(rng.normal(size=512))])
    # uncalibrated: nothing becomes 'auto'
    db.set_setting("auto_assign", True)
    run_recognition(db)
    assert db.scalar("SELECT COUNT(*) FROM face_assignments WHERE state='auto'") == 0
    sugg = db.all("SELECT face_id, person_id FROM face_assignments WHERE state='suggested'")
    pa = db.scalar("SELECT id FROM people WHERE name='A'")
    assert {s["face_id"] for s in sugg} == set(ids["?"][:3]) and {s["person_id"] for s in sugg} == {pa}
    # calibrate from confirmed labels; then auto-assignment becomes possible for clear matches
    cal = calibrate(db)
    assert cal["ok"] and cal["n_genuine"] == 12 and cal["n_impostor"] == 12
    assert cal["impostor_max"] < cal["genuine_mean"]
    db.set_setting("calibration", cal)
    th = S.thresholds(db)
    assert th["auto_enabled"] and th["accept"] >= 0.40
    run_recognition(db)
    auto = {r["face_id"] for r in db.all("SELECT face_id FROM face_assignments WHERE state='auto'")}
    assert auto <= set(ids["?"][:3])
    assert ids["?"][3] not in auto, "a random stranger is never assigned"
    # confirmed assignments untouched
    assert db.scalar("SELECT COUNT(*) FROM face_assignments WHERE state='confirmed'") == 12
    # manual mode never auto-assigns
    db.set_setting("recognition_mode", "manual")
    run_recognition(db)
    assert db.scalar("SELECT COUNT(*) FROM face_assignments WHERE state='auto'") == 0


def test_calibration_requires_enough_labels(app_env):
    app, cfg = app_env
    db = app.state.rg.db
    rng = np.random.default_rng(1)
    _seed(db, {"A": _identity(rng, rng.normal(size=512), 3, 0.5)}, [])
    assert calibrate(db)["ok"] is False


def test_clustering_is_conservative(app_env):
    app, cfg = app_env
    db = app.state.rg.db
    rng = np.random.default_rng(2)
    a = _identity(rng, rng.normal(size=512), 5, 0.6)
    b = _identity(rng, rng.normal(size=512), 4, 0.6)
    strangers = [_unit(rng.normal(size=512)) for _ in range(5)]
    _seed(db, {}, a + b + strangers)
    res = cluster_unknown(db)
    assert res["clusters"] == 2
    rows = db.all("SELECT id, cluster_id FROM faces ORDER BY id")
    ca = {r["cluster_id"] for r in rows[:5]}
    cb = {r["cluster_id"] for r in rows[5:9]}
    assert len(ca) == 1 and len(cb) == 1 and ca != cb and None not in ca
    assert all(r["cluster_id"] is None for r in rows[9:]), "unrelated faces stay unclustered"
    assert cluster_unknown(db, should_stop=lambda: True)["aborted"]
    assert db.all("SELECT id, cluster_id FROM faces ORDER BY id") == rows
