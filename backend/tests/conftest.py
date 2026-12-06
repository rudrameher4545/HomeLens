"""Shared fixtures. The fixture library is generated from public-domain sample images bundled with
scikit-image (NASA astronaut portrait = real face; coffee cup and cat = no human face)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

MODELS_DIR = Path(os.environ.get("RG_MODELS_DIR",
                                 Path.home() / "Library" / "Application Support" / "RudraGalleryAI" / "models"))
HAVE_MODELS = (MODELS_DIR / "det_10g.onnx").exists() and (MODELS_DIR / "w600k_r50.onnx").exists()
needs_models = pytest.mark.skipif(not HAVE_MODELS, reason="face models not installed")


def _skimage(name: str) -> Image.Image:
    from skimage import data
    return Image.fromarray(getattr(data, name)())


def build_library(root: Path) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    astro = _skimage("astronaut")
    (root / "people").mkdir()
    (root / "people" / "trip").mkdir()
    (root / "objects").mkdir()
    (root / ".hidden").mkdir()
    (root / "private").mkdir()
    paths = {}
    paths["astro"] = root / "people" / "astronaut.jpg"
    astro.save(paths["astro"], quality=92)
    paths["astro_flip"] = root / "people" / "trip" / "astronaut_flip.jpg"
    astro.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(paths["astro_flip"], quality=90)
    duo = Image.new("RGB", (1024, 512))
    duo.paste(astro, (0, 0))
    duo.paste(astro.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (512, 0))
    paths["duo"] = root / "people" / "two_faces.png"
    duo.save(paths["duo"])
    paths["blurry"] = root / "people" / "blurry_small.jpg"
    astro.resize((96, 96)).filter(ImageFilter.GaussianBlur(2)).save(paths["blurry"])
    paths["coffee"] = root / "objects" / "coffee.png"
    _skimage("coffee").save(paths["coffee"])
    paths["cat"] = root / "objects" / "cat.webp"
    _skimage("chelsea").save(paths["cat"], quality=85)
    paths["tiff"] = root / "objects" / "rocket.tif"
    _skimage("rocket").save(paths["tiff"])
    try:
        import pillow_heif  # noqa
        paths["heic"] = root / "objects" / "coffee.heic"
        _skimage("coffee").save(paths["heic"], format="HEIF")
    except Exception:
        pass
    paths["dupe"] = root / "objects" / "coffee_copy.png"
    shutil.copy2(paths["coffee"], paths["dupe"])
    paths["similar"] = root / "objects" / "coffee_recompressed.jpg"
    _skimage("coffee").save(paths["similar"], quality=70)
    paths["corrupt"] = root / "objects" / "broken.jpg"
    paths["corrupt"].write_bytes(b"\xff\xd8\xff\xe0" + os.urandom(2000))
    paths["fake"] = root / "objects" / "notes.png"
    paths["fake"].write_text("this is not an image")
    (root / ".hidden" / "secret.jpg").write_bytes(paths["astro"].read_bytes())
    (root / "private" / "excluded.jpg").write_bytes(paths["astro"].read_bytes())
    return paths


@pytest.fixture()
def library(tmp_path) -> tuple[Path, dict[str, Path]]:
    root = tmp_path / "Photos"
    return root, build_library(root)


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    monkeypatch.setenv("RG_DATA_DIR", str(data))
    monkeypatch.setenv("RG_MODELS_DIR", str(MODELS_DIR))
    from rudra_gallery.app import create_app
    from rudra_gallery.config import load_config
    cfg = load_config(start_worker=False, frontend_dist=tmp_path / "nodist")
    app = create_app(cfg)
    return app, cfg


def make_client(app, ip="127.0.0.1", host="localhost"):
    from fastapi.testclient import TestClient
    return TestClient(app, base_url=f"http://{host}", client=(ip, 50000))


@pytest.fixture()
def client(app_env):
    app, cfg = app_env
    with make_client(app) as c:
        r = c.post("/api/auth/setup", json={"password": "correct horse battery"})
        assert r.status_code == 200, r.text
        c.headers["x-csrf-token"] = r.json()["csrf"]
        yield c


def run_jobs(app, kinds=None, max_jobs=20):
    """Run queued worker jobs synchronously (the background thread is disabled in tests)."""
    st = app.state.rg
    w = st.worker
    for _ in range(max_jobs):
        job = w._next_job()
        if job is None or (kinds and job["kind"] not in kinds):
            return
        w._run(job)


def file_hashes(root: Path) -> dict[str, str]:
    import hashlib
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out
