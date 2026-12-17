# Desk display (Android app) — design

Date: 2026-12-17 · Status: approved 2026-12-17 (landscape)

## Intent

The Xiaomi 13T is now a secondary phone (no SIM, airplane mode + Wi-Fi, debloated, no
notifications). It gets a job: a **glanceable screen next to the desk**, always on during the day.
One look from the desk, without picking up the iPhone, answers three things:

1. **What am I doing now, and what's next?** The Google Calendar is the study plan (one
   block per course session, each with its course colour), so "planning" means the
   current block and the next ones.
2. **What's the weather?** Milan, with the what-to-bring tip Home already computes.
3. **Is the NAS fine?** Only "tutto ok"; details appear only when something is wrong.

The phone's battery is shown at the top. Because HyperOS on this phone has no 80 % charge limit,
the display also **tells the owner when to plug it in and when to unplug it**, so the battery
(already at ~81 % health) cycles between roughly 25 % and 80 %.

It's a native Android app, not a web page: the owner asked for an app, and native gives the two
things a page can't do well here: reading the phone's own calendar and the battery directly,
and behaving like a fixture (starts by itself, keeps the screen on by day, lets it sleep at night).

## Goals

- **Readable from the desk chair**: big type, few items, one screen, no scrolling, landscape
  (the phone stands sideways on the desk).
- **Planning**: the block in progress with a progress bar and its end time, then the next 2–3
  blocks of today, each with its event colour. After the last block of the day, show the first
  block(s) of tomorrow under a "Domani" label. All-day events (e.g. the Italian holidays
  calendar) as one small line on top of the list.
- **Weather**: icon, temperature, and the tip line, from Home.
- **NAS status**: one line, "NAS ✓ tutto ok"; when Home has attention items, the line turns into
  the most important item's title (and a "+N" count), in the warning colour.
- **Battery**: level + charging state at the top, always visible.
- **Battery pushes to the iPhone** through Home's existing ntfy: "Carica lo schermo" at ≤ 25 %
  while not charging, "Stacca il caricatore" at ≥ 80 % while charging. The same message also
  shows on the display itself as a banner until the condition clears.
- **Fixture behaviour**: starts after a reboot, screen kept on 06:00–23:00 (the owner's day),
  screen allowed to turn off 23:00–06:00 and turned back on at 06:00.
- **Burn-in care** (AMOLED): black background, no large static bright areas, whole layout drifts
  a few px every minute (same idea as the TV page, `DRIFT_PX = 6`).

## Non-goals

- NAS numbers, charts or history (Mission Control does that).
- Interaction beyond a settings screen: no editing events, no tapping through to details.
- Working away from home: the phone stays on the desk on the home Wi-Fi.
- Play Store publishing, other users, other phones, tablets, portrait.

## Anti-goals (would be a failure even if it works)

- Burn-in marks on the panel.
- Notification noise: more than one push per plug/unplug event, or pushes at night for
  something that can wait.
- Personal data in the public repo: no NAS name, tailnet, token, ntfy topic, calendar content.
- Keeping the battery at 100 % on the charger all day.

## Constraints

- Phone: Xiaomi 13T, HyperOS 3 / Android 16, 1220×2712, AMOLED up to 144 Hz. Google account is
  signed in and the Google Calendar app syncs the calendars. DNS is AdGuard on the NAS.
- Home (stack `stacks/home`, Python stdlib, own code) already has: the weather module
  (`weather.py`, Open-Meteo, Milan, fixed zh/en copy), the attention engine (`attention.py`),
  `send_push()` to ntfy (`NTFY_URL` in `home/.env`), the admin cookie login, and HTTPS on
  `https://<nas-name>.<tailnet>.ts.net:3443` via Caddy (the name resolves to the LAN address at
  home through an AdGuard rewrite). Plain HTTP is redirected except for the TV paths.
- Repo `Achar0/nas-homelab` is **public**: the rules in its CLAUDE.md apply (no `.env`, tokens,
  hosts, ntfy topic; README services table + changelog updated on every change).
- Build machine: the owner's CachyOS laptop. No Android toolchain yet. User-local install only
  (JDK + Android command-line tools under `~/.local/share`), no system packages.

## Approaches considered

| | How | Trade-off |
|---|---|---|
| **A. Native app (picked)** | Kotlin + Jetpack Compose. Calendar from the phone's CalendarProvider, battery from the system, NAS status + weather from Home over HTTPS. | Needs the Android SDK on the laptop (~3–5 GB). Gets everything the owner wants, and the calendar never touches the NAS. |
| B. WebView shell + `/desk` page | Tiny app showing a Home page, battery passed in via a JS bridge. | Same SDK cost, but the calendar has to reach the NAS (secret iCal URL), and the screen logic splits across two places. |
| C. Installed web app (Brave "add to home screen") | A page in Home, fullscreen with an icon. | No SDK, but no start on boot, fragile screen-on, Battery API depends on the browser. Only "looks" like an app. |

The owner picked **A**.

## Design

### Data flow

```
 Xiaomi 13T (app)                                   NAS · Home (stacks/home)
 ───────────────                                    ────────────────────────
 CalendarProvider ──► planning (local)
 Battery broadcast ─► battery (local) ──POST /api/desk/battery──► battery rules ──► send_push (ntfy) ──► iPhone
                      every 60 s  ◄──GET /api/desk────────────── {status, weather}
```

### Home: two new endpoints

Both need `Authorization: Bearer <DESK_TOKEN>`. The token is a random value in `home/.env`
(`DESK_TOKEN`); with it unset, both endpoints answer 404 (feature off). Compared in constant
time. They are not part of the cookie login and give nothing else access.

- `GET /api/desk` →
  ```json
  {"status": {"ok": true, "items": [{"title": "...", "level": "warn|urgent"}]},
   "weather": { ...weather.fresh() output, or null... },
   "now": 1797528912}
  ```
  `status.items` comes from `LATEST["attention"]["items"]` (titles and levels only, most severe
  first). `ok` is true when there are no items. `weather` is the same object the TV page gets.
- `POST /api/desk/battery` with `{"level": 0–100, "charging": bool}` → `204`. Home keeps a
  small state machine (persisted with the attention state):
  - `low`: fires when level ≤ 25 and not charging; push "Carica lo schermo (N %)". Re-arms when
    charging starts.
  - `full`: fires when level ≥ 80 and charging; push "Stacca il caricatore (N %)". Re-arms when
    charging stops.
  - Pushes are normal priority (not the `URGENT:` style of attention pushes), and between 23:00
    and 06:00 they are held and sent at 06:00 only if the condition still holds.
  - The push switch in Home's settings (`rules["push"]`) also silences these.
  - Night charging is covered by HyperOS "ricarica ottimizzata" (on: `persist.vendor.night.charge`),
    which holds at 80 % overnight; the held "unplug" push is the fallback.

**Status titles stay as Home writes them (my call):** attention titles are English today; the app
shows them unchanged rather than keeping a second translated copy.

**Expected battery rhythm (my estimate):** black UI at low-to-mid brightness drains roughly
4–6 %/h, so 80 % → 25 % is about 10–14 hours: one charge a day. The thresholds (25/80) are my
call; they live in `desk.py` constants.

**Weather in Italian (my call):** the app's labels are Italian, so `weather.py` gets a fixed
Italian copy next to the zh/en ones (it stays the only place with weather copy, nothing machine
translated). The app shows the Italian tip.

### App

- **Package** `it.achar0.desk` (name **Desk**), min SDK 34, target the phone's SDK. One
  activity, Compose UI, no third-party libraries beyond AndroidX/Compose (HTTP with
  `HttpURLConnection`, JSON with `org.json`).
- **Settings screen** (first run, and long-press anywhere): Home URL, token, test button. Stored
  in the app's private preferences. Nothing personal is compiled into the APK.
- **Calendar**: `READ_CALENDAR`; read visible calendars' instances for today and tomorrow via
  `CalendarContract.Instances`, using `DISPLAY_COLOR` for the colour. A `ContentObserver` plus a
  1-minute tick keep it fresh. "Current block" = an instance with start ≤ now < end; overlapping
  blocks: the one that started last.
- **Battery**: `ACTION_BATTERY_CHANGED` receiver; posts to Home on every change of charging
  state, on crossing 25/80, and at least every 15 minutes. The on-screen banner is computed
  locally from the same thresholds, so it works even when the NAS is down.
- **NAS / weather**: `GET /api/desk` every 60 s. On failure keep the last data and show
  "NAS non raggiungibile" in place of the status line after 3 failed polls in a row (that is
  itself a useful status).
- **Screen**: `FLAG_KEEP_SCREEN_ON` between 06:00 and 23:00; cleared at 23:00 so the normal
  screen timeout turns it off. At 06:00 an exact alarm brings the activity to the front with
  `setTurnScreenOn(true)` + `setShowWhenLocked(true)`. Fullscreen, status and navigation bars
  hidden.
- **Start on boot**: a `BOOT_COMPLETED` receiver opens the activity. HyperOS needs the app's
  "Autostart" permission and no battery restriction; the setup step turns these on (via adb where
  possible) and the README says how.
- **Layout (landscape, 2712×1220)**, black background, white/grey text, colour only for event
  dots, warnings and the battery when low. Two columns: planning on the left (the main thing),
  clock, weather and NAS on the right:

  ```
  ┌──────────────────────────────────────────────────────────────┐
  │ Venerdì 18 dicembre                          ▮▮▮▯ 62%        │  date + battery
  │ [banner: Stacca il caricatore · 81%]   (only when needed)    │
  │                                     │                        │
  │ ● ORA  Course A · exercise set…     │   14:32                │  big clock
  │   ━━━━━━━━━━━━━──────── fino 16:15  │                        │
  │ ● 16:30  Course B · review          │   ☁️ 7°                │  weather
  │ ● 18:00  …                          │   porta l'ombrello     │
  │                                     │                        │
  │                                     │   NAS ✓ tutto ok       │  or top attention title
  └──────────────────────────────────────────────────────────────┘
  ```
  Orientation locked to landscape (either side).
  Everything drifts by up to 6 dp once a minute (dp, so it is the same distance on any screen density).

### Where things live

- App: `apps/desk/` in the nas-homelab repo (moved on 2026-12-17 to its own repo, Achar0/nas-homelab-desk) (Gradle project with wrapper), built locally,
  installed with `adb install`. Debug signing is fine (single phone, no store).
- Home changes: `server.py` (routes, `DESK_TOKEN`), a new `desk.py` (pure: response shape and
  battery state machine), `weather.py` (Italian copy), tests in `stacks/home/tests`.
- README: services table row, a short "Desk display" section (setup, token, HyperOS autostart),
  changelog entry. `.env.example` gets `DESK_TOKEN=`.

### Testing

- Home: unit tests for `desk.py` (thresholds, re-arming, night hold, push switch) and for the
  token check (missing, wrong, unset feature → 404).
- App: JVM unit tests for the pure parts (picking current/next blocks incl. overlaps and the
  "tomorrow" switch, banner thresholds, 06/23 schedule). Manual check on the phone: screenshots
  via adb at a few times of day (mocked clock in a debug build).

## Left to the builder

- Exact sizes, font weights and colours (follow the calm Apple-HIG style of Home/TV pages).
- How the 06:00 wake is scheduled (exact alarm vs. WorkManager) as long as it works on HyperOS.
- Whether the poll and battery report share one request.
- Gradle/AGP/Kotlin versions.

## Restyle (2026-12-17, approved)

Seen on the phone: long titles and the weather tip were cut with "…", so the owner couldn't read
them. Readable size from the chair was fine. Changes:

- Titles (current block, next blocks, all-day line), the weather tip and the NAS line wrap to at
  most **2 lines**; only text longer than that is ellipsized at the end of line 2.
- Columns 1.6 : 1 (was 1.35 : 1); clock 88 sp (was 108).
- Next blocks: **2** when a block is in progress, **3** otherwise (two-line titles don't fit more).
- Settings open with a **two-finger press held for 2 s** (a slow swipe used to trigger the
  one-finger long press by mistake).
