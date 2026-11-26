"""Low-level async client for the JointSpace v6 API on Titan OS.

Design constraints learned from the device (PQS8651/12):
* HTTPS on port 1926 with a self-signed TPV certificate.
* HTTP Digest auth. The body must be sent with the *first* request - an empty
  probe POST is answered with 503 instead of 401. httpx does this correctly.
* Requests are serialised through a lock with a minimum interval. A stress
  test ran 4 requests/s for 90 s without any slowdown (2026-11-24); the
  known API hang came from GET ambilight/lounge, which is blocked below.
"""

import asyncio
import json
import ssl
import time
from typing import Any, Self

import httpx

from . import models as m
from .layout import MenuLayout
from .models import AmbilightState, Volume
from .quirks import TITAN_DEFAULT, Quirks

DEFAULT_PORT = 1926
API_VERSION = 6
# Request spacing and refused requests come from the model's quirks
# (quirks.py); the reasoning and measurements are in docs/api.md.
# POSTs that only read
READ_POSTS = frozenset({"menuitems/settings/current", "pair/request", "pair/grant"})
DEFAULT_TIMEOUT = 10.0
CONNECT_TIMEOUT = 4.0  # in standby the TV is not reachable at all

# After a timeout the API is usually wedged; hammering it makes things worse.
# Requests fail fast during a growing cooldown instead.
COOLDOWN_START = 30.0
COOLDOWN_MAX = 300.0


class TitanError(Exception):
    """Base error."""


class TitanConnectionError(TitanError):
    """TV not reachable / timed out."""


class TitanAuthError(TitanError):
    """Credentials rejected."""


class TitanUnreachableError(TitanConnectionError):
    """No TCP connection possible - normally the TV is in standby."""


class TitanCooldownError(TitanConnectionError):
    """Request refused because the TV recently stopped responding."""


class TitanUnsafeRequestError(TitanError):
    """Request is on the list of requests known to crash the TV."""


def _ssl_context() -> ssl.SSLContext:
    # No CA loading (blocking disk I/O, and the cert is self-signed anyway).
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    # The TV's TLS stack is old; be lenient about ciphers / key sizes.
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    return ctx


class TitanTV:
    """Async client for the JointSpace v6 API of a Titan OS TV."""

    def __init__(
        self,
        host: str,
        username: str | None = None,
        password: str | None = None,
        *,
        port: int = DEFAULT_PORT,
        quirks: Quirks = TITAN_DEFAULT,
        min_interval: float | None = None,
        write_interval: float | None = None,
        key_interval: float | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the client (no request is sent yet).

        Explicit intervals override the ones from ``quirks`` (also when other
        quirks are applied later).
        """
        self.host = host
        self.base_url = f"https://{host}:{port}/{API_VERSION}/"
        self._interval_overrides = {
            k: v
            for k, v in (
                ("min_interval", min_interval),
                ("write_interval", write_interval),
                ("key_interval", key_interval),
            )
            if v is not None
        }
        self.min_interval = self.write_interval = self.key_interval = 0.0
        self.quirks = quirks
        self.apply_quirks(quirks)
        self.menu_structure_raw: dict[str, Any] | None = None
        self._last_write = 0.0
        self.layout = MenuLayout.default()
        self._auth = httpx.DigestAuth(username, password or "") if username else None
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            verify=_ssl_context(),
            timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT),
        )
        self._lock = asyncio.Lock()
        self._last_request = 0.0
        self._cooldown = 0.0
        self._cooldown_until = 0.0

    async def close(self) -> None:
        """Close the HTTP client if it was created here."""
        if self._own_client:
            await self._client.aclose()

    async def __aenter__(self) -> Self:
        """Return the client for use in an async with block."""
        return self

    async def __aexit__(self, *exc: object) -> None:
        """Close the client."""
        await self.close()

    def apply_quirks(self, quirks: Quirks) -> None:
        """Use the behaviour of a specific model (see quirks.py)."""
        self.quirks = quirks
        for name in ("min_interval", "write_interval", "key_interval"):
            value = self._interval_overrides.get(name, getattr(quirks, name))
            setattr(self, name, value)

    @property
    def cooldown_remaining(self) -> float:
        """Seconds until requests are allowed again after an API hang (0 if none)."""
        return max(0.0, self._cooldown_until - time.monotonic())

    def set_credentials(self, username: str, password: str) -> None:
        """Use these digest credentials from now on."""
        self._auth = httpx.DigestAuth(username, password)

    # ------------------------------------------------------------------ core

    async def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        auth: bool = True,
        auth_override: httpx.Auth | None = None,
        allow_unsafe: bool = False,
    ) -> Any:
        """Send one throttled request and return the decoded JSON (or None)."""
        path = path.strip("/")
        reason = self.quirks.unsafe_requests.get((method.upper(), path))
        if reason and not allow_unsafe:
            raise TitanUnsafeRequestError(f"{method} {path} gesperrt: {reason}")
        content, headers = _encode_body(body)
        use_auth = auth_override or (self._auth if auth else None)
        kind = _request_kind(method, path)

        async with self._lock:
            await self._wait_for_slot(method, path, kind)
            try:
                resp = await self._client.request(
                    method,
                    self.base_url + path,
                    content=content,
                    headers=headers,
                    auth=use_auth,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as err:
                # TV off / standby: not a wedged API, so no cooldown.
                raise TitanUnreachableError(f"{method} {path}: {err!r}") from err
            except (httpx.TimeoutException, httpx.TransportError) as err:
                # Connected but no (valid) answer: API most likely wedged.
                self._start_cooldown()
                raise TitanConnectionError(f"{method} {path}: {err!r}") from err
            finally:
                self._last_request = time.monotonic()
                if kind != "read":
                    self._last_write = self._last_request
            self._cooldown = 0.0

        return _decode_response(resp, method, path)

    async def _wait_for_slot(self, method: str, path: str, kind: str) -> None:
        """Refuse during a cooldown, otherwise wait for the request spacing."""
        remaining = self._cooldown_until - time.monotonic()
        if remaining > 0:
            raise TitanCooldownError(
                f"{method} {path}: TV hat zuletzt nicht geantwortet, "
                f"Pause noch {remaining:.0f} s"
            )
        gap = {"write": self.write_interval, "key": self.key_interval}.get(kind, 0.0)
        next_slot = self._last_request + self.min_interval
        if gap:
            next_slot = max(next_slot, self._last_write + gap)
        if (wait := next_slot - time.monotonic()) > 0:
            await asyncio.sleep(wait)

    def _start_cooldown(self) -> None:
        """Start (or double) the pause after the API stopped answering."""
        self._cooldown = min(max(self._cooldown * 2, COOLDOWN_START), COOLDOWN_MAX)
        self._cooldown_until = time.monotonic() + self._cooldown

    async def get(self, path: str, *, auth: bool = True) -> Any:
        """Send a GET request."""
        return await self.request("GET", path, auth=auth)

    async def post(self, path: str, body: Any, *, auth: bool = True) -> Any:
        """Send a POST request."""
        return await self.request("POST", path, body, auth=auth)

    # ------------------------------------------------------------- helpers

    async def system(self) -> dict[str, Any]:
        """Return GET /system (no authentication needed)."""
        return _as_dict(await self.get("system", auth=False))

    async def menu_structure(self) -> dict[str, Any]:
        """Read the settings menu structure."""
        return _as_dict(await self.get("menuitems/settings/structure"))

    async def menu_current(self, node_ids: list[int]) -> dict[str, Any]:
        """Read the current values of menu nodes."""
        return _as_dict(
            await self.post(
                "menuitems/settings/current",
                {"version": 1, "nodes": [{"nodeid": n} for n in node_ids]},
            )
        )

    async def menu_update(
        self, node_id: int, string_id: str, data: dict[str, Any]
    ) -> Any:
        """Write a menu node.

        Sent with ``version: 1`` and the full value fields (known to work); the
        TV also accepts the bare form (2026-11-26).
        """
        return await self.post(
            "menuitems/settings/update",
            {
                "version": 1,
                "values": [
                    {
                        "value": {
                            "Nodeid": node_id,
                            "Controllable": True,
                            "Available": True,
                            "string_id": string_id,
                            "data": data,
                        }
                    }
                ],
            },
        )

    # ------------------------------------------------------- high level API
    # Each method sends only request sequences verified on the device
    # (docs/api.md). Writes to the same node are not repeated needlessly.

    async def load_menu_layout(self) -> MenuLayout:
        """Detect node ids and items from the menu structure (one GET).

        Keeps the default layout if the structure can't be read.
        """
        self.menu_structure_raw = await self.menu_structure()
        self.layout = MenuLayout.from_structure(self.menu_structure_raw)
        return self.layout

    async def ambilight_state(self) -> AmbilightState:
        """Read style, brightness and saturation in a single request."""
        lay = self.layout
        values = _menu_values(await self.menu_current(lay.state_nodes))
        raw_active = (values.get(lay.style.id) or {}).get("activenode_id")
        active = raw_active if isinstance(raw_active, int) else None
        style = None
        if active is not None and active in [n.id for n in lay.categories]:
            item = (values.get(active) or {}).get("selected_item")
            style = lay.style_for(active, item)
            if (
                style is None
                and len([s for s in lay.styles if s.category == active]) == 1
            ):
                style = next(s for s in lay.styles if s.category == active)
        return m.AmbilightState(
            on=active is not None and active != lay.off,
            style=style,
            brightness=(values.get(lay.brightness.id) or {}).get("value")
            if lay.brightness
            else None,
            saturation=(values.get(lay.saturation.id) or {}).get("value")
            if lay.saturation
            else None,
        )

    async def ambilight_off(self) -> None:
        """Switch Ambilight off (style node -> off)."""
        lay = self.layout
        await self.menu_update(lay.style.id, lay.style.sid, {"activenode_id": lay.off})

    async def set_ambilight_style(
        self, key: str, current: AmbilightState | None = None
    ) -> None:
        """Activate a style.

        ``current`` (from ambilight_state) avoids redundant writes; the TV
        ignores re-selecting the active item anyway.
        """
        lay = self.layout
        style = lay.style_by_key(key)
        cur_cat = (
            current.style.category if current and current.on and current.style else None
        )
        cur_item = current.style.item if current and current.style else None
        if cur_cat != style.category:
            await self.menu_update(
                lay.style.id, lay.style.sid, {"activenode_id": style.category}
            )
        # a list with a single entry (fixed colour) always has it selected
        single = len([s for s in lay.styles if s.category == style.category]) == 1
        if not single and cur_item != style.item:
            await self.menu_update(
                style.category, style.category_sid, {"selected_item": style.item}
            )

    async def set_ambilight_brightness(self, value: int) -> None:
        """Menu brightness (0..10 on the 65PQS8651) - works for all styles."""
        b = self.layout.brightness
        if b is None:
            raise TitanError("this TV has no Ambilight brightness node")
        await self.menu_update(
            b.id, b.sid, {"value": max(b.min, min(b.max, int(value)))}
        )

    async def set_ambilight_saturation(self, value: int) -> None:
        """Set the saturation of the active style."""
        sat = self.layout.saturation
        if sat is None:
            raise TitanError("this TV has no Ambilight saturation node")
        await self.menu_update(
            sat.id, sat.sid, {"value": max(sat.min, min(sat.max, int(value)))}
        )

    async def set_ambilight_colour(
        self,
        hue: int,
        saturation: int,
        brightness: int = 255,
        current: AmbilightState | None = None,
    ) -> None:
        """Set a fixed colour, HSB each 0..255 (hue 0 = red, 85 = green, 170 = blue).

        Switches to the fixed-colour style first unless ``current`` says it
        is already active. Note: after standby the TV shows its menu colour
        again, the lounge colour has to be re-sent.
        """
        fixed = self.layout.fixed_colour
        if fixed is None:
            raise TitanError("this TV has no fixed-colour Ambilight style")
        if not (current and current.on and current.style == fixed):
            await self.set_ambilight_style(fixed.key, current)

        def clamp(v: float) -> int:
            return max(0, min(255, int(v)))

        await self.post(
            "ambilight/lounge",
            {
                "color": {
                    "hue": clamp(hue),
                    "saturation": clamp(saturation),
                    "brightness": clamp(brightness),
                },
                "colordelta": {"hue": 0, "saturation": 0, "brightness": 0},
                "speed": 0,
                "mode": "Default",
            },
        )

    async def volume(self) -> Volume:
        """Return the volume."""
        d = await self.get("audio/volume")
        return m.Volume(
            current=d["current"],
            muted=d["muted"],
            min=d.get("min", 0),
            max=d.get("max", 60),
        )

    async def set_volume(self, current: int, muted: bool = False) -> None:
        """Set the volume (the muted flag is ignored by the TV)."""
        await self.post("audio/volume", {"muted": muted, "current": int(current)})

    async def set_muted(self, muted: bool, current: Volume | None = None) -> None:
        """Mute or unmute.

        Where ``audio/volume`` ignores the ``muted`` flag (quirk), this toggles
        with the Mute key, and only if the state differs.
        """
        if current is None:
            current = await self.volume()
        if current.muted == muted:
            return
        if self.quirks.mute_flag_ignored:
            await self.send_key("Mute")
        else:
            await self.post(
                "audio/volume", {"muted": muted, "current": current.current}
            )

    async def notify_change(
        self, state: dict[str, Any] | None = None, timeout: float = 30.0
    ) -> dict[str, Any] | None:
        """Long-poll ``notifychange``.

        Returns as soon as the TV's state differs from ``state`` (pass the
        previous result; ``{}`` returns the full state immediately). Returns
        None if nothing changed within ``timeout``.

        WARNING - not for continuous use on Titan OS: a long-poll that the
        client abandons (timeout) apparently stays open on the TV. They pile
        up until the TV only answers 503 (2026-11-24); a power cycle clears
        it. Notifications also arrived only sporadically. The HA integration
        therefore polls instead. Kept for experiments.

        Runs outside the request lock, and its read timeout is the normal
        "no change" case, so it never starts a cooldown.
        """
        if time.monotonic() < self._cooldown_until:
            raise TitanCooldownError("notifychange: cooldown active")
        try:
            resp = await self._client.post(
                self.base_url + "notifychange",
                json={"notification": state or {}},
                auth=self._auth or httpx.USE_CLIENT_DEFAULT,
                timeout=httpx.Timeout(timeout + 5, connect=CONNECT_TIMEOUT),
            )
        except httpx.ReadTimeout:
            return None
        except (httpx.ConnectError, httpx.ConnectTimeout) as err:
            raise TitanUnreachableError(f"notifychange: {err!r}") from err
        except (httpx.TimeoutException, httpx.TransportError) as err:
            # TV closing a lingering connection is not unusual
            raise TitanConnectionError(f"notifychange: {err!r}") from err
        if resp.status_code == 401:
            raise TitanAuthError("notifychange: 401 Unauthorized")
        if resp.status_code >= 400:
            raise TitanError(f"notifychange: HTTP {resp.status_code}")
        if not resp.content.strip():
            return {}
        try:
            data = resp.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def network_devices(self) -> list[dict[str, Any]]:
        """Return the network interfaces with MAC and Wake-on-LAN state."""
        data = await self.get("network/devices")
        return data if isinstance(data, list) else []

    async def wol_mac(self) -> str | None:
        """MAC of the interface with Wake-on-LAN enabled (Ethernet preferred)."""
        devices = await self.network_devices()
        devices.sort(key=lambda d: d.get("type") != "Ethernet")
        for dev in devices:
            if dev.get("mac") and str(dev.get("wake-on-lan", "")).lower() == "enabled":
                return str(dev["mac"])
        return next(
            (str(d["mac"]) for d in devices if d.get("mac") and d.get("ip")), None
        )

    async def send_key(self, key: str) -> None:
        """Send a remote control key."""
        await self.post("input/key", {"key": key})

    async def send_channel_number(self, number: str | int) -> None:
        """Type a channel number with the digit keys.

        The TV switches after its own entry timeout. Keys are throttled by
        ``key_interval``.
        """
        digits = str(number).strip()
        if not digits.isdigit() or len(digits) > 4:
            raise ValueError(f"invalid channel number: {number!r}")
        for d in digits:
            await self.send_key(f"Digit{d}")

    async def standby(self) -> None:
        """Put the TV into standby."""
        await self.send_key("Standby")


def _encode_body(body: Any) -> tuple[bytes | None, dict[str, str]]:
    """JSON-encode a request body (compact, as the TV expects)."""
    if body is None:
        return None, {}
    content = json.dumps(body, separators=(",", ":")).encode()
    return content, {"Content-Type": "application/json"}


def _decode_response(resp: httpx.Response, method: str, path: str) -> Any:
    """Map HTTP errors to exceptions; return JSON, text or None."""
    if resp.status_code == 401:
        raise TitanAuthError(f"{method} {path}: 401 Unauthorized")
    if resp.status_code >= 400:
        raise TitanError(f"{method} {path}: HTTP {resp.status_code} {resp.text[:200]}")
    if not resp.content.strip():
        return None
    try:
        return resp.json()
    except ValueError:
        return resp.text


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _request_kind(method: str, path: str) -> str:
    """Read / key / write - writes are spaced much further apart."""
    if method.upper() != "POST" or path in READ_POSTS:
        return "read"
    if path == "input/key":
        return "key"
    return "write"


def _menu_values(response: Any) -> dict[int, dict[str, Any]]:
    """Map Nodeid -> data from a menuitems/settings/current response."""
    out: dict[int, dict[str, Any]] = {}

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            if isinstance(o.get("Nodeid"), int):
                out[o["Nodeid"]] = o.get("data") or {}
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(response)
    return out
