# Paperless-ngx: searchable document archive

**Status:** approved by the owner on 2026-12-23.

## Intent

The NAS holds a few hundred family documents as plain files in several shared folders. Finding one
means remembering which folder it is in and what the file was called. Paperless-ngx reads the text
of every document (OCR for scans) and makes the whole archive searchable.

The owner asked for something useful to host, and picked Paperless-ngx on 2026-12-23. The reason
above is our reading of the files on the NAS, not something the owner said.

## Goals

- Search by any word in a document, Italian or Chinese, scans included.
- Open it from the laptop and the iPhone, at home and away, at one HTTPS address.
- Add a document by photographing it on the iPhone or by dropping a file into a folder.
- Import the existing documents, tagged with the folder they came from.
- Leave NAS performance as it is.

## Non-goals

- Replacing the shared folders, or moving or renaming anything in them.
- Accounts for the rest of the family. One owner account first; more can be added later.
- Reading mailboxes, AI suggestions or chat. No document or text is sent to another service.
- Photos and videos.

## Anti-goals

- Touching the originals. Paperless deletes what it takes from its inbox, so it only ever gets copies
  and never has the document shares mounted.
- Documents readable by other NAS users through the `docker` share.
- Share names, document names or the tailnet name in this public repo.

## Facts found (2026-12-23)

- About 335 files in 8 shares: 223 PDFs, about 82 of them scans without text, plus about 65 images,
  12 Word files and a few archives and videos.
- NAS: Intel N100, 7.5 GB RAM. The lowest free memory on each of the last 14 days was 1.7–2.4 GB.
- The UGOS antivirus scans every morning from about 6 to 11 and uses much of the CPU and disk.
- Paperless-ngx 3.6.3 is current. Version 3 requires a secret key, and the N100 meets its CPU needs.
- Chinese full-text search broke early in version 3 and has been fixed upstream. We test it anyway.
- Ports 8010 and 8013 are free.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **Picked** | **Paperless + Valkey, SQLite** | Two containers, the lightest supported setup. Word files can't be imported directly: the 12 existing ones are converted to PDF first. |
| | The same, plus Tika and Gotenberg | Reads Word and Excel files directly, but adds two more services that stay in memory for 12 files. Can be added later without re-importing. |
| | PostgreSQL instead of SQLite | Better with many users or tens of thousands of documents. Not the case here. |

## Design

**Stack:** `/volume1/docker/paperless`, mirrored in `stacks/paperless`.

| Container | Image | Role |
|---|---|---|
| `paperless-8010` | `ghcr.io/paperless-ngx/paperless-ngx:3.6.3` | Web page, OCR, search |
| `paperless-broker` | `valkey/valkey:9-alpine` | Task queue, reachable only by Paperless |

- **Address:** `https://<nas-name>.<tailnet>.ts.net:8013` through Caddy. Paperless itself listens on
  `127.0.0.1:8010`, so there is no plain-HTTP way in. Nothing is opened on the router.
- **Login:** Paperless's own account, sign-ups off. Behind Caddy it must trust exactly one proxy, or
  its login limiter can answer 403.
- **Languages:** `ita+chi_sim+eng`, Italian first. Dates are read day-month-year.
- **Limits:** one document at a time, two OCR threads, one web worker, at most 1.5 GB RAM and 2 of
  the 4 cores.
- **Storage:** `data/`, `media/`, `consume/` (inbox) and `export/` inside the stack folder, which is
  mode 700 because the `docker` share is open to other NAS users. Stored files keep readable paths
  (year / sender / title), so they can be used without Paperless.
- **Inbox:** subfolders become tags. A file that is already in the archive is skipped.
- **Secrets:** the secret key and first admin password are generated on the NAS, in `.env` (mode 600).

**Import:** copy the documents into `consume/<tag>/`, starting with one folder of about ten files,
then the rest. Run it in the afternoon or evening, clear of the antivirus scan. ID documents are left
out: they are the most sensitive files and need the least searching. Videos, archives and system
files are skipped.

**Backup:** Paperless's own exporter runs nightly into `export/`, giving a consistent copy that a new
install can import. The `docker` share's snapshots cover it, but they currently run monthly, not daily
(#7). There is still no copy outside the NAS, so **the original folders stay**.

**Around it:** Home dock entry, Uptime Kuma monitor, map (`site/js/data.js`), README (services,
security, changelog) and `scripts/sync-from-nas.sh`.

## Done when

- A word inside an Italian scan and a phrase inside a Chinese document both find the right file.
- Login and upload work from the laptop and from the iPhone, with the Swift Paperless app.
- File count and checksums of the original folders are the same before and after the import.
- Idle memory for both containers is under 1 GB, and other services stay up during the import.
- Another NAS user can't open the stack folder.
- An export imports cleanly into a throwaway second instance.

## Undo

`docker compose down`, remove the Caddy block and the dock entry, then delete the stack folder once
the owner agrees. The originals were never touched.

## Left to the builder

How the nightly export is scheduled (user crontab or a small sidecar), the exact Docker subnet for
the trusted proxy, health checks, and how the Word files are converted.
