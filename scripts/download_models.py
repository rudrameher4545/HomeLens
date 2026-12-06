#!/usr/bin/env python3
"""Download and verify the face-recognition model weights.

Models come from the official InsightFace release "buffalo_l" pack
(https://github.com/deepinsight/insightface/releases/tag/v0.7).

LICENSE NOTE: InsightFace code is MIT, but the pretrained model weights are
released for NON-COMMERCIAL RESEARCH use only. Rudra Gallery AI uses them for
personal, private photo organisation. Do not use them commercially.

Only two files of the pack are kept:
  det_10g.onnx   - SCRFD-10GF face detector with 5-point landmarks
  w600k_r50.onnx - ArcFace ResNet-50 recognition model (WebFace600K), 512-d

Usage:  python scripts/download_models.py [--dest DIR] [--verify-only]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "models" / "manifest.json"


def default_dest() -> Path:
    env = os.environ.get("RG_MODELS_DIR")
    if env:
        return Path(env).expanduser()
    data = os.environ.get("RG_DATA_DIR")
    base = Path(data).expanduser() if data else Path.home() / "Library" / "Application Support" / "RudraGalleryAI"
    return base / "models"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(dest: Path, manifest: dict) -> bool:
    ok = True
    for name, info in manifest["files"].items():
        p = dest / name
        if not p.exists():
            print(f"  MISSING  {name}")
            ok = False
            continue
        digest = sha256(p)
        if info.get("sha256") and digest != info["sha256"]:
            print(f"  BAD HASH {name}: {digest}")
            ok = False
        else:
            print(f"  OK       {name} ({p.stat().st_size/1e6:.1f} MB)")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=None)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    dest = (args.dest or default_dest()).expanduser()
    manifest = json.loads(MANIFEST.read_text())
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)

    if verify(dest, manifest):
        print(f"Models verified in {dest}")
        return 0
    if args.verify_only:
        return 1

    url = manifest["source_url"]
    print(f"Downloading {url} (~{manifest['source_size_mb']} MB) ...")
    with tempfile.TemporaryDirectory() as td:
        zpath = Path(td) / "pack.zip"
        with urllib.request.urlopen(url, timeout=60) as r, open(zpath, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r  {done/1e6:6.1f} / {total/1e6:.1f} MB", end="", flush=True) if done % (16 << 20) < (1 << 20) else None
        print()
        if manifest.get("source_sha256") and sha256(zpath) != manifest["source_sha256"]:
            print("Archive checksum mismatch - aborting", file=sys.stderr)
            return 2
        with zipfile.ZipFile(zpath) as z:
            for member in z.namelist():
                base = os.path.basename(member)
                if base in manifest["files"]:
                    with z.open(member) as src, open(dest / base, "wb") as out:
                        shutil.copyfileobj(src, out)
    if not verify(dest, manifest):
        print("Verification failed", file=sys.stderr)
        return 3
    print(f"Models installed in {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
