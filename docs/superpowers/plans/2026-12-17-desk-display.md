# Desk Display Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A native Android app ("Desk") that turns the Xiaomi 13T into a landscape desk display (planning, weather, NAS status, battery), plus two token-protected endpoints in Home that feed it and push charge/unplug reminders to the iPhone.

**Architecture:** Home (Python stdlib) gets a pure `desk.py` (response shape, battery state machine) wired into `server.py` as `GET /api/desk` and `POST /api/desk/battery` behind a bearer token. The app (Kotlin + Jetpack Compose, no third-party libs) reads the calendar and battery locally, polls Home every 60 s, keeps the screen on 06:00–23:00 and starts on boot.

**Tech Stack:** Python 3 stdlib + unittest (Home); Kotlin, Jetpack Compose, AndroidX, JUnit 4 (app); Gradle wrapper; adb.

**Spec:** `docs/superpowers/specs/2026-12-17-desk-display-design.md`

## Global Constraints

- Repo is public: no NAS name, tailnet, token, ntfy topic, IPs beyond `192.168.1.14`, calendar content or real API responses in any committed file. Commit as `Achar0 <98092805+Achar0@users.noreply.github.com>`, no Claude attribution lines.
- Every change updates README.md (services table, section, changelog) and `site/js/data.js` when a service/dependency changes.
- Home stays Python stdlib only. Existing `send_push(title, detail)` keeps its signature (tests monkeypatch it).
- `DESK_TOKEN` unset or empty → both desk endpoints answer 404.
- Thresholds: low = level ≤ 25 and not charging; full = level ≥ 80 and charging. Quiet hours 23:00–06:00 (Europe/Rome), held pushes go out at 06:00 only if the condition still holds.
- Push copy (Italian, fixed): `"Carica lo schermo (N %)"`, `"Stacca il caricatore (N %)"`; normal priority, not the `URGENT:` style.
- App: package `it.achar0.desk`, label `Desk`, minSdk 34, landscape locked (`sensorLandscape`), black background, drift ≤ 6 px once a minute, screen on 06:00–23:00.
- App HTTP with `HttpURLConnection`, JSON with `org.json`; Home URL and token only in the app's private preferences.
- Toolchain user-local only: JDK and Android SDK under `~/.local/share/` (no pacman/paru).

## Review Focus

1. **Battery hovering at a threshold** (79↔80 % while charging, 25↔26 % on battery): exactly one push per plug/unplug cycle; re-arm only on a charging-state change. → test in Task 1.
2. **NAS down or wrong token**: app keeps last data, after 3 failed polls shows "NAS non raggiungibile"; the settings test button tells "token sbagliato" (401) apart from "non raggiungibile" (network). → tests in Tasks 3 and 5.
3. **Calendar edge cases**: no permission, no events today, overlapping blocks, all-day/multi-day events (never the "current block"), last block over → tomorrow. → tests in Task 4.
4. **Reboot or clock change mid-day**: screen state computed from wall-clock time each tick, never from a stored "awake" flag. → test in Task 5.
5. **Long titles** (a 45-character study block title): one line, ellipsized, never pushing the right column off screen. → manual check in Task 6 screenshot step.

---

### Task 1: Home `desk.py` (pure logic)

**Files:**
- Create: `stacks/home/desk.py`
- Test: `stacks/home/tests/test_desk.py`

**Interfaces:**
- Produces:
  - `LOW = 25`, `FULL = 80`, `QUIET_FROM = 23`, `QUIET_UNTIL = 6`
  - `token_ok(header: str | None, token: str) -> bool` — `"Bearer <token>"`, `hmac.compare_digest`; empty `token` → False.
  - `status(items: list[dict]) -> dict` → `{"ok": bool, "items": [{"title", "level"}]}`, urgent before warn, input order otherwise.
  - `view(attention: dict, weather_fresh: dict | None, now: float) -> dict` → `{"status": status(...), "weather": weather_fresh, "now": int(now)}`
  - `battery(state: dict, level: int, charging: bool, local: datetime) -> list[str]` — mutates `state` (keys `armed_low`, `armed_full`, `held`, `last`), returns push titles to send now.
  - `due(state: dict, local: datetime) -> list[str]` — at/after 06:00 releases held titles whose condition still holds (checked against `state["last"]`), clears `held`.

- [ ] **Step 1: Write the failing tests** in `tests/test_desk.py` (unittest, same header as `test_attention.py`):
  - `test_token`: `token_ok("Bearer abc", "abc")` True; `"Bearer abd"`, `None`, `"abc"` False; `token_ok("Bearer ", "")` False.
  - `test_status_ok_and_order`: `status([])["ok"]` True; `status([{"title":"A","level":"warn",...},{"title":"B","level":"urgent",...}])["items"]` == `[{"title":"B","level":"urgent"},{"title":"A","level":"warn"}]`, extra keys dropped.
  - `test_low_fires_once`: fresh `state={}`, day time 14:00: `battery(state,30,False)` → `[]`; `25,False` → `["Carica lo schermo (25 %)"]`; `24,False` → `[]`; `26,False` then `25,False` → `[]` (hovering, Review Focus 1).
  - `test_low_rearms_on_charging`: after the low push, `30,True` → `[]`, then `25,False` → one push again.
  - `test_full_fires_once_and_rearms_on_unplug`: `80,True` → `["Stacca il caricatore (80 %)"]`; `79,True`, `80,True` → `[]`; `80,False` re-arms; `80,True` → push again.
  - `test_quiet_hours_hold_then_release`: at 23:30 `80,True` → `[]`; `due(state, 05:59)` → `[]`; `due(state, 06:00)` → `["Stacca il caricatore (80 %)"]`; second `due` → `[]`.
  - `test_held_dropped_if_condition_gone`: held full at 02:00, then `battery(state,85,False, 03:00)`; `due(06:00)` → `[]`.

- [ ] **Step 2: Run** `cd stacks/home && python3 -m unittest tests.test_desk -v` — Expected: FAIL (`ModuleNotFoundError: desk`).

- [ ] **Step 3: Implement `desk.py`** with the interfaces above. Fresh state counts as armed. Quiet = `local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL`; in quiet hours a firing title goes to `held` (deduplicated) instead of the return list.

- [ ] **Step 4: Run** the same command — Expected: all PASS.

- [ ] **Step 5: Commit** `git add stacks/home/desk.py stacks/home/tests/test_desk.py && git commit -m "Home: desk display logic (status view, battery reminders)"`

### Task 2: Italian weather copy

**Files:**
- Modify: `stacks/home/weather.py` (`CODES`, `UNKNOWN_CODE`, `ICE/RAIN/COLD/SUN`, `NOTHING`, `_tip`, `build`)
- Test: `stacks/home/tests/test_weather.py`

**Interfaces:**
- Produces: `build()` output gains `now["it"]` and `tip["it"]`; existing `zh`/`en` keys unchanged. The app (Task 5) reads `weather.now.temp`, `weather.now.icon`, `weather.tip.it`.

- [ ] **Step 1: Write failing tests**: `test_italian_copy_everywhere` — every value in `CODES` and `UNKNOWN_CODE` has 4 fields, the 4th a non-empty str; `test_tip_italian` — with the existing rainy fixture, `build(...)["tip"]["it"]` == `"Porta l'ombrello"`; with two hits joined by `" · "`; `NOTHING["it"]` == `"Bella giornata, niente di speciale"`.
- [ ] **Step 2: Run** `python3 -m unittest tests.test_weather -v` — Expected: FAIL.
- [ ] **Step 3: Implement**: add an Italian string to every copy tuple (fixed copy, written by hand: ICE `"Esci prima, strade scivolose"`, RAIN `"Porta l'ombrello"`, COLD `"Metti una giacca pesante"`, SUN `"Occhiali da sole e crema"`; codes in plain Italian, e.g. 0 `"Sereno"`, 3 `"Coperto"`, 61 `"Pioggia debole"`), and unpack 4-tuples in `build`/`_tip`.
- [ ] **Step 4: Run** `python3 -m unittest discover -s tests` — Expected: all PASS (TV tests untouched).
- [ ] **Step 5: Commit** `"Home: Italian weather copy for the desk display"`

### Task 3: Home routes, deploy, docs

**Files:**
- Modify: `stacks/home/server.py` (env `DESK_TOKEN`; `send_note()`; `do_GET`/`do_POST` routes before the login gate; `attention_tick` calls `desk.due`)
- Modify: `stacks/home/.env.example` (`DESK_TOKEN=` with a comment: random, `openssl rand -hex 32`)
- Modify: `README.md` (services table row "Desk display", section "Desk display", changelog), `site/js/data.js` (node `desk`, `needs: ["home"]`, under clients)
- Test: `stacks/home/tests/test_routes.py`

**Interfaces:**
- Consumes: Task 1 `desk.*`, Task 2 weather keys.
- Produces (HTTP, used by Task 5):
  - `GET /api/desk` + `Authorization: Bearer <token>` → 200 `desk.view(LATEST["attention"], weather.fresh(LATEST["weather"], now), now)`; wrong/missing token → 401 `{"error":"token"}`; `DESK_TOKEN` empty → 404.
  - `POST /api/desk/battery` `{"level": int 0–100, "charging": bool}` → 204; bad body → 400; token rules as above. State in `STATE["desk"]`, saved with `save_state()`.
  - `send_note(title: str, detail: str) -> None`: POST to `NTFY_URL`, headers `Title: <title>`, `Priority: default`, `Tags: battery`; no-op without `NTFY_URL`; errors logged.
- `DESK_TOKEN` is read per request (`E("DESK_TOKEN", "")`) so tests can set it.

- [ ] **Step 1: Write failing tests** in `test_routes.py`, class `Desk(Base)`, `setUp` sets `os.environ["DESK_TOKEN"]="t"*32`, patches `server.send_note` to collect titles:
  - `test_off_without_token_env`: env `""` → GET and POST 404.
  - `test_wrong_or_missing_token`: no header / `Bearer x` → 401, and the admin cookie alone → 401 (the cookie gives no access here).
  - `test_get_shape`: 200, keys `status`, `weather`, `now`; `status.ok` is bool.
  - `test_post_battery`: `{"level":25,"charging":False}` at a patched day time → 204 and one note `"Carica lo schermo (25 %)"`; `{"level":"x"}` → 400; `{"level":101,...}` → 400.
  - `test_works_over_plain_http_from_loopback_like_other_api_calls`: whatever the existing `plain_http_gate` does for `/api/*` from the test client, desk routes behave the same (no special exemption).
- [ ] **Step 2: Run** `python3 -m unittest tests.test_routes -v` — Expected: new tests FAIL.
- [ ] **Step 3: Implement** the routes and `send_note`; local time for `desk` via `datetime.now()` (container TZ is Europe/Rome, as `weather_tick` assumes); in `attention_tick`, after pushes: `for t in desk.due(STATE.setdefault("desk", {}), datetime.now()): send_note(t, "Schermo della scrivania")` (respect `rules["push"]`).
- [ ] **Step 4: Run** `python3 -m unittest discover -s tests && (cd static && node --test lib.test.mjs)` — Expected: all PASS.
- [ ] **Step 5: Deploy**: copy changed files to `/volume1/docker/home/` per CLAUDE.md; on the NAS generate the token without printing it: `ssh … 'cd /volume1/docker/home && grep -q ^DESK_TOKEN= .env || echo "DESK_TOKEN=$(openssl rand -hex 32)" >> .env'`; `docker compose up -d --build`. Verify: `curl -s -o /dev/null -w '%{http_code}' https://<nas>:3443/api/desk` → `401`; with the token header → `200`.
- [ ] **Step 6: Docs**: README row + section (what it is, endpoints, token, HyperOS autostart note to be completed in Task 6), changelog line; `site/js/data.js` node. Run `scripts/sync-from-nas.sh`.
- [ ] **Step 7: Commit** `"Home: /api/desk endpoints and battery reminders for the desk display"`

### Task 4: Android toolchain, project skeleton, planning logic

**Files:**
- Create: `apps/desk/` Gradle project (wrapper, `settings.gradle.kts`, `app/build.gradle.kts`, `AndroidManifest.xml`, `.gitignore` incl. `local.properties`, `build/`)
- Create: `apps/desk/app/src/main/java/it/achar0/desk/Planning.kt`
- Test: `apps/desk/app/src/test/java/it/achar0/desk/PlanningTest.kt`

**Interfaces:**
- Produces:
  - `data class Block(val title: String, val start: Long, val end: Long, val color: Int, val allDay: Boolean)` (epoch ms)
  - `data class Plan(val allDay: List<Block>, val current: Block?, val next: List<Block>, val tomorrow: Boolean)`
  - `fun plan(blocks: List<Block>, now: Long, zone: ZoneId): Plan` — `current` = non-all-day with start ≤ now < end, latest start wins; `next` = up to 3 later non-all-day blocks of today; if no current and no next today → `next` = first 3 of tomorrow and `tomorrow = true`; `allDay` = all-day blocks covering today.

- [ ] **Step 1: Toolchain** (user-local): Temurin JDK 21 tarball → `~/.local/share/jdk-21`; Android command-line tools → `~/.local/share/android-sdk`; `sdkmanager "platform-tools" "platforms;android-36" "build-tools;36.0.0"`; accept licenses. Verify `~/.local/share/android-sdk/cmdline-tools/latest/bin/sdkmanager --list_installed` lists them. Record exact versions in the README section.
- [ ] **Step 2: Skeleton**: empty Compose activity `MainActivity`, `screenOrientation="sensorLandscape"`, label `Desk`. Verify `./gradlew assembleDebug` succeeds and `adb install -r app/build/outputs/apk/debug/app-debug.apk` launches a black screen.
- [ ] **Step 3: Write failing tests** `PlanningTest` (fixed zone `Europe/Rome`, 2026-12-18):
  - `current_and_next`: blocks 08:15–11:15, 12:00–14:00, 14:15–16:15, 16:30–18:00; now 14:32 → current = 14:15 block, next = [16:30].
  - `overlap_latest_start_wins`: 14:00–16:00 and 14:15–15:00, now 14:30 → current = 14:15.
  - `between_blocks`: now 11:30 → current null, next starts with 12:00.
  - `after_last_goes_tomorrow`: now 18:30, tomorrow has 08:20 and 12:45 → `tomorrow = true`, next = those two.
  - `all_day_never_current`: all-day holiday today + timed block → holiday in `allDay`, not `current`; multi-day all-day event spanning today is in `allDay`.
  - `empty`: no blocks → `Plan(emptyList(), null, emptyList(), true)`.
- [ ] **Step 4: Run** `./gradlew testDebugUnitTest` — Expected: FAIL (unresolved `plan`).
- [ ] **Step 5: Implement `plan()`.**
- [ ] **Step 6: Run** `./gradlew testDebugUnitTest` — Expected: PASS.
- [ ] **Step 7: Commit** `"Desk app: project skeleton and planning logic"`

### Task 5: App logic and data sources

**Files:**
- Create in `apps/desk/app/src/main/java/it/achar0/desk/`: `Schedule.kt`, `Banner.kt`, `DeskApi.kt`, `CalendarSource.kt`, `Prefs.kt`
- Test: `ScheduleTest.kt`, `BannerTest.kt`, `DeskApiTest.kt` (parsing only)

**Interfaces:**
- Consumes: `Block` (Task 4); Home HTTP (Task 3).
- Produces:
  - `fun isAwake(t: LocalTime): Boolean` (06:00 ≤ t < 23:00); `fun nextWake(now: ZonedDateTime): ZonedDateTime` (next 06:00).
  - `fun banner(level: Int, charging: Boolean): String?` → `"Collega il caricatore · N%"` (≤ 25, not charging), `"Stacca il caricatore · N%"` (≥ 80, charging), else null.
  - `fun nasLine(last: Desk?, failures: Int, badToken: Boolean): Pair<String, Boolean>` (text, isWarning): badToken → ("Token non valido", true); failures ≥ 3 → ("NAS non raggiungibile", true); last null → ("NAS …", false); ok → ("NAS ✓ tutto ok", false); else (first problem + " +N" when more, true).
  - `data class Desk(val ok: Boolean, val problems: List<String>, val temp: Int?, val icon: String?, val tip: String?)`; `fun parseDesk(json: String): Desk` (problems = titles in order; weather null → nulls).
  - `sealed interface Fetch { data class Ok(val desk: Desk); object BadToken; object Unreachable }`; `class DeskApi(prefs: Prefs) { fun get(): Fetch; fun postBattery(level: Int, charging: Boolean): Boolean }` (timeouts 10 s, 401 → `BadToken`, IO error/other → `Unreachable`).
  - `class Prefs(ctx) { var url: String; var token: String }` (private SharedPreferences).
  - `class CalendarSource(ctx) { fun blocks(from: Long, to: Long): List<Block>? }` (`CalendarContract.Instances`, visible calendars, `DISPLAY_COLOR`; null when `READ_CALENDAR` is not granted).
- [ ] **Step 1: Write failing tests**: `ScheduleTest` — 05:59 false, 06:00 true, 22:59 true, 23:00 false; `nextWake` from 23:30 → next day 06:00, from 05:00 → same day 06:00 (Review Focus 4: pure function of time). `BannerTest` — (25,false) low text, (26,false) null, (80,true) unplug text, (80,false) null, (25,true) null; `nasLine`: 2 failures with last ok → "NAS ✓ tutto ok", 3 failures → "NAS non raggiungibile", badToken wins, two problems → "Storage needs a look +1" (Review Focus 2). `DeskApiTest` — `parseDesk` on a hand-written sample (`{"status":{"ok":false,"items":[{"title":"Storage needs a look","level":"warn"}]},"weather":{"now":{"temp":7,"icon":"☁️"},"tip":{"it":"Porta l'ombrello"}},"now":1}`) and with `"weather":null`.
- [ ] **Step 2: Run** `./gradlew testDebugUnitTest` — Expected: FAIL.
- [ ] **Step 3: Implement** the five files per the interfaces.
- [ ] **Step 4: Run** `./gradlew testDebugUnitTest` — Expected: PASS.
- [ ] **Step 5: Commit** `"Desk app: schedule, banner, Home client, calendar source"`

### Task 6: UI, screen behaviour, boot, battery reports, install

**Files:**
- Create/modify in `apps/desk/app/src/main/java/it/achar0/desk/`: `MainActivity.kt`, `DeskScreen.kt` (Compose layout), `SettingsScreen.kt`, `BootReceiver.kt`, `WakeReceiver.kt`
- Modify: `AndroidManifest.xml` (permissions `READ_CALENDAR`, `INTERNET`, `RECEIVE_BOOT_COMPLETED`, `SCHEDULE_EXACT_ALARM`/`USE_EXACT_ALARM`, `WAKE_LOCK`; receivers; `showWhenLocked`, `turnScreenOn`)
- Modify: `README.md` (Desk display section: build, install, settings, HyperOS steps)

**Interfaces:**
- Consumes: everything from Tasks 4–5.

- [ ] **Step 1: Layout** per the spec sketch (landscape, two columns: left date + all-day line + current block with progress bar and "fino HH:MM" + next blocks with colour dots; right big clock, weather icon/temp/tip, NAS line; battery top-right with charging bolt; banner under the date). Titles `maxLines = 1`, ellipsis. NAS line from `nasLine()` (amber when warning); count consecutive `Unreachable`, reset on `Ok`. Calendar `null` → "Permesso calendario mancante" in the left column; empty plan → "Niente in programma".
- [ ] **Step 2: Behaviour**: 1-minute tick (clock, plan, drift offset random within ±6 px, `isAwake` → add/clear `FLAG_KEEP_SCREEN_ON`); poll `DeskApi.get()` every 60 s while awake; battery receiver → `postBattery` on charging change, on crossing 25/80, and at least every 15 min; immersive fullscreen; long-press → `SettingsScreen` (URL, token, "Prova" showing Ok / Token sbagliato / Non raggiungibile).
- [ ] **Step 3: Fixture**: `BootReceiver` starts `MainActivity`; `WakeReceiver` on an exact alarm at `nextWake()` brings `MainActivity` to front (re-scheduled each time). On the phone: `adb shell cmd appops set it.achar0.desk 10008 allow` (HyperOS autostart op) and battery setting "Nessuna restrizione"; if the appop is refused, write the manual path in the README.
- [ ] **Step 4: Install and configure**: `./gradlew assembleDebug && adb install -r …`; grant calendar; enter Home URL + token in Settings (typed by the owner or pushed via `adb shell input text` without echoing the token in logs).
- [ ] **Step 5: Verify on the phone**: `adb exec-out screencap -p > /tmp/…/desk.png` and look at it: layout in landscape, long title ellipsized (Review Focus 5), NAS line ok. Set a wrong token in Settings and check "Token non valido", then restore. Unplug/plug at 80 % (or wait) and confirm one ntfy push on the iPhone. Reboot the phone: app comes back by itself.
- [ ] **Step 6: Commit** `"Desk app: landscape UI, screen schedule, boot start, battery reports"` and update README changelog.

### Task 7: Wrap-up

- [ ] **Step 1:** `cd stacks/home && python3 -m unittest discover -s tests`; `cd apps/desk && ./gradlew testDebugUnitTest assembleDebug` — all PASS.
- [ ] **Step 2:** Secret scan before pushing: `git diff origin/main --stat` and `git grep -nE "ts\.net|DESK_TOKEN=.+|ntfy\.sh/" -- . ':!*.example'` → only placeholders.
- [ ] **Step 3:** Ask the owner before pushing the branch / opening the PR.
