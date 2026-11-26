"""Per-model behaviour that cannot be read from the API ("quirks").

Everything the TV reports itself (menu nodes, styles, slider ranges) is
detected at runtime, see ``layout.MenuLayout``. This module only holds what
had to be found out by testing a device. Models are matched by their chassis
(decrypted ``model`` field of GET /system, e.g. ``TPN266E``).

Unknown models get ``TITAN_DEFAULT``: the most cautious behaviour known so
far. A new entry should be backed by tests on that model (see docs/api.md).
Only properties that the code actually uses belong here.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Quirks:
    """Behaviour of a TV model that cannot be detected from the API."""

    name: str
    # (method, path) -> reason; refused by the client before anything is sent
    unsafe_requests: Mapping[tuple[str, str], str] = field(default_factory=dict)
    # minimum spacing in seconds: any request / setting writes / remote keys
    min_interval: float = 0.5
    write_interval: float = 1.5
    key_interval: float = 1.0
    # audio/volume accepts but ignores "muted": mute by toggling the Mute key
    mute_flag_ignored: bool = True


TITAN_DEFAULT = Quirks(
    name="Titan OS (default, cautious)",
    unsafe_requests={
        (
            "GET",
            "ambilight/lounge",
        ): "hangs the API, the TV reboots (65PQS8651, 2026-11-24)",
    },
)

# Chassis -> quirks. Values for TPN266E come from the tests in docs/api.md:
# reads fine at 4/s, writes 1.5 s apart (one 1.2 s outlier at 1.0 s), keys at
# 1 s, the muted flag of audio/volume is ignored, GET ambilight/lounge hangs.
MODELS: dict[str, Quirks] = {
    "TPN266E": replace(TITAN_DEFAULT, name="TPN266E (65PQS8651, fw 066.002.126.131)"),
}


def quirks_for(chassis: str | None) -> Quirks:
    """Return the quirks for a chassis, or the cautious default."""
    if chassis and (quirks := MODELS.get(chassis.strip().upper())):
        return quirks
    return TITAN_DEFAULT
