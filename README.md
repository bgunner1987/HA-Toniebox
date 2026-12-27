<p align="center">
  <img src="https://raw.githubusercontent.com/git4sim/HA-Toniebox/main/logo.png" alt="HA-Toniebox Logo" width="160" />
</p>

<h1 align="center">HA-Toniebox</h1>

<p align="center">
  <strong>Unofficial Home Assistant Integration for Toniebox / Tonie Cloud</strong><br/>
  <em>Inoffizielle Home Assistant Integration für Toniebox / Tonie Cloud</em>
</p>

<p align="center">
  <a href="https://github.com/hacs/integration">
    <img src="https://img.shields.io/badge/HACS-Custom-orange.svg?logo=home-assistant&logoColor=white" alt="HACS Custom"/>
  </a>
  <img src="https://img.shields.io/github/v/release/git4sim/HA-Toniebox?label=version&color=blue" alt="Version"/>
  <img src="https://img.shields.io/badge/HA-2026.12%2B-brightgreen?logo=home-assistant" alt="Home Assistant"/>
  <img src="https://img.shields.io/github/license/git4sim/HA-Toniebox?color=lightgrey" alt="MIT License"/>
  <img src="https://img.shields.io/badge/vibecoded-%F0%9F%A4%96-blueviolet" alt="Vibecoded"/>
</p>

---
<p align="center">
  <a href="https://buymeacoffee.com/git4sim">
    <img src="https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20Tonie%20Figur&emoji=&slug=git4sim&button_colour=5F7FFF&font_colour=ffffff&font_family=Poppins&outline_colour=000000&coffee_colour=FFDD00" alt="Buy me a Tonie Figur" />
  </a>
</p>

> [!WARNING]
> **Disclaimer — Please read before use / Bitte vor der Nutzung lesen**
>
> This project has **no affiliation with Boxine GmbH** (manufacturer of Toniebox / tonies.de) and is neither supported nor endorsed by them.
> It uses the official Tonie Cloud REST API, which **may change at any time without notice**.
> Use **at your own risk**. No warranty, no support from Boxine.
>
> *Dieses Projekt steht in **keiner Verbindung zu Boxine GmbH** und wird von diesen weder unterstützt noch empfohlen. Es nutzt die offizielle Tonie Cloud REST API, die **sich jederzeit ohne Ankündigung ändern kann**. Nutzung **auf eigene Gefahr**.*
>
> 🤖 This integration was **vibecoded** — developed with AI assistance ([Claude by Anthropic](https://anthropic.com)) and tested against a real Toniebox account.

---

<!-- ENGLISH -->
# 🇬🇧 English

## Features

- 🧸 Each **Creative Tonie** as its own device with media player, cover image and chapter list
- 📻 Each **Toniebox** as its own device — shows the currently placed figure with name and cover
- ▶️ **Full playback control on the Toniebox 2 (TNG)** — play/pause, next/previous chapter, jump to any chapter (browse), volume, and put to sleep — live via the Tonie Cloud's real-time channel
- 🎚️ **Live "now playing"** — current chapter title, progress bar and play/pause state
- ⏲️ **Sleep timer** — start a timer via the `toniebox.sleeptimer` action, with a `sleep_timer_active` binary sensor and the alarm that fires at the end of the timer
- ⏰ **Weekday alarms** — manage the recurring bedtime schedules of the tonies app, with a `next_alarm` sensor and an on/off switch per schedule
- 📊 **Sensors** for chapter count, total duration, firmware version, online status, battery level, active figure and figure ID
- 🔘 **Buttons** to sort (title / filename / date), shuffle, clear and refresh
- 🔀 **Shuffle** the chapter order on demand (`sort_chapters` with `sort_by: random`) or automatically **on swap** — a per-Creative-Tonie switch that reshuffles a Tonie once a different one replaces it on a box
- 🔴 **Binary Sensors** for online state, charging, LED, headphones, household lock, active figure and running sleep timer
- 🎛️ **Switches** for chapter skipping, scrubbing, live mode, household lock and bedtime schedules
- 🌐 **Select entities** for language, LED brightness, tap and skip direction, age mode
- ⚙️ **Services** for automations: sleeptimer, sort, clear, rename, apply tune, redeem voucher and more
- 🌍 **Translations** for English, German, French, Spanish and Italian
- 🔐 Keycloak OpenID Connect authentication — same credentials as the Toniebox app
- 🛠️ Config Flow setup — **no YAML required**
- 📦 Available via the Home Assistant Marketplace / HACS

---

## Use cases

- **Bedtime without the app**: start a sleep timer as soon as the bedtime figure is placed, lower the maximum volume in the evening and raise it again in the morning.
- **Wake up**: arm the alarm of the Toniebox 2 from its bedtime schedule, together with the lights of the kids' room.
- **Figures as buttons**: every figure can trigger something at home, for example a scene when the favourite Tonie is placed.
- **Creative Tonies without a computer**: upload new recordings from Home Assistant, sort or shuffle the chapters.
- **Overview**: see which box is offline, needs charging or is playing right now.

---

## Supported devices

| Device | What works |
|---|---|
| **Toniebox 2 (TNG)** | Everything: settings, live state (playback, battery, headphones, sleep timer) and remote control |
| **Toniebox 1** (generation `classic` and `rosered`) | Settings, firmware, online state and image. The cloud offers no live state and no remote control for these boxes. |
| **Creative Tonies** | Chapters, upload, sorting, renaming |
| **Content Tonies** and **Content Discs** of the account | Lock, series ID and on which box they are; Tonies also chapters, language and Tunes |

Headphones appear as a device of their own once they belong to a Toniebox 2. You need a tonies account; boxes that run without the tonies cloud (for example with a self-hosted server) are not supported.

---

<!-- ha-marketplace:exclude-start -->
## Installation via Marketplace / HACS

**Home Assistant 2026.12 or newer is required.** The built-in **Marketplace** is the successor of HACS: go to **Settings → Marketplace**, search for **Toniebox** and download. If it is not listed, add `https://github.com/git4sim/HA-Toniebox` as a custom repository of type **Integration**.

**With HACS** installed:

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=git4sim&repository=HA-Toniebox&category=integration)

> [!NOTE]
> If the button does not work: add `https://github.com/git4sim/HA-Toniebox` manually in HACS as a Custom Repository of type **Integration**, search for **Toniebox** and download.

**Home Assistant 2026.3 to 2026.11**: choose version 4.2.0 when you download; it is the last one for these versions.

Restart Home Assistant after download.

### Manual Installation

Copy the `custom_components/toniebox/` folder from the [latest release](https://github.com/git4sim/HA-Toniebox/releases/latest) into your HA configuration directory:

```
/config/custom_components/toniebox/
```

Restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

---

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=toniebox)

> [!NOTE]
> If the button does not work: go to **Settings → Devices & Services → Add Integration** and search for **Toniebox**.

Enter the email address and password of your Toniebox account (the same credentials as in the [Toniebox app](https://tonies.com) or on [my.tonies.com](https://my.tonies.com)).

| Parameter | Description |
|---|---|
| **Email** | Email address of your tonies account. It identifies the account, so each account can be added only once. |
| **Password** | Password of that account. The integration checks the login before the entry is created. To change it later, open **Settings → Devices & Services → Toniebox**, the three-dot menu of the entry and **Reconfigure**. If the cloud rejects the login, Home Assistant asks for the new password by itself. |

The integration has no further options. All Tonieboxes, Creative Tonies and households of the account are added automatically.

### Data updates and cloud outages

- The integration reads all data from the tonies cloud **once at startup** and then **every 5 minutes**. Toniebox 2 (TNG) devices additionally send live updates (playback, volume, placed figure, battery, headphones, sleep timer) through the real-time ICI channel.
- A change made in the tonies app can therefore take up to 5 minutes until Home Assistant shows it. The **Refresh** buttons read the data at once.
- New Tonieboxes, figures, discs, households and bedtime schedules appear by themselves with the next update; devices that left the account are removed after about an hour, so that a short cloud problem deletes nothing. You can delete them earlier on their device page.
- If the tonies cloud is unreachable (network error, timeout, HTTP 5xx), the entities become **unavailable** until the next successful update. If only one part of the answer is missing, only its entities are. The log gets **one** info message when the outage starts and **one** when the connection is back, not one message per attempt.
- If the live channel is interrupted, it is rebuilt automatically, also after the access token has been renewed. You will see at most one info message per interruption.
- If the password is rejected, Home Assistant starts the re-authentication instead of retrying forever.

---

## Removal

1. Go to **Settings → Devices & Services → Toniebox**, open the three-dot menu of the entry and choose **Delete**. This removes all devices and entities of the account. Your tonies account and the content of your Creative Tonies stay unchanged.
2. Optional: remove the integration files. In the Marketplace / HACS open **Toniebox** and choose **Remove**; after a manual installation delete the folder `/config/custom_components/toniebox/`.
3. Restart Home Assistant.

---

## Device Hierarchy

The integration creates a logical device hierarchy in Home Assistant:

```
Household (Hub)
├── Toniebox 1       →  Media Player · Switches · Sensors · Buttons · Select
├── Toniebox 2       →  ...
├── Creative Tonie A →  Media Player · Chapters · Duration · Sort/Clear Buttons · Live/Private Switch
└── Creative Tonie B →  ...
```

Each device appears under **Settings → Devices & Services → Toniebox** with its own entities.

---

## Entities

The entity IDs apply to new installations with English as the language of Home Assistant; other languages use the translated names. Entities you already have keep their IDs. "Toniebox 1" stands for all boxes without the features of the Toniebox 2 (TNG).

Settings are in the category **Configuration** of the device page, background values in **Diagnostic**.

### Household (Hub device)

| Entity | Entity ID | Description |
|---|---|---|
| Account | `sensor.<household>_account` | Logged-in account (email). |
| Creative Tonies | `sensor.<household>_creative_tonies` | Number of Creative Tonies. |
| Content Tonies | `sensor.<household>_content_tonies` | Number of Content Tonies. |
| Content Discs | `sensor.<household>_content_discs` | Number of Content Discs. |
| Tonieboxes | `sensor.<household>_tonieboxes` | Number of Tonieboxes. |
| Children | `sensor.<household>_children` | Number of child profiles. |
| Members | `sensor.<household>_members` | Number of household members. |
| Notifications | `sensor.<household>_notifications` | Number of notifications of the account. |
| Pending Invitations | `sensor.<household>_pending_invitations` | Number of pending invitations, with the invitations as attribute. |
| Refresh All | `button.<household>_refresh_all` | Reads all data from the cloud now. |

### Per Toniebox

| Entity | Entity ID | Description | Available for |
|---|---|---|---|
| Player | `media_player.<toniebox>` | Current chapter, cover, progress and play/pause state. On the Toniebox 2 also play/pause, next/previous chapter, chapter browsing, volume and sleep (turn off). | all |
| Image | `image.<toniebox>_image` | Picture of the box in its color. | all |
| Current Figure | `sensor.<toniebox>_current_figure` | Figure on the box (name). | all |
| Current Figure ID | `sensor.<toniebox>_current_figure_id` | Figure on the box (Tonie ID), useful as an automation trigger. | all |
| Settings Applied | `sensor.<toniebox>_settings_applied` | Whether the box has received the latest settings (`yes` / `no`). | all |
| Firmware | `sensor.<toniebox>_firmware` | Firmware version. | all |
| Online Status | `sensor.<toniebox>_online_status` | State reported by the cloud, for example `connected` or `offline`. | all |
| Generation | `sensor.<toniebox>_generation` | Generation of the box, for example `classic`, `rosered` or `tng`. | all |
| Last Seen | `sensor.<toniebox>_last_seen` | When the box last contacted the cloud. Disabled by default. | all |
| Registered At | `sensor.<toniebox>_registered_at` | When the box was added to the account. Disabled by default. | all |
| Features | `sensor.<toniebox>_features` | Functions the box supports. Disabled by default. | all |
| Timezone | `sensor.<toniebox>_timezone` | Time zone of the box. Disabled by default. | all |
| Setup Wi-Fi (SSID) | `sensor.<toniebox>_setup_wi_fi_ssid` | Name of the setup Wi-Fi of the box. Disabled by default. | all |
| Current Battery | `sensor.<toniebox>_current_battery` | Battery level, unknown while the box is offline. | Toniebox 2 |
| Current Battery Status | `sensor.<toniebox>_current_battery_status` | Charging status, unknown while the box is offline. | Toniebox 2 |
| Last Battery | `sensor.<toniebox>_last_battery` | Last known battery level. | Toniebox 2 |
| Last Battery Status | `sensor.<toniebox>_last_battery_status` | Last known charging status. | Toniebox 2 |
| Last Online | `sensor.<toniebox>_last_online` | When the box was last connected to the cloud. | Toniebox 2 |
| Audio Output | `sensor.<toniebox>_audio_output` | What plays the sound: speaker or headphones. | Toniebox 2 |
| Bedtime Color | `sensor.<toniebox>_bedtime_color` | Color of the night light. | Toniebox 2 |
| Next Alarm | `sensor.<toniebox>_next_alarm` | Next wake-up of the enabled bedtime schedules. The attribute `schedule` is the schedule it belongs to, `schedules` lists them all. | Toniebox 2 |
| Online | `binary_sensor.<toniebox>_online` | Whether the box is connected. Toniebox 1: whether it contacted the cloud in the last 30 minutes. | all |
| LED Active | `binary_sensor.<toniebox>_led_active` | Whether the LED or the light ring is on according to its setting. | all |
| Charging | `binary_sensor.<toniebox>_charging` | Whether the box is charging, unknown while it is offline. | Toniebox 2 |
| Sleep Timer Active | `binary_sensor.<toniebox>_sleep_timer_active` | Whether a sleep timer is running. The attribute `sleep_until` is the time the box will sleep, `alarm` the armed alarm. | Toniebox 2 |
| Skip with Ear Press | `switch.<toniebox>_skip_with_ear_press` | Skip chapters with the ears or by tapping. | all |
| Tilt to Scrub | `switch.<toniebox>_tilt_to_scrub` | Rewind and fast forward by tilting the box. | all |
| Offline Mode | `switch.<toniebox>_offline_mode` | Offline mode of the box. Read-only: it can only be changed on the box. | all |
| Tilt & Tap | `switch.<toniebox>_tilt_tap` | Control by tilting and tapping. | Toniebox 1 |
| Name of the schedule | `switch.<toniebox>_<schedule>` | One switch per bedtime schedule, turns it on or off. | Toniebox 2 |
| LED Brightness | `select.<toniebox>_led_brightness` | Brightness of the LED. | Toniebox 1 |
| Tap Direction | `select.<toniebox>_tap_direction` | Side to tap for the next chapter. | Toniebox 1 |
| Ear Direction for Skipping | `select.<toniebox>_ear_direction_for_skipping` | Ear that skips to the next chapter. | Toniebox 2 |
| Age Mode | `select.<toniebox>_age_mode` | Age mode `1+` or `3+`. | boxes with this function |
| Box Language | `select.<toniebox>_box_language` | Language of the box. | boxes with this function |
| Max. Box Volume | `number.<toniebox>_max_box_volume` | Maximum volume of the speaker. | all |
| Max. Headphone Volume | `number.<toniebox>_max_headphone_volume` | Maximum volume of the headphones. | all |
| Bedtime Max. Box Volume | `number.<toniebox>_bedtime_max_box_volume` | Maximum volume of the speaker at bedtime. | Toniebox 2 |
| Bedtime Max. Headphone Volume | `number.<toniebox>_bedtime_max_headphone_volume` | Maximum volume of the headphones at bedtime. | Toniebox 2 |
| Ring Brightness | `number.<toniebox>_ring_brightness` | Brightness of the light ring. | Toniebox 2 |
| Bedtime Ring Brightness | `number.<toniebox>_bedtime_ring_brightness` | Brightness of the light ring at bedtime. | Toniebox 2 |
| Refresh | `button.<toniebox>_refresh` | Reads the data from the cloud now. | all |
| Factory Reset | `button.<toniebox>_factory_reset` | Resets the settings of the box to factory defaults. Disabled by default. | all |

Headphones are a device of their own below their Toniebox 2:

| Entity | Entity ID | Description |
|---|---|---|
| Connected | `binary_sensor.<headphones>_connected` | Whether headphones are connected. |
| Headphones Battery | `sensor.<headphones>_headphones_battery` | Battery level of the headphones. |
| Color | `sensor.<headphones>_color` | Color of the headphones. |

### Per Creative Tonie

| Entity | Entity ID | Description |
|---|---|---|
| Player | `media_player.<tonie>` | Cover image and chapters. |
| Chapters | `sensor.<tonie>_chapters` | Number of chapters, with the chapter list as attribute. |
| Total Duration | `sensor.<tonie>_total_duration` | Total duration in minutes. |
| Free Time | `sensor.<tonie>_free_time` | Free space in minutes. Disabled by default. |
| Transcoding | `sensor.<tonie>_transcoding` | Whether the cloud is converting chapters (`active` / `inactive`). Disabled by default. |
| Play in This Household Only | `switch.<tonie>_play_in_this_household_only` | The Tonie only plays on the boxes of this household. |
| Live Mode | `switch.<tonie>_live_mode` | Live mode of the Tonie. |
| Shuffle on swap | `switch.<tonie>_shuffle_on_swap` | **Local only**: shuffles the chapters of this Tonie once a *different* Tonie replaces it on a box, see below. |
| Sort by Title | `button.<tonie>_sort_by_title` | Sorts the chapters by title. |
| Sort by Filename | `button.<tonie>_sort_by_filename` | Sorts the chapters by file name. |
| Sort by Date | `button.<tonie>_sort_by_date` | Sorts the chapters by date. |
| Shuffle Chapters | `button.<tonie>_shuffle_chapters` | Shuffles the chapters. |
| Clear All Chapters | `button.<tonie>_clear_all_chapters` | Removes all chapters. Disabled by default. |
| Refresh | `button.<tonie>_refresh` | Reads the data from the cloud now. |

> **Shuffle on swap** (`switch.<tonie>_shuffle_on_swap`) is a local convenience toggle with no counterpart in the Tonie Cloud:
> - Only a *displacement* counts: the shuffle fires for the Tonie that gets **replaced** on a box by a different Tonie. Simply lifting a Tonie off (box goes empty) never shuffles it, so you can pick it up and put it back later to keep listening where you left off.
> - Only **Creative Tonies** with **≥ 2 chapters** are shuffled.
> - Each shuffle triggers a full re-transcode on the Tonie Cloud (typically 1–60 s) — expected, not an error.
> - Real-time on the Toniebox 2 (TNG) via the cloud's push channel; on classic (non-TNG) boxes there is currently no placement data source to detect a swap from, so this only works on TNG.

### Per Content Tonie and Content Disc

| Entity | Entity ID | Description | Available for |
|---|---|---|---|
| Currently Active | `binary_sensor.<tonie>_currently_active` | Whether the figure is on a box right now. | Content Tonies and Content Discs |
| Current Box | `sensor.<tonie>_current_box` | Box the figure is on. | Content Tonies and Content Discs |
| Locked to Household | `binary_sensor.<tonie>_locked_to_household` | Whether the figure is locked to the household. | Content Tonies and Content Discs |
| Lock to Household | `switch.<tonie>_lock_to_household` | Locks the figure to the household. | Content Tonies and Content Discs |
| Series ID | `sensor.<tonie>_series_id` | Series ID of the figure. | Content Tonies and Content Discs |
| Chapters | `sensor.<tonie>_chapters` | Number of chapters. | Content Tonies |
| Total Duration | `sensor.<tonie>_total_duration` | Total duration in minutes. | Content Tonies |
| Transcoding Active | `binary_sensor.<tonie>_transcoding_active` | Whether the cloud is converting content. | Content Tonies |
| Box Language | `select.<tonie>_box_language` | Language of the content. Disabled by default. | Content Tonies |
| Remove Tune | `button.<tonie>_remove_tune` | Removes the Tune and restores the original content. Disabled by default. | Content Tonies |

---

## Services

### `toniebox.sort_chapters` — Sort Chapters

```yaml
service: toniebox.sort_chapters
data:
  entity_id: media_player.my_tonie
  sort_by: title   # title | filename | date | random
```

> `random` shuffles the chapters into a new random order. Like every reorder, it triggers a full re-transcode of the Tonie on the Tonie Cloud (typically 1–60 s). Needs at least 2 chapters.

### `toniebox.clear_chapters` — Clear All Chapters

```yaml
service: toniebox.clear_chapters
data:
  entity_id: media_player.my_tonie
```

### `toniebox.remove_chapter` — Remove a Single Chapter

```yaml
service: toniebox.remove_chapter
data:
  entity_id: media_player.my_tonie
  chapter_id: "abc123"
```

> Chapter IDs are available as the `chapters` attribute on the media player or chapter sensor.

### `toniebox.move_chapter` — Move Chapter

```yaml
service: toniebox.move_chapter
data:
  entity_id: media_player.my_tonie
  chapter_id: "abc123"
  direction: up   # up | down
```

### `toniebox.upload_audio` — Upload Audio

```yaml
service: toniebox.upload_audio
data:
  entity_id: media_player.my_tonie
  file_path: /config/tonie_audio/story.mp3
  title: "My Story"   # optional
```

Supported formats: `mp3`, `ogg`, `wav`, `flac`, `m4a`, `aac`, `opus`.

This action can only be called by Home Assistant administrators (automations and scripts are allowed), because it reads a file from the host.

### `toniebox.rename_tonie` — Rename Tonie

```yaml
service: toniebox.rename_tonie
data:
  entity_id: media_player.my_tonie
  name: "Bedtime Tonie"
```

### `toniebox.rename_toniebox` — Rename Toniebox

```yaml
service: toniebox.rename_toniebox
data:
  entity_id: media_player.my_toniebox
  name: "Kids Room"
```

### `toniebox.sleeptimer` — Sleep Timer (Toniebox 2 / TNG only)

Start a sleep timer: the box falls asleep on its own after the given number of
minutes. Pass `0` to cancel a running timer.

```yaml
service: toniebox.sleeptimer
data:
  entity_id: media_player.my_toniebox
  minutes: 30   # 0 = cancel the running timer
```

> Setting a timer has no immediate visible effect — the box keeps playing and
> sleeps later. Watch `binary_sensor.<toniebox>_sleep_timer_active` (attribute
> `sleep_until`) to confirm it is running.

The alarm that fires at the end of the timer is part of the same command and has to be
requested explicitly — without it the box only falls asleep and never wakes up on its own:

```yaml
service: toniebox.sleeptimer
data:
  entity_id: media_player.my_toniebox
  minutes: 480            # maximum 1092, see below
  one_time_alarm: true    # a one-time alarm has to be armed again every night
  alarm:
    tone: "alarmLoop1.opus"
    volume: 100
    morning_light: true
```

> The duration is stored as a 16-bit value in seconds on the box, so **1092 minutes** is
> the maximum; a larger value wraps silently (1093 min is applied as 44 s). The alarm
> fires when the timer ends, not at a fixed clock time — a fixed wake-up time means
> arming a timer that ends at that time.

### `toniebox.set_bedtime_schedule` / `toniebox.delete_bedtime_schedule` — Bedtime Schedules (TNG only)

The recurring schedules from the tonies app. Without `schedule_id` a new one is created,
with it only the given fields are changed:

```yaml
service: toniebox.set_bedtime_schedule
data:
  entity_id: media_player.my_toniebox
  name: School days
  sleep_time: "19:00"
  wakeup_time: "06:40"
  days: [monday, tuesday, wednesday, thursday, friday]
  enabled: true
  alarm_enabled: true
  alarm_tone: "alarmLoop1.opus"
  alarm_volume: 50
  alarm_morning_light: false
```

> A schedule alone does **not** make the box ring — the alarm still has to be armed
> each evening with `toniebox.sleeptimer` (see the weekday alarm example below).

### `toniebox.redeem_content_token` — Redeem Content Token

```yaml
service: toniebox.redeem_content_token
data:
  entity_id: media_player.my_tonie
  token: "TOKEN123"
```

### `toniebox.apply_tune` — Apply Tune to Tonie

```yaml
service: toniebox.apply_tune
data:
  entity_id: media_player.my_tonie
  tune_id: "tune-id-xyz"
```

### `toniebox.remove_tune` — Remove Tune (Restore Original)

```yaml
service: toniebox.remove_tune
data:
  entity_id: media_player.my_tonie
```

### `toniebox.redeem_voucher` — Redeem Voucher Code

```yaml
service: toniebox.redeem_voucher
data:
  code: "VOUCHER123"
```

### `toniebox.dismiss_all_notifications` — Dismiss All Notifications

```yaml
service: toniebox.dismiss_all_notifications
```

### `toniebox.accept_invitation` / `toniebox.decline_invitation` — Accept/Decline Invitation

```yaml
service: toniebox.accept_invitation
data:
  invitation_id: "invitation-id"
```

### Fields of the actions

| Action | Field | Description |
|---|---|---|
| all with a Tonie or box | `entity_id` | The `media_player` entity of the Creative Tonie or Toniebox, required |
| `sort_chapters` | `sort_by` | `title` (default), `filename`, `date` or `random` |
| `remove_chapter`, `move_chapter` | `chapter_id` | ID of the chapter, required |
| `move_chapter` | `direction` | `up` (default) or `down` |
| `upload_audio` | `file_path` | Absolute path of the file on the Home Assistant host, required |
| | `title` | Title of the chapter, by default the file name |
| `rename_tonie`, `rename_toniebox` | `name` | The new name, required |
| `sleeptimer` | `minutes` | 0 to 1092, required; 0 cancels the timer |
| | `one_time_alarm` | The alarm rings once, default `false` |
| | `alarm` | `tone`, `volume` (0–100, default 100) and `morning_light` (default `true`) |
| `set_bedtime_schedule` | `schedule_id` | Schedule to change; without it a new one is created |
| | `name`, `sleep_time`, `wakeup_time`, `days`, `enabled` | Name, times (`HH:MM`), weekdays (`monday` … `sunday`) and whether the schedule is active |
| | `alarm_enabled`, `alarm_tone`, `alarm_volume`, `alarm_morning_light` | Alarm of the schedule |
| `delete_bedtime_schedule` | `schedule_id` | Schedule to delete, required; see the `schedules` attribute of the **Next Alarm** sensor |
| `redeem_content_token` | `token` | Token to redeem, required |
| `apply_tune` | `tune_id` | ID of the Tune, required |
| `redeem_voucher` | `code` | Voucher code, required |
| `accept_invitation`, `decline_invitation` | `invitation_id` | ID of the invitation, required: the `token` of the entry in the `invitations` attribute of the **Pending Invitations** sensor |

---

## Automation Examples

### Turn on light when favourite Tonie is placed

```yaml
automation:
  trigger:
    - platform: state
      entity_id: binary_sensor.benjamin_bear_currently_active
      to: "on"
  action:
    - service: light.turn_on
      target:
        entity_id: light.kids_room
```

### Automatic sleep timer for a specific figure (TNG)

Start a 60-minute sleep timer when a bedtime figure is placed, and cancel it
when it is removed (uses the `current_figure_id` sensor and `sleeptimer` action):

```yaml
automation:
  alias: Toniebox - automatic sleep timer
  triggers:
    - trigger: state
      entity_id: sensor.toniebox_current_figure_id
      to: "6B6A3428500304E0"          # bedtime figure -> start timer
      id: figure_placed
    - trigger: state
      entity_id: sensor.toniebox_current_figure_id
      from: "6B6A3428500304E0"        # removed -> cancel timer
      id: figure_removed
  actions:
    - choose:
        - conditions: [{ condition: trigger, id: figure_placed }]
          sequence:
            - action: toniebox.sleeptimer
              data: { entity_id: media_player.toniebox, minutes: 60 }
        - conditions: [{ condition: trigger, id: figure_removed }]
          sequence:
            - action: toniebox.sleeptimer
              data: { entity_id: media_player.toniebox, minutes: 0 }
```

### Weekday alarm from a bedtime schedule (TNG)

The box only accepts the alarm while it is online, so arm it each evening when it
comes online, using the next wake-up from the `next_alarm` sensor:

```yaml
automation:
  alias: Toniebox - arm alarm
  triggers:
    - trigger: state
      entity_id: binary_sensor.toniebox_online
      from: "off"
      to: "on"
  conditions:
    - "{{ states('sensor.toniebox_next_alarm') not in ['unknown', 'unavailable'] }}"
  actions:
    - delay: "00:00:30"   # the box ignores commands right after coming online
    - variables:
        s: "{{ state_attr('sensor.toniebox_next_alarm', 'schedule') }}"
    - action: toniebox.sleeptimer
      data:
        entity_id: media_player.toniebox
        minutes: >
          {{ ((as_datetime(states('sensor.toniebox_next_alarm')) - now())
              .total_seconds() / 60) | round(0, 'ceil') | int }}
        one_time_alarm: true
        alarm:
          tone: "{{ s.alarmTone }}"
          volume: "{{ s.alarmVolume }}"
          morning_light: "{{ s.alarmMorningLight }}"
```

### Volume 100% during the day, reduced to 50% at night

```yaml
automation:
  - alias: "Toniebox Volume Day"
    trigger:
      - platform: time
        at: "07:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.kids_room_max_box_volume
        data:
          value: 100

  - alias: "Toniebox Volume Night"
    trigger:
      - platform: time
        at: "20:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.kids_room_max_box_volume
        data:
          value: 50
```

### Notification when Toniebox goes offline

```yaml
automation:
  trigger:
    - platform: state
      entity_id: binary_sensor.kids_room_online
      to: "off"
      for: "00:05:00"
  action:
    - service: notify.mobile_app
      data:
        message: "Toniebox Kids Room has been offline for 5 minutes."
```

---

## Dashboard Example

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: media_player.my_toniebox
    show_name: true
    show_state: true
  - type: entities
    title: Creative Tonie
    entities:
      - sensor.my_tonie_chapters
      - sensor.my_tonie_total_duration
      - sensor.my_tonie_free_time   # disabled by default
      - switch.my_tonie_shuffle_on_swap
  - type: horizontal-stack
    cards:
      - type: button
        entity: button.my_tonie_clear_all_chapters   # disabled by default
        name: "Clear"
      - type: button
        entity: button.my_tonie_sort_by_title
        name: "A–Z"
      - type: button
        entity: button.my_tonie_refresh
        name: "Refresh"
```

---

## Known limitations

- The integration needs the tonies cloud and an internet connection. It does not talk to the box directly.
- Remote control, battery, headphones, sleep timer and bedtime schedules only exist for the Toniebox 2. The cloud currently does not report the placed figure of a Toniebox 1 either.
- Going to the next or previous chapter needs the current chapter, which the box only reports while it plays.
- The offline mode can only be read. It has to be changed on the box itself.
- The box only accepts commands while it is online. It cannot be woken up remotely.
- Every upload, sorting or shuffling makes the cloud convert the Tonie again. This takes 1 to 60 seconds.
- Name and cover are only certain for figures of the account. Others are shown with what the cloud knows about them.
- Bought content cannot be downloaded or played in Home Assistant.

---

## Troubleshooting

| Problem | Cause and solution |
|---|---|
| The setup shows **"Invalid email address or password"** | Check the login on [my.tonies.com](https://my.tonies.com). The integration can only log in with an email address and a password. |
| All entities are **unavailable** | The tonies cloud or your internet connection is down. The integration tries again every 5 minutes. If the tonies app does not work either, wait. |
| Battery, playback or headphones stay **unknown** | They need a Toniebox 2 that has been online since Home Assistant started. Wake the box up. |
| A command to the box has **no effect** or ends with an error | The box is offline or has just come online. Wait about 30 seconds after it came online and try again. |
| A new figure or box is **missing** | Press **Refresh All** on the household device or wait for the next update. It must be visible in the tonies app. |
| Home Assistant asks to **re-authenticate** | The cloud rejected the password, usually because it was changed. Enter the new one. |

If that does not help, open an [issue](https://github.com/git4sim/HA-Toniebox/issues) and attach the diagnostics: **Settings → Devices & Services → Toniebox**, three-dot menu, **Download diagnostics**. Email, password, names, IDs and addresses are removed from that file.

---

## Debug Logging

```yaml
logger:
  default: info
  logs:
    custom_components.toniebox: debug
```

Or via **Settings → Devices & Services → Toniebox → Enable debug logging**.

> [!TIP]
> Debug logs are especially helpful when Creative Tonies or Tonieboxes are not displayed correctly — they show the exact API response fields and help diagnose parsing issues.
>
> They contain MAC addresses, IDs and names from your account. Remove them before you publish a log.

---

## 🤖 About Vibecoding

This integration was developed with **AI pair programming** ([Claude by Anthropic](https://anthropic.com)). Architecture, authentication flow and all platforms were built iteratively with AI assistance and tested against a real Toniebox account.

That means: it works — but **edge cases may occur**. PRs, bug reports and improvements are very welcome!

---

## Sources & Attribution

| Source | License | Usage |
|---|---|---|
| [Wilhelmsson177/tonie-api](https://github.com/Wilhelmsson177/tonie-api) | MIT | API endpoint research, Python concepts |
| [maximilianvoss/toniebox-api](https://github.com/maximilianvoss/toniebox-api) | Apache-2.0 | Concrete API URLs from `Constants.java` |
| [toniebox-reverse-engineering/teddycloud](https://github.com/toniebox-reverse-engineering/teddycloud) | GPL-3.0 | Keycloak SSO flow documentation |
| [api.tonie.cloud/v2/doc](https://api.tonie.cloud/v2/doc/) | — | Official REST API documentation |

> The endpoints used are part of the official Tonie Cloud API. No DRM protections or access controls are bypassed. The integration uses the same API as the official app.

---

## Legal

- Published under the **[MIT License](LICENSE)**
- **Not affiliated with Boxine GmbH**
- Toniebox® and Tonies® are registered trademarks of Boxine GmbH
- Use in accordance with [Boxine's Terms of Service](https://tonies.com/terms)

---

<!-- GERMAN -->
# 🇩🇪 Deutsch

## Features

- 🧸 Jede **Creative Tonie** als eigenes Gerät mit Media Player, Cover-Bild und Kapitelliste
- 📻 Jede **Toniebox** als eigenes Gerät — zeigt die aktuell aufgelegte Figur mit Name und Cover
- ▶️ **Volle Wiedergabesteuerung bei der Toniebox 2 (TNG)** — Play/Pause, Kapitel vor/zurück, zu beliebigem Kapitel springen (Browse), Lautstärke und Schlafenlegen — live über den Echtzeit-Kanal der Tonie Cloud
- 🎚️ **Live „Now Playing"** — aktueller Kapiteltitel, Fortschrittsbalken und Play/Pause-Status
- ⏲️ **Schlaftimer** — per Action `toniebox.sleeptimer` starten, mit Binary-Sensor `schlaftimer_aktiv` und dem Wecker, der am Ende des Timers losgeht
- ⏰ **Wecker an Wochentagen** — die wiederkehrenden Schlafenszeiten der tonies-App verwalten, mit Sensor `nachster_wecker` und einem Schalter pro Zeitplan
- 📊 **Sensoren** für Kapitelanzahl, Gesamtdauer, Firmware-Version, Online-Status, Batteriestand, aktive Figur und Figur-ID
- 🔘 **Buttons** zum Sortieren (Titel / Dateiname / Datum), Mischen, Leeren und Aktualisieren
- 🔀 **Mischen** der Kapitelreihenfolge auf Wunsch (`sort_chapters` mit `sort_by: random`) oder automatisch **beim Wechsel** — ein Schalter pro Creative Tonie, der einen Tonie neu mischt, sobald er auf einer Box durch einen anderen ersetzt wird
- 🔴 **Binary Sensors** für Online-Status, Laden, LED, Kopfhörer, Haushalt-Sperre, aktive Figur und laufenden Schlaftimer
- 🎛️ **Switches** für Kapitel-Überspringen, Scrubbing, Live-Funktion, Haushalt-Sperre und Schlafenszeiten
- 🌐 **Select-Entities** für Sprache, LED-Helligkeit, Klopf- und Klapps-Richtung, Altersmodus
- ⚙️ **Services** für Automationen: Schlaftimer, sortieren, löschen, umbenennen, Tune aufspielen, Gutschein einlösen u.v.m.
- 🌍 **Übersetzungen** für Deutsch, Englisch, Französisch, Spanisch und Italienisch
- 🔐 Keycloak OpenID Connect Authentifizierung — selbe Zugangsdaten wie die Toniebox App
- 🛠️ Config Flow Setup — **kein YAML erforderlich**
- 📦 Installierbar über den Home Assistant Marketplace / HACS

---

## Anwendungsfälle

- **Ins Bett ohne App**: den Schlaftimer starten, sobald die Einschlaf-Figur aufgelegt wird, abends die maximale Lautstärke senken und morgens wieder anheben.
- **Aufwachen**: den Wecker der Toniebox 2 aus ihrer Schlafenszeit stellen, zusammen mit dem Licht im Kinderzimmer.
- **Figuren als Schalter**: jede Figur kann zu Hause etwas auslösen, zum Beispiel eine Szene, wenn der Lieblings-Tonie aufgelegt wird.
- **Kreativ-Tonies ohne Computer**: neue Aufnahmen aus Home Assistant hochladen, Kapitel sortieren oder mischen.
- **Überblick**: sehen, welche Box offline ist, geladen werden muss oder gerade spielt.

---

## Unterstützte Geräte

| Gerät | Was funktioniert |
|---|---|
| **Toniebox 2 (TNG)** | Alles: Einstellungen, Live-Zustand (Wiedergabe, Batterie, Kopfhörer, Schlaftimer) und Fernsteuerung |
| **Toniebox 1** (Generation `classic` und `rosered`) | Einstellungen, Firmware, Online-Status und Bild. Live-Zustand und Fernsteuerung bietet die Cloud für diese Boxen nicht an. |
| **Creative Tonies** (Kreativ-Tonies) | Kapitel, Hochladen, Sortieren, Umbenennen |
| **Content Tonies** und **Content Discs** des Kontos | Sperre, Serien-ID und auf welcher Box sie stehen; bei Tonies auch Kapitel, Sprache und Tunes |

Kopfhörer erscheinen als eigenes Gerät, sobald sie zu einer Toniebox 2 gehören. Nötig ist ein tonies-Konto; Boxen ohne tonies-Cloud (zum Beispiel mit eigenem Server) werden nicht unterstützt.

---

<!-- ha-marketplace:exclude-start -->
## Installation über Marketplace / HACS

**Nötig ist Home Assistant 2026.12 oder neuer.** Der eingebaute **Marketplace** ist der Nachfolger von HACS: **Einstellungen → Marketplace** öffnen, nach **Toniebox** suchen und herunterladen. Falls die Integration nicht gelistet ist, `https://github.com/git4sim/HA-Toniebox` als benutzerdefiniertes Repository vom Typ **Integration** hinzufügen.

**Mit installiertem HACS**:

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=git4sim&repository=HA-Toniebox&category=integration)

> [!NOTE]
> Falls der Button nicht funktioniert: `https://github.com/git4sim/HA-Toniebox` in HACS manuell als Custom Repository vom Typ **Integration** hinzufügen, nach **Toniebox** suchen und herunterladen.

**Home Assistant 2026.3 bis 2026.11**: beim Herunterladen die Version 4.2.0 wählen, sie ist die letzte für diese Versionen.

Nach dem Download Home Assistant neu starten.

### Manuelle Installation

Den Ordner `custom_components/toniebox/` aus dem [neuesten Release](https://github.com/git4sim/HA-Toniebox/releases/latest) in das HA-Konfigurationsverzeichnis kopieren:

```
/config/custom_components/toniebox/
```

Home Assistant neu starten.

<!-- ha-marketplace:exclude-end -->

---

## Einrichtung

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=toniebox)

> [!NOTE]
> Falls der Button nicht funktioniert: **Einstellungen → Geräte & Dienste → Integration hinzufügen** und nach **Toniebox** suchen.

E-Mail-Adresse und Passwort des Toniebox-Kontos eingeben (dieselben Zugangsdaten wie in der [Toniebox App](https://tonies.com) oder auf [my.tonies.com](https://my.tonies.com)).

| Parameter | Beschreibung |
|---|---|
| **E-Mail** | E-Mail-Adresse deines tonies-Kontos. Sie kennzeichnet das Konto, jedes Konto lässt sich deshalb nur einmal hinzufügen. |
| **Passwort** | Passwort dieses Kontos. Die Integration prüft die Anmeldung, bevor der Eintrag angelegt wird. Zum späteren Ändern **Einstellungen → Geräte & Dienste → Toniebox** öffnen und im Drei-Punkte-Menü des Eintrags **Neu konfigurieren** wählen. Lehnt die Cloud die Anmeldung ab, fragt Home Assistant von selbst nach dem neuen Passwort. |

Weitere Optionen gibt es nicht. Alle Tonieboxen, Creative Tonies und Haushalte des Kontos werden automatisch angelegt.

### Datenaktualisierung und Cloud-Ausfälle

- Die Integration liest alle Daten **einmal beim Start** und danach **alle 5 Minuten** aus der tonies-Cloud. Die Toniebox 2 (TNG) schickt zusätzlich Live-Updates (Wiedergabe, Lautstärke, aufgelegte Figur, Batterie, Kopfhörer, Schlaftimer) über den Echtzeitkanal ICI.
- Eine Änderung in der tonies-App zeigt Home Assistant deshalb erst nach bis zu 5 Minuten. Die Buttons **Aktualisieren** lesen die Daten sofort.
- Neue Tonieboxen, Figuren, Discs, Haushalte und Schlafenszeiten erscheinen mit der nächsten Abfrage von selbst; Geräte, die nicht mehr zum Konto gehören, werden nach etwa einer Stunde entfernt, damit eine kurze Störung der Cloud nichts löscht. Auf ihrer Geräteseite lassen sie sich auch früher löschen.
- Ist die tonies-Cloud nicht erreichbar (Netzwerkfehler, Zeitüberschreitung, HTTP 5xx), werden die Entitäten bis zur nächsten erfolgreichen Abfrage **nicht verfügbar**. Fehlt nur ein Teil der Antwort, betrifft das nur dessen Entitäten. Im Log steht **eine** Info-Meldung beim Ausfall und **eine**, sobald die Verbindung wieder steht, nicht eine Meldung pro Versuch.
- Bricht der Echtzeitkanal ab, baut die Integration ihn selbst wieder auf, auch nach einer Erneuerung des Zugriffstokens. Pro Unterbrechung erscheint höchstens eine Info-Meldung.
- Wird das Passwort abgelehnt, startet Home Assistant die erneute Authentifizierung, statt endlos weiter zu versuchen.

---

## Entfernen

1. **Einstellungen → Geräte & Dienste → Toniebox** öffnen, beim Eintrag das Drei-Punkte-Menü öffnen und **Löschen** wählen. Damit verschwinden alle Geräte und Entitäten des Kontos. Dein tonies-Konto und die Inhalte deiner Creative Tonies bleiben unverändert.
2. Optional die Dateien der Integration entfernen: im Marketplace / in HACS **Toniebox** öffnen und **Entfernen** wählen; nach einer manuellen Installation den Ordner `/config/custom_components/toniebox/` löschen.
3. Home Assistant neu starten.

---

## Gerätehierarchie

Die Integration erstellt eine logische Gerätehierarchie in Home Assistant:

```
Haushalt (Hub)
├── Toniebox 1       →  Media Player · Switches · Sensoren · Buttons · Select
├── Toniebox 2       →  ...
├── Creative Tonie A →  Media Player · Kapitel · Dauer · Sort/Clear Buttons · Live/Privat Switch
└── Creative Tonie B →  ...
```

Jedes Gerät erscheint unter **Einstellungen → Geräte & Dienste → Toniebox** mit seinen eigenen Entities.

---

## Entities

Die Entitäts-IDs gelten für neue Installationen mit Deutsch als Sprache von Home Assistant; andere Sprachen verwenden die übersetzten Namen. Entitäten, die du schon hast, behalten ihre ID. „Toniebox 1“ steht für alle Boxen ohne die Funktionen der Toniebox 2 (TNG).

Einstellungen stehen auf der Geräteseite in der Kategorie **Konfiguration**, Hintergrundwerte unter **Diagnose**.

### Haushalt (Hub-Gerät)

| Entität | Entitäts-ID | Beschreibung |
|---|---|---|
| Konto | `sensor.<haushalt>_konto` | Angemeldetes Konto (E-Mail). |
| Kreativ-Tonies | `sensor.<haushalt>_kreativ_tonies` | Anzahl der Kreativ-Tonies. |
| Content Tonies | `sensor.<haushalt>_content_tonies` | Anzahl der Content Tonies. |
| Content Discs | `sensor.<haushalt>_content_discs` | Anzahl der Content Discs. |
| Tonieboxen | `sensor.<haushalt>_tonieboxen` | Anzahl der Tonieboxen. |
| Kinder | `sensor.<haushalt>_kinder` | Anzahl der Kinderprofile. |
| Mitglieder | `sensor.<haushalt>_mitglieder` | Anzahl der Haushaltsmitglieder. |
| Benachrichtigungen | `sensor.<haushalt>_benachrichtigungen` | Anzahl der Benachrichtigungen des Kontos. |
| Offene Einladungen | `sensor.<haushalt>_offene_einladungen` | Anzahl offener Einladungen, mit den Einladungen als Attribut. |
| Alle aktualisieren | `button.<haushalt>_alle_aktualisieren` | Liest alle Daten sofort neu aus der Cloud. |

### Pro Toniebox

| Entität | Entitäts-ID | Beschreibung | Verfügbar für |
|---|---|---|---|
| Player | `media_player.<toniebox>` | Aktuelles Kapitel, Cover, Fortschritt und Wiedergabezustand. Bei der Toniebox 2 zusätzlich Play/Pause, Kapitel vor/zurück, Kapitel-Auswahl, Lautstärke und Schlafenlegen (Ausschalten). | alle |
| Bild | `image.<toniebox>_bild` | Bild der Box in ihrer Farbe. | alle |
| Aktuelle Figur | `sensor.<toniebox>_aktuelle_figur` | Aufgelegte Figur (Name). | alle |
| Aktuelle Figur ID | `sensor.<toniebox>_aktuelle_figur_id` | Aufgelegte Figur (Tonie-ID), praktisch als Auslöser für Automationen. | alle |
| Einstellungen übertragen | `sensor.<toniebox>_einstellungen_ubertragen` | Ob die Box die letzten Einstellungen erhalten hat (`yes` / `no`). | alle |
| Firmware | `sensor.<toniebox>_firmware` | Firmware-Version. | alle |
| Online-Status | `sensor.<toniebox>_online_status` | Status laut Cloud, zum Beispiel `connected` oder `offline`. | alle |
| Generation | `sensor.<toniebox>_generation` | Generation der Box, zum Beispiel `classic`, `rosered` oder `tng`. | alle |
| Zuletzt gesehen | `sensor.<toniebox>_zuletzt_gesehen` | Letzter Kontakt der Box mit der Cloud. Standardmäßig deaktiviert. | alle |
| Hinzugefügt am | `sensor.<toniebox>_hinzugefugt_am` | Wann die Box zum Konto hinzugefügt wurde. Standardmäßig deaktiviert. | alle |
| Features | `sensor.<toniebox>_features` | Funktionen, die die Box unterstützt. Standardmäßig deaktiviert. | alle |
| Zeitzone | `sensor.<toniebox>_zeitzone` | Zeitzone der Box. Standardmäßig deaktiviert. | alle |
| Setup-WLAN (SSID) | `sensor.<toniebox>_setup_wlan_ssid` | Name des Setup-WLANs der Box. Standardmäßig deaktiviert. | alle |
| Aktuelle Batterie | `sensor.<toniebox>_aktuelle_batterie` | Ladestand, unbekannt solange die Box offline ist. | Toniebox 2 |
| Aktueller Batteriestatus | `sensor.<toniebox>_aktueller_batteriestatus` | Ladestatus, unbekannt solange die Box offline ist. | Toniebox 2 |
| Letzte Batterie | `sensor.<toniebox>_letzte_batterie` | Letzter bekannter Ladestand. | Toniebox 2 |
| Letzter Batteriestatus | `sensor.<toniebox>_letzter_batteriestatus` | Letzter bekannter Ladestatus. | Toniebox 2 |
| Zuletzt online | `sensor.<toniebox>_zuletzt_online` | Wann die Box zuletzt mit der Cloud verbunden war. | Toniebox 2 |
| Audioausgabe | `sensor.<toniebox>_audioausgabe` | Worüber der Ton läuft: Lautsprecher oder Kopfhörer. | Toniebox 2 |
| Schlafenszeit-Farbe | `sensor.<toniebox>_schlafenszeit_farbe` | Farbe des Nachtlichts. | Toniebox 2 |
| Nächster Wecker | `sensor.<toniebox>_nachster_wecker` | Nächste Weckzeit der aktiven Schlafenszeiten. Das Attribut `schedule` ist der zugehörige Zeitplan, `schedules` listet alle. | Toniebox 2 |
| Online | `binary_sensor.<toniebox>_online` | Ob die Box verbunden ist. Toniebox 1: ob sie sich in den letzten 30 Minuten bei der Cloud gemeldet hat. | alle |
| LED aktiv | `binary_sensor.<toniebox>_led_aktiv` | Ob LED oder Lichtring laut Einstellung an ist. | alle |
| Wird geladen | `binary_sensor.<toniebox>_wird_geladen` | Ob die Box lädt, unbekannt solange sie offline ist. | Toniebox 2 |
| Schlaftimer aktiv | `binary_sensor.<toniebox>_schlaftimer_aktiv` | Ob ein Schlaftimer läuft. Das Attribut `sleep_until` zeigt die Einschlafzeit, `alarm` den gestellten Wecker. | Toniebox 2 |
| Klappsen zum Überspringen | `switch.<toniebox>_klappsen_zum_uberspringen` | Kapitel über die Ohren oder durch Klopfen überspringen. | alle |
| Neigen zum Zurück- und Vorspulen | `switch.<toniebox>_neigen_zum_zuruck_und_vorspulen` | Durch Neigen der Box zurück- und vorspulen. | alle |
| Offline-Modus | `switch.<toniebox>_offline_modus` | Offline-Modus der Box. Nur lesbar: ändern lässt er sich nur an der Box. | alle |
| Kippen & Klopfen | `switch.<toniebox>_kippen_klopfen` | Steuerung durch Kippen und Klopfen. | Toniebox 1 |
| Name des Zeitplans | `switch.<toniebox>_<zeitplan>` | Ein Schalter pro Schlafenszeit, schaltet sie ein oder aus. | Toniebox 2 |
| LED-Helligkeit | `select.<toniebox>_led_helligkeit` | Helligkeit der LED. | Toniebox 1 |
| Klopf-Richtung | `select.<toniebox>_klopf_richtung` | Seite, auf die für das nächste Kapitel geklopft wird. | Toniebox 1 |
| Klapps-Richtung | `select.<toniebox>_klapps_richtung` | Ohr, das zum nächsten Kapitel springt. | Toniebox 2 |
| Altersmodus | `select.<toniebox>_altersmodus` | Altersmodus `1+` oder `3+`. | Boxen mit dieser Funktion |
| Boxsprache | `select.<toniebox>_boxsprache` | Sprache der Box. | Boxen mit dieser Funktion |
| Max. Lautstärke Box | `number.<toniebox>_max_lautstarke_box` | Maximale Lautstärke des Lautsprechers. | alle |
| Max. Kopfhörerlautstärke | `number.<toniebox>_max_kopfhorerlautstarke` | Maximale Lautstärke der Kopfhörer. | alle |
| Schlafenszeit Max. Lautstärke Box | `number.<toniebox>_schlafenszeit_max_lautstarke_box` | Maximale Lautstärke des Lautsprechers zur Schlafenszeit. | Toniebox 2 |
| Schlafenszeit Max. Kopfhörerlautstärke | `number.<toniebox>_schlafenszeit_max_kopfhorerlautstarke` | Maximale Lautstärke der Kopfhörer zur Schlafenszeit. | Toniebox 2 |
| Helligkeit Ring | `number.<toniebox>_helligkeit_ring` | Helligkeit des Lichtrings. | Toniebox 2 |
| Schlafenszeit Helligkeit Ring | `number.<toniebox>_schlafenszeit_helligkeit_ring` | Helligkeit des Lichtrings zur Schlafenszeit. | Toniebox 2 |
| Aktualisieren | `button.<toniebox>_aktualisieren` | Liest die Daten sofort neu aus der Cloud. | alle |
| Auf Werkseinstellungen zurücksetzen | `button.<toniebox>_auf_werkseinstellungen_zurucksetzen` | Setzt die Einstellungen der Box auf Werkseinstellungen zurück. Standardmäßig deaktiviert. | alle |

Kopfhörer sind ein eigenes Gerät unter ihrer Toniebox 2:

| Entität | Entitäts-ID | Beschreibung |
|---|---|---|
| Verbunden | `binary_sensor.<kopfhoerer>_verbunden` | Ob Kopfhörer verbunden sind. |
| Kopfhörer-Batterie | `sensor.<kopfhoerer>_kopfhorer_batterie` | Ladestand der Kopfhörer. |
| Farbe | `sensor.<kopfhoerer>_farbe` | Farbe der Kopfhörer. |

### Pro Creative Tonie

| Entität | Entitäts-ID | Beschreibung |
|---|---|---|
| Player | `media_player.<tonie>` | Cover-Bild und Kapitel. |
| Kapitel | `sensor.<tonie>_kapitel` | Anzahl der Kapitel, mit der Kapitelliste als Attribut. |
| Gesamtdauer | `sensor.<tonie>_gesamtdauer` | Gesamtdauer in Minuten. |
| Freie Zeit | `sensor.<tonie>_freie_zeit` | Freier Platz in Minuten. Standardmäßig deaktiviert. |
| Transkodierung | `sensor.<tonie>_transkodierung` | Ob die Cloud gerade Kapitel umwandelt (`active` / `inactive`). Standardmäßig deaktiviert. |
| Nur in diesem Haushalt abspielen | `switch.<tonie>_nur_in_diesem_haushalt_abspielen` | Der Tonie spielt nur auf den Boxen dieses Haushalts. |
| Live-Funktion | `switch.<tonie>_live_funktion` | Live-Funktion des Tonies. |
| Beim Wechsel mischen | `switch.<tonie>_beim_wechsel_mischen` | **Nur lokal**: mischt die Kapitel dieses Tonies, sobald ein *anderer* Tonie ihn auf einer Box ersetzt, siehe unten. |
| Nach Titel sortieren | `button.<tonie>_nach_titel_sortieren` | Sortiert die Kapitel nach Titel. |
| Nach Dateiname sortieren | `button.<tonie>_nach_dateiname_sortieren` | Sortiert die Kapitel nach Dateiname. |
| Nach Datum sortieren | `button.<tonie>_nach_datum_sortieren` | Sortiert die Kapitel nach Datum. |
| Kapitel mischen | `button.<tonie>_kapitel_mischen` | Mischt die Kapitel. |
| Alle Kapitel löschen | `button.<tonie>_alle_kapitel_loschen` | Entfernt alle Kapitel. Standardmäßig deaktiviert. |
| Aktualisieren | `button.<tonie>_aktualisieren` | Liest die Daten sofort neu aus der Cloud. |

> **Beim Wechsel mischen** (`switch.<tonie>_beim_wechsel_mischen`) ist ein rein lokaler Schalter ohne Entsprechung in der Tonie Cloud:
> - Nur die *Verdrängung* zählt: Gemischt wird der Tonie, der auf einer Box durch einen **anderen** Tonie ersetzt wird. Das bloße Abnehmen (Box wird leer) löst kein Mischen aus — so kannst du ihn abnehmen und später wieder auflegen, um weiterzuhören.
> - Nur **Kreativ-Tonies** mit **≥ 2 Kapiteln** werden gemischt.
> - Jedes Mischen löst ein vollständiges Neu-Transkodieren in der Tonie Cloud aus (typisch 1–60 s) — das ist normal, kein Fehler.
> - In Echtzeit auf der Toniebox 2 (TNG) über den Push-Kanal der Cloud; auf klassischen (Nicht-TNG) Boxen gibt es aktuell keine Placement-Datenquelle, um einen Wechsel zu erkennen — funktioniert daher nur auf TNG.

### Pro Content Tonie und Content Disc

| Entität | Entitäts-ID | Beschreibung | Verfügbar für |
|---|---|---|---|
| Gerade aktiv | `binary_sensor.<tonie>_gerade_aktiv` | Ob die Figur gerade auf einer Box steht. | Content Tonies und Content Discs |
| Aktuelle Box | `sensor.<tonie>_aktuelle_box` | Box, auf der die Figur steht. | Content Tonies und Content Discs |
| Im Haushalt gesperrt | `binary_sensor.<tonie>_im_haushalt_gesperrt` | Ob die Figur für den Haushalt gesperrt ist. | Content Tonies und Content Discs |
| Im Haushalt sperren | `switch.<tonie>_im_haushalt_sperren` | Sperrt die Figur für den Haushalt. | Content Tonies und Content Discs |
| Serien-ID | `sensor.<tonie>_serien_id` | Serien-ID der Figur. | Content Tonies und Content Discs |
| Kapitel | `sensor.<tonie>_kapitel` | Anzahl der Kapitel. | Content Tonies |
| Gesamtdauer | `sensor.<tonie>_gesamtdauer` | Gesamtdauer in Minuten. | Content Tonies |
| Transkodierung aktiv | `binary_sensor.<tonie>_transkodierung_aktiv` | Ob die Cloud gerade Inhalte umwandelt. | Content Tonies |
| Boxsprache | `select.<tonie>_boxsprache` | Sprache des Inhalts. Standardmäßig deaktiviert. | Content Tonies |
| Tune entfernen | `button.<tonie>_tune_entfernen` | Entfernt den Tune und stellt den Originalinhalt wieder her. Standardmäßig deaktiviert. | Content Tonies |

---

## Services

### `toniebox.sort_chapters` — Kapitel sortieren

```yaml
service: toniebox.sort_chapters
data:
  entity_id: media_player.mein_tonie
  sort_by: title   # title | filename | date | random
```

> `random` mischt die Kapitel in eine neue zufällige Reihenfolge. Wie jede Umsortierung löst das ein vollständiges Neu-Transkodieren des Tonies in der Tonie Cloud aus (typisch 1–60 s). Es werden mindestens 2 Kapitel benötigt.

### `toniebox.clear_chapters` — Alle Kapitel löschen

```yaml
service: toniebox.clear_chapters
data:
  entity_id: media_player.mein_tonie
```

### `toniebox.remove_chapter` — Einzelnes Kapitel löschen

```yaml
service: toniebox.remove_chapter
data:
  entity_id: media_player.mein_tonie
  chapter_id: "abc123"
```

> Die Kapitel-IDs stehen als Attribut `chapters` am Media Player oder Kapitel-Sensor.

### `toniebox.move_chapter` — Kapitel verschieben

```yaml
service: toniebox.move_chapter
data:
  entity_id: media_player.mein_tonie
  chapter_id: "abc123"
  direction: up   # up | down
```

### `toniebox.upload_audio` — Audio hochladen

```yaml
service: toniebox.upload_audio
data:
  entity_id: media_player.mein_tonie
  file_path: /config/tonie_audio/geschichte.mp3
  title: "Meine Geschichte"   # optional
```

Unterstützte Formate: `mp3`, `ogg`, `wav`, `flac`, `m4a`, `aac`, `opus`.

Diese Action dürfen nur Home-Assistant-Administratoren aufrufen (Automationen und Skripte funktionieren weiterhin), da sie eine Datei vom Host liest.

### `toniebox.rename_tonie` — Tonie umbenennen

```yaml
service: toniebox.rename_tonie
data:
  entity_id: media_player.mein_tonie
  name: "Schlaf Tonie"
```

### `toniebox.rename_toniebox` — Toniebox umbenennen

```yaml
service: toniebox.rename_toniebox
data:
  entity_id: media_player.meine_toniebox
  name: "Kinderzimmer"
```

### `toniebox.sleeptimer` — Schlaftimer (nur Toniebox 2 / TNG)

Startet einen Schlaftimer: Die Box schläft nach der angegebenen Minutenzahl von
selbst ein. Mit `0` wird ein laufender Timer abgebrochen.

```yaml
service: toniebox.sleeptimer
data:
  entity_id: media_player.meine_toniebox
  minutes: 30   # 0 = laufenden Timer abbrechen
```

> Das Setzen eines Timers hat keinen sofort sichtbaren Effekt — die Box spielt
> weiter und schläft erst später ein. Zur Kontrolle
> `binary_sensor.<toniebox>_schlaftimer_aktiv` (Attribut `sleep_until`) beobachten.

Der Wecker, der am Ende des Timers losgeht, ist Teil desselben Befehls und muss
explizit gesetzt werden — ohne ihn schläft die Box ein und wacht nie von selbst auf:

```yaml
service: toniebox.sleeptimer
data:
  entity_id: media_player.meine_toniebox
  minutes: 480            # maximal 1092, siehe unten
  one_time_alarm: true    # ein Einmal-Wecker muss jeden Tag neu gesetzt werden
  alarm:
    tone: "alarmLoop1.opus"
    volume: 100
    morning_light: true
```

> Die Dauer wird auf der Box als 16-Bit-Wert in Sekunden gespeichert, daher ist
> **1092 Minuten** das Maximum; größere Werte laufen still um (1093 min werden als
> 44 s angewandt). Der Wecker fällt am Ende des Timers, nicht zu einer festen Uhrzeit —
> eine feste Aufstehzeit heißt, den Timer so zu setzen, dass er zu dieser Zeit endet.

### `toniebox.set_bedtime_schedule` / `toniebox.delete_bedtime_schedule` — Schlafenszeiten (nur TNG)

Die wiederkehrenden Zeitpläne aus der tonies-App. Ohne `schedule_id` wird ein neuer
angelegt, mit `schedule_id` werden nur die angegebenen Felder geändert:

```yaml
service: toniebox.set_bedtime_schedule
data:
  entity_id: media_player.meine_toniebox
  name: Schultage
  sleep_time: "19:00"
  wakeup_time: "06:40"
  days: [monday, tuesday, wednesday, thursday, friday]
  enabled: true
  alarm_enabled: true
  alarm_tone: "alarmLoop1.opus"
  alarm_volume: 50
  alarm_morning_light: false
```

> Ein Zeitplan allein lässt die Box **nicht** klingeln — der Wecker muss trotzdem jeden
> Abend mit `toniebox.sleeptimer` gestellt werden (siehe Wecker-Beispiel unten).

### `toniebox.redeem_content_token` — Content Token einlösen

```yaml
service: toniebox.redeem_content_token
data:
  entity_id: media_player.mein_tonie
  token: "TOKEN123"
```

### `toniebox.apply_tune` — Tune auf Tonie aufspielen

```yaml
service: toniebox.apply_tune
data:
  entity_id: media_player.mein_tonie
  tune_id: "tune-id-xyz"
```

### `toniebox.remove_tune` — Tune entfernen (Original wiederherstellen)

```yaml
service: toniebox.remove_tune
data:
  entity_id: media_player.mein_tonie
```

### `toniebox.redeem_voucher` — Gutscheincode einlösen

```yaml
service: toniebox.redeem_voucher
data:
  code: "GUTSCHEIN123"
```

### `toniebox.dismiss_all_notifications` — Alle Benachrichtigungen löschen

```yaml
service: toniebox.dismiss_all_notifications
```

### `toniebox.accept_invitation` / `toniebox.decline_invitation` — Einladung annehmen/ablehnen

```yaml
service: toniebox.accept_invitation
data:
  invitation_id: "einladungs-id"
```

### Felder der Actions

| Action | Feld | Beschreibung |
|---|---|---|
| alle mit Tonie oder Box | `entity_id` | Die `media_player`-Entität des Kreativ-Tonies oder der Toniebox, Pflichtfeld |
| `sort_chapters` | `sort_by` | `title` (Standard), `filename`, `date` oder `random` |
| `remove_chapter`, `move_chapter` | `chapter_id` | ID des Kapitels, Pflichtfeld |
| `move_chapter` | `direction` | `up` (Standard) oder `down` |
| `upload_audio` | `file_path` | Absoluter Pfad der Datei auf dem Home-Assistant-Host, Pflichtfeld |
| | `title` | Titel des Kapitels, sonst der Dateiname |
| `rename_tonie`, `rename_toniebox` | `name` | Der neue Name, Pflichtfeld |
| `sleeptimer` | `minutes` | 0 bis 1092, Pflichtfeld; 0 bricht den Timer ab |
| | `one_time_alarm` | Der Wecker klingelt einmal, Standard `false` |
| | `alarm` | `tone`, `volume` (0–100, Standard 100) und `morning_light` (Standard `true`) |
| `set_bedtime_schedule` | `schedule_id` | Zeitplan, der geändert wird; ohne entsteht ein neuer |
| | `name`, `sleep_time`, `wakeup_time`, `days`, `enabled` | Name, Zeiten (`HH:MM`), Wochentage (`monday` … `sunday`) und ob der Zeitplan aktiv ist |
| | `alarm_enabled`, `alarm_tone`, `alarm_volume`, `alarm_morning_light` | Wecker des Zeitplans |
| `delete_bedtime_schedule` | `schedule_id` | Zeitplan, der gelöscht wird, Pflichtfeld; siehe Attribut `schedules` am Sensor **Nächster Wecker** |
| `redeem_content_token` | `token` | Token, das eingelöst wird, Pflichtfeld |
| `apply_tune` | `tune_id` | ID des Tunes, Pflichtfeld |
| `redeem_voucher` | `code` | Gutscheincode, Pflichtfeld |
| `accept_invitation`, `decline_invitation` | `invitation_id` | ID der Einladung, Pflichtfeld: der Wert `token` des Eintrags im Attribut `invitations` des Sensors **Offene Einladungen** |

---

## Automations-Beispiele

### Licht einschalten wenn Lieblings-Tonie aufgelegt wird

```yaml
automation:
  trigger:
    - platform: state
      entity_id: binary_sensor.benjamin_bluemchen_gerade_aktiv
      to: "on"
  action:
    - service: light.turn_on
      target:
        entity_id: light.kinderzimmer
```

### Automatischer Schlaftimer für eine bestimmte Figur (TNG)

Startet beim Auflegen einer Einschlaf-Figur einen 60-Minuten-Timer und bricht
ihn beim Hochnehmen ab (nutzt den `aktuelle_figur_id`-Sensor und die
`sleeptimer`-Action):

```yaml
automation:
  alias: Toniebox - Automatischer Schlaftimer
  triggers:
    - trigger: state
      entity_id: sensor.toniebox_aktuelle_figur_id
      to: "6B6A3428500304E0"          # Einschlaf-Figur -> Timer starten
      id: figur_aufgelegt
    - trigger: state
      entity_id: sensor.toniebox_aktuelle_figur_id
      from: "6B6A3428500304E0"        # entfernt -> Timer abbrechen
      id: figur_entfernt
  actions:
    - choose:
        - conditions: [{ condition: trigger, id: figur_aufgelegt }]
          sequence:
            - action: toniebox.sleeptimer
              data: { entity_id: media_player.toniebox, minutes: 60 }
        - conditions: [{ condition: trigger, id: figur_entfernt }]
          sequence:
            - action: toniebox.sleeptimer
              data: { entity_id: media_player.toniebox, minutes: 0 }
```

### Wecker an Wochentagen aus einer Schlafenszeit (TNG)

Die Box nimmt den Wecker nur an, solange sie online ist — also jeden Abend beim
Online-Gehen stellen, mit der nächsten Weckzeit aus dem Sensor `nachster_wecker`:

```yaml
automation:
  alias: Toniebox - Wecker stellen
  triggers:
    - trigger: state
      entity_id: binary_sensor.toniebox_online
      from: "off"
      to: "on"
  conditions:
    - "{{ states('sensor.toniebox_nachster_wecker') not in ['unknown', 'unavailable'] }}"
  actions:
    - delay: "00:00:30"   # direkt nach dem Online-Gehen ignoriert die Box Befehle
    - variables:
        s: "{{ state_attr('sensor.toniebox_nachster_wecker', 'schedule') }}"
    - action: toniebox.sleeptimer
      data:
        entity_id: media_player.toniebox
        minutes: >
          {{ ((as_datetime(states('sensor.toniebox_nachster_wecker')) - now())
              .total_seconds() / 60) | round(0, 'ceil') | int }}
        one_time_alarm: true
        alarm:
          tone: "{{ s.alarmTone }}"
          volume: "{{ s.alarmVolume }}"
          morning_light: "{{ s.alarmMorningLight }}"
```

### Lautstärke tagsüber 100 %, nachts auf 50 % reduzieren

```yaml
automation:
  - alias: "Toniebox Lautstärke Tag"
    trigger:
      - platform: time
        at: "07:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.kinderzimmer_max_lautstarke_box
        data:
          value: 100

  - alias: "Toniebox Lautstärke Nacht"
    trigger:
      - platform: time
        at: "20:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.kinderzimmer_max_lautstarke_box
        data:
          value: 50
```

### Benachrichtigung wenn Toniebox offline geht

```yaml
automation:
  trigger:
    - platform: state
      entity_id: binary_sensor.kinderzimmer_online
      to: "off"
      for: "00:05:00"
  action:
    - service: notify.mobile_app
      data:
        message: "Toniebox Kinderzimmer ist seit 5 Minuten offline."
```

---

## Dashboard-Beispiel

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: media_player.meine_toniebox
    show_name: true
    show_state: true
  - type: entities
    title: Creative Tonie
    entities:
      - sensor.mein_tonie_kapitel
      - sensor.mein_tonie_gesamtdauer
      - sensor.mein_tonie_freie_zeit   # standardmäßig deaktiviert
      - switch.mein_tonie_beim_wechsel_mischen
  - type: horizontal-stack
    cards:
      - type: button
        entity: button.mein_tonie_alle_kapitel_loschen   # standardmäßig deaktiviert
        name: "Leeren"
      - type: button
        entity: button.mein_tonie_nach_titel_sortieren
        name: "A–Z"
      - type: button
        entity: button.mein_tonie_aktualisieren
        name: "Aktualisieren"
```

---

## Bekannte Einschränkungen

- Die Integration braucht die tonies-Cloud und eine Internetverbindung. Mit der Box selbst spricht sie nicht direkt.
- Fernsteuerung, Batterie, Kopfhörer, Schlaftimer und Schlafenszeiten gibt es nur bei der Toniebox 2. Auch die aufgelegte Figur meldet die Cloud bei einer Toniebox 1 derzeit nicht.
- Kapitel vor und zurück braucht das aktuelle Kapitel, und das meldet die Box nur, während sie spielt.
- Der Offline-Modus lässt sich nur lesen. Ändern muss man ihn an der Box selbst.
- Die Box nimmt Befehle nur an, solange sie online ist. Aus der Ferne aufwecken lässt sie sich nicht.
- Nach jedem Hochladen, Sortieren oder Mischen wandelt die Cloud den Tonie neu um. Das dauert 1 bis 60 Sekunden.
- Name und Cover gibt es sicher nur für Figuren des Kontos. Von anderen wird gezeigt, was die Cloud über sie weiß.
- Gekaufte Inhalte lassen sich in Home Assistant weder herunterladen noch abspielen.

---

## Fehlerbehebung

| Problem | Ursache und Lösung |
|---|---|
| Die Einrichtung meldet **„Ungültige E-Mail-Adresse oder falsches Passwort“** | Die Anmeldung auf [my.tonies.com](https://my.tonies.com) prüfen. Die Integration kann sich nur mit E-Mail-Adresse und Passwort anmelden. |
| Alle Entitäten sind **nicht verfügbar** | Die tonies-Cloud oder deine Internetverbindung ist ausgefallen. Die Integration versucht es alle 5 Minuten erneut. Geht auch die tonies-App nicht, hilft nur warten. |
| Batterie, Wiedergabe oder Kopfhörer bleiben **unbekannt** | Dafür muss eine Toniebox 2 seit dem Start von Home Assistant online gewesen sein. Die Box aufwecken. |
| Ein Befehl an die Box **bewirkt nichts** oder endet mit einem Fehler | Die Box ist offline oder gerade erst online gegangen. Nach dem Online-Gehen etwa 30 Sekunden warten und erneut versuchen. |
| Eine neue Figur oder Box **fehlt** | Am Haushalt **Alle aktualisieren** drücken oder die nächste Abfrage abwarten. In der tonies-App muss sie sichtbar sein. |
| Home Assistant verlangt eine **erneute Anmeldung** | Die Cloud hat das Passwort abgelehnt, meist weil es geändert wurde. Das neue eingeben. |

Hilft das nicht, ein [Issue](https://github.com/git4sim/HA-Toniebox/issues) öffnen und die Diagnose anhängen: **Einstellungen → Geräte & Dienste → Toniebox**, Drei-Punkte-Menü, **Diagnose herunterladen**. E-Mail, Passwort, Namen, IDs und Adressen sind aus dieser Datei entfernt.

---

## Debug Logging

```yaml
logger:
  default: info
  logs:
    custom_components.toniebox: debug
```

Oder über **Einstellungen → Geräte & Dienste → Toniebox → Debug-Protokollierung aktivieren**.

> [!TIP]
> Debug-Logs sind besonders hilfreich wenn Creative Tonies oder Tonieboxen nicht korrekt angezeigt werden — sie zeigen die exakten API-Antwortfelder und helfen beim Diagnosieren von Parsing-Problemen.
>
> Sie enthalten MAC-Adressen, IDs und Namen aus dem Konto. Vor dem Veröffentlichen eines Logs entfernen.

---

## 🤖 Über Vibecoding

Diese Integration wurde mit **KI-Pair-Programming** ([Claude by Anthropic](https://anthropic.com)) entwickelt. Architektur, Authentifizierungsflow und alle Plattformen wurden iterativ mit KI-Unterstützung erstellt und gegen ein echtes Toniebox-Konto getestet.

Das bedeutet: Es funktioniert — aber **Randfälle können vorkommen**. PRs, Bug Reports und Verbesserungen sind herzlich willkommen!

---

## Quellen & Attribution

| Quelle | Lizenz | Verwendung |
|---|---|---|
| [Wilhelmsson177/tonie-api](https://github.com/Wilhelmsson177/tonie-api) | MIT | API-Endpoint-Recherche, Python-Konzept |
| [maximilianvoss/toniebox-api](https://github.com/maximilianvoss/toniebox-api) | Apache-2.0 | Konkrete API-URLs aus `Constants.java` |
| [toniebox-reverse-engineering/teddycloud](https://github.com/toniebox-reverse-engineering/teddycloud) | GPL-3.0 | Keycloak SSO Flow Dokumentation |
| [api.tonie.cloud/v2/doc](https://api.tonie.cloud/v2/doc/) | — | Offizielle REST API Dokumentation |

> Die verwendeten Endpunkte sind Teil der offiziellen Tonie Cloud API. Es werden keine DRM-Schutzmaßnahmen oder Zugriffskontrollen umgangen. Die Integration nutzt dieselbe API wie die offizielle App.

---

## Legal

- Veröffentlicht unter der **[MIT-Lizenz](LICENSE)**
- **Nicht verbunden mit Boxine GmbH**
- Toniebox® und Tonies® sind eingetragene Marken der Boxine GmbH
- Nutzung gemäß den [Nutzungsbedingungen](https://tonies.com/terms) von Boxine

---

<p align="center">Made with 🧸 + 🤖 + ☕ &nbsp;|&nbsp; <a href="https://github.com/git4sim/HA-Toniebox/issues">Report a bug / Bug melden</a></p>
