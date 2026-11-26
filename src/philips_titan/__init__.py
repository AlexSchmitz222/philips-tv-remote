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

__all__ = [
    "KEYS",
    "AmbilightState",
    "AmbilightStyle",
    "MenuLayout",
    "PairingSession",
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
]
