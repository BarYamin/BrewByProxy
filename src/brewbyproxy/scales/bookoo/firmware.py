"""Read-only BOOKOO scale firmware update checker (Mini & Ultra) using official public endpoints.

Queries BOOKOO's public, unauthenticated JSON version endpoint politely (at most every 6 hours or on demand):
- BOOKOO Mini:  ``getDeviceVersionData?device=weight`` (~4 KB JSON with version + English release notes).
- BOOKOO Ultra: ``getDeviceVersionData?device=weight_ultra_scale`` (~4 KB JSON with version + English release notes).

Flashing is never performed by the bridge; users are prompted to click "Release BOOKOO (5 min)" and
update safely via the official BOOKOO N mobile app.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import logging
import re
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)

BOOKOO_VERSION_API_HOST = "fc-mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.next.bspapp.com"
MINI_VERSION_API_URL = f"https://{BOOKOO_VERSION_API_HOST}/getDeviceVersionData?device=weight"
ULTRA_VERSION_API_URL = f"https://{BOOKOO_VERSION_API_HOST}/getDeviceVersionData?device=weight_ultra_scale"
MODEL_VERSION_API_URLS: dict[str, str] = {
    "mini": MINI_VERSION_API_URL,
    "ultra": ULTRA_VERSION_API_URL,
}
ALLOWED_HOSTS = frozenset({BOOKOO_VERSION_API_HOST})

HTTP_TIMEOUT_SEC = 10.0
POLL_INTERVAL_SEC = 6 * 3600
MAX_API_BYTES = 256 * 1024
USER_AGENT = "brewbyproxy-scale-fw-check"

_VER_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def format_raw_version(raw_u16: int) -> str:
    """Formats a BOOKOO integer firmware version (e.g. 151 -> '1.5.1', 405 -> '4.0.5')."""
    v = max(0, int(raw_u16))
    return f"{(v // 100) % 100}.{(v // 10) % 10}.{v % 10}"


def parse_version_tuple(version_str: Optional[str]) -> Optional[tuple[int, int, int]]:
    if not version_str:
        return None
    m = _VER_RE.search(str(version_str).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def version_tuple_to_raw(ver: tuple[int, int, int]) -> int:
    return ver[0] * 100 + ver[1] * 10 + ver[2]


def is_newer_version(
    installed_ver: Optional[str],
    latest_ver: Optional[str],
    installed_raw: Optional[int] = None,
    latest_raw: Optional[int] = None,
) -> bool:
    inst_t = parse_version_tuple(installed_ver)
    lat_t = parse_version_tuple(latest_ver)
    if inst_t is not None and lat_t is not None:
        return lat_t > inst_t
    if installed_raw is not None and latest_raw is not None:
        return int(latest_raw) > int(installed_raw)
    return False


def parse_version_json(payload: bytes) -> Optional[tuple[str, int, str]]:
    """Parses BOOKOO ``getDeviceVersionData`` JSON into ``(version, raw, notes_en)``."""
    try:
        obj = json.loads(payload.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(obj, dict) or not obj.get("success"):
        return None
    items = obj.get("data")
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    item = items[0]
    ver_t = parse_version_tuple(item.get("version"))
    if ver_t is None:
        return None
    ver_str = f"{ver_t[0]}.{ver_t[1]}.{ver_t[2]}"
    raw = version_tuple_to_raw(ver_t)
    notes = str(item.get("content_en") or item.get("content") or "").strip()
    return ver_str, raw, notes


# Backwards-compatible alias
parse_mini_version_json = parse_version_json


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection restricted to IPv4 (avoids IPv6 blackholes on bspapp.com CDN)."""

    def connect(self) -> None:
        err: Optional[OSError] = None
        for af, socktype, proto, _canon, sa in socket.getaddrinfo(
            self.host, self.port, socket.AF_INET, socket.SOCK_STREAM
        ):
            sock: Optional[socket.socket] = None
            try:
                sock = socket.socket(af, socktype, proto)
                sock.settimeout(self.timeout)
                sock.connect(sa)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError as exc:
                err = exc
                if sock is not None:
                    sock.close()
        if err is not None:
            raise err
        raise OSError(f"Could not resolve IPv4 address for {self.host}")


def _https_get_ipv4(
    url: str,
    max_bytes: int,
    *,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> tuple[int, bytes, dict[str, str]]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise ValueError(f"Disallowed firmware check URL: {url}")
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    ctx = ssl.create_default_context()
    conn = _IPv4HTTPSConnection(
        parsed.hostname or "",
        parsed.port or 443,
        timeout=timeout,
        context=ctx,
    )
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        if resp.status == 304:
            resp.read()
            return 304, b"", resp_headers
        if resp.status != 200:
            resp.read(1024)
            return resp.status, b"", resp_headers
        buf = bytearray()
        while True:
            chunk = resp.read(16384)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                raise ValueError(f"Response exceeded {max_bytes} bytes")
            buf.extend(chunk)
        return 200, bytes(buf), resp_headers
    finally:
        conn.close()


@dataclass
class _ModelCache:
    latest_version: Optional[str] = None
    latest_raw: Optional[int] = None
    release_notes: str = ""
    source: str = ""
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    checked_at: float = 0.0
    last_error: Optional[str] = None


class ScaleFirmwareChecker:
    """Tracks installed BOOKOO scale firmware and polls BOOKOO's official latest versions."""

    def __init__(
        self,
        *,
        initial_model: Optional[str] = None,
        initial_raw: Optional[int] = None,
        initial_version: Optional[str] = None,
        on_scale_info_changed: Optional[Callable[[Optional[str], Optional[int], Optional[str]], None]] = None,
        fetcher: Optional[Callable[..., tuple[int, bytes, dict[str, str]]]] = None,
        poll_interval_sec: float = POLL_INTERVAL_SEC,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._model: Optional[str] = initial_model if initial_model in MODEL_VERSION_API_URLS else None
        self._installed_raw: Optional[int] = int(initial_raw) if initial_raw is not None else None
        self._installed_version: Optional[str] = str(initial_version) if initial_version else None
        self._on_changed = on_scale_info_changed
        self._fetcher = fetcher or _https_get_ipv4
        self._poll_interval = max(60.0, float(poll_interval_sec))
        self._clock = clock
        self._caches: dict[str, _ModelCache] = {
            model: _ModelCache() for model in MODEL_VERSION_API_URLS
        }
        self._checking = False
        self._check_lock = asyncio.Lock()
        self._poll_task: Optional[asyncio.Task[None]] = None

    def record_scale_info(
        self,
        model: Optional[str],
        raw_u16: Optional[int],
        version: Optional[str],
    ) -> None:
        norm_model = model if model in self._caches else self._model
        norm_raw = int(raw_u16) if raw_u16 is not None else self._installed_raw
        norm_ver = str(version).strip() if version else (
            format_raw_version(norm_raw) if norm_raw is not None else self._installed_version
        )
        changed = (
            norm_model != self._model
            or norm_raw != self._installed_raw
            or norm_ver != self._installed_version
        )
        self._model = norm_model
        self._installed_raw = norm_raw
        self._installed_version = norm_ver
        if changed and self._on_changed is not None:
            try:
                self._on_changed(self._model, self._installed_raw, self._installed_version)
            except Exception:
                pass
        # If this model has never been checked yet, schedule a single non-blocking check
        if norm_model in self._caches and self._caches[norm_model].checked_at == 0.0:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.check_now(norm_model))
            except RuntimeError:
                pass

    def clear_scale_info(self) -> None:
        self._model = None
        self._installed_raw = None
        self._installed_version = None
        if self._on_changed is not None:
            try:
                self._on_changed(None, None, None)
            except Exception:
                pass

    def start_polling(self) -> None:
        if self._poll_task is not None and not self._poll_task.done():
            return
        self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop_polling(self) -> None:
        if self._poll_task is not None and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._poll_task = None

    async def _poll_loop(self) -> None:
        try:
            await asyncio.sleep(15.0)
            while True:
                if self._model in self._caches:
                    await self.check_now(self._model)
                await asyncio.sleep(self._poll_interval)
        except asyncio.CancelledError:
            return

    async def check_now(self, model: Optional[str] = None) -> dict[str, Any]:
        target = model if model in self._caches else self._model
        if target not in self._caches:
            return self.get_status()
        api_url = MODEL_VERSION_API_URLS[target]
        async with self._check_lock:
            self._checking = True
            cache = self._caches[target]
            try:
                status, body, hdrs = await asyncio.to_thread(
                    self._fetcher,
                    api_url,
                    MAX_API_BYTES,
                    etag=cache.etag,
                    last_modified=cache.last_modified,
                )
                if status == 304 and cache.latest_raw is not None:
                    cache.checked_at = self._clock()
                    cache.last_error = None
                elif status == 200:
                    parsed = parse_version_json(body)
                    if parsed is None:
                        raise RuntimeError("Unexpected BOOKOO version API payload")
                    ver_str, raw, notes = parsed
                    cache.latest_version = ver_str
                    cache.latest_raw = raw
                    cache.release_notes = notes
                    cache.source = "bookoo_api"
                    cache.etag = hdrs.get("etag") or cache.etag
                    cache.last_modified = hdrs.get("last-modified") or cache.last_modified
                    cache.checked_at = self._clock()
                    cache.last_error = None
                else:
                    raise RuntimeError(f"HTTP {status} from BOOKOO version API")
            except Exception as exc:
                cache.last_error = str(exc)
                log.debug("BOOKOO scale firmware check (%s) failed: %s", target, exc)
            finally:
                self._checking = False
        return self.get_status()

    def get_status(
        self,
        *,
        live_model: Optional[str] = None,
        live_raw: Optional[int] = None,
        live_version: Optional[str] = None,
    ) -> dict[str, Any]:
        model = live_model if live_model in self._caches else self._model
        inst_raw = live_raw if live_raw is not None else self._installed_raw
        inst_ver = live_version or self._installed_version
        if not inst_ver and inst_raw is not None:
            inst_ver = format_raw_version(inst_raw)

        cache = self._caches.get(model) if model else None
        latest_ver = cache.latest_version if cache else None
        latest_raw = cache.latest_raw if cache else None
        update_avail = is_newer_version(inst_ver, latest_ver, inst_raw, latest_raw)
        checked_ago = (
            max(0, int(self._clock() - cache.checked_at))
            if (cache and cache.checked_at > 0.0)
            else None
        )
        return {
            "model": model,
            "installed_version": inst_ver,
            "installed_raw": inst_raw,
            "latest_version": latest_ver,
            "latest_raw": latest_raw,
            "update_available": update_avail,
            "release_notes": (cache.release_notes if cache else "") or None,
            "checking": self._checking,
            "last_checked_ago_s": checked_ago,
            "last_error": cache.last_error if cache else None,
            "source": (cache.source if cache and cache.source else None),
        }
