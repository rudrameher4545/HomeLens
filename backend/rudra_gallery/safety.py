"""Filesystem safety: allowlisted roots, traversal/symlink protection, file type validation."""
from __future__ import annotations

import os
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
SUPPORTED_EXTS = IMAGE_EXTS | VIDEO_EXTS
MIME_BY_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".heic": "image/heic", ".heif": "image/heif", ".tif": "image/tiff", ".tiff": "image/tiff",
    ".gif": "image/gif", ".bmp": "image/bmp",
    ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".mov": "video/quicktime", ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}
# What a <video> element is told it is playing. QuickTime/M4V files are MP4-family containers; labelling them
# video/mp4 lets Chrome and Android WebView play the (usually H.264/HEVC) streams instead of refusing the type.
STREAM_MIME_BY_EXT = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm",
                      ".mkv": "video/webm"}


def media_kind(ext: str) -> str:
    return "video" if ext.lower() in VIDEO_EXTS else "image"

# Directories that must never be configured as a library root.
_FORBIDDEN_ROOTS = ["/", "/System", "/Library", "/usr", "/bin", "/sbin", "/etc", "/private", "/var",
                    "/dev", "/opt", "/Applications", "/Volumes", "/Users", "/cores", "/tmp"]


class UnsafePathError(ValueError):
    pass


def sniff_kind(header: bytes) -> str | None:
    """Identify an image container from its magic bytes."""
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if header[4:8] == b"ftyp" and header[8:12] in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis", b"avif"):
        return "heif"
    if header[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if header[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if header[:2] == b"BM":
        return "bmp"
    return None


_EXT_KIND = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp", ".heic": "heif", ".heif": "heif",
             ".tif": "tiff", ".tiff": "tiff", ".gif": "gif", ".bmp": "bmp"}


def validate_image_file(path: Path) -> str:
    """Return the sniffed kind; raise if the content does not match a supported image type."""
    ext = path.suffix.lower()
    if ext not in IMAGE_EXTS:
        raise UnsafePathError(f"unsupported extension {ext}")
    with open(path, "rb") as f:
        header = f.read(32)
    kind = sniff_kind(header)
    if kind is None:
        raise UnsafePathError("file content is not a recognised image")
    # Mislabelled-but-real images (e.g. a PNG saved as .jpg) are common; accept any real image kind,
    # but report it so the decoder picks the right path.
    return kind


_ISO_BOXES = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")


def sniff_video(header: bytes) -> str | None:
    """Identify a video container from its magic bytes (ISO-BMFF/QuickTime or Matroska/WebM)."""
    if header[:4] == b"\x1a\x45\xdf\xa3":
        return "matroska"
    if header[4:8] in _ISO_BOXES:
        if header[4:8] == b"ftyp" and header[8:12] in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1",
                                                        b"heim", b"heis", b"avif"):
            return None  # a HEIF/AVIF still image, not a movie
        return "isobmff"
    return None


def validate_video_file(path: Path) -> str:
    """Return the sniffed container; raise if the content is not a supported video."""
    if path.suffix.lower() not in VIDEO_EXTS:
        raise UnsafePathError(f"unsupported extension {path.suffix.lower()}")
    with open(path, "rb") as f:
        header = f.read(32)
    kind = sniff_video(header)
    if kind is None:
        raise UnsafePathError("file content is not a recognised video")
    return kind


def is_within(child: Path, root: Path) -> bool:
    try:
        child_r = os.path.realpath(child)
        root_r = os.path.realpath(root)
        return os.path.commonpath([child_r, root_r]) == root_r
    except ValueError:
        return False


def safe_join(root: str | Path, rel_path: str) -> Path:
    """Join rel_path under root, refusing traversal, absolute paths and symlink escapes."""
    if not rel_path or rel_path.startswith("/") or "\x00" in rel_path:
        raise UnsafePathError("invalid relative path")
    parts = Path(rel_path).parts
    if any(p in ("..", "") for p in parts):
        raise UnsafePathError("path traversal rejected")
    root_p = Path(root)
    candidate = root_p.joinpath(*parts)
    # Reject symlinks anywhere below the root.
    cur = root_p
    for p in parts:
        cur = cur / p
        if cur.is_symlink():
            raise UnsafePathError("symbolic links are not served")
    if not is_within(candidate, root_p):
        raise UnsafePathError("path escapes library root")
    return candidate


def validate_library_root(path_str: str, data_dir: Path) -> Path:
    """Validate a directory the owner wants to add as a library root."""
    if not path_str or "\x00" in path_str:
        raise UnsafePathError("empty path")
    p = Path(os.path.expanduser(path_str.strip()))
    if not p.is_absolute():
        raise UnsafePathError("path must be absolute")
    real = Path(os.path.realpath(p))
    if not real.exists() or not real.is_dir():
        raise UnsafePathError("directory does not exist (is the drive connected?)")
    home = Path.home().resolve()
    forbidden = {Path(os.path.realpath(f)) for f in _FORBIDDEN_ROOTS} | {home}
    if real in forbidden:
        raise UnsafePathError("refusing to index a system or top-level directory; choose a specific photo folder")
    for sysdir in ("/System", "/usr", "/bin", "/sbin", "/etc", "/private/etc", "/Library"):
        if is_within(real, Path(sysdir)):
            raise UnsafePathError("system directories cannot be indexed")
    if is_within(real, data_dir) or is_within(data_dir, real):
        raise UnsafePathError("the application data directory cannot overlap a library folder")
    if not os.access(real, os.R_OK | os.X_OK):
        raise UnsafePathError("directory is not readable (grant Full Disk Access or check permissions)")
    return real


def volume_of(path: Path) -> str | None:
    """Return '/Volumes/<name>' for external volumes, else None."""
    parts = Path(path).parts
    if len(parts) >= 3 and parts[1] == "Volumes":
        return str(Path("/", parts[1], parts[2]))
    return None


def root_available(path: Path) -> bool:
    """True when a library root is present. For /Volumes/X roots also require the volume to be mounted,
    so an unmounted SSD (whose mount point may linger as an empty dir) is treated as offline."""
    vol = volume_of(path)
    if vol is not None and not os.path.ismount(vol):
        return False
    return path.is_dir()
