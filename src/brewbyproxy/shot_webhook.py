"""Optional shot webhook: POSTs each finished shot as JSON to ``SHOT_WEBHOOK_URL``.

Fire-and-forget and standard library only. A slow or unreachable receiver never delays shot
tracking, the Linea Mini link or the portal: each POST runs in a worker thread with a short
timeout, is retried once, and a failure is only logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from . import __version__

log = logging.getLogger(__name__)

EVENT_SHOT_COMPLETED = "shot_completed"
TIMEOUT_S = 5.0
RETRY_DELAY_S = 3.0
MAX_PENDING = 4  # a dead receiver must not pile up threads; newer shots are dropped instead


def validate_url(url: str) -> str:
    """Returns the URL if it is an absolute http(s) URL, else raises ValueError."""
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"SHOT_WEBHOOK_URL must be an http:// or https:// URL, got {url!r}")
    return url.strip()


def redacted(url: str) -> str:
    """Scheme, host and port only: the path or query may carry a token, so it is never logged."""
    parts = urllib.parse.urlsplit(url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def build_payload(shot: dict[str, Any]) -> dict[str, Any]:
    return {"event": EVENT_SHOT_COMPLETED, "version": __version__, "shot": shot}


class ShotWebhook:
    def __init__(self, url: str, timeout_s: float = TIMEOUT_S, retry_delay_s: float = RETRY_DELAY_S) -> None:
        self.url = validate_url(url)
        self.timeout_s = timeout_s
        self.retry_delay_s = retry_delay_s
        self._pending: set[asyncio.Task[bool]] = set()

    def _post_blocking(self, body: bytes) -> int:
        req = urllib.request.Request(
            self.url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": f"BrewByProxy/{__version__}"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310 (validated http/https)
            return int(resp.status)

    async def deliver(self, shot: dict[str, Any]) -> bool:
        """POSTs one shot; retries once after a failure. Returns True when the receiver answered 2xx."""
        body = json.dumps(build_payload(shot), separators=(",", ":")).encode("utf-8")
        for attempt in (1, 2):
            try:
                status = await asyncio.to_thread(self._post_blocking, body)
                log.info("Shot webhook delivered to %s (HTTP %d)", redacted(self.url), status)
                return True
            except urllib.error.HTTPError as exc:
                error = f"HTTP {exc.code}"
            except (urllib.error.URLError, OSError, ValueError) as exc:
                error = str(getattr(exc, "reason", exc)) or type(exc).__name__
            if attempt == 1:
                await asyncio.sleep(self.retry_delay_s)
        log.warning("Shot webhook to %s failed: %s", redacted(self.url), error)
        return False

    def notify(self, shot: dict[str, Any]) -> Optional[asyncio.Task[bool]]:
        """Schedules delivery on the running loop and returns at once (called from ShotTracker)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log.warning("Shot webhook skipped: no running event loop")
            return None
        if len(self._pending) >= MAX_PENDING:
            log.warning("Shot webhook skipped: %d deliveries still pending", len(self._pending))
            return None
        task = loop.create_task(self.deliver(shot))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return task
