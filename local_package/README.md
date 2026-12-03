# Local Android TV package

This is the anonymized snapshot of the separately live-tested TCL deployment
published with release **0.2.0**. It is an **alternative to the HACS integration**,
not a drop-in update to that integration. It requires manual configuration.
The original deployment was tested on TCL Android 12 and HA 2026.11.1; the
anonymized templates have additional regression coverage.

## Included functionality

- Disney+ title, episode, duration, advancing progress and exact-film artwork.
- Prime exact-content-ID title, catalog duration and cover lookup.
- TCL satellite current channel/EPG, fixed programme end time and remaining time.
- Satellite channel next/previous, volume, and no misleading pause/stop control.
- ARD programme-image search with exact-title matching and channel-logo fallback.
- One native player, subtitle-preserving more-info dialog, now-playing,
  remaining-time and expected-end sensors.
- Standby/off detection, ADB/Remote reconnect, and a combined power button.
- Immediate source-app event refreshes; the safety poll does not cancel an
  in-flight event query.
- Optional TV off timer and modern `nfandroidtv.send_message` notifications.
- Optional seven-minute satellite advertising timer with a dialog button,
  countdown, early return, and restoration of the saved channel and mute state.
- Click or keyboard-activate the artwork to open programme information in a new
  tab, with sender/title search when no matching detail page is available.

**Netflix remains limited to playback state and position.** Title, cover and
duration were unavailable through the tested MediaSession, UI, screenshot and
title-load logcat routes. YouTube metadata has not been live-tested.

## Prerequisites and installation

1. Configure and authorize HA's built-in Android Debug Bridge and Android TV
   Remote integrations. Confirm their controls work before adding this package.
2. Do not simultaneously enable the HACS integration for the same TV. If moving
   from it, disable its config entry first; do not delete the original TV sources.
3. Copy `android_tv_media/` into `/config/android_tv_media/` and
   `www/android-tv-more-info.js` into `/config/www/android-tv-more-info.js`.
4. Copy `integrations/android_tv.yaml` into your HA package directory. The
   notification, off-timer and advertising-timer packages are optional and can
   be omitted.
5. Replace the following values **throughout the copied files** before loading
   the configuration:

| Template value | Replace with |
| --- | --- |
| `media_player.android_tv_adb` | Existing native ADB media player |
| `remote.android_tv` | Existing Android TV Remote remote entity |
| `media_player.android_tv_remote` | Existing Android TV Remote media player |
| `sensor.android_tv_power` | Optional TV-plug active-power sensor in watts |
| `switch.android_tv_power` | Optional TV-plug power switch |
| `notify.android_tv` | Optional Notifications for Android TV notify entity |
| `ADB_CONFIG_ENTRY_ID` | Native ADB integration config-entry ID |
| `REMOTE_CONFIG_ENTRY_ID` | Android TV Remote config-entry ID |
| `NOTIFY_CONFIG_ENTRY_ID` | Notifications for Android TV config-entry ID |
| `TV_IP_ADDRESS` | TV host address in the notification HTTP probe |
| `00:00:00:00:00:00` | TV MAC for the fallback magic packet |
| `192.0.2.255` | Your LAN's broadcast address |

Keep the generated player name `Android TV` and internal package entity names,
or consistently update **all** their references too. The generated player is
`media_player.android_tv`; existing entities with that name can cause an HA
suffix and must be resolved. Config-entry IDs are not entity IDs: find them in
the corresponding integration's URL/configuration entry.

The optional power entities must actually measure/control **this TV only**.
Standby detection uses 0-8 W only when Remote does not positively report "on";
automatic reconnect considers more than 10 W operating power. These thresholds
match the tested TV and may need adjustment for another model. Without a plug,
remove its optional power-control action and power-based recovery automation if
you do not use them. Positive Remote "off" detection still works; a disconnected
TV cannot otherwise reliably be distinguished from a network fault.

After editing `android_tv_media/build_command.py` to use your remote entity,
regenerate the bundled read command using HA's existing Python:

```sh
docker exec ha python /config/android_tv_media/build_command.py
```

Replace `ha` if your container has a different name. The builder does not contact
the TV. It embeds the included DEX and routes the foreground TCL app to the EPG
reader. Regenerate whenever the helper or selected remote entity changes.

Include each package **once**, merged into your existing `homeassistant:` section:

```yaml
homeassistant:
  packages:
    android_tv: !include integrations/android_tv.yaml
    # Optional; requires the third-party notification app and integration:
    tv_notifications: !include integrations/tv_notifications.yaml
    tv_timer: !include integrations/tv_timer.yaml
    # Optional satellite advertising timer:
    tv_werbetimer: !include integrations/tv_werbetimer.yaml
```

If `!include_dir_named integrations` already loads these files, do not add the
explicit includes as well. Do not retain duplicate `.yaml` backups in a loaded
directory; use a different suffix or keep backups outside it.

Merge the JS registration into the existing frontend configuration:

```yaml
frontend:
  extra_module_url:
    - /local/android-tv-more-info.js?v=0.2.0-2
```

If `frontend:` uses an included theme file, put `extra_module_url` in that file,
not in a second `frontend:` block. Validate HA configuration before restarting.
Future Python shell helpers are read on invocation; template/automation changes
can generally be reloaded. Hard-refresh existing browsers after JS changes.

The same-day **0.2.0 update** adds the advertising timer and artwork links. For an
existing local installation, replace `integrations/android_tv.yaml` and the JS
file, optionally add `integrations/tv_werbetimer.yaml`, and update the frontend
URL above. Keep your configured entities and placeholders when merging. The
HACS integration and EPG APK are unchanged; installing the HACS integration alone
does not install these local-package features.

Recorder filters are not changed. If you use an explicit include list, add your
combined player and now-playing sensor as described in the main README.

## TCL satellite helper APK

`android_tv_media/epg_reader/epg-reader.apk` is our small **Local TV EPG Reader**
(`com.benpru.androidtv.epgreader`, APK version 0.1.0). Java source and manifest are
included in the same directory. It uses TCL-specific APIs through reflection;
support for other TV manufacturers is not claimed.

The app has no UI, internet permission, cloud connection or persistent daemon.
It requests Android's runtime `READ_TV_LISTINGS` permission and exposes a query
receiver protected by `android.permission.DUMP`, so it is callable by authorized
ADB shell, not arbitrary normal TV apps. It only reads the current channel and
programme data; it does not modify EPG records or tune the TV.

Installing it is an explicit opt-in action:

```sh
adb connect YOUR_TV_HOST:5555
adb install -r -g epg-reader.apk
adb shell am broadcast --user 0 --receiver-foreground -f 0x20 \
  -a com.benpru.androidtv.epgreader.QUERY \
  -n com.benpru.androidtv.epgreader/.QueryReceiver
```

The package can be removed with:

```sh
adb uninstall com.benpru.androidtv.epgreader
```

The helper source needs an Android API 31+ `android.jar`, Java compiler, Android
D8, aapt, zipalign and apksigner to rebuild. Compile `QueryReceiver.java` against
`android.jar`, convert its class files with D8 (min API 26), package the DEX with
the supplied manifest, zipalign and sign with **your own** Android signing key.
Our private signing key is not distributed. A differently signed build cannot
replace the supplied APK without uninstalling the previous build.

The MediaSession `.java`/`.dex` helper is separate: it needs no installed APK.
See the main integration's [helper build guide](../custom_components/androidtv_media_session/helper/README.md).

## TV notifications and off timer

These are optional and require the **separate third-party Notifications for
Android TV app** plus HA's built-in `nfandroidtv` integration. That app is not
bundled here. Configure its overlay permission and check that `notify.android_tv`
is available.

The notification package handles both "off -> on" and "unavailable -> available"
recovery. If its HTTP service is absent, it briefly opens the notification app
through ADB, then presses Back **only if that app is still foreground**. This
avoids navigating away from an app the user has selected in the meantime.
There is a two-minute cooldown; failures are logged. This can briefly interrupt
viewing when recovering a stopped notification service.

Use the modern `nfandroidtv.send_message` action; do not restore the deprecated
`notify.android_tv_fire_tv` service. Native `cmd notification post` was accepted
by the tested TV but did **not** show an overlay over playback.

`tv_timer.yaml` defines two timers and four automations. If you already have
timers with those IDs, merge rather than defining them twice. Start a timer with:

```yaml
action: timer.start
target:
  entity_id: timer.tv_off_timer
data:
  duration: "00:30:00"
```

The package announces activation, starts warnings three minutes before the end
(immediately for shorter timers), repeats warnings about once per minute, and
turns off the combined player at expiry. Notification errors are logged without
preventing warning scheduling or the actual turn-off action.

## Satellite advertising timer and programme links

The optional `tv_werbetimer.yaml` package defines its own timer, persisted channel
snapshot, scripts and expiry automation. It requires the main local TV package,
the EPG helper, and working native ADB mute control. The dialog button appears
only for TCL satellite (`TYPE_DVB_S`/`TYPE_DVB_S2`); it remains disabled if this
optional package is not loaded.

Start it from the dialog or an existing automation:

```yaml
action: script.android_tv_werbetimer
```

The script reads the current satellite channel, saves its internal channel ID
and original mute state, mutes the TV and starts seven minutes. The dialog shows
the countdown. Pressing the button again calls the same script and returns
early, without overwriting the saved channel. At expiry, the script tunes back
using TCL's channel intent, waits for fresh channel readback and restores the
original mute state. A TV that was already muted stays muted.

Both entry points send start/end messages through `notify.android_tv`.
Notifications require the separately configured app/integration above; their
failure is logged and does not prevent timer or channel restoration. If you have
an existing `script.werbetimer` or webhook automation, change its action to the
namespaced script above rather than importing a second copy of the old logic.
No private webhook or old TV scene is included in this package.

The timer and channel snapshot survive HA restarts. A minute-based recovery check
also handles expiry while HA was offline. The script does not wake an explicitly
off TV. Connection/tuning failures retain the snapshot for another attempt;
invalid start data aborts rather than guessing a channel.

Artwork click/Enter opens a matching TVmaze, Wikipedia, Prime or ARD programme
page in a new tab. An ARD homepage or channel-logo credit is not treated as a
programme page: the fallback is a Google search for channel/app and title.
Missing titles and off/unavailable players do not keep an old information link.
The image-source attribution remains separate and unchanged.

## Network standby and limits

In the tested TCL setup, enabling the TV's network-standby setting was necessary
to retain a usable connection while asleep. The combined player's Remote power
command then successfully woke the TV. A magic packet **alone did not** wake this
model. Configure network standby through your TV's settings; it can increase
standby consumption. The package does not change hidden Android settings.

While connected but waiting for metadata, the player remains "on" instead of
losing all controls. A confirmed off/standby signal produces "off"; a genuine
unknown connection state is not falsely labelled off. The two original native
players are not modified and may still become unavailable when disconnected.

The watchdog reloads only the relevant native integration, not all of HA. It
does not repair HA core's previously observed stuck `UNLOAD_IN_PROGRESS` state,
and does not automatically restart HA.

## External requests and privacy

**Installing this local example enables its external lookup automations.**
Unlike the HACS UI path, there is no separate consent checkbox. Review or disable
the Prime/cover lookup automations before use if you want LAN-only operation.

- Amazon.de receives the exact current Prime content ID; artwork is downloaded
  from Amazon's public image CDN. No login, cookies or account tokens are used.
- TVmaze receives series titles and provides exact-match covers.
- English Wikipedia receives movie-title lookups; images use Wikimedia.
- ARD Mediathek receives current programme-title searches; images use ARD's API.
- Channel-logo fallbacks are downloaded from the public `tv-logo/tv-logos`
  repository on GitHub.
- Activating an artwork information link opens the selected external page in
  your browser. The Google fallback sends channel/app and title only when you
  activate it; the dialog does not prefetch information links or search results.

Only exact, unambiguous matches are accepted. Movie requests never fall back to
a same-named TV series. Cache files and downloaded images are created locally
at runtime; no caches, viewing-history snapshots or private keys are shipped.
