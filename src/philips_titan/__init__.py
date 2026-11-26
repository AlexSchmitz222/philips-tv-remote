"""Async client for Philips TVs running Titan OS (JointSpace API v6)."""

from .client import (
    TitanAuthError,
    TitanConnectionError,
    TitanCooldownError,
    TitanError,
    TitanTV,
    TitanUnreachableError,
    TitanUnsafeRequestError,
)
from .layout import MenuLayout
from .models import KEYS, AmbilightState, AmbilightStyle, Volume
from .pairing import PairingSession, pair_grant, pair_request
from .quirks import TITAN_DEFAULT, Quirks, quirks_for

__all__ = [
    "KEYS",
    "TITAN_DEFAULT",
    "AmbilightState",
    "AmbilightStyle",
    "MenuLayout",
    "PairingSession",
    "Quirks",
    "TitanAuthError",
    "TitanConnectionError",
    "TitanCooldownError",
    "TitanError",
    "TitanTV",
    "TitanUnreachableError",
    "TitanUnsafeRequestError",
    "Volume",
    "pair_grant",
    "pair_request",
    "quirks_for",
]
