"""Best-effort Avahi D-Bus mDNS publisher for BrewByProxy (`brewbyproxy.local` + `_http._tcp`).

Uses the already-installed `dbus-fast` system bus connection (zero extra dependencies) so:
1. `_http._tcp` service `BrewByProxy` is advertised on the Web Portal's actual bound port.
2. `brewbyproxy.local` resolves over mDNS even on hosts whose OS hostname is not `brewbyproxy`
   (e.g. `raspberrypi.local`), without conflicting when the OS hostname already is `brewbyproxy`.
"""

from __future__ import annotations

import logging
import socket
from typing import Callable, Optional

from dbus_fast import BusType, Message, MessageType
from dbus_fast.aio import MessageBus

log = logging.getLogger(__name__)

AVAHI_SERVICE = "org.freedesktop.Avahi"
AVAHI_SERVER_PATH = "/"
AVAHI_SERVER_IFACE = "org.freedesktop.Avahi.Server"
AVAHI_ENTRY_GROUP_IFACE = "org.freedesktop.Avahi.EntryGroup"

AVAHI_IF_UNSPEC = -1
AVAHI_PROTO_INET = 0
AVAHI_PROTO_UNSPEC = -1
AVAHI_PUBLISH_NO_REVERSE = 16

DEFAULT_MDNS_HOST = "brewbyproxy"
DEFAULT_SERVICE_NAME = "BrewByProxy"
DEFAULT_SERVICE_TYPE = "_http._tcp"


def detect_lan_ipv4() -> Optional[str]:
    """Returns the primary local IPv4 address via kernel routing table lookup (no packets sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        ip = str(sock.getsockname()[0] or "").strip()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        return None
    finally:
        sock.close()
    return None


class MdnsAdvertiser:
    """Publishes `_http._tcp` BrewByProxy service and `brewbyproxy.local` alias via Avahi D-Bus."""

    def __init__(
        self,
        port: int,
        hostname_label: str = DEFAULT_MDNS_HOST,
        service_name: str = DEFAULT_SERVICE_NAME,
        bus_factory: Optional[Callable[[], MessageBus]] = None,
        get_hostname: Callable[[], str] = socket.gethostname,
        get_lan_ipv4: Callable[[], Optional[str]] = detect_lan_ipv4,
    ) -> None:
        self._port = int(port)
        self._hostname_label = (hostname_label or DEFAULT_MDNS_HOST).strip().lower().removesuffix(".local")
        self._service_name = (service_name or DEFAULT_SERVICE_NAME).strip()
        self._bus_factory = bus_factory
        self._get_hostname = get_hostname
        self._get_lan_ipv4 = get_lan_ipv4
        self._bus: Optional[MessageBus] = None
        self._group_path: Optional[str] = None
        self._published_host_alias: bool = False

    @property
    def active(self) -> bool:
        return self._group_path is not None

    @property
    def published_host_alias(self) -> bool:
        return self._published_host_alias

    async def _call(
        self,
        bus: MessageBus,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: Optional[list[object]] = None,
    ) -> Message:
        reply = await bus.call(
            Message(
                destination=AVAHI_SERVICE,
                path=path,
                interface=interface,
                member=member,
                signature=signature,
                body=body or [],
            )
        )
        if reply is None or reply.message_type == MessageType.ERROR:
            err = reply.body[0] if (reply and reply.body) else "D-Bus error"
            raise RuntimeError(f"Avahi {interface}.{member} failed: {err}")
        return reply

    async def start(self) -> bool:
        """Publishes the mDNS service and hostname alias (best-effort; never raises)."""
        if self._port <= 0:
            return False
        bus: Optional[MessageBus] = None
        try:
            if self._bus_factory is not None:
                bus = self._bus_factory()
            else:
                bus = await MessageBus(bus_type=BusType.SYSTEM).connect()

            reply = await self._call(bus, AVAHI_SERVER_PATH, AVAHI_SERVER_IFACE, "EntryGroupNew")
            group_path = str(reply.body[0])

            # 1. Advertise _http._tcp service "BrewByProxy" on the actual web portal port
            await self._call(
                bus,
                group_path,
                AVAHI_ENTRY_GROUP_IFACE,
                "AddService",
                signature="iiussssqaay",
                body=[
                    AVAHI_IF_UNSPEC,
                    AVAHI_PROTO_UNSPEC,
                    0,
                    self._service_name,
                    DEFAULT_SERVICE_TYPE,
                    "",
                    "",
                    self._port,
                    [b"path=/"],
                ],
            )

            # 2. If host's OS hostname isn't already "brewbyproxy", publish brewbyproxy.local A record
            current_short = (self._get_hostname() or "").strip().lower().split(".", 1)[0]
            published_alias = False
            if self._hostname_label and current_short != self._hostname_label:
                lan_ip = self._get_lan_ipv4()
                if lan_ip:
                    fqdn = f"{self._hostname_label}.local"
                    await self._call(
                        bus,
                        group_path,
                        AVAHI_ENTRY_GROUP_IFACE,
                        "AddAddress",
                        signature="iiuss",
                        body=[
                            AVAHI_IF_UNSPEC,
                            AVAHI_PROTO_INET,
                            AVAHI_PUBLISH_NO_REVERSE,
                            fqdn,
                            lan_ip,
                        ],
                    )
                    published_alias = True

            await self._call(bus, group_path, AVAHI_ENTRY_GROUP_IFACE, "Commit")
            self._bus = bus
            self._group_path = group_path
            self._published_host_alias = published_alias
            if published_alias:
                log.info(
                    "mDNS advertising %s (%s:%d) and %s.local",
                    self._service_name,
                    DEFAULT_SERVICE_TYPE,
                    self._port,
                    self._hostname_label,
                )
            else:
                log.info(
                    "mDNS advertising %s (%s:%d; native hostname=%s.local)",
                    self._service_name,
                    DEFAULT_SERVICE_TYPE,
                    self._port,
                    current_short or self._hostname_label,
                )
            return True
        except Exception as exc:
            log.debug("Avahi mDNS publication skipped (%s)", exc)
            if bus is not None:
                try:
                    bus.disconnect()
                except Exception:
                    pass
            return False

    async def stop(self) -> None:
        bus = self._bus
        group_path = self._group_path
        self._bus = None
        self._group_path = None
        self._published_host_alias = False
        if bus is not None and group_path:
            try:
                await self._call(bus, group_path, AVAHI_ENTRY_GROUP_IFACE, "Free")
            except Exception:
                pass
        if bus is not None:
            try:
                bus.disconnect()
            except Exception:
                pass
