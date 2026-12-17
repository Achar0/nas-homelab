# Desk Restyle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Long texts on the desk display wrap to two lines instead of being cut, and Settings need a deliberate two-finger hold.

**Architecture:** `plan()` caps the next blocks at 2 with a current block, 3 without; `DeskScreen` lets titles, tip and NAS line wrap to 2 lines and rebalances the columns; `MainActivity` swaps the one-finger long press for a two-finger 2 s hold.

**Tech Stack:** Kotlin, Jetpack Compose, JUnit 4.

**Spec:** `docs/superpowers/specs/2026-12-17-desk-display-design.md` (section "Restyle")

## Global Constraints

- Max 2 lines for every title, the weather tip and the NAS line; ellipsis only after line 2.
- Columns weight 1.6 : 1; clock 88 sp.
- Next blocks: 2 with a current block, 3 without.
- Settings: two pointers down, held 2000 ms without lifting.
- No real calendar titles in committed files (public repo).

## Review Focus

1. Three-line title (very long event): still ellipsized after line 2, right column unaffected. → manual screenshot in Task 2.
2. Current block + 2 next, all with 2-line titles + all-day line + banner: nothing clipped at the bottom of a 1220 px tall screen. → manual screenshot in Task 2 with the real calendar at a time with a current block.
3. One-finger long press or a slow swipe no longer opens Settings. → manual check in Task 2.
4. Two fingers lifted before 2 s: Settings stay closed. → manual check in Task 2.
5. Tomorrow view (after the last block): 3 blocks under "DOMANI". → existing `after_last_goes_tomorrow` test.

---

### Task 1: Next-blocks cap in `plan()`

**Files:** Modify `apps/desk/app/src/main/kotlin/it/achar0/desk/Planning.kt`; Test `apps/desk/app/src/test/kotlin/it/achar0/desk/PlanningTest.kt`

**Interfaces:** Produces `plan()` unchanged in signature; `Plan.next.size` ≤ 2 when `current != null`, ≤ 3 otherwise.

- [ ] **Step 1: Failing test** `two_next_while_a_block_is_running`: friday blocks + one more at 18:30–19:00; now 08:30 → current "Systems", `next.map { it.title }` == `listOf("Circuits", "Lab theory")`.
- [ ] **Step 2:** `./gradlew testDebugUnitTest` — Expected: FAIL (3 items).
- [ ] **Step 3:** cap = `if (current != null) 2 else 3`.
- [ ] **Step 4:** `./gradlew testDebugUnitTest` — Expected: PASS (all).
- [ ] **Step 5:** Commit "Desk app: two next blocks while one is running".

### Task 2: Wrapping layout and two-finger Settings

**Files:** Modify `DeskScreen.kt`, `MainActivity.kt`; `README.md` (Desk display: Settings gesture).

- [ ] **Step 1:** `Line()` gains `maxLines: Int = 2`; plan titles, all-day line, tip and NAS line use 2; columns `weight(1.6f)` / `weight(1f)`; clock 88.sp; in the next-block Row align time to the first line (`Alignment.Top`).
- [ ] **Step 2:** Replace `detectTapGestures(onLongPress)` with `awaitEachGesture`: wait until 2 pointers are pressed, then open Settings if none lifts within 2000 ms.
- [ ] **Step 3:** Build, install, screenshot now (current block case) and check Review Focus 1–4 on the phone.
- [ ] **Step 4:** README line about the gesture; commit "Desk app: two-line titles, wider plan column, two-finger Settings".
