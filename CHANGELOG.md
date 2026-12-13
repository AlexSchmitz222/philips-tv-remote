# Changelog

## Unreleased

- Licence changed from MIT to PolyForm Noncommercial 1.0.0 (code) and CC BY-NC 4.0 (documentation,
  images); attribution, non-commercial. Releases up to 0.2.0 stay under MIT.
- **Per-model quirks** (`quirks.py`): request spacing, refused requests and how muting works are defined per
  chassis (entry `TPN266E` for the 65PQS8651); unknown models get the cautious defaults. Applied as soon as the
  chassis is known, also if the TV was off at setup.
- Diagnostics include the applied quirks, the detected menu layout and the menu structure, so reports for other
  models contain what is needed for a new entry.
- **Requires Home Assistant 2026.10** (tested version; Python 3.14). The code now follows the
  Home Assistant core lint and format rules (`ruff.toml`, taken from HA core): `probatio`
  instead of `voluptuous`, no `from __future__ import annotations`, docstrings everywhere.
  Users of older HA versions stay on 0.2.0.
- Library cleanup: removed the hard-coded menu constants (superseded by the detected `MenuLayout`)
  and the Ambilight colour readout (`ambilight/processed` only returns zeros on Titan OS).
- Docs: menu writes also work without `"version": 1` (re-tested); API notes reorganised.
- CI: lint with ruff; test artefacts (`.coverage`) no longer tracked.
- Documentation in English (`README.md`, `docs/api.md`); German README in `README.de.md`.
- Dependabot for GitHub Actions and pip; pre-commit hooks (ruff, mypy, library copy).

## 0.2.0

- **Home Assistant quality scale** (see `quality_scale.yaml`): zeroconf discovery, reconfigure flow,
  shared HA HTTP client, translated errors and icons, repair issue without MAC, strict typing,
  100 % test coverage of the integration; README covers installation, removal, options, examples,
  limitations and troubleshooting.
- **Other Titan models:** the Ambilight menu layout (node ids, string ids with or without the
  `MLM_PHM_KEY_` prefix, list items, slider ranges) is read from the TV once; unknown styles show
  up as effects. Falls back to the layout verified on the 65PQS8651/12.
- **Stability:** setting writes at least 1.5 s apart, remote keys 1 s, reads 0.5 s; rapid
  commands (clicking, dragging the colour wheel or sliders) are coalesced. The TV crashed
  when settings were written in quick succession.
- Polling interval configurable (default 5 s).
- Media player: play/pause (remote keys, forwarded via HDMI-CEC; stop/next/previous/
  fast-forward/rewind did not reach a set-top box and are only in `remote.send_command`),
  channel numbers via `media_player.play_media` with type `channel`, mute via the Mute key.
- New entities: input sensor (home / satellite / TV / HDMI / other app), volume in TV
  steps (0–60).
- Effects grouped by source: "Video: …", "Audio: …", "Fixed colour".
- No `notifychange` long-poll: abandoned long-polls pile up on the TV until it answers 503
  (an intermediate development version used it).
- MAC address from the TV (`network/devices`), model and serial in the device info.
- Diagnostics download (credentials, MAC, IP and serial redacted).
- Integration icon.
- Optional MQTT push (opt-in in the options, second PIN): instant standby and input changes via the
  TV's Titan OS MQTT service (`state/power`, `channels/state`).
- Blueprints: Ambilight effect per input, lights on when the TV turns off.
- Media player marked as assumed state, so HA shows separate play and pause buttons.

## 0.1.0

- First version: pairing, Ambilight light (styles, fixed colour, brightness per style),
  saturation, media player (Wake-on-LAN, standby, volume), remote.
