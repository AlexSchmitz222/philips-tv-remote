"""Coordinator - the only place that reads from the TV.

Polls every ``scan_interval`` (default 5 s): ambilight state, volume and
activity context. No ``notifychange`` long-poll: abandoned long-polls pile
up on the TV until the service answers 503 (see docs/api.md).
"""

from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_MAC, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MQTT_OFF_STATES,
    WAKE_REFRESH_DELAY,
)
from .titan import AmbilightState, TitanTV, Volume
from .titan.client import TitanAuthError, TitanError, TitanUnreachableError
from .titan.quirks import quirks_for
from .titan.system import system_info
from .titan.wol import wake


@dataclass
class TitanData:
    """State of the TV as seen by the coordinator."""

    on: bool
    ambilight: AmbilightState | None = None
    volume: Volume | None = None
    context: str | None = None  # context.level1, e.g. "WatchExtension"
    context_raw: dict[str, Any] | None = None  # full GET context answer


type TitanConfigEntry = ConfigEntry[TitanCoordinator]


class TitanCoordinator(DataUpdateCoordinator[TitanData]):
    """Polls the TV and holds its state."""

    config_entry: TitanConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: TitanConfigEntry, tv: TitanTV
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
            # refreshes after commands should show up right away
            request_refresh_debouncer=Debouncer(
                hass, LOGGER, cooldown=1.0, immediate=True
            ),
        )
        self.tv = tv
        # Fixed colour set via ambilight/lounge. It cannot be read back
        # (GET lounge crashes the TV), so it is remembered here.
        self.lounge_hs: tuple[float, float] | None = None
        # Style to restore when the light is switched on without arguments.
        self.last_style_key = "standard"
        self._context: str | None = None
        self.system_info: dict[str, str | None] = {}
        self._layout_loaded = False
        # optional MQTT push (see handle_push)
        self.mqtt_connected = False
        self._push_power: str | None = None

    async def _load_layout(self) -> None:
        """Detect the Ambilight menu layout once (one GET).

        Raises TitanUnreachableError when the TV is off; then it is retried on
        the next poll.
        """
        try:
            layout = await self.tv.load_menu_layout()
        except TitanUnreachableError:
            raise
        except TitanError as err:
            LOGGER.warning("Menu structure not readable, using default layout: %s", err)
        else:
            LOGGER.debug("Menu layout detected: %s styles", len(layout.styles))
        self._layout_loaded = True

    async def async_load_system_info(self) -> None:
        """Read model/serial (one unauthenticated GET) and apply the model's quirks."""
        try:
            self.system_info = system_info(await self.tv.system())
        except TitanError as err:
            LOGGER.debug("No system info (TV off?): %s", err)
            return
        quirks = quirks_for(self.system_info.get("model"))
        self.tv.apply_quirks(quirks)
        LOGGER.debug("Using quirks: %s", quirks.name)

    @property
    def push_says_off(self) -> bool:
        """Return True if MQTT reported standby.

        Trusted only while the connection is up: right after switching off,
        JointSpace still answers for a few seconds.
        """
        return self.mqtt_connected and self._push_power in MQTT_OFF_STATES

    @callback
    def handle_mqtt_connection(self, connected: bool) -> None:
        """Track the MQTT connection state."""
        if connected != self.mqtt_connected:
            # once per change, not on every reconnect attempt (log-when-unavailable)
            LOGGER.info("MQTT push %s", "connected" if connected else "disconnected")
        self.mqtt_connected = connected
        if not connected:
            self._push_power = None

    @callback
    def handle_push(self, topic: str, payload: dict[str, Any]) -> None:
        """Handle a push message from the TV (runs in the event loop).

        Never sends anything itself except a normal, debounced refresh.
        """
        if topic == "state/power":
            power = payload.get("power")
            self._push_power = power
            LOGGER.debug("MQTT state/power: %s", power)
            if power in MQTT_OFF_STATES:
                if self.data is None or self.data.on:
                    self.async_set_updated_data(TitanData(on=False))
            elif power == "on" and not (self.data and self.data.on):
                self.hass.async_create_task(self.async_request_refresh())
        elif topic == "channels/state" and self.data and self.data.on:
            # home screen <-> app/source: read the input right away
            self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> TitanData:
        if self.push_says_off:
            return TitanData(on=False)
        try:
            if not self._layout_loaded:
                await self._first_contact()
            ambilight = await self.tv.ambilight_state()
            volume = await self.tv.volume()
            context = await self.tv.get("context")
        except TitanUnreachableError:
            return TitanData(on=False)  # standby
        except TitanAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TitanError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        was_off = self.data is not None and not self.data.on
        if ambilight.on and ambilight.style:
            self.last_style_key = ambilight.style.key
            if was_off:
                await self._restore_lounge_colour(ambilight)
        raw = context if isinstance(context, dict) else None
        if raw and raw.get("level1"):
            self._context = raw["level1"]
        return TitanData(
            on=True,
            ambilight=ambilight,
            volume=volume,
            context=self._context,
            context_raw=raw,
        )

    async def _first_contact(self) -> None:
        """Detect the menu layout and, if still unknown, the model's quirks."""
        await self._load_layout()
        if not self.system_info:  # TV was off at setup
            await self.async_load_system_info()

    async def _restore_lounge_colour(self, ambilight: AmbilightState) -> None:
        """Re-send the fixed colour: after standby the TV shows its menu colour."""
        if ambilight.style != self.tv.layout.fixed_colour or not self.lounge_hs:
            return
        LOGGER.debug("TV is back on, re-sending lounge colour %s", self.lounge_hs)
        try:
            await self.send_lounge_colour(ambilight)
        except TitanError as err:
            LOGGER.warning("Could not restore lounge colour: %s", err)

    async def send_lounge_colour(self, current: AmbilightState | None) -> None:
        """Send the remembered fixed colour (switches to fixed colour if needed)."""
        h, s = self.lounge_hs or (0.0, 0.0)
        await self.tv.set_ambilight_colour(
            round(h * 255 / 360), round(s * 255 / 100), 255, current
        )

    @property
    def mac(self) -> str | None:
        """Return the MAC address used for Wake-on-LAN."""
        return self.config_entry.data.get(CONF_MAC)

    async def async_wake(self) -> None:
        """Wake-on-LAN (the API itself is unreachable in standby)."""
        if not self.mac:
            return
        await self.hass.async_add_executor_job(wake, self.mac)

        async def _refresh(_now: Any) -> None:
            await self.async_request_refresh()

        # cancelled on unload, so no timer outlives the config entry
        self.config_entry.async_on_unload(
            async_call_later(self.hass, WAKE_REFRESH_DELAY, _refresh)
        )

    async def async_standby(self) -> None:
        """Put the TV into standby and show it as off right away."""
        await self.tv.standby()
        # The API is gone right after this; reflect it without polling.
        self.async_set_updated_data(TitanData(on=False))

    def set_volume_optimistic(
        self, current: int | None = None, muted: bool | None = None
    ) -> None:
        """Show a volume change before the next poll confirms it."""
        if self.data and self.data.volume:
            vol = replace(
                self.data.volume,
                current=self.data.volume.current if current is None else current,
                muted=self.data.volume.muted if muted is None else muted,
            )
            self.async_set_updated_data(replace(self.data, volume=vol))

    def set_ambilight_optimistic(self, **changes: Any) -> None:
        """Reflect a command immediately; the next poll confirms it.

        Refreshes are debounced to protect the TV, so they may lag.
        """
        if self.data and self.data.ambilight:
            amb = replace(self.data.ambilight, **changes)
            if amb.on and amb.style:
                self.last_style_key = amb.style.key
            self.async_set_updated_data(replace(self.data, ambilight=amb))
