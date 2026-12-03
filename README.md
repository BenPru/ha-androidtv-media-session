# Android TV MediaSession for Home Assistant

Read the current title, original episode subtitle, **total duration** and playback
position from an Android TV's full MediaSession metadata over your **existing
Android Debug Bridge integration**. The HACS integration requires no TV app,
root, MQTT broker, Java installation on Home Assistant, or second ADB connection.
The separate optional local satellite package includes a small EPG-reader APK.

**Early release.** Live-tested on one TCL Android 12 TV: Disney+ provides title
and duration; Netflix and Prime Video provide playback state and position
**but no title or duration in MediaSession**. Prime content IDs can optionally
be resolved against Amazon.de for the exact catalog title, runtime and cover.
Hidden Android Binder interfaces can differ
between firmware versions; errors are surfaced as unavailable entities, not
invented or stale media data.

## Release 0.2.0: two separate installation paths

This release publishes both the HACS integration and the separately developed,
live-tested [local YAML package](local_package/README.md). They are **alternatives**,
not two layers to enable for the same TV.

| Feature | HACS integration | Local YAML package |
| --- | --- | --- |
| Disney+ metadata and progress | Yes | Yes |
| Opt-in exact-ID Prime metadata and cover | Yes | Yes |
| TVmaze series covers | Opt-in | External lookups enabled by installing the example |
| Disney film posters via Wikipedia | Not yet | Yes |
| TCL satellite EPG, programme images and channel logos | Not yet | Yes, with the supplied EPG helper APK |
| Satellite channel/volume controls without pause | Not yet | Yes |
| Power-sensor standby detection, reconnect and wake fallback | Not yet | Yes, after configuring the placeholders |
| TV timer notifications and notification-app startup | Not included | Optional example, using Notifications for Android TV |
| Satellite advertising timer with channel/mute restoration | Not included | Optional seven-minute timer and dialog button |
| Artwork click opens programme information | Not yet | Matching detail page or sender/title search |

The local package is an anonymized deployment template, **not an automatic HACS
migration**. Its entities, host, MAC and config-entry IDs must be configured before
use. No production configuration, credentials, signing keys, databases or images
from the tested installation are included. The local package and helper APK are
also attached to the GitHub release.

## What it adds

- One **native media player** with title, original subtitle, season/episode,
  position, duration, and optional cover.
- **Now playing** text, for example `Disney+: Example Show`.
- **Remaining time** in seconds, frozen during pause.
- **Estimated end time**, unavailable while paused or when duration is unknown.
- A live **elapsed-position display** in the more-info dialog when total duration
  is unknown, for example `Position: 12:34 (total duration unknown)`. It advances
  while playing, freezes while paused, and does not invent a total or percentage.
- Immediate refresh on relevant source entity changes and after playback commands,
  plus a 5-second safety poll (configurable from 2 to 60 seconds).
- Native playback/power/volume controls delegated to the existing integrations.
- An automatically, **globally** registered more-info dialog adapter that preserves
  the exact subtitle, e.g. `S2:F11 Episode 11`, instead of HA's generated
  `Example Show S2E11`. It also works when opening an entity outside a dashboard.

The original entities remain unchanged. No Home Assistant core files are patched.

## Verified app compatibility

These observations apply to the tested TV and installed app versions, not every
Android TV or future app release.

| App | State / position | Title / episode | Duration / remaining | Controls |
| --- | --- | --- | --- | --- |
| Disney+ | Verified | Verified | Verified | Verified |
| Netflix | Verified | Not published | Not published | Play / pause verified |
| Prime Video | Verified | Verified via optional exact-ID lookup | Verified via catalog lookup | Not tested |

During actual Netflix movie playback, the full Binder metadata object,
session extras, playback-state extras, media-session queue and launch
PendingIntent were all absent. No stable content ID was available through those
interfaces. Pausing did not make metadata appear. The
local Watch Next database and Cast receiver supplied no alternative metadata,
and the native Netflix Gibbon overlay exposed no accessible text even while
paused. Screenshot capture also returned no usable image in this setup.

Netflix therefore currently shows its app name, playback state and position.
Title, cover, total duration, remaining time and estimated end stay unknown.
This is not a Home Assistant loading error. The integration does not fill the
gap with the previous app's title or a guessed runtime from a search result.

A subsequent 120-second, read-only logcat capture started before loading another
Netflix title also yielded no title or content ID. The Netflix process did not
restart during that test. This is a result for the tested release build, not a
claim that every possible Netflix build or interface behaves identically.

Prime Video was checked during actual movie playback after pre-roll advertising.
Its `DISPLAY_TITLE` remained empty and standard `DURATION` was `-1`. A complete
field inventory also found Amazon's session extra `com.amazon.media.MEDIA_LENGTH`,
but that too was `-1`. The session provides a stable media ID and an advancing
position, not a usable title or runtime. Accessible local program records and the
visible UI hierarchy supplied no alternative metadata. However, the published
`amzn1.dv.gti` media ID resolves to an Amazon detail page. With optional Prime
lookup enabled, the integration reads the catalog record whose `catalogId`
**exactly matches** that ID, including runtime in seconds and artwork. Live
MediaSession values always take priority over catalog values.

The public Amazon page sometimes returns HTTP 503. Successful results are cached
for seven days; errors are logged, exposed as `prime_lookup_status: error` and
retried no more often than every five minutes. Requests run independently of ADB
polling. Changing content or apps immediately invalidates the previous result.
While lookup is unavailable, elapsed position remains usable without a fake total.
Catalog runtime excludes advertisements; estimated end time cannot predict future
ad breaks. The source URL is exposed as `media_metadata_source`.

## Requirements

1. Home Assistant **2026.11.1 or later** (runtime-tested with **2026.11.1**).
2. The built-in **Android Debug Bridge** integration already connected and
   authorized on the TV.
3. The built-in **Android TV Remote** integration, including its `remote` entity.
4. An Android TV that permits the shell user to read MediaSessions through
   `app_process`. Android 12 is the only version live-tested so far.

ADB grants powerful access to a TV. Enable it only on a trusted network; never
expose its port to the internet.

## Install through HACS

[Add custom repository](https://my.home-assistant.io/redirect/hacs_repository/?owner=BenPru&repository=ha-androidtv-media-session&category=integration)

1. HACS > menu > **Custom repositories**.
2. Add `https://github.com/BenPru/ha-androidtv-media-session`, category **Integration**.
3. Download **Android TV MediaSession**, then restart Home Assistant.
4. Settings > Devices & services > Add integration > **Android TV MediaSession**.
5. Select the existing **ADB media player** and **Android TV Remote remote entity**.
   Optionally choose a different media player as the volume source.
6. Leave **External TVmaze covers** disabled for LAN-only operation, or explicitly
   enable it to send series titles to TVmaze.
7. Optionally enable **Resolve Prime content IDs on Amazon.de**. This sends only
   the currently reported Prime content ID to Amazon.de and retrieves public
   catalog metadata without login credentials or account cookies.

This is a **HACS custom repository**, not a claim of inclusion in the default HACS
catalog. For manual installation, copy `custom_components/androidtv_media_session`
into your HA configuration's `custom_components` folder and restart.

Options allow changing the polling interval, Prime lookup and cover consent. Rename the device
or entities through Home Assistant. To select different source entities, remove
and re-add this integration; do not remove your existing TV integrations.

## Covers and privacy

External covers are **off by default**. When enabled:

- The current title is sent to `api.tvmaze.com`; images come from
  `static.tvmaze.com`. Viewing history is not uploaded in bulk.
- Only exact normalized title matches are accepted; a unique matching platform
  is preferred. Ambiguous results are not guessed.
- Search results, including misses, are cached locally for 24 hours (128 entries).
  Home Assistant's media image proxy handles image caching.
- Lookup runs independently of playback polling; a slow service cannot hold up
  position or pause updates. Failures are logged and exposed in `cover_status`.
- TVmaze is series-focused: movie artwork and season-specific artwork are not
  guaranteed. The dialog links to the source as `Cover: TVmaze`.

Prime lookup is a separate **off-by-default** external option. It fetches the
public German Amazon catalog (`www.amazon.de`) and its artwork
(`m.media-amazon.com`), even if TVmaze covers are disabled. Regional titles or
availability can differ outside Germany. It requires no Amazon login.

All playback metadata otherwise stays on your LAN. There is no telemetry.
No native artwork is extracted by the current Android helper.

## History / Recorder

These are ordinary HA entities and are recorded by default. **This integration
does not override your Recorder filters.** If you use an explicit include list,
add the actual entity IDs shown in your instance, for example:

```yaml
recorder:
  include:
    entities:
      - media_player.living_room_tv
      - sensor.living_room_tv_now_playing
```

Merge those entries into your existing Recorder configuration; do not add a
second `recorder:` block. Recorder filter changes require a restart. Playback
position attributes can create frequent history rows; choose retention
appropriate for your database. Remaining/end-time sensors need not be recorded.

## Why not just `dumpsys media_session`?

Android's text dump prints a shortened metadata description and can omit
`android.media.metadata.DURATION` even though the app publishes it.

The small bundled DEX helper calls the MediaSession Binder interfaces as Android's
shell user and reads the actual `MediaMetadata` object. It selects the foreground
app's session, extrapolates position using Android's monotonic clock, and returns
a JSON snapshot. The helper is copied on demand into `/data/local/tmp` under a
content-hashed filename; it is **not an APK**, has no background service and
requires no installed JDK. After a TV cleanup it is deployed again automatically.
Removing the integration leaves only that inert temporary file on the TV.

## Related projects / prior art

- [Android TV HA Bridge](https://github.com/CyborgFingers/android-tv-ha-bridge):
  HACS integration and local push through an additional TV app.
- [MediaSession2MQTT](https://github.com/cbeyls/MediaSession2MQTT):
  TV app, MediaSession push and MQTT discovery.
- [NVIDIA Shield](https://github.com/ltomes/ha-nvidia-shield):
  ADB tracking, Jellyfin metadata and Shield-specific features. Its general
  `dumpsys` parser does not expose total duration.
- [TCL NXTFRAME](https://github.com/pwca101/tcl_homeassistant):
  extensive model-specific controls; documents the duration/artwork limitations
  of Android's media-session text dump.
- [Integration Blueprint](https://github.com/ludeeus/integration_blueprint):
  a general custom-integration project skeleton, not a MediaSession solution.

This project is independently implemented; it does not bundle those projects.

## Development and validation

```sh
python -m venv .venv
.venv/bin/pip install -r requirements_dev.txt
.venv/bin/ruff check .
.venv/bin/ruff format --check .
docker run --rm -v "$PWD:/work" -w /work --entrypoint python \
  ghcr.io/home-assistant/home-assistant:2026.11.1 \
  -m unittest discover -s tests -v
```

The test suite uses real HA services, coordinators, entities and template-free
timing logic with synthetic ADB responses. It never connects to a real TV.
CI also runs hassfest and HACS validation. Live app/firmware coverage is narrower
than unit-test coverage; please include app and Android versions in bug reports,
without tokens, ADB keys, full private diagnostics or viewing history.

The Java helper source is included alongside the DEX. Build instructions are in
[`helper/README.md`](custom_components/androidtv_media_session/helper/README.md).

## License

MIT. Android TV, Home Assistant and streaming service names are trademarks of
their respective owners. This is an unofficial community integration.
