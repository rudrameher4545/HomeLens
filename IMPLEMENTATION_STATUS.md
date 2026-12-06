# Implementation status

Last updated: 2026-12-06 · Target: MacBook Air M4, 16 GB · Spec: `Rudra_Gallery_AI_Master_Prompt_v2.txt` (Section 23 phases)

**Overall: not production-ready.** Phases 1–4 pass their gates. Phases 5–7 are partly done: they still need
a phone on the same Wi-Fi, a labelled photo set and other real hardware to finish.

## Phase tracker

| Phase | Scope | Gate | Status |
|---|---|---|---|
| 1 | Foundation: schema + migrations, safe scanner, thumbnails, file-safety rules | Fixture import, originals byte-identical, traversal/symlink rejection, SSD offline handling, resumable scan: all tested | ✅ passed |
| 2 | Gallery: auth, keyset pagination, thumbnails, viewer, favourites, trash, albums, folders, duplicates, backups | API + security tests, browser walkthrough, 100k-row query benchmark | ✅ passed |
| 3 | Face pipeline: SCRFD + ArcFace (ONNX, CoreML EP), alignment, quality, resumable indexing | Real-model tests (counts, embeddings, invariance, interruption) | ✅ passed |
| 4 | People: clustering, naming, confirm/reject/split/merge, references, review queue, calibration, person search | Recognition-safety + workflow tests; UI walkthrough | ✅ passed (logic). **Accuracy not validated** |
| 5 | LAN + HTTPS, PWA, scripts, keep-awake, LaunchAgent | Phone reaches the Mac over Wi-Fi with a trusted CA | 🟡 partial: HTTPS + CA checked over loopback, scripts and `install.sh` run end-to-end; **phone over Wi-Fi not tested**, LaunchAgent not installed |
| 6 | Search, duplicates, dashboard, settings, privacy controls | Feature tests | 🟡 partial: everything listed works and is tested, except CLIP/semantic search, which is **not implemented** (the UI says so) |
| 7 | Evaluation, benchmarks, docs, release gates | Measured metrics, eval on labelled data | 🟡 partial: benchmarks measured, docs written; recognition eval **not run** (no dataset); no Playwright e2e suite |

## Release gates (Section 23)

| Gate | Status |
|---|---|
| Automated tests pass | ✅ 49/49 backend; tsc/build pass; lint 0 errors |
| Originals never modified or deleted | ✅ tested (byte-identical hashes); physical delete deliberately not implemented |
| No outbound network at runtime | ✅ audited (model download only at install) |
| Auth on every private endpoint | ✅ tested |
| LAN only over HTTPS | ✅ enforced and tested; ⏳ real phone pending |
| Recognition precision measured on owner data | ⏳ pending (`scripts/evaluate_recognition.py`) |
| Performance targets on a real 10k+ library | ⏳ pending (loopback + 100k synthetic measured) |
| Clean-machine install | ⏳ pending (run end-to-end on this Mac only) |

## Blockers (need the owner)

1. **Recognition accuracy:** needs a labelled set of the owner's photos (one folder per person plus `_unknown/`).
   Until then auto-assign stays off; recognition only *suggests*.
2. **Phone access:** generate the cert in Settings, install the CA on the phone, enable LAN, restart, then test.
3. **Real library:** the owner needs to add their photo folders. I did not open any private photo directory.

## Known limitations

- Android app (`android/`) builds and its signature is verified, but it has **not been run on a phone or emulator yet**
  (the installed emulator system image is incomplete).

- Semantic (CLIP) search not implemented. RAW formats (CR2/NEF/ARW/DNG) are not decoded.
- No physical delete or move of originals (by design). Trash is app-level only.
- Thumbnail cache eviction is an approximate LRU based on atime.
- No thermal monitoring: indexing backs off on browsing activity and memory pressure only.
- Backups made before a face-data purge still contain embeddings until deleted.
- Single owner account. No multi-user support.
- Main JS chunk is 661 kB (212 kB gzip). Routes are lazy-loaded; could be split further.
- The InsightFace model weights are licensed for non-commercial use only.

## Next actions

1. Owner adds a library folder, then runs a full index and reviews clusters.
2. Run `scripts/evaluate_recognition.py` on a labelled set and record the results in `docs/TEST_REPORT.md`.
3. Test from a phone over Wi-Fi with the CA installed; measure latency and scrolling there.
4. Add a Playwright e2e suite (login → add folder → name person → person search).
5. Optional: CLIP semantic search (ONNX), RAW decoding via `rawpy`.
