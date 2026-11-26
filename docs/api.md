# JointSpace v6 on Titan OS – endpoint catalogue

Device: 65PQS8651/12, API 6.1.0, `https://<ip>:1926/6/`, digest authentication.
Status: **ok** = tested and works · **404** = does not exist · **DANGEROUS** = hangs the API.

## Safety rules
- Spacing (enforced by `TitanTV`): reads ≥ 0.5 s, setting writes ≥ 1.5 s, keys ≥ 1 s (see the load tests).
- After a timeout, send nothing else (client pause 30 s → 300 s).
- Probe unknown endpoints **one at a time**: `titan dump --only <path>`.
- Dangerous requests and the request spacing are per model in `quirks.py` (`unsafe_requests`, refused by the client before anything is sent).

## Reading (GET)
| Path | Status | Notes |
|---|---|---|
| `system` | ok | no auth; `featuring` includes `ambilight`, `matter`, `pairing_type: digest_auth_pairing` |
| `powerstate` | 404 | does not exist on Titan OS |
| `audio/volume` | ok | `{"muted","current","min":0,"max":60}`; follows the **physical remote** (set to 5 → GET reports 5, 2026-11-24) |
| `ambilight/power` | ok | `{"power":"On"}` |
| `ambilight/mode` | ok | `{"current":"internal"}` |
| `ambilight/topology` | ok | 1 layer, left 4 / top 9 / right 4 / bottom 0 = 17 zones |
| `ambilight/currentconfiguration` | ok | `styleName`, `menuSetting`, `stringValue`: the current style |
| `ambilight/supportedstyles` | ok | FOLLOW_AUDIO algorithms (9), FOLLOW_COLOR: MANUAL_HUE / AUTOMATIC_HUE |
| `ambilight/lounge` | **DANGEROUS** | GET → timeout, afterwards the API stopped answering (2026-11-24) |
| `ambilight/cached`, `/measured`, `/processed` | ok, but **always 0** | RGB per zone (`layer1.left/top/right`), 17 zones; only zeros in every style (Rhythm, Standard) on this firmware (2026-11-24). In the first dump these timed out because `lounge` had already hung the API |
| `ambilight/ambihue/power`, `huelamp/power` | 404 | no Ambilight+Hue |
| `activities/current` | ok, but useless | always `{"id":"skype"}`, whatever is on screen |
| `activities/tv` | ok | `channel`/`channelList` empty |
| `channeldb/tv` | ok | `{}` |
| `context` | ok | `level1` per view (2026-11-24): `NetTv` = home screen, Disney+, Prime Video · `WatchSatellite` = satellite · `WatchTv` = antenna and streaming channels · `WatchExtension` = HDMI 1–3, Titan Channels, Joyn · `NA` = Netflix, YouTube, AirPlay, screen mirroring, media, network. `level2`/`level3`/`data` always `NA` so far, plus `Recording` |
| `system/epgsource`, `input/textentry`, `input/pointer` | ok | `no_epg`; text entry / pointer status |
| `system/storage/status`, `menuitems/settings/version`, `channeldb/tv/favoriteLists/all` | 404 | |
| `applications`, `sources` | 403 | blocked even with scope read/write/control |
| `menuitems/settings/structure` | ok | contains **only** the Ambilight branch (picture node 2 is empty) |
| `screenstate` | ok, but stale | GET always says "Off" (even after POST On). `POST {"screenstate":"Off"/"On"}` → HTTP 200 but **no effect** (picture stayed on, observed 2026-11-25) |
| `network/devices` | ok | per interface `mac`, `ip`, `type`, **`wake-on-lan`** (Enabled/Disabled) → MAC for WoL without ARP |
| `channels`, `channels/current`, `sources/current` | 403 | |
| `recordings/list`, `activities/browser`, `HueLamp/power` | 404 | |

Second pass (2026-11-24 21:02) with the `lounge` GET blocked: all endpoints, no crash.
→ `GET ambilight/lounge` is very likely the trigger (the TV reboots by itself afterwards).
Third pass (2026-11-24 22:14, more endpoints one by one) and fourth (2026-11-24 23:57): no crash.

## Write load test (2026-11-25)
| Writes | Spacing | Result |
|---|---|---|
| Brightness (710), 15× | 1.5 s / 1.0 s | median 0.015 s, max 0.07 s |
| Style switch (320 → 322/323), 15× | 1.5 s / 1.0 s | median 0.024 s, max 0.07 s |
| Category (300: 320 ↔ 340) + lounge colour, 24× | 1.0 s | median 0.024 s, **one outlier of 1.2 s** |

→ 1.5 s between writes (previously 2 s). The crash at 0.5 s coincided with the `notifychange` loop that was
still running then; which of the two caused it is open.

Reads: 4 requests/s for 90 s (alternating menu state and volume) with no slowdown (2026-11-24,
`scripts/stress_poll.py`).

## Menu nodes (Ambilight branch)
| Node | string_id | Type | context | Current value |
|---|---|---|---|---|
| 300 | MAIN_AMBILIGHT_STYLE | PARENT | ambilight_style | `activenode_id` 320 |
| 310 | MAIN_AMBILIGHT_STYLE_OFF | PARENT | ambilight_off | (as `activenode_id` = Ambilight off) |
| 320 | MAIN_FOLLOW_VIDEO | LIST 321–325 | ambilight_follow_video | 322 |
| 330 | MAIN_FOLLOW_AUDIO | LIST 331–333 | ambilight_follow_audio | 331 |
| 340 | MAIN_FOLLOW_COLOUR | LIST 345 | ambilight_lounge_light | 345 |
| 360 | MAIN_FOLLOW_APP | PARENT | ambilight_follow_app | – |
| 400 | MAIN_LOUNGE_LIGHT | PARENT | ambilight_custom_colour | – |
| 500 | MAIN_AMBISLEEP (510–550) | PARENT | ambisleep | not controllable (`Controllable: false`) |
| 710 | PC_ID_BRIGH_L12 | SLIDER 0..10 | ambilight_brightness | 5 (writes take effect) |
| 720 | ID_AMB_SAT | SLIDER -2..2 | ambilight_saturation | 0 |
| 730 | DESC_ID_WALL_L151 | WALL_COLOR | – | – |
| 740 | ID_SWTH_L148 | LIST | ambilight_tv_switch_off | switch-off behaviour (both items have `enum_id` 1) |

## `notifychange` (long-poll)
Background (research 2026-11-24): according to the Homey app (PR lucasvdh/codes.lucasvdh.philips-jointspace#87)
the TV **never** answers a long-poll without changes but closes the connection after 60–120 s (once ~180 s);
a correct client keeps **one** request open and waits longer than the TV (`haphilipsjs`: 130 s).
`haphilipsjs` only uses `notifychange` if `/system` reports a `notifyChange` field; this TV does **not**.
Our client timeouts (12–45 s) were shorter → most likely stacked open requests → 503.

**Clean test after a power cycle (2026-11-24, 23:31–23:39)**: exactly one request, client timeout 200 s,
never abandoned, HA integration disabled, MQTT listened to in parallel:

| Step | Result |
|---|---|
| `{}` (baseline) | immediately (0.3 s), 10 keys |
| Idle | **HTTP 200 after exactly 120 s**, content unchanged (a real answer, not a reset) |
| Brightness 10 → 3 | answer **12 s** after the change, no changed keys |
| Volume 5 → 6 | no notification (answer only after 120 s) |
| Brightness → 10 | **no** notification (120 s) |
| Volume → 5 | no notification (120 s) |

Without stacked requests the service stays healthy (no 503), but it is **useless** for change notifications:
one of two Ambilight changes was reported, and only after 12 s; volume never. A client must wait longer than
120 s, otherwise requests pile up. MQTT reported nothing in the same time except `channels/state` on connect:
Ambilight and volume changes do not arrive there either.
→ **Conclusion:** polling is the right approach.

`POST notifychange {"notification": <last known state>}`: the TV answers as soon as something differs from the
state sent, otherwise the request stays open (read timeout on the client side).
- Empty notification `{}` → immediate answer with the full state: `context`, `powerstate` (404 via GET!),
  `activities/tv`, `screenstate`, `network/devices`, `channeldb/tv`, `system/epgsource`,
  `system/storage/status`, `input/textentry`, `input/pointer`.
- First observation (22:16): **change of a menu node** (brightness 710) → notification after 0.08 s. The clean
  test above shows that this is not reliable.
- **Volume** (`audio/volume`) → **no** notification.
- A subset as notification (e.g. only `audio/volume`, `powerstate`) stayed open without an answer.
- An open long-poll in parallel to normal requests caused no problems.
- **Unreliable:** from about 22:20, after an aborted HA live test, `notifychange` did not answer at all: neither
  `{}` (three tries, 45 s each) nor Ambilight changes during an open request (three tries), nor
  `menuitems/settings/version: 0`. The normal API stayed healthy. `philips_js` was not active; the explanation
  below (stacked, abandoned requests) fits.
- **After a power cycle (23:12):** baseline answered immediately, but only one of three changes was reported
  (the HA integration held its own long-polls in parallel). With the integration disabled (23:15): baseline
  unanswered, no notifications, then **HTTP 503**. The normal API stayed healthy.
- **Explanation (plausible, not proven):** a request abandoned by the client stays open on the TV. They pile up
  until the service only answers 503; a restart clears them.
- **Consequence:** the integration does **not** use `notifychange` (since 0.2.0). Experiments only, preferably
  followed by a power cycle.

## Other services on the device
| Port | Service | Notes |
|---|---|---|
| 1925 / 1926 | JointSpace HTTP / HTTPS | |
| 8008 / 8009 | **Google Cast** | `/setup/eureka_info`: name `PHILIPS_TV_65PQS8651/12`; usable with HA's Cast integration (state only for Cast playback) |
| 49153 | **UPnP/DLNA MediaRenderer** | AVTransport, RenderingControl, ConnectionManager (`/description.xml`) |
| 8883 | **Titan OS MQTT** | see below |
| 56789 / 56790 | **DIAL** | see below |
| 49152 | unknown | open, not examined |

mDNS/zeroconf announcements: `_philipstv_s_rpc._tcp.local.` (port 1926, instance `6_<model>`),
`_secure-mqtt._tcp.titanos.local.` (port 8883), `_googlecast._tcp`, `_airplay._tcp`, `_raop._tcp`.

## Titan OS MQTT (port 8883)
A separate service next to JointSpace: MQTT v5 over TLS (self-signed, connect by IP without verification).
Protocol as described by github.com/bedirhanyildirim/philips-titan-os-55pml9019-remote, verified here
(2026-11-24):
- **Without login:** connecting works; subscribing to `info` and `channels/state` → "Not authorized".
- **Pairing** (`scripts/mqtt_probe.py pair`): `pairing/start` `{"type":"mobile"}` → challenge + PIN on the TV
  (the TV calls it the "Titan OS app") → `pairing/finish` with `hex(HMAC-SHA256(PIN, challenge))` →
  user name/password. **Works** on the 65PQS8651/12.
- **With login:** `info`, `channels/state` and `state/power` can be subscribed (retained), `#` cannot.
- **`info`:** `mqttv_version` v2.12.0, `fw_version` 066.002.126.131, model, market DE, MAC addresses,
  `capabilities.rc.longpress`, `mqttv_topics`: `keyboard`, `rc`, `deeplink_v2`, `pairing/*`, `proxy_v2`,
  `settings`, `screenshot`, `screencast`, `screencast/keepalive`, `automation/set`.
  (The source describes `deeplink`/`proxy`; here they are called `_v2`.)
- **`channels/state`:** a real **push message**, immediately on every change: `{"state":"launcher"}` on the
  home screen, `{"state":"inactive"}` in an app or on a source; `channel` has always been `null` so far.
- **`settings`:** `{}` → code 10 "Invalid message format"; the field is called `method`. `get`, `GET`, `list`,
  `read`, `query`, `status`, `describe`, `info`, `options`, `get_all`, `set`, `update` → code 14 "Operation not
  implemented". The real names are in the app (`wowlan.get/set`, `tvname.set`, see below).
- Not examined: `automation/set`, `rc`, `deeplink_v2`, `screenshot`, `screencast`.

### From the "Titan OS Mobile" app (`tv.titanos.eos.mobile` 1.5.3, static analysis 2026-11-25)
Protocol findings only; no code was copied.
- **`state/power`** (subscribe, retained): `{"power": "on" | "standby" | "semi-standby" | "off"}`.
  Confirmed on the 65PQS8651: `{"power":"on"}`.
- **`channels/state`**: `{"state": "launcher" | "inactive", "channel": …}`; for Titan's own channels `channel`
  contains e.g. `playback_state` = `playing` / `paused` / `buffering` / `stopped`.
- **`channels/command`**: `{"action": "open" | "toggle_favourite", "channelId": …, "requestId": …}`.
- **`settings`**: `{"method": <name>, "params": {…}}`. The app only knows `wowlan.get`, `wowlan.set`
  (`params: {"enable": bool}`) and `tvname.set` (`params`: the new name). There are no Ambilight, picture or
  sound settings there.
- **`rc`**: keys as `key_code`; **`info`**, **`pairing/*`**, **`deeplink_v2`**, **`proxy_v2`** as above.

### From the "Philips TV Remote" app (`com.tpvision.philipstvapp2` 3.0.93)
Uses JointSpace like this project: menu nodes are found via `context` (`ambilight_style`,
`ambilight_follow_video`, `ambilight_lounge_light`, `ambilight_brightness`, `ambilight_saturation` …), same
endpoints. It sends the lounge colour with the key `colorDelta` (this project: `colordelta`, also works). The app
knows contexts like `ambilight_custom_left_color_set` (colour per side); this TV's menu does not offer them.

## DIAL (port 56789/56790)
Open. According to the source, without pairing: `POST http://<tv>:56789/apps/<Name>` (YouTube, Netflix,
AmazonInstantVideo …, some with an `Origin` header), device description `http://<tv>:56790/dd.xml`.
Not tested.

## `/system`, encrypted fields
AES-CBC with the first 16 bytes of the shared key; the first 16 bytes of the data are the IV; PKCS7
(like `haphilipsjs.cbc_decode`): `model` = TPN266E, `serialnumber` readable, `softwareversion` =
`-000.000.000.000` (placeholder).

## Writing (POST)
| Path | Status | Notes |
|---|---|---|
| `pair/request`, `pair/grant` | ok | signature = base64(HMAC-SHA1(shared_key, timestamp+pin)), field `auth_appId` |
| `menuitems/settings/update` | ok | `"version": 1` is **not** required: `{"values":[{"value":{"Nodeid":320,"data":{"selected_item":323}}}]}` (the form `ha-philipsjs` sends, without `string_id`) works as well (verified 2026-11-26). The original assumption "only with version 1" was wrong or no longer applies |
| `menuitems/settings/current` | ok | |
| `ambilight/lounge` | ok | fixed colour (HSB 0–255), only effective with the "fixed colour" style |
| `ambilight/currentconfiguration` | no effect | the TV immediately restores the menu value |
| `input/key` | ok | `{"key":"VolumeUp"}` → volume +1; empty answer |
| `audio/volume` | ok | `current` is applied, **`muted` is ignored** |
| `input/key` `Digit0`–`Digit9` | ok | channel selection without `Confirm`: "5004", "5005" with 1 s spacing → the TV switches (streaming, 2026-11-24). `activities/tv` stays empty; the channel cannot be read via the API |
| `input/key` media keys | partly | a set-top box (Spotify) on HDMI-CEC only receives `Play`/`Pause`/`PlayPause`; `Stop`, `Next`, `Previous`, `FastForward`, `Rewind` have no effect there (2026-11-24) |
| `input/key` `Mute` | ok | toggles; afterwards `GET audio/volume` reports `muted` |
| Menu 710 `data.value` | ok | brightness 0–10, **visible** effect (tested 2026-11-24). Stored **per style**: Standard 5, Cinema 10, fixed colour 5 → re-read after every style change |
| Menu 720 `data.value` | ok | saturation −2..2, read back; **visible** effect (−2 pale, +2 vivid; tested 2026-11-24). Also stored **per style** (AI −2, Cinema 0; 2026-11-26) |
| Menu 710 in style AI | quirk | after switching away from AI and back, the TV always reports brightness 4 for AI, even if 3 was set before (reproduced twice, 2026-11-26). Cinema stayed at 10 |
| Menu 740 | – | `menuitems/settings/current` returns **no** value for 740 |

## Styles ↔ names (from `GET ambilight/currentconfiguration`, 2026-11-24)
| Menu | string_id | styleName | menuSetting | stringValue |
|---|---|---|---|---|
| 310 | MAIN_AMBILIGHT_STYLE_OFF | – (empty answer) | – | `ambilight/power` = Off |
| 321 | MISC_AI | FOLLOW_VIDEO | NATURAL | Natural |
| 322 | …VIDEO_1_2K20 | FOLLOW_VIDEO | STANDARD | Standard |
| 323 | …VIDEO_3_2K20 | FOLLOW_VIDEO | SPORTS | Sports |
| 324 | MAIN_AMBILIGHT_CINEMA | FOLLOW_VIDEO | NATURAL | Natural |
| 325 | MAIN_AMBILIGHT_GAME_2K23 | FOLLOW_VIDEO | GAME | Game |
| 331 | …AUDIO_1_2K20 | FOLLOW_AUDIO | ENERGY_ADAPTIVE_BRIGHTNESS | Lumina |
| 332 | MAIN_FOLLOW_AUDIO_STYLE_3_2K23 | FOLLOW_AUDIO | PARTY | Party |
| 333 | …AUDIO_3_2K20 | FOLLOW_AUDIO | RANDOM_PIXEL_FLASH | Rhythm |
| 345 | MAIN_AMBILIGHT_FIXED_COLOUR | FOLLOW_COLOR | – | – |

AI (321) and Cinema (324) both report NATURAL, so `currentconfiguration` cannot tell them apart; which one is
active is only in menu node 320 (`selected_item`).

## Power / standby
- In standby the API does **not** answer at all (not even `/system`); "on" means "API reachable".
- **Switching off:** `POST input/key {"key":"Standby"}` works. Empty answer; the API is gone after ≤ 15 s
  (tested 2026-11-24).
- In standby the TV does not answer ping either; the router reports "No route to host".
- So switching on via the API is impossible. Wake-on-LAN has to come from the TV's **own** network segment; a
  host in a routed network cannot reach the TV. **Tested: WoL works** (LAN, magic packet to the broadcast
  address, ports 7 and 9).

## Open questions
- Does brightness (710) have a visible effect on audio styles and the fixed colour?
- Does MQTT `state/power` still report `standby` before the TV drops off the network?
- The expert path (`ambilight/mode` manual + `POST ambilight/cached`) used by `ha-philipsjs`: not tested on this
  model (crash risk).
- Matter (`featuring.matter`) as a second path.
