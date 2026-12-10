#!/usr/bin/env bash
# Rudra Gallery AI - install on macOS Apple Silicon.
set -euo pipefail
cd "$(dirname "$0")"
echo "==> Checking platform"
[[ "$(uname -s)" == "Darwin" ]] || { echo "This installer targets macOS."; exit 1; }
[[ "$(uname -m)" == "arm64" ]] || echo "Warning: not Apple Silicon - CoreML acceleration may be unavailable."
command -v uv >/dev/null || { echo "Install uv first:  brew install uv"; exit 1; }
command -v npm >/dev/null || { echo "Install Node.js first:  brew install node"; exit 1; }

echo "==> Python environment (3.12, pinned by uv.lock)"
uv sync --frozen 2>/dev/null || uv sync

echo "==> Frontend build"
(cd frontend && npm ci --no-audit --no-fund && npm run build)

echo "==> Face models (InsightFace buffalo_l: SCRFD + ArcFace; non-commercial licence)"
.venv/bin/python scripts/download_models.py

if [[ "$(uname -m)" == "arm64" ]]; then
  echo "==> Offline scene-search models (Apple MobileCLIP-S0)"
  .venv/bin/python scripts/install_mobileclip.py
fi

echo "==> Database migrations"
PYTHONPATH=backend .venv/bin/python -c "from rudra_gallery.config import load_config; from rudra_gallery.db import make_engine, migrate; c=load_config(); c.ensure_dirs(); print('schema version', migrate(make_engine(c.db_path), c.db_path, c.backups_dir))"

[[ -f .env ]] || cp .env.example .env
echo
echo "Installed. Start with:  ./start.sh"
