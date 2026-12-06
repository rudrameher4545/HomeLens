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
