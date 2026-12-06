"""LAN addresses, QR codes and mDNS advertisement."""
from __future__ import annotations

import io
import logging
import socket

import psutil
import qrcode
import qrcode.image.svg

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

    def start(self, name: str, port: int, ips: list[str], https: bool) -> bool:
        try:
            from zeroconf import ServiceInfo, Zeroconf
            self.zc = Zeroconf()
            self.info = ServiceInfo(
                "_https._tcp.local." if https else "_http._tcp.local.",
                f"Rudra Gallery AI._{'https' if https else 'http'}._tcp.local.",
                addresses=[socket.inet_aton(ip) for ip in ips],
                port=port,
                server=f"{name}.local.",
                properties={"path": "/"},
            )
            self.zc.register_service(self.info, allow_name_change=True)
            return True
        except Exception as e:  # mDNS is a convenience; never fatal
            log.warning("mDNS registration failed: %s", e)
            return False

    def stop(self) -> None:
        try:
            if self.zc and self.info:
                self.zc.unregister_service(self.info)
                self.zc.close()
        except Exception:
            pass
