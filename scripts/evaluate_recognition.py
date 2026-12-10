#!/usr/bin/env python3
"""Evaluate face recognition on YOUR labelled photos with separate reference / calibration / test splits.

Dataset layout (one folder per person; each photo should contain that person as the largest face):
    DATASET/
      Alice/  img1.jpg img2.jpg ...
      Bob/    ...
      _unknown/  photos of people who are NOT enrolled (impostors - strongly recommended)
      _synthetic_<Name>/ optional: AI-generated images of an enrolled person (reported separately)

Per enrolled person, images are shuffled (seeded) and split: --refs for references, --calib for threshold
calibration, the rest is the held-out test set. Matching uses exactly the app's decision rule
(top-3 mean similarity, absolute threshold, top-1/top-2 margin, quality floor).

    .venv/bin/python scripts/evaluate_recognition.py DATASET [--refs 8 --calib 4 --far 0.001]
    .venv/bin/python scripts/evaluate_recognition.py DATASET --clusters

Nothing is written to the app database. Results print as JSON.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from rudra_gallery import imaging  # noqa: E402
from rudra_gallery.config import load_config  # noqa: E402
from rudra_gallery.faces.engine import FaceEngine  # noqa: E402
from rudra_gallery.faces.recognition import cluster_unknown, decide  # noqa: E402
from rudra_gallery.safety import SUPPORTED_EXTS  # noqa: E402
from rudra_gallery.settings import MODES  # noqa: E402


def embed_dir(engine, files):
    out = []
    for p in files:
        try:
            img = imaging.open_image(p, max_side=1920)
            faces = engine.analyze(imaging.pil_to_bgr(img), scale_to_original=1.0)
        except Exception as e:
            print(f"skip {p}: {e}", file=sys.stderr)
            continue
        if not faces:
            out.append((p, None, 0.0))
            continue
        f = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
        out.append((p, f.embedding, f.quality))
    return out


def score(refs: dict[str, np.ndarray], e: np.ndarray) -> tuple[list[str], np.ndarray]:
    names = list(refs)
    s = np.array([np.sort(refs[n] @ e)[::-1][:3].mean() for n in names], np.float32)
    return names, s


def evaluate_clusters(engine, people: list[Path], files) -> dict:
    from rudra_gallery.db import DB, make_engine, migrate
    from rudra_gallery.faces.engine import EMBED_DIM, MODEL_ID, PREPROCESS_VERSION
    from rudra_gallery.settings import CLUSTER_MIN_QUALITY, CLUSTER_THRESHOLD

    labeled = {}
    n = 0
    with tempfile.TemporaryDirectory(prefix="rudra-gallery-clusters-") as root:
        path = Path(root) / "clusters.db"
        sql = make_engine(path)
        migrate(sql, path)
        db = DB(sql)
        db.exec("INSERT INTO folders(id,path,label,created_at) VALUES(1,:p,'cluster sample',0)", p=root)
        for person in people:
            paths = files(person)
            n += len(paths)
            for photo, embedding, quality in embed_dir(engine, paths):
                if embedding is None:
                    continue
                ident = len(labeled) + 1
                labeled[ident] = person.name
                db.exec("""INSERT INTO images(id,folder_id,rel_path,rel_dir,filename,ext,size,mtime_ns,taken_at,added_at,updated_at)
                           VALUES(:i,1,:rel,:p,:name,:ext,1,0,0,0,0)""",
                        i=ident, rel=f"{person.name}/{photo.name}", p=person.name, name=photo.name, ext=photo.suffix)
                db.exec("""INSERT INTO faces(id,image_id,model_id,x1,y1,x2,y2,det_score,landmarks,quality,blur,yaw,roll,size_px,created_at)
                           VALUES(:i,:i,:m,0,0,1,1,1,'[]',:q,0,0,0,32,0)""", i=ident, m=MODEL_ID, q=quality)
                db.exec("INSERT INTO face_embeddings VALUES(:i,:m,:p,:d,:v)", i=ident, m=MODEL_ID,
                        p=PREPROCESS_VERSION, d=EMBED_DIM, v=embedding.astype(np.float32).tobytes())
        t = time.perf_counter()
        result = cluster_unknown(db)
        seconds = time.perf_counter() - t
        clusters = {row["id"]: row["cluster_id"] for row in db.all("SELECT id,cluster_id FROM faces")}
        sql.dispose()
    tp = fp = fn = tn = 0
    for a, b in combinations(labeled, 2):
        same_person = labeled[a] == labeled[b]
        same_cluster = clusters[a] is not None and clusters[a] == clusters[b]
        tp += same_person and same_cluster
        fp += not same_person and same_cluster
        fn += same_person and not same_cluster
        tn += not same_person and not same_cluster
    return {**result, "input_photos": n, "detected_labeled_faces": len(labeled), "identities": len(people),
            "seconds": round(seconds, 4), "threshold": CLUSTER_THRESHOLD, "quality_floor": CLUSTER_MIN_QUALITY,
            "tp_pairs": tp, "fp_pairs": fp, "fn_pairs": fn, "tn_pairs": tn,
            "pair_precision": tp / (tp + fp) if tp + fp else None,
            "pair_recall": tp / (tp + fn) if tp + fn else None,
            "pair_f1": (2 * tp) / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--refs", type=int, default=8)
    ap.add_argument("--calib", type=int, default=4)
    ap.add_argument("--far", type=float, default=0.001, help="target false-accept rate for calibration")
    ap.add_argument("--mode", default="strict", choices=["strict", "balanced"])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--clusters", action="store_true", help="evaluate the production clustering rule on labeled photos")
    a = ap.parse_args()
    cfg = load_config()
    engine = FaceEngine(cfg.models_dir, "coreml")
    rnd = random.Random(a.seed)

    def files(d):
        return sorted(p for p in d.iterdir() if p.suffix.lower() in SUPPORTED_EXTS)

    people = [d for d in sorted(a.dataset.iterdir()) if d.is_dir() and not d.name.startswith("_")]
    if a.clusters:
        print(json.dumps(evaluate_clusters(engine, people, files), indent=2))
        return
    refs, calib, test = {}, [], []
    no_face = 0
    for d in people:
        fs = files(d)
        rnd.shuffle(fs)
        if len(fs) < a.refs + a.calib + 1:
            print(f"warning: {d.name} has only {len(fs)} images; skipped", file=sys.stderr)
            continue
        emb = embed_dir(engine, fs)
        no_face += sum(1 for _, e, _ in emb if e is None)
        emb = [(p, e, q) for p, e, q in emb if e is not None]
        refs[d.name] = np.vstack([e for _, e, _ in emb[: a.refs]])
        calib += [(d.name, e, q) for _, e, q in emb[a.refs: a.refs + a.calib]]
        test += [(d.name, e, q, "real") for _, e, q in emb[a.refs + a.calib:]]
    unknown_dir = a.dataset / "_unknown"
    impostors = []
    if unknown_dir.is_dir():
        u = [(None, e, q) for _, e, q in embed_dir(engine, files(unknown_dir)) if e is not None]
        rnd.shuffle(u)
        half = len(u) // 2
        calib += u[:half]
        impostors = [(None, e, q, "unknown") for _, e, q in u[half:]]
    for d in sorted(a.dataset.glob("_synthetic_*")):
        name = d.name[len("_synthetic_"):]
        test += [(name, e, q, "synthetic") for _, e, q in embed_dir(engine, files(d)) if e is not None]
    test += impostors
    if len(refs) < 2:
        sys.exit("Need at least 2 enrolled people with enough images.")

    # calibrate: threshold at the (1 - FAR) quantile of impostor scores on the calibration split
    imp_scores, gen_scores = [], []
    for name, e, _ in calib:
        names, s = score(refs, e)
        for n, v in zip(names, s):
            (gen_scores if n == name else imp_scores).append(float(v))
    thr = float(np.quantile(imp_scores, 1 - a.far)) if imp_scores else MODES[a.mode]["accept"]
    th = {**MODES[a.mode], "accept": max(thr, 0.35), "auto_enabled": True}

    res = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "n": 0})
    for true, e, q, kind in test:
        names, s = score(refs, e)
        state, pid_idx, sc, m = decide(s, list(range(len(names))), set(), q, lambda p: -1.0, th)
        pred = names[pid_idx] if state == "auto" else None
        r = res[kind]
        r["n"] += 1
        if true is None:
            r["fp"] += pred is not None
        elif pred == true:
            r["tp"] += 1
        elif pred is None:
            r["fn"] += 1
        else:
            r["fp"] += 1
    report = {"enrolled_people": len(refs), "refs_per_person": a.refs, "calibration_samples": len(calib),
              "test_samples": len(test), "images_without_face": no_face, "mode": a.mode,
              "thresholds": {k: round(v, 4) if isinstance(v, float) else v for k, v in th.items()},
              "calibration": {"impostor_pairs": len(imp_scores), "genuine_pairs": len(gen_scores), "target_far": a.far},
              "by_kind": {}}
    for kind, r in res.items():
        genuine = r["n"] if kind != "unknown" else 0
        prec = r["tp"] / (r["tp"] + r["fp"]) if r["tp"] + r["fp"] else None
        rec = r["tp"] / genuine if genuine else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
        report["by_kind"][kind] = {
            **r, "precision": prec, "recall": rec, "f1": f1,
            "false_acceptance_rate": r["fp"] / r["n"] if r["n"] else None,
            "false_rejection_rate": r["fn"] / genuine if genuine else None,
        }
    report["note"] = ("Small datasets give wide confidence intervals; FAR below 1/impostor_pairs cannot be "
                      "measured. Report these numbers with their sample counts.")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
