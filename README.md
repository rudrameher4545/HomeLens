# HomeLens

**Find the photo you remember in the folders you already have.** HomeLens is a local photo and video gallery. Search by person, scene, place, or date, and edit a copy while your originals stay intact.

**[Watch the 90-second demo](https://cdn.jsdelivr.net/gh/rudrameher4545/HomeLens@2826c64076fef2752243c89c839130ad1a6b04b6/docs/demo/homelens-demo.mp4)** (captioned MP4) · [Download from GitHub](https://github.com/rudrameher4545/HomeLens/raw/refs/heads/main/docs/demo/homelens-demo.mp4) · [Read the walkthrough](#90-second-demo)

![HomeLens running its offline scene search for a cup of coffee, with ranked photo results](docs/demo/scene-search.png)

[Quick start](#quick-start) · [90-second demo](#90-second-demo) · [Feature guide](#feature-guide) · [How it works](#how-it-works) · [Measured results](#measured-results)

## Why HomeLens

A folder tree is good at telling you where you saved an image. It can’t answer “Where are the photos of Maa in Goa?” or “Which shots have a cup of coffee?” HomeLens indexes the same files where they already live. Face grouping, scene ranking, maps, memories, and editing run on your host device after setup. Your originals stay byte-for-byte untouched.

> Claude dimaag hai, photos kabhi nahi dekhta. Claude interprets approved text. HomeLens finds and displays the photos locally.

## Quick start

The host device needs **macOS on Apple Silicon**, Git, Homebrew, and Node.js 22.12 or later. The first install uses the internet to fetch dependencies and models. The installer provisions Python 3.12 with uv, builds React, installs the face and scene models, and initializes SQLite.

```bash
brew install uv node
git clone https://github.com/rudrameher4545/HomeLens.git
cd HomeLens
./install.sh
./start.sh
```

1. Open the **Desktop** URL printed by `start.sh` (default [http://localhost:8080](http://localhost:8080/)). Create the owner password on your host device.
2. Go to **Settings → Library folders → Add folder or drive…**. Select a photo folder or a connected external drive. Use **Type a path** if the folder is easier to reach by its full path.
3. Watch scanning and indexing in **Overview**. Photos appear as they are scanned. Scene search and face suggestions fill in as the background jobs finish.
4. Optionally run `brew install ffmpeg` for better video thumbnails and metadata.

You can generate a small sample library after installation. Add **HomeLensDemo** in Settings and try `a cup of coffee`, `a cat`, or `an astronaut` in **Search → Scenes**.

```bash
.venv/bin/python scripts/make_demo_library.py "$HOME/HomeLensDemo" --synthetic 12
```

## 90-second demo

Index your sample folder before presenting. For **Map**, include photos with EXIF GPS coordinates. For **Memories**, include at least one photo with a capture date matching today’s month and day in an earlier year. The basic sample generator is enough for scene search, faces, duplicate detection, and editing.

| Time | Show | What to look for |
| --- | --- | --- |
| 0:00–0:25 | Open **Search → Scenes**, enter `a cup of coffee`, and click **Search offline**. | The indexed library is ranked by visual relevance. Scene search works with Wi-Fi off after setup. |
| 0:25–0:45 | Open **Map**, select a pin, then open **Memories**. | A pin opens photos in its area. On this day uses past capture dates. |
| 0:45–1:05 | Open **Name Faces**, name a sample astronaut face, and open that person in **People**. | A user-confirmed label becomes a local reference. **Review Matches** is where suggestions can be confirmed or rejected. |
| 1:05–1:30 | Open a photo, choose **Edit**, apply **Brighten**, and choose **Download copy**. | The browser downloads a separate JPEG. The source file stays intact. |

| Offline map | Local photo editor |
| --- | --- |
| ![HomeLens offline map showing a selected sample GPS pin and its matching photo](docs/demo/offline-map.png) | ![HomeLens photo editor showing the brightness, contrast, and saturation controls](docs/demo/local-editor.png) |

Screenshots are from the running app with a separate sample library. Map coordinates in the screenshots were added for the demo. [Submission notes and credits](docs/SUBMISSION.md)

### Optional Claude demo

Set `ANTHROPIC_API_KEY` in `.env` on your host device and run `./restart.sh`. You can set `RG_CLAUDE_MODEL` to override the default model.

1. **Search → Ask Claude**. Try `2023 mein Goa mein maa ke saath hasti hui photos`, then approve the text submission. Claude returns candidate filters for **Maa**, **Goa**, **2023**, and **Smiling**. HomeLens resolves the name and queries the local index. Seed the demo with a named face and matching photo metadata before presenting.
2. **Albums → open a populated album → Draft album story**. Review the date range, approximate places, named people, and photo count in the preview. Approve the request, edit the draft, then select **Save to album**.

## Feature guide

| I want to… | Where to go and what to do |
| --- | --- |
| Browse photos and videos | **Photos** shows the indexed gallery. Open an item for the full viewer, photo info, original download, or faces in that photo. **Reels** browses videos. |
| Keep a collection or find recent items | Use the heart to save **Favorites**, open **Recently Added** for new imports, or select photos and add them to an **Album**. Albums reference files in place. |
| Find a person or group | Name faces under **Name Faces**. Open **Search → Library** and select one or more people. Multiple selections match photos containing everyone selected. **Only these people** excludes photos with other significant faces, including unnamed ones. |
| Review recognition | In **Review Matches**, confirm or reject suggestions. **People** lets you manage profiles and merge duplicate profiles. Automatic assignment starts off and is available after owner calibration in **Overview**. |
| Narrow results by metadata | **Search → Library** looks up names, files, folders, albums, and tags. Use **Filters** for dates, album, file type, minimum width, and people. |
| Find a scene from a description | **Search → Scenes → Search offline**. Try a subject or an activity. Results are ranked by similarity, so weaker results may also appear. |
| Explore by location or date | **Map** uses EXIF GPS coordinates and bundled map data. Select a pin for photos in the area. **Memories → On this day** uses capture dates from prior years. |
| Find duplicates and clean up | **Duplicates → Exact** groups byte-identical files, while **Similar** groups visually close photos. **Trash** hides items from the gallery and offers restore. |
| Edit or export an image | Open a photo and choose **Edit** for brightness, contrast, saturation, and rotation. **Download copy** produces a separate JPEG up to 4096 px per side without source EXIF. **Download original** retrieves the source file. |
| See indexing progress or recover a job | **Overview** shows worker activity, progress, errors, and the face engine. It also exposes pause, resume, and thumbnail cache controls. **Folders** browses the indexed structure. |
| Back up the catalog or manage face data | **Settings → Data, backup & privacy** offers SQLite backup and restore, metadata and label export, and face-data deletion. Older backups retain face data. |

Optional **Export to ChatGPT** is separate from Claude. Set `RG_CHATGPT_EXPORT=1` in `.env`, restart, and open **Edit → Export to ChatGPT**. If you attach or share the photo to ChatGPT, you are sending that image to an external service.

## How it works

### From files to gallery

```mermaid
flowchart LR
    Desktop["Browser on your device"]
    Phone["Phone browser or Android app"]
    subgraph Host["Host device: macOS on Apple Silicon"]
        Web["FastAPI serves React and the JSON API"]
        Files["Original photo and video folders"]
        Worker["Background scanner and persistent jobs"]
        Catalog[("SQLite catalog, labels and indexes")]
        Cache["WebP previews and face crops"]
        Files -->|Read files and EXIF| Worker
        Files -->|Read an original on request| Web
        Worker <-->|Claim jobs and save results| Catalog
        Worker -->|Build| Cache
        Cache -->|Serve previews| Web
        Web <-->|Query index and queue work| Catalog
    end
    Desktop <-->|Local HTTP or HTTPS| Web
    Phone <-->|Optional local Wi-Fi HTTPS| Web
```

The scanner reads EXIF dates and GPS, hashes files for duplicates, and builds previews. The worker runs SCRFD face detection and ArcFace embedding through ONNX Runtime with a Core ML provider or CPU fallback. It groups unknown faces, suggests matches using confirmed labels, and stores the results locally. A separate discovery job runs MobileCLIP scene indexing and OpenCV smile estimates. Scene search encodes the typed query on your host device and ranks image vectors by cosine similarity.

### What Claude sees

```mermaid
sequenceDiagram
    actor User
    participant Host as HomeLens on your device
    participant Claude as Anthropic Messages API
    User->>Host: Approve a search query or an album preview
    alt Search query
        Host->>Claude: Submitted query text
        Claude-->>Host: Candidate person, place, year, expression
        Host->>Host: Resolve names and search the SQLite catalog
        Host-->>User: Matched photos and filters
    else Album story
        Host->>Claude: Approved dates, places, names and photo count
        Claude-->>Host: Draft title and story
        Host-->>User: Editable draft for review and saving
    end
```

The outbound gallery data in these two calls is the text shown for approval. Images, thumbnails, and face vectors stay on your host device. [Architecture, file safety, and recognition rules](docs/ARCHITECTURE.md)

## Measured results

Recorded on an Apple M4 with 16 GB RAM.

| Check | Observed |
| --- | --- |
| Demo library of 413 files | **29.8 s** scan, **20.9 s** face indexing, **2.1 s** scene and expression indexing. The fixture had 411 valid images and two deliberately corrupt files. |
| Warm offline scene search | **8.11 ms p95** across 20 demo-library queries, including Core ML text encoding. |
| 50,000 synthetic image rows and scene vectors | **0.67 ms p95** for the first 200 gallery rows and **113.56 ms p95** to rank scene vectors. |
| Clustering on 120 LFW photos from 10 identities | **90.46% pairwise F1**, with 100% pairwise precision and 82.58% recall on that sample. |
| Small faces on a 160-image WIDER FACE sample | Recall for 24–47 px faces rose from **75.00% to 79.17%** with a selective second pass at 1280 px. Detection latency rose from 8.99 ms to 33.08 ms p95. |
| Desktop and phone-width offline Chrome capture | **0 external browser requests** and **0 external Python socket or DNS events** during scene search, map selection, memories, and JPEG export. |

The 50,000-row measurement uses synthetic data. The clustering score applies to the sampled dataset. The offline capture uses loopback Chrome, and Claude flows were checked separately against fixtures. Physical phone Wi-Fi and recognition accuracy on a private library remain unmeasured. [Methods and raw results](docs/BENCHMARKS.md) · [Network capture](docs/evidence/offline-network.png)

## Experimental phone and tablet access

Local HTTPS and APK signing have been verified. Physical phone access and Android runtime behavior are pending validation. Use the browser on your host device for the demo.

1. Connect your phone and host device to the same Wi-Fi. On your host device, open **Settings → Wi-Fi access from phone & tablet → Generate** to create the local certificate authority and server certificate.
2. Download the public `rootCA.pem` from Settings and install it on each device. On iPhone or iPad, install the downloaded profile and enable full trust under **Settings → General → About → Certificate Trust Settings**. On Android, install it as a CA certificate under **Security → Encryption & credentials**. Menu names vary by device.
3. Enable **Use HTTPS** and **Allow Wi-Fi devices**, then run `./restart.sh`. Scan the printed QR code and sign in with the same owner password. Your host device needs to stay awake.

For the optional Android 10+ wrapper, install Android SDK build tools and a JDK, generate the gallery CA, and run `./android/build_apk.sh` on your host device. Open the gallery on the phone, then go to **Settings → Android app → Get app**. If you replace the gallery CA, rebuild the APK. Keep the signing key under the gallery data directory to install future updates over the existing app.

## Operation and troubleshooting

| Situation | What to do |
| --- | --- |
| Start, stop, or restart | Run `./start.sh`, `./stop.sh`, or `./restart.sh` from the repo. Use the printed URL, especially after enabling HTTPS or changing the port. |
| Server fails to start | Run `./start.sh --foreground` with the server stopped. Check `logs/stdout.log` in the app data directory. |
| Scene search says models are missing | Rerun `./install.sh`, then restart. For an existing install, `.venv/bin/python scripts/install_mobileclip.py` verifies or fetches the scene models. |
| An external drive is offline | Reconnect it. Cached previews remain visible while the originals are unavailable. Sync resumes when the drive comes back. |
| Phone cannot connect | Check that your host device is awake, both devices are on the same Wi-Fi, and the firewall allows incoming Python connections. If the host’s IP changed, regenerate the server certificate and restart. |
| Need the data directory | The default is `~/Library/Application Support/RudraGalleryAI`. Set `RG_DATA_DIR` in `.env` to override it. It holds the database, face data, previews, models, certificates, logs, and backups. Keep it on private storage. |

`start.sh` keeps your host device awake while the server runs by default. Set `RG_KEEP_AWAKE=0` to turn that off. To start the app when you sign in to macOS, run `scripts/install_launchagent.sh`. Remove it with `scripts/install_launchagent.sh remove`.

Existing installations keep their catalog, certificates, and saved local addresses during the HomeLens upgrade. Run `./install.sh` and `./restart.sh` to update the web app. Rebuild the Android wrapper for the new launcher label.

## Development and credits

```bash
.venv/bin/python -m pytest -q
(cd frontend && npm run build && npm run lint -- src)
```

For frontend hot reload, run the gallery on local HTTP port 8080, then run `cd frontend && npm run dev` and open [http://localhost:5173](http://localhost:5173/). The Vite dev server proxies `/api` to the gallery.

HomeLens is a single-owner app. RAW photos are outside the supported formats. InsightFace’s pretrained weights are for non-commercial research use. MobileCLIP uses Apple’s model-weights license. The bundled map and place lookup use Natural Earth and GeoNames. [InsightFace licensing](https://github.com/deepinsight/insightface#license) · [MobileCLIP weights license](https://github.com/apple/ml-mobileclip/blob/main/LICENSE_weights_data) · [Data and model credits](docs/SUBMISSION.md#data-and-model-credits)

[Submission](docs/SUBMISSION.md) · [Architecture](docs/ARCHITECTURE.md) · [Benchmarks](docs/BENCHMARKS.md) · [Implementation status](IMPLEMENTATION_STATUS.md)
