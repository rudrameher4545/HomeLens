# Rudra Gallery AI

**Original photos are never modified.** Rudra Gallery indexes your library in place on your Mac, and local edits
download as separate copies. Phones and tablets on your Wi-Fi can browse over encrypted HTTPS.

**“Claude dimaag hai, photos kabhi nahi dekhta.”** Claude is optional. It receives the query text you submit or
album metadata you approve. The Mac indexes, searches and displays the photos.

See the [submission and demo](docs/SUBMISSION.md) and [benchmark evidence](docs/BENCHMARKS.md).

## Quick start

Use a Mac with Apple Silicon, Git, [uv](https://docs.astral.sh/uv/), and Node.js 22.12 or later. The repository is private, so sign in to GitHub CLI with an account that has access. If you are already signed in, skip `gh auth login`. The first install needs internet access to fetch dependencies and models. `uv` manages Python 3.12. For video metadata and thumbnails, also install `ffmpeg` with `brew install ffmpeg`.

```bash
brew install gh uv node
gh auth login
gh repo clone rudrameher4545/ImageWEB
cd ImageWEB
./install.sh
./start.sh
open http://localhost:8080
```

1. Open the gallery on the Mac and create the owner password. First-run setup is available from the Mac itself.
2. Go to **Settings → Library folders → Add folder or drive…** and pick a folder of photos or an attached drive.
3. Open **Overview** to watch scanning and face indexing. **Photos** fills as the scan runs. Face groups and scene search results appear as their background jobs finish.
4. Open **Name Faces** to label faces and **Review Matches** to confirm or reject suggestions. Open **Search → Scenes** and try a subject you know is in the library. **Map** requires photos with GPS metadata, and **Memories** requires photos from this calendar date in an earlier year.

To try the gallery with sample images, run `.venv/bin/python scripts/make_demo_library.py "$HOME/RudraGalleryDemo" --synthetic 12` after installation and add that folder in Settings.

`install.sh` syncs the locked dependencies, builds React, installs the face models and MobileCLIP-S0 encoders, and migrates SQLite. The full face-model archive is about 288 MB, and MobileCLIP uses about 109 MB. You can rerun `./install.sh` when upgrading and then run `./restart.sh` to use the new build and backfill existing photos.

**Model licence:** the InsightFace `buffalo_l` weights (SCRFD detector, ArcFace recogniser) are licensed for
non-commercial research use only. This app uses them for private, personal photo organisation.
MobileCLIP model weights use [Apple's separate model license](https://github.com/apple/ml-mobileclip/blob/main/LICENSE_weights_data).

## How it works

```mermaid
flowchart LR
    Mac[Mac browser] <-->|Local HTTP or HTTPS| API
    Phone[Phone browser or Android app] <-->|Optional Wi-Fi HTTPS| API
    subgraph Host[Gallery Mac]
        API[FastAPI serves React and the API]
        Originals[Photo and video folders]
        Worker[Background scan and indexing]
        DB[(SQLite catalog and job queue)]
        Cache[Thumbnails and face crops]
        Originals -->|Read files and EXIF| Worker
        Worker -->|Face and scene analysis on Mac| DB
        Worker --> Cache
        API <-->|Queries and job requests| DB
        Cache --> API
        Originals -->|Read on request| API
    end
    API -.->|Approved query text or album metadata| Claude[Optional Claude API]
```

The worker reads originals in place, builds previews and records dates, GPS coordinates and duplicate hashes. It runs local face recognition and MobileCLIP scene indexing, then stores results in SQLite. FastAPI serves the React interface and looks up photos in that index. The offline map uses bundled data and the photos' own GPS coordinates. Local editing downloads a separate file. See [Architecture](docs/ARCHITECTURE.md) for the recognition rules, security boundaries and recovery behavior.

## Search, memories and editing

- **Search → Scenes** ranks photos for descriptions like “sunset”, “birthday cake” or “dog” with both MobileCLIP
  encoders running in Core ML on the Mac. The background worker indexes new and existing photos. The same worker
  estimates smiles on detected faces using OpenCV.
- **Map** uses EXIF GPS coordinates and a bundled Natural Earth outline. Approximate city, region and country
  labels come from a bundled GeoNames snapshot. **Memories** shows photos captured on today's date in earlier years.
- **Edit photo** adjusts brightness, contrast and saturation. Rotate updates the gallery view. Download creates a
  separate JPEG without the source EXIF metadata.
- To enable **Ask Claude** and **Draft album story**, set `ANTHROPIC_API_KEY` (optionally `RG_CLAUDE_MODEL`) in
  `.env` and restart. Each action requests approval before sending text. Name a face **Maa** in People to resolve
  queries about her locally. Review and edit album drafts before saving them.
- Optional ChatGPT photo export is independent of Claude. Set `RG_CHATGPT_EXPORT=1` in `.env` and restart to
  make **Export to ChatGPT** available from the editor. Sharing a photo to ChatGPT can disclose the photo.

## Start / stop

```bash
./start.sh
```

```bash
./stop.sh
```

```bash
./restart.sh
```

`start.sh` prints the desktop URL, data folder, model status and configured folders. When Wi-Fi access is enabled, it also prints a QR code. Use the printed URL if you changed the port or enabled HTTPS. On startup problems, run `./start.sh --foreground` while the gallery is stopped, or check `logs/stdout.log` in the data folder. If a folder cannot be read, verify the drive is mounted and macOS grants your terminal access to the folder.

Optional auto-start at login: `scripts/install_launchagent.sh` (remove with `scripts/install_launchagent.sh remove`).

### Keeping the Mac awake

`start.sh` runs `caffeinate -i -w <server pid>`: it prevents *idle system sleep* only while the server runs; the
**display can still turn off**. Set `RG_KEEP_AWAKE=0` in `.env` to disable. Closing the lid still sleeps a MacBook
unless it is connected to power and an external display; when the Mac sleeps, phones cannot reach the library.

## Where things live

| What | Where |
|---|---|
| Originals | Your folders — read-only to the app, never modified |
| Database, thumbnails, face crops, models, certificates, logs, backups | `~/Library/Application Support/RudraGalleryAI` (`RG_DATA_DIR`), mode 700 |

The data folder contains biometric data (face embeddings, labels). Keep it on the internal disk and out of
cloud-synced folders. Backups in `backups/` also contain face data.

## Phone & tablet access (Wi-Fi)

LAN access is **off by default** and requires HTTPS, so private photos never cross Wi-Fi unencrypted.

1. On the Mac: **Settings → Wi-Fi access → Generate** certificate. This creates a private certificate authority
   that exists only on your Mac, plus a server certificate for your Mac's IP and `rudra-gallery.local`.
2. Install the CA on each device once:
   - **iPhone/iPad:** download `rootCA.pem` in Settings on the Mac, AirDrop it to the phone, open *Settings → Profile
     Downloaded → Install*, then enable it in *Settings → General → About → Certificate Trust Settings*.
   - **Android:** copy the file to the phone, *Settings → Security → Encryption & credentials → Install a certificate →
     CA certificate*.
   - Never tap through a certificate warning instead — install the CA.
3. Turn on **Use HTTPS** and **Allow Wi-Fi devices**, then `./restart.sh`.
4. Scan the QR code shown in Settings (or printed by `start.sh`), e.g. `https://192.168.31.41:8080`, and sign in.
   Add it to the home screen for an app-like experience.

**Tips & troubleshooting**
- *IP changed?* Routers hand out addresses by DHCP. Reserve one for the Mac (router admin → DHCP reservation /
  static lease → pick the Mac's MAC address from *System Settings → Wi-Fi → Details*). If it changes anyway, click
  *Regenerate* and restart. `https://rudra-gallery.local:8080` works on devices that support mDNS (iOS, macOS; many Android
  browsers do not).
- *Phone cannot connect:* both devices must be on the same network (not a guest network; disable "AP/client isolation" on
  the router). On the Mac, *System Settings → Network → Firewall → Options* must allow incoming connections for Python.
- *External SSD unplugged:* its photos stay in the library with cached previews; originals show "drive offline" and
  sync resumes automatically when it is reconnected. Nothing is marked deleted.
- No port forwarding, UPnP or tunnels are used; the app rejects requests from non-private IP addresses and unknown Host
  headers.

## Android app

`./android/build_apk.sh` builds a small native Android app (about 25 KB, Android 10+) with the Android SDK on
this Mac; Gradle is not needed. The app opens the gallery full-screen, handles the phone's Back button, and saves
"Download original" into *Pictures/Rudra Gallery*. It trusts the gallery's own local CA (public certificate only,
copied in at build time) and refuses any other certificate. Photos are never stored in the app.

- Get it on the phone: open the gallery in the phone's browser, go to **Settings → Android app → Get app**, then
  allow the install when Android asks.
- Rebuild after re-generating the HTTPS certificate. The signing key is kept in
  `~/Library/Application Support/RudraGalleryAI/android/`. Keep it, because Android only accepts updates signed with the same key.
- The address the app opens can be changed on its start screen. It appears again whenever the Mac can't be reached.

## Development

Run `./start.sh` for the API on the default local HTTP port 8080. In a second terminal, run `cd frontend && npm run dev` and open `http://localhost:5173` for Vite hot reload. The dev proxy targets `http://127.0.0.1:8080`, so use the local HTTP configuration for this workflow.

Tests and checks (see [docs/TEST_REPORT.md](docs/TEST_REPORT.md)):

```bash
.venv/bin/python -m pytest -q
```

```bash
(cd frontend && npm run build && npm run lint -- src)
```

Evaluate recognition on your own labelled photos (one folder per person, plus `_unknown/`):

```bash
.venv/bin/python scripts/evaluate_recognition.py /path/to/labelled-set
```

Further reading: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/BENCHMARKS.md](docs/BENCHMARKS.md) ·
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
