"""Process-level configuration (paths, network). Runtime preferences live in the DB settings table."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

APP_NAME = "Rudra Gallery AI"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _default_data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "RudraGalleryAI"


@dataclass
class Config:
    data_dir: Path
    models_dir: Path
    host: str = "127.0.0.1"
    port: int = 8080
    lan_enabled: bool = False
    https_enabled: bool = False
    cert_file: Path | None = None
    key_file: Path | None = None
    mdns_name: str = "rudra-gallery"
    session_hours: int = 24 * 7
    frontend_dist: Path = field(default_factory=lambda: PROJECT_ROOT / "frontend" / "dist")
    start_worker: bool = True
    scan_interval_s: int = 300

    @property
    def db_path(self) -> Path:
        return self.data_dir / "gallery.db"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "thumbs"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def certs_dir(self) -> Path:
        return self.data_dir / "certs"

    @property
    def config_file(self) -> Path:
        return self.data_dir / "config.json"

    @property
    def secure_cookies(self) -> bool:
        return self.https_enabled

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.thumbs_dir, self.backups_dir, self.logs_dir, self.certs_dir, self.models_dir):
            d.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass

    def save_network(self) -> None:
        data = {
            "port": self.port,
            "lan_enabled": self.lan_enabled,
            "https_enabled": self.https_enabled,
            "cert_file": str(self.cert_file) if self.cert_file else None,
            "key_file": str(self.key_file) if self.key_file else None,
            "mdns_name": self.mdns_name,
        }
        self.config_file.write_text(json.dumps(data, indent=2))
        os.chmod(self.config_file, 0o600)

    def public_dict(self) -> dict:
        d = asdict(self)
        return {k: (str(v) if isinstance(v, Path) else v) for k, v in d.items()}


def load_config(**overrides) -> Config:
    data_dir = Path(os.environ.get("RG_DATA_DIR", str(_default_data_dir()))).expanduser()
    models_dir = Path(os.environ.get("RG_MODELS_DIR", str(data_dir / "models"))).expanduser()
    cfg = Config(data_dir=data_dir, models_dir=models_dir)
    cfg_file = data_dir / "config.json"
    if cfg_file.exists():
        try:
            raw = json.loads(cfg_file.read_text())
            cfg.port = int(raw.get("port", cfg.port))
            cfg.lan_enabled = bool(raw.get("lan_enabled", False))
            cfg.https_enabled = bool(raw.get("https_enabled", False))
            cfg.cert_file = Path(raw["cert_file"]) if raw.get("cert_file") else None
            cfg.key_file = Path(raw["key_file"]) if raw.get("key_file") else None
            cfg.mdns_name = raw.get("mdns_name", cfg.mdns_name)
        except (ValueError, OSError):
            pass
    if "RG_PORT" in os.environ:
        cfg.port = int(os.environ["RG_PORT"])
    if os.environ.get("RG_LAN") in ("0", "1"):
        cfg.lan_enabled = os.environ["RG_LAN"] == "1"
    for k, v in overrides.items():
        setattr(cfg, k, v)
    # LAN exposure is only allowed with HTTPS (private data must not cross the network in clear text).
    if cfg.lan_enabled and cfg.https_enabled and cfg.cert_file and cfg.key_file:
        cfg.host = "0.0.0.0"
    else:
        cfg.host = "127.0.0.1"
    return cfg
