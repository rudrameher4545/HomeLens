# Test report

Run date: 2026-12-06 · MacBook Air M4 16 GB · macOS 27.2.1 · Python 3.12.14 · Node 26.7.0.
Evidence: `docs/evidence/pytest_results.txt`, `docs/evidence/pytest_summary.txt`.

## Backend — `.venv/bin/python -m pytest -q`

**45 passed, 0 failed, 0 skipped** (63 s). Face tests run the *real* SCRFD + ArcFace models.

Fixtures: generated per test from public-domain scikit-image samples (NASA astronaut portrait — real face; coffee, cat,
rocket — no human face), flipped / two-face / blurred-and-downscaled variants, HEIC, TIFF, WebP, PNG, exact and
recompressed duplicates, a corrupt JPEG, a text file named `.png`, hidden and excluded folders, symlinks.

| Area | Tests (file) | What is verified |
|---|---|---|
| File safety | `test_phase1_scanner_safety.py` | traversal / absolute / NUL / symlink (file and dir) rejected; system, home, `/Volumes`, overlapping and data-dir roots rejected; magic-byte validation |
| Scanning & sync | same | fixture import; hidden + excluded skipped; corrupt files recorded as errors; re-scan idempotent; **originals byte-identical after scanning**; change, move (identity preserved), missing (flagged, not deleted), reappear |
| SSD disconnect | same | root removed → offline, no record touched; empty mount point → offline; reconnect → online + new file found |
| Interrupted scan | same | abort mid-scan → resume → no duplicate rows |
| Auth & security | `test_phase2_api_gallery.py` | setup only from loopback, only once, min length; anonymous access to images, thumbs, originals, faces, crops, people, stats, settings, export, folders, audit → 401; CSRF missing/wrong → 403; foreign Origin → 403; foreign Host → 421; public IP → 403; cookie HttpOnly + SameSite=Strict; login rate limit (8 then 429, even with right password); password change; logout; argon2id hashes; audit entries |
| Gallery | same | cursor pagination with no skips/repeats for 5 sorts × 2 orders; bad cursor 400; thumbnails (3 sizes, ETag/304, regenerate after cache delete, 415 for undecodable); detail; original bytes; download disposition; HEIC/TIFF → JPEG display; favourites, trash/restore (original untouched), rotate; folder tree; recursive/non-recursive dirs; text/ext/min-size/album/tag/added-recently/timeline filters; albums CRUD |
| Duplicates | same | exact (SHA-256) vs similar (pHash) distinguished; suggested keep; similar-images endpoint |
| Backup/restore | same | consistent backup passes `integrity_check`; restore reverts later changes; path traversal in backup name rejected |
| Settings/jobs/network | same | validation; all job actions; LAN refused without HTTPS; cert generation; CA key mode 0600; config persisted → binds 0.0.0.0 only with HTTPS+LAN |
| Real face pipeline | `test_phase3_4_faces_people.py` | 1 face (portrait), 1 (flipped), 2 (multi-face), 0 (coffee, cat); blurred face low quality; 512-d unit-norm embeddings with model id; same identity flip similarity > 0.8; corrupt files skipped |
| Recognition safety | same | unknown faces clustered; **no auto-assignment while uncalibrated** (suggestions only); rejected match never re-suggested after re-running recognition; confirmed faces stay confirmed after recognition and rescan; re-confirm clears rejection |
| People workflows | same | create, rename, notes, tags, cover (must be confirmed), merge, split (with rejection memory), references (pin; unconfirmed refused), related people, hide/unhide, reassign, delete, audit |
| Person search | same | A; A AND B; only A; only A+B; ≥2 faces; unknown faces; name text search |
| Interrupted face indexing | same | stop part-way → resume → face counts consistent, no duplicates, single model id |
| Privacy | same | purge removes faces + embeddings and pauses indexing; export has labels but no embeddings |
| Recognition logic | `test_recognition_logic.py` | decision rules (margin, quality, threshold, rejection, hard negatives, auto disabled); calibration end-to-end on synthetic identities; random stranger never auto-assigned; manual mode; calibration refuses with too few labels; clustering separates identities, leaves strangers unclustered |

**Important:** synthetic-vector tests verify decision *logic* only. They are not accuracy evidence.

## Frontend

| Command | Result |
|---|---|
| `npx tsc -b` | pass, 0 errors |
| `npm run build` | pass (main chunk 661 kB / 212 kB gzip; routes lazy-loaded) |
| `npx oxlint src` | 0 errors, 8 warnings (React-compiler style hints: set-state-in-effect, fast-refresh exports) |

No automated browser (Playwright) suite exists yet. **Manual verification** in the desktop app's browser pane against
the real server and demo library: first-run setup, add folder via Settings, live dashboard during indexing, justified
grid with day headers + sticky toolbar, viewer with face boxes, unrecognised-face group → name person → People → person
page; mobile emulation (375×812): person page, search page, bottom navigation. Browser console: no errors.

## Scripts

| Check | Result |
|---|---|
| `start.sh` / `stop.sh` with isolated data dir | banner printed; health OK; API 401 without session; `caffeinate -i -w` attached and exits with server |
| HTTPS (loopback) with generated CA | `curl --cacert rootCA.pem` → 200; without CA → rejected (exit 60); HSTS + CSP present; listening on 127.0.0.1 only |
| Runtime network audit | server process holds only a loopback listening socket; built frontend references no external origins at runtime; CSP `connect-src 'self'` |
| `download_models.py` | downloaded and SHA-256-verified both models |
| `install.sh` end-to-end (existing checkout, models already present) | pass: venv sync, frontend build, model SHA-256 verification, migrations (schema v1). A fresh clone on a second machine has not been tried |
| LaunchAgent | **not installed** during testing (would change login items) |

## Not tested / pending
- Phone → Mac over Wi-Fi with the installed CA (needs the phone).
- Recognition accuracy (precision / recall / FAR / FRR / F1): no labelled, owner-approved dataset yet →
  **unvalidated**. Use `scripts/evaluate_recognition.py` (written, `--help` verified, not yet run on real data).
- Real external SSD unplug/replug (simulated in tests by moving the root / empty mount point).
- PWA install and service worker on iOS/Android.
