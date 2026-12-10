# HomeLens validation status

Updated December 11, 2026. HomeLens is a hackathon prototype. The desktop workflow has been exercised on an Apple Silicon M4 host with a sample library.

## Verified

| Area | Evidence |
| --- | --- |
| Desktop demo | Offline scene search, a map pin, Memories, face naming, and local JPEG export. The exported copy differed from the byte-identical source. [Demo and walkthrough](README.md#90-second-demo) |
| Scanner and gallery | 62 backend tests passed with the face models installed. Coverage includes file safety, resumable scans, private API sessions, and gallery workflows. [Earlier detailed test report](docs/TEST_REPORT.md) |
| Recognition and discovery | Real-model face tests and sample clustering, plus local Core ML scene search. Claude flows used fixture responses. [Benchmarks and methods](docs/BENCHMARKS.md) |
| Install | Fresh workspace and data directory on the same M4 host. The installer synced dependencies, built the app, downloaded and verified models, and migrated SQLite. |
| Network and Android | Local HTTPS was checked over loopback. The HomeLens Android APK built and passed signature verification. |
| Web bundle | The entry chunk is about 547 kB minified (179 kB gzip), down from 730 kB (234 kB gzip). The photo grid, viewer, and map load in separate chunks. Sizes are from the production build. |

## Pending hardware and library checks

- Fresh install on a second host device.
- Physical phone access over Wi-Fi and Android runtime behavior. The APK build and loopback HTTPS checks cover the package and service. Use the desktop workflow for the demo.
- Recognition accuracy on a labelled owner library and indexing throughput on a large real library. See [benchmark scope and fixture sizes](docs/BENCHMARKS.md).
- LaunchAgent installation and mobile PWA installation.

## Known limitations

- HomeLens hosts a single owner’s library on macOS with Apple Silicon. Scene search requires the installed MobileCLIP models. RAW decoding is outside the current scope.
- Gallery Trash manages visibility. Original files remain in place, and editing exports a JPEG copy.
- Backups may retain face data after an active-catalog purge. Keep the data directory and backup media private.
- Indexing throttles for browsing activity and memory pressure. Thermal behavior during long scans remains unmeasured.
- HomeLens uses InsightFace pretrained weights under their non-commercial research terms. Commercial distribution would require an appropriately licensed replacement or permission. [Model licensing](https://github.com/deepinsight/insightface#license)
