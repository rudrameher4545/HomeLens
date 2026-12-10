"""LAN addresses, QR codes and mDNS advertisement."""
from __future__ import annotations

import io
import logging
import socket
import threading

import psutil
import qrcode
import qrcode.image.svg

from .config import APP_NAME

log = logging.getLogger(__name__)


def lan_ipv4() -> list[str]:
    ips = []
    for name, addrs in psutil.net_if_addrs().items():
        if name.startswith(("lo", "utun", "awdl", "llw", "bridge", "anpi", "gif", "stf")):
            continue
        for a in addrs:
            if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")):
                ips.append(a.address)
    # prefer the primary interface (en0 = Wi-Fi on MacBook Air)
    order = {ip: i for i, ip in enumerate(ips)}
    try:
        en0 = [a.address for a in psutil.net_if_addrs().get("en0", []) if a.family == socket.AF_INET]
        for ip in en0:
            order[ip] = -1
    except Exception:
        pass
    return sorted(set(ips), key=lambda ip: order.get(ip, 99))


def qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()


def qr_ascii(data: str) -> str:
    q = qrcode.QRCode(border=1)
    q.add_data(data)
    q.make(fit=True)
    buf = io.StringIO()
    q.print_ascii(out=buf, invert=True)
    return buf.getvalue()


class MDNS:
    """Advertise <name>.local via zeroconf (Bonjour)."""

    def __init__(self):
        self.zc = None
        self.info = None
        self._lock = threading.Lock()
        self._stopped = False

    def start(self, name: str, port: int, ips: list[str], https: bool) -> None:
        """Register in a background thread: registration can block for ~30 s on networks that drop
        multicast, and mDNS is only a convenience, so server startup never waits for it."""
        threading.Thread(target=self._register, args=(name, port, ips, https),
                         name="mdns-register", daemon=True).start()

    def _register(self, name: str, port: int, ips: list[str], https: bool) -> bool:
        zc = None
        try:
            from zeroconf import ServiceInfo, Zeroconf
            zc = Zeroconf()
            info = ServiceInfo(
                "_https._tcp.local." if https else "_http._tcp.local.",
                f"{APP_NAME}._{'https' if https else 'http'}._tcp.local.",
                addresses=[socket.inet_aton(ip) for ip in ips],
                port=port,
                server=f"{name}.local.",
                properties={"path": "/"},
            )
            zc.register_service(info, allow_name_change=True)
            with self._lock:
                if self._stopped:
                    raise RuntimeError("server stopped during registration")
                self.zc, self.info = zc, info
            log.info("mDNS: advertised %s.local", name)
            return True
        except Exception as e:  # mDNS is a convenience; never fatal
            log.warning("mDNS registration failed (%s): %s - use the IP address instead",
                        type(e).__name__, e)
            if zc is not None:
                try:
                    zc.close()
                except Exception:
                    pass
            return False

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
        try:
            if self.zc and self.info:
                self.zc.unregister_service(self.info)
                self.zc.close()
        except Exception:
            pass
