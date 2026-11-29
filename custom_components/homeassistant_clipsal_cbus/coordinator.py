"""WebSocket coordinator for the Clipsal C-Bus 5500SHAC."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import APP_USER_PARAM, DOMAIN
from .discovery import TOUCH_PATH, DiscoveryAuthError, DiscoveryConnectionError
from .layout import Layout

_LOGGER = logging.getLogger(__name__)

PING_INTERVAL = 10
RECONNECT_DELAY = 5
CONNECT_TIMEOUT = 10
FETCH_TIMEOUT = 20


class CbusConnectionError(HomeAssistantError):
    """The SHAC could not be reached."""


def websocket_url(host: str, port: int) -> str:
    """Return the SHAC WebSocket URL."""
    return f"ws://{host}:{port}/scada-vis/objects/ws"


def encode_address(app: int, group: int, net: int = 0) -> int:
    """Encode a C-Bus group address into the raw integer the SHAC expects."""
    if app == APP_USER_PARAM:
        return (APP_USER_PARAM << 24) | group
    return (app << 24) | (net << 16) | (group << 8)


def decode_address(raw: int) -> tuple[int, int, int]:
    """Decode a raw address into (application, network, group)."""
    app = (raw >> 24) & 0xFF
    if app == APP_USER_PARAM:
        return (app, 0, raw & 0xFFFFFF)
    return (app, (raw >> 16) & 0xFF, (raw >> 8) & 0xFF)


def parse_level(app: int, datahex: str) -> int | None:
    """Return the value carried by a message, or None if it is not a number.

    User parameter (temperature) values are in the last byte of a 4 byte
    payload; every other application carries its value in the first byte.
    """
    try:
        if app == APP_USER_PARAM:
            if len(datahex) != 8:
                return None
            return int(datahex[6:8], 16)
        return int(datahex[:2], 16)
    except ValueError:
        return None


def _extract_json(raw: str | bytes | bytearray) -> dict[str, Any] | None:
    """The SHAC sends JSON inside binary frames, sometimes with leading bytes."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="ignore")
    start = raw.find("{")
    if start == -1:
        return None
    try:
        data = json.loads(raw[start:])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


async def async_test_connection(
    session: aiohttp.ClientSession, host: str, port: int
) -> str | None:
    """Return None if the SHAC answers, otherwise a config flow error key."""
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            async with session.ws_connect(websocket_url(host, port), heartbeat=None) as ws:
                msg = await ws.receive()
    except (aiohttp.ClientError, TimeoutError, OSError):
        return "cannot_connect"
    if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
        return "invalid_response"
    return None if _extract_json(msg.data) is not None else "invalid_response"


async def async_fetch_touch_page(
    session: aiohttp.ClientSession, host: str, port: int
) -> str:
    """Download the SHAC touch page, which carries the object list."""
    url = f"http://{host}:{port}{TOUCH_PATH}"
    try:
        async with asyncio.timeout(FETCH_TIMEOUT):
            async with session.get(url) as resp:
                if resp.status in (401, 403):
                    raise DiscoveryAuthError(f"The SHAC asked for a login ({resp.status})")
                if resp.status != 200:
                    raise DiscoveryConnectionError(f"The SHAC answered {resp.status}")
                return await resp.text(errors="replace")
    except (aiohttp.ClientError, TimeoutError, OSError) as err:
        raise DiscoveryConnectionError(f"Cannot reach {url}") from err


class CbusCoordinator:
    """Owns the persistent WebSocket connection and fans updates out to entities."""

    def __init__(
        self, hass: HomeAssistant, entry_id: str, host: str, port: int, layout: Layout
    ) -> None:
        """Initialise the coordinator."""
        self.hass = hass
        self.entry_id = entry_id
        self.host = host
        self.port = port
        self.layout = layout
        self.state: dict[tuple[int, int], int] = {}
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def signal(self, app: int, group: int) -> str:
        """Dispatcher signal for one group on this SHAC."""
        return f"{DOMAIN}_{self.entry_id}_{app}_{group}"

    def get_level(self, app: int, group: int) -> int | None:
        """Last value seen for a group."""
        return self.state.get((app, group))

    async def _open(self, session: aiohttp.ClientSession) -> aiohttp.ClientWebSocketResponse:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            return await session.ws_connect(websocket_url(self.host, self.port), heartbeat=None)

    async def async_start(self) -> None:
        """Connect once (raising if the SHAC is unreachable), then keep it connected."""
        session = async_get_clientsession(self.hass)
        try:
            ws = await self._open(session)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise CbusConnectionError(
                f"Cannot connect to the SHAC at {self.host}:{self.port}"
            ) from err
        self._running = True
        self._task = self.hass.async_create_background_task(
            self._run(session, ws), name=f"{DOMAIN} connection {self.host}"
        )

    async def async_stop(self) -> None:
        """Stop the connection."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(
        self, session: aiohttp.ClientSession, ws: aiohttp.ClientWebSocketResponse | None
    ) -> None:
        """Listen forever, reconnecting after any failure."""
        while self._running:
            try:
                if ws is None:
                    ws = await self._open(session)
                await self._listen(ws)
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.warning(
                    "Lost the connection to the SHAC (%s); retrying in %ss", err, RECONNECT_DELAY
                )
            finally:
                self._ws = None
                if ws is not None and not ws.closed:
                    with contextlib.suppress(Exception):
                        await ws.close()
                ws = None
            if self._running:
                await asyncio.sleep(RECONNECT_DELAY)

    async def _listen(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self._ws = ws
        _LOGGER.debug("Connected to the SHAC at %s:%s", self.host, self.port)
        ping = self.hass.async_create_background_task(
            self._ping(ws), name=f"{DOMAIN} keepalive {self.host}"
        )
        try:
            async for msg in ws:
                if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    self._handle_message(msg.data)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            ping.cancel()

    async def _ping(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """The SHAC drops idle connections, so send a keepalive."""
        while not ws.closed:
            await asyncio.sleep(PING_INTERVAL)
            if not ws.closed:
                await ws.send_str("ping")

    def _handle_message(self, raw: str | bytes | bytearray) -> None:
        data = _extract_json(raw)
        if data is None or data.get("type") != "groupwrite":
            return
        dstraw = data.get("dstraw")
        datahex = data.get("datahex")
        if not isinstance(dstraw, int) or not isinstance(datahex, str) or not datahex:
            return
        app, _net, group = decode_address(dstraw)
        level = parse_level(app, datahex)
        if level is None:
            return
        self.state[(app, group)] = level
        async_dispatcher_send(self.hass, self.signal(app, group), level)

    async def async_write(self, app: int, group: int, value: int, net: int = 0) -> None:
        """Write a value to a group.

        "update" must stay false: asking the SHAC to update a group writes a
        zero to it.
        """
        ws = self._ws
        if ws is None or ws.closed:
            raise HomeAssistantError("Not connected to the SHAC")
        await ws.send_str(
            json.dumps(
                {
                    "address": encode_address(app, group, net),
                    "datatype": 5,
                    "value": value,
                    "type": "text",
                    "update": False,
                    "action": "write",
                }
            )
        )


type CbusConfigEntry = ConfigEntry[CbusCoordinator]
