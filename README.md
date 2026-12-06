# Rudra Gallery AI

A private, local photo gallery with on-device face recognition for macOS (Apple Silicon). Your originals stay
where they are (internal disk or an external SSD), nothing is uploaded anywhere, and phones/tablets on your
Wi-Fi can browse the library over encrypted HTTPS.

> Status: core application implemented and tested on the target Mac (MacBook Air M4, 16 GB). Recognition
> accuracy has **not** been validated on a labelled dataset yet — see [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Install

Requirements: macOS on Apple Silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`), Node.js 20+ (`brew install node`).

```bash
./install.sh
```

This creates the Python 3.12 environment (pinned by `uv.lock`), builds the frontend, downloads and checksum-verifies
the face models (~290 MB download, ~190 MB kept) and runs database migrations. After this, the app needs no internet.

**Model licence:** the InsightFace `buffalo_l` weights (SCRFD detector, ArcFace recogniser) are licensed for
non-commercial research use only. This app uses them for private, personal photo organisation.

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

`start.sh` prints the status banner: desktop URL, Wi-Fi URLs + QR code (when LAN is enabled), data folder, model status and
configured folders. Then open **http://localhost:8080** on the Mac and create the owner password (first-run setup is only
accepted from the Mac itself). Add photo folders in **Settings → Library folders**.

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

```bash
PYTHONPATH=backend .venv/bin/python -m rudra_gallery.main      # API + built frontend on :8080
```

```bash
cd frontend && npm run dev                                       # Vite on :5173, proxies /api to :8080
```

Tests and checks (see [docs/TEST_REPORT.md](docs/TEST_REPORT.md)):

```bash
.venv/bin/python -m pytest -q
```

```bash
cd frontend && npx tsc -b && npm run build && npx oxlint src
```

Evaluate recognition on your own labelled photos (one folder per person, plus `_unknown/`):

```bash
.venv/bin/python scripts/evaluate_recognition.py /path/to/labelled-set
```

Further reading: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/BENCHMARKS.md](docs/BENCHMARKS.md) ·
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
