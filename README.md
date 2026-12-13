# Philips TV (Titan OS) – Home Assistant integration

*English · [Deutsch](README.de.md)*

Local control of Philips TVs running **Titan OS**: Ambilight (styles, fixed colour, brightness,
saturation), power, volume, remote keys and the current input. Everything stays on your local network;
no cloud.

The official `philips_js` integration is built for Android TVs. On Titan OS, its Ambilight control made the
TV used for this project crash. This integration only uses requests that were tested on the device
(see [docs/api.md](docs/api.md)), keeps minimum gaps between requests and refuses requests that are known
to hang the TV.

## Supported devices
- **Tested:** Philips **65PQS8651/12**, firmware 066.002.126.131, JointSpace API 6.1.
- **Should work:** other Philips TVs with Titan OS and JointSpace 6 with PIN pairing. The Ambilight menu
  nodes are read from the TV at start-up; menu names with and without the `MLM_PHM_KEY_` prefix are
  recognised. Reports for other models are welcome.
- **Not supported:** Philips Android/Google TV (use `philips_js`) and older Saphi models.

## Features
| Entity | What it does |
|---|---|
| `light.…_ambilight` | On/off, effects (Video: AI/Standard/Sports/Cinema/Game, Audio: Lumina/Party/Rhythm, Fixed colour), colour (fixed colour), brightness (stored per style) |
| `media_player.…` | On (Wake-on-LAN), standby, volume set/step, mute, play/pause, channel numbers, `source` |
| `number.…_volume` | Volume in the TV's own steps (0–60); disabled by default |
| `number.…_ambilight_saturation` | Ambilight saturation −2 … +2; configuration entity, disabled by default |
| `sensor.…_input` | Current input: home screen/web apps, satellite, TV, HDMI/extension, other app |
| `remote.…_remote` | Send remote keys, on/off |
| Diagnostics | Device → *Download diagnostics* (credentials, MAC, IP and serial number redacted) |

### Actions
The integration adds no actions of its own; it uses Home Assistant's standard actions:
- **Send keys:** `remote.send_command`, e.g. `command: ["Home", "CursorDown", "Confirm"]`, optionally
  `num_repeats` and `delay_secs`. Only known keys are accepted (e.g. `Standby`, `VolumeUp`, `Mute`,
  `CursorUp/Down/Left/Right`, `Confirm`, `Back`, `Home`, `Source`, `WatchTV`, `ChannelStepUp/Down`,
  `Digit0`–`Digit9`, `Play`, `Pause`, `PlayPause`, `Stop`, `Next`, `Previous`, `FastForward`, `Rewind`,
  colour keys). Unknown keys are rejected.
- **Select a channel:** `media_player.play_media` with `media_content_type: channel`,
  `media_content_id: "12"`.
- **Ambilight:** `light.turn_on` with `effect`, `hs_color` and/or `brightness`.

## Installation
Requires **Home Assistant 2026.10** or later (tested with 2026.10.4). Older versions: stay on 0.2.0.

**HACS:**
1. HACS → ⋮ → *Custom repositories* → `https://github.com/AlexSchmitz222/philips-tv-remote`,
   type **Integration**.
2. Search for *Philips TV (Titan OS)* → Download → restart Home Assistant.

**Manually:** copy `custom_components/philips_titan` to `/config/custom_components/` (e.g. with the Samba
or SSH add-on) and restart Home Assistant.

## Setup
The TV is usually **discovered automatically** (zeroconf). Otherwise: Settings → Devices & services →
Add integration → **Philips TV (Titan OS)**. The TV has to be **on**.

| Field | Meaning |
|---|---|
| Host | IP address or host name of the TV |
| MAC address (optional) | For switching on via Wake-on-LAN. Detected automatically: from the ARP cache, otherwise from the TV (`network/devices`) |
| PIN | Shown on the TV after the first step |

If the IP address changed: integration → ⋮ → **Reconfigure**. If the TV drops the pairing, Home Assistant
asks you to pair again.

**Important:** disable other integrations that poll the same TV (`philips_js`, `ha-philips-titanos`).
Parallel polling adds load.

### Options
Integration → **Configure**:

| Option | Default | Meaning |
|---|---|---|
| Polling interval | 5 s | How often the state is read (2–300 s), three read requests per poll |
| Instant on/off and input changes via MQTT | off | Second pairing with the TV's MQTT service (port 8883). The TV shows a PIN and calls this the "Titan OS app". Afterwards standby and input changes appear immediately. Unticking discards the pairing |

## How data is updated
- **Polling:** every 5 s (configurable): Ambilight state (one menu read), volume and input.
- **After commands** Home Assistant shows the expected result right away; the next poll confirms it.
- **Protecting the TV:** at least 0.5 s between reads, 1.5 s between setting writes, 1 s between keys.
  Rapid commands (clicking, dragging the colour wheel or a slider) are coalesced. If the API stops
  answering, the integration backs off (30 s up to 5 min).
- **Optional MQTT push:** standby and input changes arrive immediately.
- **Standby:** the TV is unreachable on the network and shown as off; Ambilight, the sensor and the numbers
  are unavailable.

## Examples and use cases
**Blueprints** to import (Settings → Automations → Blueprints → Import blueprint):

| Blueprint | Effect |
|---|---|
| [Ambilight effect per input](blueprints/automation/philips_titan/ambilight_per_input.yaml) | e.g. HDMI → "Video: Game", home screen → "Fixed colour" |
| [Lights on when the TV turns off](blueprints/automation/philips_titan/lights_when_tv_off.yaml) | Turn on lights/a scene, optionally only after sunset |

Import URLs: `https://github.com/AlexSchmitz222/philips-tv-remote/blob/main/blueprints/automation/philips_titan/ambilight_per_input.yaml`
and `…/lights_when_tv_off.yaml`.

**Automation: audio Ambilight while music plays**
```yaml
triggers:
  - trigger: state
    entity_id: media_player.spotify   # adjust
    to: playing
actions:
  - action: light.turn_on
    target: { entity_id: light.65pqs8651_12_ambilight }
    data: { effect: "Audio: Rhythm" }
```

**Script: switch the TV on and tune to channel 5004**
```yaml
sequence:
  - action: media_player.turn_on
    target: { entity_id: media_player.65pqs8651_12 }
  - wait_template: "{{ is_state('media_player.65pqs8651_12', 'on') }}"
    timeout: "00:01:00"
  - action: media_player.play_media
    target: { entity_id: media_player.65pqs8651_12 }
    data: { media_content_type: channel, media_content_id: "5004" }
```

## Known limitations
- **Switching on:** in standby the TV is unreachable. It can only be woken via Wake-on-LAN from the same
  network, and only if its MAC address is known; otherwise Home Assistant shows a repair issue.
- **Playback:** the TV does not report a playback state; the media player only knows on/off. A set-top box
  on HDMI-CEC only receives play/pause, not stop/next/previous/fast-forward/rewind.
- **Input:** HDMI 1–4 cannot be told apart. Netflix, YouTube, AirPlay and media all report "other app".
- **Apps and sources:** listing and switching are blocked by Titan OS (403).
- **Ambilight colours:** the LED colours cannot be read (`ambilight/processed` returns only zeros), so the
  fixed colour is remembered and re-sent after standby.
- **Screen off** (`screenstate`): accepted by the TV but ignored.
- **Styles:** AI and Cinema both report "Natural" internally; they are told apart by the menu node.
- **Per style:** brightness and saturation are stored per style by the TV.
- **Blocked:** `GET ambilight/lounge` hangs the API and is refused by the library.

## Troubleshooting
| Problem | Solution |
|---|---|
| Setup: "Cannot connect" | Switch the TV on (in standby it is unreachable), check the IP |
| "Wrong PIN" | The TV now shows a new PIN; enter that one |
| "Not a Philips TV with Titan OS" | Android/Google TV models: use `philips_js` |
| TV does not react at all | The API hangs: unplug the TV briefly. The integration pauses by itself meanwhile |
| TV cannot be switched on | MAC address missing (repair issue) or Wake-on-LAN off on the TV; Home Assistant must be on the same network |
| Values lag behind | Lower the polling interval in the options, or enable the MQTT push |
| Bug report | Enable debug logging (integration → ⋮), download diagnostics and attach both |

## Removal
1. Settings → Devices & services → *Philips TV (Titan OS)* → ⋮ → **Delete**.
2. Installed via HACS: HACS → *Philips TV (Titan OS)* → ⋮ → **Remove**, then restart Home Assistant.
   Installed manually: delete `custom_components/philips_titan`.
3. The credentials are deleted with the entry. If the TV lists paired devices or apps in its settings, you
   can also remove the pairing there (not verified whether Titan OS offers this).

## Adding another TV model
What the TV reports itself (menu nodes, styles, slider ranges) is detected automatically. Behaviour that can
only be found by testing (requests that hang the API, request spacing, how muting works) is defined per chassis
in [`quirks.py`](src/philips_titan/quirks.py); unknown models get the most cautious settings known so far.

To report a model: download the diagnostics (they contain chassis, firmware, the detected menu layout and the
menu structure, but no credentials, MAC, IP or serial number) and attach them to an issue, together with what
works and what doesn't.

## Releases
Versions are listed in [CHANGELOG.md](CHANGELOG.md). To release:
1. Bump `version` in `custom_components/philips_titan/manifest.json` (and `pyproject.toml`), add a
   section to `CHANGELOG.md`, commit.
2. `git tag vX.Y.Z && git push && git push --tags`. The `release.yml` workflow checks that tag and manifest
   match and creates the GitHub release.

## Development
```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[mqtt]" pytest    # library + "titan" CLI
python3 -m venv .venv-ha && .venv-ha/bin/pip install -e ".[mqtt,dev]"
./scripts/bundle_lib.sh                                                 # copy the library into the integration
.venv-ha/bin/python -m pytest tests tests_ha --cov=custom_components/philips_titan --cov=src/philips_titan
.venv-ha/bin/mypy custom_components/philips_titan src/philips_titan     # strict
.venv-ha/bin/ruff check && .venv-ha/bin/ruff format --check           # HA core rules (ruff.toml)
TITAN_LIVE=1 .venv-ha/bin/python -m pytest -s tests_ha/test_live.py      # against the real TV
pre-commit install                                                      # optional: run the checks before each commit
```
The library lives in `src/philips_titan`; `custom_components/philips_titan/titan` is a copy that CI checks
against it. The Home Assistant quality scale status is in
[quality_scale.yaml](custom_components/philips_titan/quality_scale.yaml).

## License
Copyright (c) 2026 Alex Schmitz. Code: [PolyForm Noncommercial 1.0.0](LICENSE), free for non-commercial use
with credit. Documentation and images: [CC BY-NC 4.0](LICENSE-DATA). Neither is an OSI open-source licence.
Releases up to 0.2.0 were published under MIT.
Not affiliated with Philips/TP Vision or Titan OS. "Philips", "Ambilight" and
"Titan OS" are trademarks of their respective owners.
