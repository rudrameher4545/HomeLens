# Architecture

## Overview

FastAPI (Uvicorn) serves the JSON API under `/api/*` and the built React app on the same origin. A background worker thread runs persistent jobs. SQLite in WAL mode stores the catalog, user decisions, derived indexes and job state. Thumbnails, face crops and the reference index can be rebuilt.

```mermaid
flowchart TD
    Folders["Allowlisted folders"] -->|Read originals| Scan["Scan job: EXIF, SHA-256 and perceptual hash"]
    Scan -->|Write WebP| Cache["Preview and face crop cache"]
    Scan -->|Save file records| DB[("SQLite")]
    Scan -->|Queue| Face["Faces job: SCRFD and ArcFace"]
    Scan -->|Queue| Discover["Discovery job: MobileCLIP, places and smiles"]
    Face -->|Save boxes and embeddings| DB
    Face -->|Write crops| Cache
    Face -->|Queue when faces were processed| Recognize["Recognition job: score against confirmed references"]
    Face -->|Queue when faces were processed| Discover
    Recognize -->|Save assignments| DB
    Recognize -->|Queue| Cluster["Cluster job: group remaining unknown faces"]
    Cluster -->|Save groups| DB
    Discover -->|Save scene vectors, place labels and smile estimates| DB
    DB -->|Read results| API["Gallery, search, map and review APIs"]
    Cache -->|Serve previews| API
```

The arrows between jobs show queue relationships. The worker claims jobs from SQLite and prioritizes scans, faces, recognition, and clustering ahead of discovery. Map and Memories query metadata in the catalog. Scene queries use MobileCLIP's local text encoder and rank the indexed image vectors by cosine similarity. Face inference uses ONNX Runtime with Core ML or a CPU fallback.

## Decisions

| Area | Choice | Why |
|---|---|---|
| Python | 3.12 via uv, locked (`uv.lock`) | Best ARM64 wheel coverage (onnxruntime, opencv, pillow-heif). |
| DB | SQLite WAL, SQLAlchemy engine + SQL text, hand-written versioned migrations (`db.MIGRATIONS`) | Simple, single-user, transactional. A consistent backup (SQLite backup API) is taken before any migration of an existing DB. |
| Face detection | SCRFD-10GF (`det_10g.onnx`), 640 px input (configurable), NMS 0.4 | High-quality detector with 5-point landmarks. |
| Alignment | 5-point similarity transform to the ArcFace 112×112 template (`cv2.estimateAffinePartial2D`, LMEDS) | Standard ArcFace preprocessing, versioned as `align5pt-112-v1`. |
| Embedding | ArcFace R50 WebFace600K (`w600k_r50.onnx`), 512-d, L2-normalised | Strong open model; model id `scrfd10g+arcface-w600k-r50` stored with every embedding. |
| Inference provider | CoreML EP by default, CPU fallback | Measured on the M4: median 38 ms vs 76 ms per image (detect + embed, 512 px image); CoreML and CPU embeddings agree (cos 0.9998). |
| Vector search | Exact cosine in NumPy | Reference sets are small (≤30 per person); clustering uses chunked matrix products. ANN (FAISS/HNSW) is unnecessary until measured scale says otherwise. |
| Clustering | Mutual-kNN graph (k=10) with similarity ≥ 0.50 → connected components → consistency pass (drop members with mean intra-cluster sim < 0.38) | Conservative and deterministic; avoids HDBSCAN's chaining of different people and the scikit-learn dependency. Only faces with quality ≥ 0.35 are clustered. |
| Perceptual hash | 64-bit DCT pHash; multi-index hashing (5 chunks) for ≤4-bit neighbours | Exact duplicates via SHA-256, similar via pHash; no extra dependency. |
| Thumbnails | WebP 256 / 512 / 1280 px, pre-rendered during scan from one decode (JPEG draft mode), atomic writes, versioned by (size, mtime, rotation) | Cache-busting URLs + ETag + `immutable`. |
| Frontend | React 19, TS, Vite 8, Tailwind 4, Framer Motion, Lucide, TanStack Query + Virtual, Radix Dialog, react-zoom-pan-pinch | shadcn/ui-style primitives are hand-authored in `components/ui.tsx` (no CLI). |

## Face pipeline

1. Decode upright image (EXIF orientation applied) at ≤1920 px.
2. SCRFD detection → boxes, scores, 5 landmarks; faces smaller than `min_face_px` (original pixels) are dropped.
3. Align to 112×112; quality = f(detector score, face size, Laplacian blur, yaw from landmarks); roll/yaw stored.
4. ArcFace embedding (batched per image), L2-normalised, stored with model id, preprocessing version and dimension.
5. One transaction per image: delete old detections for that image, insert faces + embeddings, mark image `done`.
   A crash mid-image rolls back, so re-runs never duplicate faces (tested).

## Recognition rules (precision first)

Person score = mean of the top-3 cosine similarities against that person's references.
References = up to 30 confirmed faces (pinned first, then quality-weighted farthest-point sampling for diversity).
**Only user-confirmed faces become references.**

A face is matched to its best person only if all hold:
- not previously rejected for that person (`rejected_matches` – permanent hard negatives);
- score ≥ `suggest`; and it is closer to the person's references than to any of the person's rejected faces;
- for *automatic* assignment additionally: score ≥ `accept`, top-1 − top-2 margin ≥ `margin`, quality ≥ `min_quality`,
  **and** calibration exists **and** the owner enabled auto-assign **and** mode ≠ manual.

Otherwise the face becomes a *suggestion* (review queue) or stays unknown. The recogniser never modifies `confirmed`
assignments.

| Mode | accept | margin | suggest | min quality |
|---|---|---|---|---|
| strict (default) | 0.55 | 0.10 | 0.40 | 0.45 |
| balanced | 0.45 | 0.07 | 0.32 | 0.30 |
| manual | never auto | – | 0.32 | – |

These are conservative priors, **not validated accuracy claims**. *Recalibrate* computes genuine vs impostor score
distributions from the owner's confirmed labels (leave-one-out, same top-3 scoring) and sets the strict threshold at the
99.9th impostor percentile (balanced: 99th), never below 0.40/0.35. Needs ≥2 people with ≥4 confirmed faces.

### Person-search semantics
- A person *appears* in a photo when one of its faces is `confirmed` or `auto`-assigned to them (suggestions don't count).
- `people=A,B` = AND. `only=1` = those people appear and every other *significant* face (quality ≥ 0.35) belongs to one
  of them — unknown significant faces disqualify; tiny/blurry background faces are ignored.
- `min_faces=n` counts significant faces (known or unknown). `unknown=1` = at least one significant unnamed face.

## Data model

`images` (one row per file under a root; `missing_since`, `trashed_at`, `face_status`, `face_model`), `folders`,
`faces`, `face_embeddings` (model id, preprocess, dim, float32 blob), `people`, `face_assignments`
(confirmed | auto | suggested), `person_reference_faces`, `rejected_matches`, `albums`/`album_images`, `favorites`,
`tags`/`image_tags`/`person_tags`, `scene_embeddings`, `processing_jobs`, `settings`, `users`, `sessions`, `audit_log`, `schema_version`.
Foreign keys with cascades keep referential integrity. Model upgrades: embeddings carry `model_id`; queries load only
the current model's vectors, so mixing is impossible; re-index by resetting `face_status`.

## File safety

- Library roots must be absolute, existing, readable, not system/top-level dirs, not overlapping each other or the
  data dir. Only addable/removable from the Mac itself (loopback).
- The scanner never follows symlinks, skips hidden folders and exclusions, and validates file magic bytes.
- Files are served only by DB id → `safe_join(root, rel_path)` rejects `..`, absolute paths, NUL, and any symlink
  component, and re-checks `realpath` containment.
- An unavailable root (unmounted `/Volumes/X`, missing dir, or a root that suddenly appears empty) marks the folder
  *offline* and touches no records. Files that vanish while the root is online get `missing_since` (hidden, never deleted).
  A vanished file reappearing elsewhere with the same SHA-256 is a *move* (faces, favourites, albums preserved).
- "Trash" is an app-level flag. **The app never deletes or moves original files** (physical deletion is deliberately not
  implemented). Rotation is stored in the DB, not written to files.

## Security & privacy

- Argon2id password hashing; owner password set on first run from localhost only; no default credentials.
- Session cookie: random 256-bit token (stored hashed), HttpOnly, SameSite=Strict, Secure under HTTPS, 7-day expiry.
- CSRF: per-session token required in `X-CSRF-Token` for every non-GET API call, plus Origin check.
- Host-header allow-list (DNS-rebinding defence); requests from non-private IPs are refused.
- Rate limits: login 8 attempts / 5 min / IP; JSON API 1200 req / 10 s / IP (thumbnail & face-crop GETs exempt).
- LAN binding only when HTTPS is configured *and* LAN is enabled; otherwise 127.0.0.1. Local CA + leaf cert
  (EC P-256, SAN = LAN IPs, `rudra-gallery.local`, localhost; leaf ≤397 days for Apple clients); private keys 0600.
- Headers: CSP (`default-src 'self'`, no external origins), HSTS under HTTPS, X-Frame-Options DENY, nosniff,
  no-referrer, COOP. `Cache-Control: no-store` on JSON API; images `private`.
- Service worker caches only the static app shell, never `/api/*` (no photos, crops or biometric data); cleared on logout
  together with `Clear-Site-Data`.
- Audit log: sign-ins (incl. failures), password change, trash/restore, downloads, folder add/remove, person
  create/merge/delete, settings, exports, backup/restore, face-data purge, cache clear.
- The default gallery flow uses the local Mac. The installers download model weights once. The two explicit Claude
  actions send only submitted query text or approved album metadata to the fixed Anthropic Messages endpoint.
  ChatGPT photo export is disabled by default and is a separate action.
- Privacy controls: export labels (no embeddings), delete all face data (detections, embeddings, people, labels, crops).
  Older backups still contain face data until the owner deletes them (`backups/`).

## Recovery model

- Jobs persist in `processing_jobs`; `running` jobs are re-queued at start. Per-image state lives on the image row, so
  scans and face indexing are idempotent and resumable.
- Derived state (thumbnails, crops, reference index, clusters) can be deleted and rebuilt (Overview controls).
- Restore: pause worker → safety backup → integrity-checked restore via backup API → migrate → re-run recognition.

## Known limitations

See [IMPLEMENTATION_STATUS.md](../IMPLEMENTATION_STATUS.md#known-limitations).
