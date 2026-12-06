"""Entry point: python -m rudra_gallery.main"""
from __future__ import annotations

import logging
import logging.handlers
import sys

import uvicorn

from . import netinfo
from .config import APP_NAME, load_config
from .faces.engine import DETECTOR_FILE, EMBEDDER_FILE


def main() -> int:
    cfg = load_config()
    cfg.ensure_dirs()
    handler = logging.handlers.RotatingFileHandler(cfg.logs_dir / "server.log", maxBytes=5_000_000, backupCount=3)
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler(sys.stdout)],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .app import create_app
    app = create_app(cfg)
    db = app.state.rg.db
    scheme = "https" if cfg.https_enabled else "http"
    models_ok = (cfg.models_dir / DETECTOR_FILE).exists() and (cfg.models_dir / EMBEDDER_FILE).exists()
    folders = db.all("SELECT path, status FROM folders")
    print("\n" + "=" * 64)
    print(f"  {APP_NAME} is running")
    print("=" * 64)
    print(f"  Desktop:   {scheme}://localhost:{cfg.port}")
    if cfg.host != "127.0.0.1":
        ips = netinfo.lan_ipv4()
        for ip in ips:
            print(f"  Wi-Fi:     {scheme}://{ip}:{cfg.port}")
        print(f"  mDNS:      {scheme}://{cfg.mdns_name}.local:{cfg.port}")
        if ips:
            print("\n" + netinfo.qr_ascii(f"{scheme}://{ips[0]}:{cfg.port}"))
    else:
        print("  Wi-Fi:     disabled (loopback only). Enable HTTPS + LAN in Settings > Network.")
    print(f"  Data:      {cfg.data_dir}")
    print(f"  AI models: {'OK' if models_ok else 'MISSING - run: .venv/bin/python scripts/download_models.py'}")
    print("  Folders:   " + (", ".join(f"{f['path']} [{f['status']}]" for f in folders) or "none yet - add in Settings"))
    print("=" * 64 + "\n", flush=True)
    kwargs = {}
    if cfg.https_enabled and cfg.cert_file and cfg.key_file:
        kwargs = {"ssl_certfile": str(cfg.cert_file), "ssl_keyfile": str(cfg.key_file)}
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning", access_log=False,
                proxy_headers=False, server_header=False, **kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
