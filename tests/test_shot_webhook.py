"""Optional shot webhook (SHOT_WEBHOOK_URL): one JSON POST per finished shot, never in the way."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from datetime import datetime, timezone

import pytest

from brewbyproxy import __version__, main
from brewbyproxy.brew import webhook as shot_webhook
from brewbyproxy.ble import acaia_protocol as acaia
from brewbyproxy.brew.shot_tracker import ShotTracker
from brewbyproxy.brew.webhook import ShotWebhook, build_payload, redacted, validate_url
from brewbyproxy.brew.state_machine import BridgeSession

from test_shot_tracker import _record_real_bbw_shot


def _tracker(tmp_path) -> tuple[ShotTracker, BridgeSession, list[float]]:
    now = [100.0]
    n_wall = [0]

    def wall() -> datetime:
        n_wall[0] += 1
        return datetime(2026, 12, 27, 8, n_wall[0], 0, tzinfo=timezone.utc)

    tracker = ShotTracker(shots_file=tmp_path / "shots.json", clock=lambda: now[0], wall_clock=wall)
    session = BridgeSession(clock=lambda: now[0], shot_tracker=tracker)
    session.on_mini_subscribed()
    session.on_mini_write(acaia.encode_frame(acaia.MSG_IDENTIFY, b"---------------"))
    return tracker, session, now


def test_tracker_reports_each_recorded_shot_once(tmp_path) -> None:
    tracker, session, now = _tracker(tmp_path)
    seen: list[dict] = []
    tracker.on_shot_recorded = seen.append
    _record_real_bbw_shot(session, now, start_t=100.0)
    _record_real_bbw_shot(session, now, start_t=200.0)
    assert [s["id"] for s in seen] == [s["id"] for s in reversed(tracker.get_history())]
    assert seen[0]["final_weight_g"] == pytest.approx(35.3) and seen[0]["curve"]


def test_a_failing_listener_never_breaks_shot_recording(tmp_path, caplog) -> None:
    tracker, session, now = _tracker(tmp_path)

    def boom(_shot: dict) -> None:
        raise RuntimeError("receiver bug")

    tracker.on_shot_recorded = boom
    with caplog.at_level(logging.ERROR):
        _record_real_bbw_shot(session, now, start_t=100.0)
    assert len(tracker.get_history()) == 1
    assert "on_shot_recorded listener failed" in caplog.text


def test_url_validation_and_redaction() -> None:
    assert validate_url(" https://hooks.example/x?token=abc ") == "https://hooks.example/x?token=abc"
    for bad in ("ftp://x", "hooks.example/x", "http://", "file:///etc/passwd", "http://host:99999/hook", "http://host:abc/"):
        with pytest.raises(ValueError):
            validate_url(bad)
    assert redacted("http://pi.local:8081/hook?token=secret") == "http://pi.local:8081"
    assert build_payload({"id": "s1"}) == {"event": "shot_completed", "version": __version__, "shot": {"id": "s1"}}


class _Receiver:
    """Minimal HTTP receiver: records requests, answers with the next queued status code."""

    def __init__(self, statuses: list[int]) -> None:
        self.statuses = statuses
        self.requests: list[tuple[str, dict[str, str], bytes]] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        line = (await reader.readline()).decode()
        headers: dict[str, str] = {}
        while (raw := (await reader.readline()).decode().strip()):
            name, _, value = raw.partition(":")
            headers[name.strip().lower()] = value.strip()
        body = await reader.readexactly(int(headers.get("content-length", "0")))
        self.requests.append((line.strip(), headers, body))
        status = self.statuses.pop(0) if self.statuses else 200
        location = f"Location: {self.url}\r\n" if 300 <= status < 400 else ""  # redirect back to itself
        writer.write(f"HTTP/1.1 {status} X\r\n{location}Content-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()
        writer.close()

    async def __aenter__(self) -> "_Receiver":
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/hook?token=secret"
        return self

    async def __aexit__(self, *exc) -> None:
        self.server.close()
        await self.server.wait_closed()


async def test_posts_the_finished_shot_as_json(caplog) -> None:
    async with _Receiver([200]) as rx:
        hook = ShotWebhook(rx.url, retry_delay_s=0.01)
        with caplog.at_level(logging.INFO):
            task = hook.notify({"id": "2026-12-27T08:01:00Z", "final_weight_g": 36.2, "curve": [[0, 0, 0]]})
            assert task is not None and await asyncio.wait_for(task, timeout=10)
    line, headers, body = rx.requests[0]
    assert line == "POST /hook?token=secret HTTP/1.1"
    assert headers["content-type"] == "application/json"
    assert headers["user-agent"] == f"BrewByProxy/{__version__}"
    payload = json.loads(body)
    assert payload["event"] == "shot_completed" and payload["shot"]["final_weight_g"] == 36.2
    assert "secret" not in caplog.text  # the token in the URL is never logged


async def test_retries_once_then_logs_and_gives_up(caplog) -> None:
    async with _Receiver([503, 200]) as rx:
        assert await ShotWebhook(rx.url, retry_delay_s=0.01).deliver({"id": "s1"})
        assert len(rx.requests) == 2
    async with _Receiver([500, 500]) as rx:
        with caplog.at_level(logging.WARNING):
            assert not await ShotWebhook(rx.url, retry_delay_s=0.01).deliver({"id": "s2"})
        assert len(rx.requests) == 2 and "HTTP 500" in caplog.text and "secret" not in caplog.text
    hook = ShotWebhook("http://127.0.0.1:9/hook", retry_delay_s=0.01)  # nothing listens on port 9
    assert not await hook.deliver({"id": "s3"})


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirects_are_refused_not_followed(status, caplog) -> None:
    async with _Receiver([status, 200]) as rx:
        with caplog.at_level(logging.WARNING):
            assert not await ShotWebhook(rx.url, retry_delay_s=0.01).deliver({"id": "s1"})
        assert [r[0] for r in rx.requests] == ["POST /hook?token=secret HTTP/1.1"]  # no GET, no retry
    assert f"HTTP {status}" in caplog.text


async def test_client_errors_are_not_retried(caplog) -> None:
    async with _Receiver([404, 200]) as rx:
        with caplog.at_level(logging.WARNING):
            assert not await ShotWebhook(rx.url, retry_delay_s=0.01).deliver({"id": "s1"})
        assert len(rx.requests) == 1 and "HTTP 404" in caplog.text


async def test_a_dead_receiver_cannot_pile_up_deliveries(monkeypatch) -> None:
    gate = asyncio.Event()

    async def stuck(self, shot):  # noqa: ARG001
        await gate.wait()
        return True

    monkeypatch.setattr(ShotWebhook, "deliver", stuck)
    hook = ShotWebhook("http://127.0.0.1:9/hook")
    tasks = [hook.notify({"id": str(i)}) for i in range(shot_webhook.MAX_PENDING + 2)]
    assert sum(t is not None for t in tasks) == shot_webhook.MAX_PENDING
    gate.set()
    await asyncio.gather(*(t for t in tasks if t is not None))
    late = hook.notify({"id": "late"})
    assert late is not None and await late  # room again once they finish


def test_notify_outside_an_event_loop_is_a_no_op() -> None:
    assert ShotWebhook("https://hooks.example/x").notify({"id": "s1"}) is None


def test_daemon_and_cli_wiring() -> None:
    src = inspect.getsource(main.run_daemon)
    assert "shot_tracker.on_shot_recorded = webhook.notify" in src
    cli = inspect.getsource(main.cli)
    assert 'os.environ.get("SHOT_WEBHOOK_URL")' in cli and "shot_webhook_url=args.shot_webhook_url" in cli
