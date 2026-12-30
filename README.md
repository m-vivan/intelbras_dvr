<p align="center">
  <img src="custom_components/intelbras_dvr/brand/logo.png" width="128" alt="">
</p>

<h1 align="center">DVR Selfhost</h1>

<p align="center">
  Your Intelbras or Dahua DVR in Home Assistant: live channels and a timeline of<br>
  recordings, also for iCSee/XMEye and Tapo cameras with a memory card.
</p>

> Fork of [constantini-ha/dvr-selfhost](https://github.com/constantini-ha/dvr-selfhost),
> where most of this code comes from. Original MIT license preserved.

<p align="center">
  <a href="https://github.com/m-vivan/intelbras_dvr/releases"><img src="https://img.shields.io/github/v/release/m-vivan/intelbras_dvr?style=flat-square&color=41BDF5" alt="release"></a>
  <img src="https://img.shields.io/badge/Home_Assistant-2025.12+-41BDF5?style=flat-square" alt="Home Assistant">
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT">
</p>

<p align="center">
  <b>English</b> · <a href="README.pt-BR.md">Português</a> · <a href="README.es.md">Español</a>
</p>

> **Unofficial.** Intelbras® and Dahua® are registered trademarks of their owners.
> This is a community integration with no affiliation with, endorsement by, or
> support from Intelbras S.A. or Dahua Technology.

---

## What you get

```
  DVR ──┬── live      one camera entity per channel
        │             HTTP snapshot (digest) + RTSP stream
        │
        ├── recordings  timeline in the Cameras page, in the card and in Media
        │               downloaded over HTTP, converted to H.264 by Home Assistant
        │
        ├── events      motion, people, vehicles and alarms as binary sensors
        │
        └── itself      tracked by MAC, so a new IP is followed on its own

  iCSee/XMEye and Tapo ── recordings on the camera's memory card, same timeline
```

| | DVR | iCSee/XMEye | Tapo |
| --- | --- | --- | --- |
| Live | this integration | `icsee_ptz` | any integration |
| Recordings | converted to H.264 | as recorded, usually H.265 | as recorded |
| Marks on the timeline | people | motion | motion |
| Speeds | 2x, 4x, 8x | 2x, 4x | 2x, 4x |
| SD/HD | yes | no | no |
| Password | asked here | the one `icsee_ptz` has | TP-Link account, asked here |

## The Cameras page and the card

The integration adds a **Cameras** entry to the sidebar. It opens on one camera,
live, with the day's timeline under it; **Grid** shows every channel at once and
a tap on any of them opens that camera. Admins also get the credentials form and
an **Add to dashboard** button there.

The **SD/HD** button in the camera view switches live pictures to the DVR's main
stream and converts recordings at 1080 lines instead of 540, at any speed. The DVR
often sends it as H.265 at half width (1080N), so Home Assistant converts it to
H.264 at 1080 lines, the same shape as SD, which every browser plays. A camera always opens
in SD: the live conversion runs only after a tap on HD, uses about three quarters of
one processor core, and stops as soon as nobody watches (back to SD or the grid,
the app closed or sent to the background).

Pinch a camera to zoom in (up to 4x), drag to look around and double tap to go
back; with a mouse, ctrl + wheel, drag and double click.

The same view is a dashboard card. Pick **DVR Selfhost cameras** in the card
picker, or write it by hand:

```yaml
type: custom:intelbras-dvr-card
columns: 2            # optional
default_view: grid    # optional: grid (default) or timeline
title: Cameras        # optional
hide_title: true      # optional: drops the card's name; with a single camera, the whole bar
space_below: 60       # optional: pixels kept free under the card, for buttons in the same popup
entities:             # optional, default is every DVR channel
  - camera.dvr_canal_1
```

The sound button shows in the open camera when its picture carries audio; every camera
opens muted. The DVR's recordings are converted without sound.

The timeline works like the DVR's own app: drag the strip under the needle to go
back or forward and let go to watch from that moment. The recorded stretches are
painted on it. Change the scale (10 min, 1 h, 6 h, 24 h), pause, jump a minute,
pick another day, and press **Live** to return to the present. A recording can
run at 2x, 4x or 8x.

When a person passed is marked on the timeline too, and the two person buttons
jump to the visit before or after. The DVR finds the people by itself and Home
Assistant only asks it for the times, so this costs the Home Assistant machine
nothing. It works for the cameras that have smart detection of people turned on
in the DVR (Artificial intelligence, Smart detection), on the days recorded with it on.

DVR recordings are converted to H.264 by Home Assistant while you watch, so they
play in every browser and on the iPhone. That uses the processor of the machine
running Home Assistant for as long as a recording is playing.

The card also shows iCSee/XMEye cameras added with the `icsee_ptz` integration:
put one in `camera` and the timeline comes from the camera's own memory card,
with its motion marked. The address and password are the ones Home Assistant
already has. That video is not converted, so the browser has to play what the
camera records, usually H.265.

```yaml
type: custom:intelbras-dvr-card
camera: camera.icsee
```

Tapo cameras with a memory card work the same way. Keep them live in Home Assistant
through any integration, then add this one again and choose **Recordings of a Tapo
camera**. It asks for the TP-Link account password, which the camera demands for its
recordings, and "Third-Party Compatibility" has to be on in the Tapo app. Everything
stays on the local network. The card then needs `on_card`:

```yaml
type: custom:intelbras-dvr-card
camera: camera.tapo
on_card: true
```

A dashboard of `picture-glance` cards can have an HD/SD button, which switches its
cameras between two entities and remembers the choice in each browser. It is a badge
of a heading card. Every DVR channel has a light version for it, hidden by default:

```yaml
type: heading
heading: Cameras
badges:
  - type: custom:intelbras-dvr-quality-badge
    place: toolbar        # optional: in the bar at the top
    cameras:              # high quality: low quality
      camera.dvr_canal_1: camera.dvr_canal_1_leve
```

No other card library is needed. The page and the card speak English,
Portuguese and Spanish, following Home Assistant.

## Installation

Needs Home Assistant 2025.12 or newer; it is used and tested on 2026.12.

1. **HACS** (or Marketplace from 2026.11) → ⋮ → **Custom repositories**
2. URL `https://github.com/m-vivan/intelbras_dvr`, category *Integration*
3. Install, restart, then **Settings → Devices & services → Add integration → DVR Selfhost**

Manually: copy `custom_components/intelbras_dvr/` into your `config/custom_components/`.

## Adding the DVR

| Field | Default | What it is |
| --- | --- | --- |
| `host` | — | the DVR's IP, for example `172.16.0.12` |
| `username` | `admin` | DVR user |
| `password` | — | DVR password |
| `channels` | `4` | how many camera entities to create |
| `rtsp_port` | `554` | RTSP port |
| `rtsp_subtype` | `1` | live stream: `0` main, `1` substream |
| `http_port` | `80` | HTTP port |
| `event_codes` | `VideoMotion` | events that become binary sensors |
| `event_auto_off` | `60` | seconds until a sensor turns off by itself, `0` never |
| `track_by_mac` | `true` | follow the DVR when its IP changes |
| `scan_interval` | `300` | how often to check, in seconds |

Submitting calls `snapshot.cgi?channel=1` with digest auth; on HTTP 200 the
channels are created. All of it except the address and the login can be changed
later under **Configure**.

## Events

Each channel gets a binary sensor per code in `event_codes`: `VideoMotion`,
`SmartMotionHuman`, `SmartMotionVehicle`, `CrossLineDetection`,
`CrossRegionDetection`, `VideoLoss`, `VideoBlind` and `AlarmLocal`. The DVR pushes
them, so there is no polling. `VideoMotion` fires on any change in the picture; for
automations, `SmartMotionHuman` is usually the useful one, and it needs smart
detection turned on in the DVR.

## When the IP changes

Nothing to do. Every tick the integration reads the local ARP table, learns the
DVR's MAC the first time, and from then on looks the device up by that MAC —
which survives a lease change, unlike the address. When it moves, the entry is
updated, the integration reloads, and every `generic` camera entry pointing at
the old address is repointed at the new one. Cameras of other devices are left
alone.

This needs Home Assistant on the same L2 as the DVR, with `network_mode: host`
or on bare metal. A bridged container cannot see the host's ARP table.

## Changing credentials

```yaml
action: intelbras_dvr.apply_credentials
data:
  entry_id: <config_entry_id>   # optional when there is only one DVR
  host: 172.16.0.12
  username: admin
  password: new-password
```

Validates against the DVR, updates the entry and reloads in place — no restart.
The **Último resultado** sensor reports what happened: `OK:`, `FAIL:` or `AUTO:`.

## What to expect

- **Lockout.** These DVRs block the client IP for around 30 minutes after 3 to 5
  failed logins. The integration notices HTTP 401 and pauses stream retries for
  5 minutes rather than making the ban worse.
- **Playback sessions.** Entry-level units allow one or two at a time. If a video
  will not start, close the others.
- **HEVC.** The live main stream may be H.265, which Firefox plays poorly; the
  substream, used by default, is H.264. DVR recordings are converted, so the codec
  on disk does not matter; iCSee and Tapo ones are not.
- **Media panel.** The last 7 days, by hour, in 5-minute stretches. The timeline
  goes to any day still on the disk.
- **iCSee cameras.** They handle one thing at a time: opening a recording stops the
  live picture for a moment.

## Security and privacy

- **Local only.** The integration talks to the DVR and the cameras on your network
  and to nothing on the internet. Do not open their ports on the router.
- **Passwords** stay in Home Assistant's own configuration, which is not encrypted:
  treat its backups as secret. The DVR speaks plain HTTP and RTSP, so whoever can
  listen to your network can see the video.
- **A user just for this.** Create a DVR user for Home Assistant, with live view and
  playback only, instead of using `admin`.
- **Who sees it.** The Cameras page opens for every user of your Home Assistant, but
  live HD and recordings follow the permission each user has for the camera entity, in
  the Media panel too. By default Home Assistant gives every user all entities.
- **Who changes it.** Only administrators, and automations, can change the DVR's
  address and login.
- **Video links** carry a random key and need no login, as players demand. Each one
  stops working when the video is closed, or 5 minutes after it was last used.

Found a security problem? Please do not put the details in a public issue: open one
asking for a private contact.

## Tests

```
pip install pytest-homeassistant-custom-component
python -m pytest tests --asyncio-mode=auto
```

## License

[MIT](LICENSE).
