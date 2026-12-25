"""Downloads item icons once and keeps them resized on disk."""

from __future__ import annotations

import hashlib
import logging
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .icon_match import CELL, IconLibrary, IconTemplate
from .prices import USER_AGENT

log = logging.getLogger(__name__)

ICON_HOSTS = frozenset({"assets.poe.ninja", "web.poecdn.com"})
MAX_BYTES = 2_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in ICON_HOSTS


def download(url: str) -> bytes:
    if not allowed(url):
        raise ValueError(f"icon host not allowed: {url}")
    with _opener.open(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=20) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"icon too large: {url}")
    return data


def cell_shape(width: int, height: int) -> tuple[int, int]:
    """Image size -> inventory cells. Unique art is 47 px per cell, the rest about 106."""
    unit = 47 if width % 47 <= 1 and height % 47 <= 1 else 106
    return max(1, round(width / unit)), max(1, round(height / unit))


def resized(image: QImage, width: int, height: int) -> bytes:
    """BGRA premultiplied pixels at the requested size."""
    image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return bytes(image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied).constBits())


def decode(data: bytes) -> bytes:
    """Image file -> [cells wide][cells high] + pixels."""
    image = QImage.fromData(data)
    if image.isNull():
        raise ValueError("not an image")
    w, h = cell_shape(image.width(), image.height())
    return bytes((w, h)) + resized(image, w * CELL, h * CELL)


class IconStore:
    def __init__(self, folder: Path, fetch=download) -> None:
        self.folder = folder
        self._fetch = fetch
        self._templates: dict[str, IconTemplate] = {}
        self.failed = 0

    def _path(self, url: str) -> Path:
        return self.folder / (hashlib.sha1(url.encode()).hexdigest() + ".bgra")

    def load(self, urls, on_progress=None) -> IconLibrary:
        self.folder.mkdir(parents=True, exist_ok=True)
        wanted = [u for u in dict.fromkeys(urls) if allowed(u)]
        missing = [u for u in wanted if u not in self._templates and not self._read(u)]
        self.failed = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            for done, ok in enumerate(pool.map(self._download, missing), start=1):
                self.failed += not ok
                if on_progress and (done % 25 == 0 or done == len(missing)):
                    on_progress(done, len(missing))
        for url in missing:
            self._read(url)
        return IconLibrary(self._templates[u] for u in wanted if u in self._templates)

    def _read(self, url: str) -> bool:
        try:
            data = self._path(url).read_bytes()
            self._templates[url] = IconTemplate(url, data[0], data[1], data[2:])
            return True
        except (OSError, IndexError, ValueError):
            return False

    def _download(self, url: str) -> bool:
        path = self._path(url)
        try:
            data = decode(self._fetch(url))
            temp = path.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.replace(path)
            return True
        except Exception as exc:  # one broken icon must not stop the rest
            log.warning("icon %s: %r", url, exc)
            return False
