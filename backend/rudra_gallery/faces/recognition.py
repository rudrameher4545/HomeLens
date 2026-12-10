"""Identity matching against verified reference faces, clustering of unknown faces, and calibration.

Precision-first rules:
* confirmed (user) assignments are never modified by the recogniser;
* a face is never matched to a person it was rejected for;
* a match must clear an absolute threshold AND a top-1/top-2 margin AND a quality floor;
* the candidate must be closer to the person's references than to that person's hard negatives;
* automatic assignment is disabled until calibration exists and the owner enables it - otherwise
  candidates only become *suggestions* for review;
* only confirmed faces are ever promoted to references.
"""
from __future__ import annotations

import time
from collections import defaultdict

import numpy as np
from sqlalchemy import text

from .. import settings as S
from ..db import DB
from .engine import EMBED_DIM, MODEL_ID


def _vec(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def load_embeddings(db: DB, where: str = "", **params) -> tuple[np.ndarray, np.ndarray]:
    rows = db.all(f"""SELECT f.id, e.vector FROM faces f JOIN face_embeddings e ON e.face_id=f.id
                     WHERE e.model_id=:m AND e.dim=:d {where}""", m=MODEL_ID, d=EMBED_DIM, **params)
    if not rows:
        return np.zeros(0, np.int64), np.zeros((0, EMBED_DIM), np.float32)
    ids = np.array([r["id"] for r in rows], dtype=np.int64)
    mat = np.vstack([_vec(r["vector"]) for r in rows])
    return ids, mat


def _farthest_point_subset(mat: np.ndarray, quality: np.ndarray, k: int, forced: int = 0) -> list[int]:
    """Pick k diverse references: start with the best-quality ones, then add the most dissimilar."""
    n = len(mat)
    if n <= k:
        return list(range(n))
    order = list(np.argsort(-quality))
    chosen = list(range(forced)) if forced else [order[0]]
    best_sim = (mat @ mat[chosen].T).max(axis=1)
    while len(chosen) < k:
        # weight by quality so blurry outliers are not picked just for being different
        score = (1 - best_sim) * (0.5 + quality)
        score[chosen] = -1
        nxt = int(np.argmax(score))
        chosen.append(nxt)
        best_sim = np.maximum(best_sim, mat @ mat[nxt])
    return chosen


class ReferenceIndex:
    """In-memory exact cosine index of verified reference faces per person (derived, rebuildable)."""

    def __init__(self, db: DB):
        self.person_ids: list[int] = []
        self.refs: dict[int, np.ndarray] = {}
        self.negs: dict[int, np.ndarray] = {}
        rows = db.all("""
            SELECT a.person_id, f.id AS face_id, f.quality, e.vector,
                   CASE WHEN r.face_id IS NOT NULL THEN 1 ELSE 0 END AS explicit_ref,
                   COALESCE(r.pinned, 0) AS pinned
            FROM face_assignments a
            JOIN faces f ON f.id = a.face_id
            JOIN face_embeddings e ON e.face_id = f.id AND e.model_id=:m AND e.dim=:d
            JOIN people p ON p.id = a.person_id
            LEFT JOIN person_reference_faces r ON r.face_id = f.id AND r.person_id = a.person_id
            WHERE a.state = 'confirmed' AND (f.quality >= :q OR r.face_id IS NOT NULL)
        """, m=MODEL_ID, d=EMBED_DIM, q=S.REFERENCE_MIN_QUALITY)
        by_person: dict[int, list] = defaultdict(list)
        for r in rows:
            by_person[r["person_id"]].append(r)
        for pid, items in by_person.items():
            items.sort(key=lambda r: (-r["pinned"], -r["explicit_ref"], -r["quality"]))
            mat = np.vstack([_vec(r["vector"]) for r in items])
            q = np.array([r["quality"] for r in items], dtype=np.float32)
            forced = sum(1 for r in items if r["pinned"] or r["explicit_ref"])
            idx = _farthest_point_subset(mat, q, S.MAX_REFERENCES, forced=min(forced, S.MAX_REFERENCES))
            self.refs[pid] = mat[idx]
            self.person_ids.append(pid)
        for r in db.all("""SELECT rm.person_id, e.vector FROM rejected_matches rm
                           JOIN face_embeddings e ON e.face_id = rm.face_id AND e.model_id=:m""", m=MODEL_ID):
            self.negs.setdefault(r["person_id"], []).append(_vec(r["vector"]))
        self.negs = {k: np.vstack(v) for k, v in self.negs.items()}

    def score(self, emb: np.ndarray) -> np.ndarray:
        """Return (n_faces, n_people) person scores = mean of top-3 reference similarities."""
        out = np.zeros((len(emb), len(self.person_ids)), np.float32)
        for j, pid in enumerate(self.person_ids):
            sims = emb @ self.refs[pid].T
            k = min(3, sims.shape[1])
            top = -np.sort(-sims, axis=1)[:, :k]
            out[:, j] = top.mean(axis=1)
        return out

    def neg_max(self, pid: int, emb: np.ndarray) -> np.ndarray:
        n = self.negs.get(pid)
        if n is None:
            return np.full(len(emb), -1.0, np.float32)
        return (emb @ n.T).max(axis=1)


def decide(scores_row: np.ndarray, person_ids: list[int], rejected: set[int], quality: float,
           neg_fn, th: dict) -> tuple[str | None, int | None, float, float]:
    """Return (state, person_id, score, margin). state in {'auto','suggested',None}."""
    order = np.argsort(-scores_row)
    cand = [(person_ids[i], float(scores_row[i])) for i in order if person_ids[i] not in rejected]
    if not cand:
        return None, None, 0.0, 0.0
    pid, s1 = cand[0]
    s2 = cand[1][1] if len(cand) > 1 else 0.0
    margin = s1 - max(s2, 0.0)
    if s1 < th["suggest"]:
        return None, None, s1, margin
    if neg_fn(pid) >= s1:  # closer to a known wrong match than to the person's references
        return None, None, s1, margin
    if (th["auto_enabled"] and s1 >= th["accept"] and margin >= th["margin"]
            and quality >= th["min_quality"]):
        return "auto", pid, s1, margin
    return "suggested", pid, s1, margin


def run_recognition(db: DB, face_ids: list[int] | None = None, should_stop=None) -> dict:
    """(Re)compute recogniser assignments for every face without a confirmed assignment."""
    th = S.thresholds(db)
    index = ReferenceIndex(db)
    stats = {"auto": 0, "suggested": 0, "cleared": 0, "considered": 0}
    where = "AND NOT EXISTS (SELECT 1 FROM face_assignments a WHERE a.face_id=f.id AND a.state='confirmed')"
    ids, mat = load_embeddings(db, where)
    if face_ids is not None:
        keep = np.isin(ids, np.array(face_ids, dtype=np.int64))
        ids, mat = ids[keep], mat[keep]
    if len(ids) == 0:
        return stats
    quality = {r["id"]: r["quality"] for r in db.all("SELECT id, quality FROM faces")}
    rejected: dict[int, set[int]] = defaultdict(set)
    for r in db.all("SELECT face_id, person_id FROM rejected_matches"):
        rejected[r["face_id"]].add(r["person_id"])
    now = time.time()
    CH = 2000
    for start in range(0, len(ids), CH):
        if should_stop and should_stop():
            break
        cid, cmat = ids[start:start + CH], mat[start:start + CH]
        sc = index.score(cmat) if index.person_ids else np.zeros((len(cid), 0), np.float32)
        with db.tx() as c:
            for i, fid in enumerate(cid.tolist()):
                stats["considered"] += 1
                if index.person_ids:
                    state, pid, s, m = decide(sc[i], index.person_ids, rejected.get(fid, set()),
                                              quality.get(fid, 0.0),
                                              lambda p, i=i, batch=cmat: float(index.neg_max(p, batch[i:i + 1])[0]), th)
                else:
                    state, pid, s, m = None, None, 0.0, 0.0
                if state is None:
                    r = c.execute(text("DELETE FROM face_assignments WHERE face_id=:f AND state!='confirmed'"),
                                  {"f": fid})
                    stats["cleared"] += r.rowcount
                    continue
                c.execute(text("""INSERT INTO face_assignments(face_id, person_id, state, score, margin, source, updated_at)
                    VALUES(:f,:p,:s,:sc,:m,'recognizer',:t)
                    ON CONFLICT(face_id) DO UPDATE SET person_id=excluded.person_id, state=excluded.state,
                    score=excluded.score, margin=excluded.margin, source=excluded.source, updated_at=excluded.updated_at
                    WHERE face_assignments.state != 'confirmed'"""),
                          {"f": fid, "p": pid, "s": state, "sc": round(s, 4), "m": round(m, 4), "t": now})
                stats[state] += 1
    return stats


def cluster_unknown(db: DB, threshold: float = S.CLUSTER_THRESHOLD, k: int = 10, should_stop=None) -> dict:
    """Conservative clustering of unassigned faces: mutual-kNN graph with a similarity floor, connected
    components, then a consistency pass that detaches members weakly connected to the rest."""
    where = """AND f.quality >= :q AND NOT EXISTS (SELECT 1 FROM face_assignments a
               WHERE a.face_id=f.id AND a.state IN ('confirmed','auto'))"""
    ids, mat = load_embeddings(db, where, q=S.CLUSTER_MIN_QUALITY)
    n = len(ids)
    if n < 2:
        db.exec("UPDATE faces SET cluster_id=NULL WHERE cluster_id IS NOT NULL")
        return {"faces": n, "clusters": 0}
    kk = min(k, n - 1)
    nbrs = np.zeros((n, kk), np.int64)
    nsim = np.zeros((n, kk), np.float32)
    # Bound simultaneous float scores and int64 partition indices to about 24 MB.
    chunk = max(1, min(4096, 2_000_000 // n))
    for s in range(0, n, chunk):
        if should_stop and should_stop():
            return {"faces": n, "clusters": 0, "aborted": True}
        sims = mat[s:s + chunk] @ mat.T
        for i in range(sims.shape[0]):
            sims[i, s + i] = -1
        idx = np.argpartition(sims, -kk, axis=1)[:, -kk:]
        nbrs[s:s + chunk] = idx
        nsim[s:s + chunk] = np.take_along_axis(sims, idx, axis=1)
    neighbour_sets = [set(row.tolist()) for row in nbrs]
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        if i % 1024 == 0 and should_stop and should_stop():
            return {"faces": n, "clusters": 0, "aborted": True}
        for j, sv in zip(nbrs[i], nsim[i]):
            if sv >= threshold and i in neighbour_sets[j]:
                ri, rj = find(i), find(int(j))
                if ri != rj:
                    parent[ri] = rj
    comps: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        comps[find(i)].append(i)
    clusters = []
    for members in comps.values():
        if len(members) < 2:
            continue
        sub = mat[members]
        if len(members) > 2:
            mean_sim = (sub @ sub.sum(axis=0) - np.einsum("ij,ij->i", sub, sub)) / (len(members) - 1)
            keep = [m for m, ms in zip(members, mean_sim) if ms >= threshold - 0.12]
        else:
            keep = members
        if len(keep) >= 2:
            clusters.append(keep)
    if should_stop and should_stop():
        return {"faces": n, "clusters": 0, "aborted": True}
    with db.tx() as c:
        c.execute(text("UPDATE faces SET cluster_id=NULL WHERE cluster_id IS NOT NULL"))
        for members in clusters:
            fids = [int(ids[m]) for m in members]
            cid = min(fids)
            for i in range(0, len(fids), 500):
                c.execute(text(f"UPDATE faces SET cluster_id=:c WHERE id IN ({','.join(map(str, fids[i:i+500]))})"),
                          {"c": cid})
    return {"faces": n, "clusters": len(clusters), "clustered_faces": sum(len(c) for c in clusters)}


def calibrate(db: DB, far_targets=(0.001, 0.01)) -> dict:
    """Derive thresholds from the owner's confirmed labels: genuine pairs (same person) vs impostor
    pairs (different people), using the same top-3-mean scoring as live matching (leave-one-out)."""
    rows = db.all("""SELECT a.person_id, f.id, e.vector FROM face_assignments a JOIN faces f ON f.id=a.face_id
                     JOIN face_embeddings e ON e.face_id=f.id AND e.model_id=:m
                     WHERE a.state='confirmed'""", m=MODEL_ID)
    by_p: dict[int, list[np.ndarray]] = defaultdict(list)
    for r in rows:
        by_p[r["person_id"]].append(_vec(r["vector"]))
    eligible = {p: np.vstack(v) for p, v in by_p.items() if len(v) >= 4}
    if len(eligible) < 2:
        return {"ok": False, "reason": "Need at least 2 people with 4+ confirmed faces each.",
                "people": len(eligible)}
    genuine, impostor = [], []
    pids = list(eligible)
    for p in pids:
        m = eligible[p]
        for i in range(len(m)):
            others = np.delete(m, i, axis=0)
            s = np.sort(others @ m[i])[::-1][:3].mean()
            genuine.append(s)
            for q in pids:
                if q == p:
                    continue
                s2 = np.sort(eligible[q] @ m[i])[::-1][:3].mean()
                impostor.append(s2)
    g, imp = np.array(genuine), np.array(impostor)
    res = {"ok": True, "people": len(pids), "n_genuine": len(g), "n_impostor": len(imp),
           "computed_at": time.time(), "model_id": MODEL_ID}
    for far, key in zip(far_targets, ("strict_threshold", "balanced_threshold")):
        thr = float(np.quantile(imp, 1 - far)) if len(imp) else 1.0
        thr = max(thr, float(imp.max()) + 1e-3) if len(imp) < 1 / far else thr  # too few impostors -> use max
        res[key] = round(thr, 4)
        res[key.replace("threshold", "frr")] = round(float((g < thr).mean()), 4)
    res["genuine_mean"] = round(float(g.mean()), 4)
    res["impostor_mean"] = round(float(imp.mean()), 4)
    res["impostor_max"] = round(float(imp.max()), 4)
    res["note"] = ("Measured on your confirmed labels (leave-one-out). Small samples give unreliable "
                   "estimates; FAR is bounded by the number of impostor pairs available.")
    return res
