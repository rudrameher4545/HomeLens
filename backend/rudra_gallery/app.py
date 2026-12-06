"""FastAPI application factory: one origin serves the API and the built frontend."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from . import netinfo, security
from .config import Config, load_config
from .db import DB, make_engine, migrate
from .worker import Activity, Worker

log = logging.getLogger("rudra_gallery")

PUBLIC_API = {"/api/auth/status", "/api/auth/login", "/api/auth/setup", "/api/health"}


class AppState:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        cfg.ensure_dirs()
        self.engine = make_engine(cfg.db_path)
        migrate(self.engine, cfg.db_path, cfg.backups_dir)
        try:
            cfg.db_path.chmod(0o600)
        except OSError:
            pass
        self.db = DB(self.engine)
        self.worker = Worker(self.db, cfg)
        self.login_limiter = security.RateLimiter(8, 300)      # 8 attempts / 5 min / IP
        self.api_limiter = security.RateLimiter(1200, 10)       # JSON API; protects against runaway clients
        self.mdns = netinfo.MDNS()
        self.allowed_hosts = self._compute_hosts()

    def _compute_hosts(self) -> set[str]:
        hosts = {"localhost", "127.0.0.1", "[::1]", "::1", f"{self.cfg.mdns_name}.local"}
        if self.cfg.host != "127.0.0.1":
            hosts.update(netinfo.lan_ipv4())
        return hosts


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _host_only(host: str) -> str:
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if ":" in host else host


class GuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        st: AppState = request.app.state.rg
        ip = client_ip(request)
        # 1. only loopback / private LAN clients (the app is never meant to be public)
        if ip and not security.is_private_lan(ip):
            return JSONResponse({"detail": "forbidden"}, status_code=403)
        # 2. Host header allow-list (DNS-rebinding protection)
        host = _host_only(request.headers.get("host") or "")
        if host not in st.allowed_hosts:
            st.allowed_hosts = st._compute_hosts()  # IP may have changed (DHCP)
            if host not in st.allowed_hosts:
                return JSONResponse({"detail": "invalid host"}, status_code=421)
        path = request.url.path
        if path.startswith("/api/"):
            Activity.last_request = time.time()
            # image bytes (thumbnails / face crops) are cheap, cached and requested in bursts while
            # scrolling; they are authenticated but not rate limited. Login has its own strict limiter.
            # video streams issue many small Range requests while seeking: same treatment.
            is_media = request.method == "GET" and (path.endswith("/crop") or path.endswith("/stream")
                                                    or "/thumb/" in path)
            if not is_media and not st.api_limiter.allow(ip):
                return JSONResponse({"detail": "rate limited"}, status_code=429)
            # 3. Origin check for state-changing requests
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if origin:
                    o = urlparse(origin)
                    if (o.hostname or "") not in st.allowed_hosts and f"[{o.hostname}]" not in st.allowed_hosts:
                        return JSONResponse({"detail": "cross-origin request rejected"}, status_code=403)
            # 4. authentication + CSRF
            if path not in PUBLIC_API:
                sess = security.get_session(st.db, request.cookies.get(security.SESSION_COOKIE))
                if not sess:
                    return JSONResponse({"detail": "not authenticated"}, status_code=401)
                if request.method not in ("GET", "HEAD", "OPTIONS"):
                    if request.headers.get(security.CSRF_HEADER) != sess["csrf"]:
                        return JSONResponse({"detail": "CSRF token missing or invalid"}, status_code=403)
                request.state.session = sess
        response: Response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Content-Security-Policy",
                     "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                     "script-src 'self'; connect-src 'self'; font-src 'self' data:; object-src 'none'; "
                     "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if st.cfg.https_enabled:
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        if path.startswith("/api/") and "cache-control" not in h:
            h["Cache-Control"] = "no-store"
        return response


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or load_config()
    state = AppState(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if cfg.start_worker:
            state.worker.start()
        if cfg.host != "127.0.0.1":
            state.mdns.start(cfg.mdns_name, cfg.port, netinfo.lan_ipv4(), cfg.https_enabled)
        yield
        state.worker.stop()
        state.mdns.stop()
        state.engine.dispose()

    app = FastAPI(title="Rudra Gallery AI", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.rg = state
    app.add_middleware(GuardMiddleware)

    from .api import auth, images, people, library, system
    for mod in (auth, images, people, library, system):
        app.include_router(mod.router)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    dist = cfg.frontend_dist

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "not found"}, status_code=404)
        if not dist.exists():
            return JSONResponse({"detail": "frontend not built; run ./install.sh"}, status_code=503)
        target = (dist / full_path).resolve() if full_path else dist / "index.html"
        dist_r = dist.resolve()
        if full_path and target.is_file() and str(target).startswith(str(dist_r) + "/"):
            headers = {}
            if full_path.startswith("assets/"):
                headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif full_path in ("sw.js", "manifest.webmanifest"):
                headers["Cache-Control"] = "no-cache"
            return FileResponse(target, headers=headers)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def get_state(request: Request) -> AppState:
    return request.app.state.rg
