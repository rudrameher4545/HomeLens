# Benchmarks (measured)

All numbers below were measured on 2026-12-06. Raw output: `docs/evidence/bench_http.json`,
`docs/evidence/bench_scale_100k.json`. They are measurements on the described fixtures, not guarantees.

**Device:** MacBook Air, Apple M4, 16 GB, macOS 27.2.1, Python 3.12.14, onnxruntime 1.32.0, internal SSD.
**Client:** same Mac over loopback HTTP (`scripts/benchmark.py http`). **Wi-Fi latency from a phone was not measured.**

## Fixture A — real files (demo library)

`scripts/make_demo_library.py`: 413 files — 400 synthetic JPEG photos (1920×1080 … 4032×3024, avg 5.8 MP, EXIF dates),
the public-domain NASA astronaut portrait (and flipped / two-face / blurred variants), coffee/cat/rocket images, a HEIC,
a TIFF, duplicates, plus 2 deliberately corrupt files. Only 5 faces in total, so face throughput below is dominated by
images *without* faces.

| Operation | Result |
|---|---|
| Initial scan (SHA-256, EXIF, pHash, 3 WebP thumbnails per image), 2 workers | 413 files in 29.5 s → **14.0 files/s** |
| Face indexing (CoreML EP: decode ≤1920 px, detect, align, embed) | 411 images in 27.3 s → **15.0 images/s** (UI reported 15.8/s live) |
| Single-image detect+embed, 512×512 portrait, median of 5 | **38 ms CoreML**, 76 ms CPU |
| Thumbnail cache | 8.1 MB for 411 images (3 sizes) |
| Server RSS | 64 MB idle; ~890 MB while indexing with the CoreML models loaded |

### API latency over loopback (n = requests)

| Endpoint | n | p50 | p95 |
|---|---|---|---|
| `GET /api/images` first page (200 items + total count) | 30 | 2.5 ms | 2.7 ms |
| `GET /api/images` next cursor page | 2 | 0.8 ms | 2.7 ms |
| `GET /api/images/{id}` detail | 30 | 0.7 ms | 0.8 ms |
| `GET /api/people` | 30 | 0.7 ms | 0.8 ms |
| `GET /api/stats` (dashboard) | 30 | 1.2 ms | 1.6 ms |
| 512 px thumbnail, server disk cache hit (no browser cache) | 120 | 0.9 ms | 15.3 ms |
| 512 px thumbnail, conditional request → 304 | 50 | 0.5 ms | 0.6 ms |
| 512 px thumbnail **cold** (decode original + resize + WebP encode) | 20 | 13.9 ms | 15.9 ms |
| 1280 px preview, cached | 40 | 1.0 ms | 1.1 ms |

Against the Section 12 goals (cached API < 50 ms, visible thumbnail < 100 ms) these loopback numbers are well inside
the targets; real Wi-Fi adds network latency that has **not** been measured.

## Fixture B — synthetic metadata scale test (no image files, no AI)

`scripts/benchmark.py scale --rows 100000`: 100,000 image rows + 33,333 faces (half confirmed to two people), measuring
the query layer directly (no HTTP). DB size 30 MB.

| Query (200-item page) | p50 | p95 |
|---|---|---|
| First page, newest first | 0.57 ms | 0.60 ms |
| Page 200 levels deep (cursor) | 1.9 ms | 2.0 ms |
| Sort by name | 6.9 ms | 7.2 ms |
| Count all | 4.5 ms | 4.6 ms |
| Person A | 4.8 ms | 5.3 ms |
| Person A AND B | 7.1 ms | 8.4 ms |
| Text search `IMG_99` | 12.0 ms | 16.8 ms |
| Folder sub-directory | 0.6 ms | 0.8 ms |

**Regression found and fixed by this benchmark:** person filters originally used a correlated `EXISTS`, measured at
**1,384 ms** (person A) and **19,146 ms** (A AND B) at 100k rows. Rewritten as an uncorrelated `IN (…)` set:
4.8 ms / 7.1 ms. The benchmark also showed the general API rate limit would throttle fast scrolling; thumbnail and
face-crop GETs are now exempt.

## Not yet measured
- Phone/tablet over Wi-Fi (latency, scrolling FPS on device).
- Gallery scrolling frame rate (no FPS instrumentation; visually smooth in the desktop browser pane).
- AI indexing throughput on a real, face-heavy 10k+ photo library; thermal behaviour over long runs.
- Memory/latency with 100k *real* images and thumbnails (Fixture B is metadata only).

## Discovery update · December 9, 2026

Measured on an Apple M4 with 16 GB RAM.

| Measurement | Observed |
|---|---|
| Scan 413 demo files with SHA-256, metadata and thumbnails | 29.765 s, 411 valid and 2 deliberately corrupt |
| Face detection and embeddings for the 411 valid photos | 20.923 s |
| MobileCLIP and expression indexing for those photos | 2.073 s |
| Warm scene query on the demo library, including Core ML text encoding | 8.11 ms p95, 20 queries |
| 50,000 synthetic image rows, first 200 gallery rows | 0.67 ms p95 |
| 50,000 synthetic image rows, GPS box page and On This Day count | 2.19 ms and 9.51 ms p95 |
| 50,000 synthetic scene vectors, rank top 120 | 113.56 ms p95 |
| Production clustering on a seeded sample of 120 LFW photos from 10 identities | 90.46% pairwise F1, 100% precision, 82.58% recall |

The real-file run uses the existing demo generator with 400 synthetic JPEGs plus the bundled sample fixtures.
The scale run creates metadata and vectors directly. A full 50,000-file run on an M2 MacBook Air remains unmeasured.

For the face-cluster sample, the source was the [funneled LFW archive](https://ndownloader.figshare.com/files/5976018).
Python's `Random(42)` sampled 10 identities from the sorted list of identities with at least 12 files, then 12 files
from each identity's sorted list. The production face engine detected all 120 largest faces. Eleven fell below the
0.35 quality floor and counted as unclustered. There were 545 correct matched pairs, zero incorrect matched pairs,
and 115 same-identity pairs left apart. This is a small dataset check with unknown training-set overlap.

```bash
.venv/bin/python scripts/benchmark.py files /path/to/photos
.venv/bin/python scripts/benchmark.py scale --rows 50000
.venv/bin/python scripts/evaluate_recognition.py /path/to/labeled/photos --clusters
```

[Real-file measurements](evidence/bench_discovery_files.json) · [50,000-row measurements](evidence/bench_discovery_50k.json) · [Clustering measurements](evidence/bench_discovery_clusters.json)

### Offline network capture

On desktop and a 390 px mobile viewport, Playwright recorded page requests through scene search, map pin selection,
memories and JPEG export. A Python audit hook observed and blocked attempts at external socket and DNS calls on the
loopback API server. There were zero external browser requests and zero external Python socket or DNS calls.
Requests to the Mac were expected. The Claude UI was exercised separately with fixture responses, and backend tests
verified the text-only HTTP payload shape.

[Captured network summary](evidence/offline-network.png) · [Recorded requests](evidence/offline-network.json)

### Small-face detection

A seeded [WIDER FACE validation](https://mmlab.ie.cuhk.edu.hk/projects/WIDERFace/index.html) sample combined 80 images with at least three valid faces and 80 with fewer. Boxes counted as hits at IoU ≥ 0.50. Evaluation included 935 valid faces of at least 24 px, including 576 in the 24–47 px range. The confidence threshold stayed at 0.50.

| Apple M4 with CoreML | Fixed 640 px | Adaptive 640 → 1280 px |
|---|---:|---:|
| Recall across eligible faces | 81.93% | 85.13% |
| Recall for 24–47 px faces | 75.00% | 79.17% |
| Precision | 96.23% | 95.56% |
| Detection latency (p95) | 8.99 ms | 33.08 ms |

This sample measures face box detection. It excludes identity assignment, whole-library precision and file decode time. The adaptive pass runs in the background and retains first-pass boxes when the two passes overlap. [Raw results](evidence/face_detection_wider.json)
