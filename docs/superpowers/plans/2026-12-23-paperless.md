# Paperless-ngx Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A private, searchable archive of the family documents on the NAS, filled with copies of the existing files.

**Architecture:** Paperless-ngx and Valkey run as one compose stack, listening on loopback. Caddy publishes it on the tailnet name at :8013. Home, Uptime Kuma and the map learn about it.

**Tech Stack:** Paperless-ngx 3.6.3, Valkey 9, SQLite, Caddy 2.11.7, Python 3.12 (Home).

**Spec:** `docs/superpowers/specs/2026-12-23-paperless-design.md`

**Execution:** native, in the session that wrote the plan. The owner approved the install and the import on 2026-12-23.

## Global Constraints

- Originals are never written, moved, renamed or mounted. Only copies enter `consume/`.
- `/volume1/docker/paperless` is mode 700; `.env` is 600. No secret is printed.
- Paperless listens on `127.0.0.1:8010`; the public address is `https://$NAS_TS_NAME:8013`.
- Limits: 1 task worker, 2 threads per worker, 1 web worker, 1.5 GB RAM, 2 CPUs.
- `PAPERLESS_OCR_LANGUAGE=ita+chi_sim+eng`, AI off, sign-ups off.
- ID documents, videos, archives and system files are not imported.
- The repo is public: no share, document, user or tailnet names. No push without the owner's OK.
- Documents stay on the NAS, including during conversion.

## Review Focus

1. Login through Caddy answers 403 because the proxy isn't trusted: a normal login must work (Task 1).
2. A Chinese phrase inside a longer sentence isn't found: search must match it (Task 2).
3. The same file sits in two shares: it is stored once, and the import doesn't stall (Task 3).
4. A password-protected or damaged PDF: it is reported by name to the owner, and the rest go in (Task 3).
5. An export that can't be restored: it is proved on a throwaway instance (Task 4).

---

### Task 1: The stack, reachable over HTTPS

**Files:**
- Create: `stacks/paperless/docker-compose.yaml`, `stacks/paperless/.env.example`
- Modify: `stacks/caddy/Caddyfile`, `scripts/sync-from-nas.sh`

**Interfaces:**
- Produces: containers `paperless-8010` and `paperless-broker`; service name `webserver`; folders `data media consume export` under `/volume1/docker/paperless`; `.env` keys `NAS_TS_NAME`, `PAPERLESS_SECRET_KEY`, `PAPERLESS_ADMIN_USER`, `PAPERLESS_ADMIN_PASSWORD`.

- [ ] Write the compose file with the constraints above and a fixed subnet `172.30.10.0/24`, so Caddy always arrives from `172.30.10.1`, the one trusted proxy.
- [ ] `docker compose config -q` passes on the NAS.
- [ ] Create the folder (700) and `.env` (600) on the NAS with generated secrets, then start the stack.
- [ ] Add the `:8013` block to the Caddyfile, `caddy validate`, then `caddy reload`. The other sites still answer.
- [ ] Verify: `https://$NAS_TS_NAME:8013` serves a valid certificate, an API login with the right password returns a token, a wrong one returns 400 and not 403, and `http://192.168.1.14:8010` refuses.
- [ ] Commit.

### Task 2: Search works in Italian and Chinese

- [ ] Make two image-only PDFs with invented text, one Italian and one Chinese, and drop them in `consume/test/`.
- [ ] Verify: one inner word of the Italian one and one phrase from the middle of the Chinese one each return exactly that document, tagged `test`.
- [ ] Verify: dropping the Italian file again doesn't create a second document.
- [ ] Delete the test documents and empty Paperless's trash.

### Task 3: Import copies of the documents

- [ ] On the NAS, write a checksum list of every file in the source folders to the stack folder.
- [ ] Copy one folder of about ten files to `consume/<tag>/`; check the results before going on.
- [ ] Convert the Word files with a temporary Gotenberg container on the NAS, then remove it.
- [ ] Copy the rest: PDFs, images and converted files only.
- [ ] Verify: stored documents + duplicates + failures = files copied; list failures by name for the owner; the checksum list still matches; peak memory stays under the limit; no other container restarted.

### Task 4: Nightly export that can be restored

**Files:**
- Modify: `stacks/paperless/docker-compose.yaml`

- [ ] Schedule `document_exporter ../export --delete` nightly at 02:30, clear of the antivirus scan.
- [ ] Run it once by hand; it exits 0 and writes `manifest.json`.
- [ ] Import the export into a throwaway instance with its own folders and no published port. Its document count matches. Remove the instance.
- [ ] Commit.

### Task 5: Home, Uptime Kuma, map and README

**Files:**
- Modify: `stacks/home/settings.py`, `stacks/home/guest.py`, `site/js/data.js`, `README.md`
- Create: `stacks/home/static/icons/paperless.svg`
- Test: `stacks/home/tests/test_settings.py`, `stacks/home/tests/test_guest.py`

**Interfaces:**
- Produces: `service("paperless", "Paperless", "paperless.svg", False, 8013, "paperless-8010", scheme="https")` in `SEED_SERVICES`, after `autobangumi`; `("paperless", "Documents")` in `PLAIN_NAMES`.

- [ ] Write the failing tests: the seed order includes `paperless`; its port and scheme are `(8013, "https")`; a guest sees "Documents is down" when the monitor is down.
- [ ] Implement; run Home's whole test suite.
- [ ] Deploy Home, and set the live dock entry in `settings.json` after keeping a copy.
- [ ] Add the Uptime Kuma monitor, copied from "Home"'s settings, after a `.backup` of its database.
- [ ] Add the map node and its links, the README service row, security row, section and changelog.
- [ ] Verify the dock link opens Paperless and the monitor turns green.
- [ ] Commit, then ask the owner about pushing.
