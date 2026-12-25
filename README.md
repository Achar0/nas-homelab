# NAS homelab

Technical documentation and configuration for the home NAS (UGREEN DXP4800, UGOS Pro).
Every Docker stack running on the NAS is mirrored here, with secrets removed, so changes can be reviewed, versioned and rolled back.

- **Home** (guest summary): http://192.168.1.14:3001 (redirects to `https://<nas-name>.<tailnet>.ts.net:3443` once HTTPS is on; the TV page stays on HTTP)
- **Home admin** (the owner's page, behind the admin login): `https://<nas-name>.<tailnet>.ts.net:3443/admin/`
- **Mission Control** (performance history): `https://<nas-name>.<tailnet>.ts.net:8843` — needs the admin login
- **Last full review:** 2026-11-06
- **Interactive map:** https://achar0.github.io/nas-homelab/ — every component, its links and dependencies, guided flows and a failure simulator. Source in [`site/`](site/); topology in [`site/js/data.js`](site/js/data.js), checked by `node --test tests/map.test.mjs`.

---

## Screenshots

Made-up data unless noted, because this repo is public. All of them, with descriptions, are in [`docs/screenshots`](docs/screenshots/README.md).

**Guest page:** what family and guests see at `:3001`.

![Guest page with status, news and downloads](docs/screenshots/guest.png)

**Owner's page:** alerts with a button to what fixes them, news, new episodes and the dock, behind the admin login.

![Owner's page with alert cards, news, NAS numbers and dock](docs/screenshots/home.png)

**Open or search:** press `/` anywhere on the owner's page to open an app or a setting, or to search the documents.

![Search field over the owner's page, with the matching apps listed](docs/screenshots/quick.png)

**TV idle page:** what the Fire TV shows when nobody is using it, at `/tv`.

![TV page with a large clock, weather, a what-to-bring tip, a news card and new episodes](docs/screenshots/tv.png)

**TV channels:** how many work, the playlist address for the TV, and the lists it is made from.

![TV channels page with the number of working channels, the playlist address and the lists](docs/screenshots/iptv.png)

**Mission Control:** performance history, disks and services.

![Mission Control with a processor history chart and service cards](docs/screenshots/mission.png)

**Connections globe:** live connections from home, expanded from Mission Control's rail. This one is the real page, with no addresses or names showing.

![3D globe with arcs from home to live connections, one flagged in red](docs/screenshots/mission-globe.png)

**Netwatch:** where the NAS's connections go, with flagged addresses in red.

![Netwatch world map of connections with a list of addresses](docs/screenshots/netwatch.png)

**Settings:** apps, alerts, numbers, news and account, with new apps on the NAS appearing by themselves.

![Settings page with two new apps to add and a switch for each app in the dock](docs/screenshots/settings-services.png)

---

## Contents

1. [Hardware and OS](#1-hardware-and-os)
2. [Network](#2-network)
3. [Services](#3-services)
4. [Storage layout](#4-storage-layout)
5. [Home (landing page)](#5-home-landing-page)
6. [Netwatch (connection map)](#6-netwatch-connection-map)
7. [Mission Control (performance history)](#7-mission-control-performance-history)
8. [Media pipeline](#8-media-pipeline)
9. [Operations](#9-operations)
10. [Security](#10-security)
11. [Known issues and next steps](#11-known-issues-and-next-steps)
12. [Changelog](#12-changelog)

---

## 1. Hardware and OS

| Item | Value |
|---|---|
| Model | UGREEN DXP4800 |
| CPU / RAM | Intel N100 (4 cores) / 8 GB |
| Data disks | 2 × 4 TB Seagate IronWolf, **RAID 1** |
| Cache | 500 GB Crucial NVMe as an LVM cache in **writethrough** mode (no data loss if it fails) |
| Filesystem | btrfs on `/volume1` (~3.6 TB usable) |
| OS | UGOS Pro (Debian 12 based), kernel 6.18 |
| Docker | Engine 29.6, Compose v5.1 |

Harmless kernel message: `btrfs usrquota disabled (failed to load tree)`.

## 2. Network

| Item | Value |
|---|---|
| Router | ISP router (Wi-Fi 6), `192.168.1.1` |
| NAS address | `192.168.1.14`, reserved by DHCP (eth0) |
| LAN DNS | AdGuard Home on the NAS. The router hands out `192.168.1.14` as DNS to every device (*Configura il DNS per tutti i dispositivi*). |
| IPv6 DNS | AdGuard public DNS `2a10:50c0::ad1:ff`. The LAN has no global IPv6, so this field only satisfies the router form. |
| Port forwarding | None automatic: the router does not answer UPnP requests (checked with `scripts/upnp_list.py`). |
| Remote access | **Tailscale** (stack `tailscale`). The NAS is node `nas` on the tailnet and advertises the subnet route `192.168.1.0/24`, so the `192.168.1.x` addresses work from outside home. The route must be approved once in the Tailscale admin console. |
| DNS away from home | AdGuard answers on the NAS's Tailscale address too, through the small forwarder [`adguard-away`](stacks/adguard-away/docker-compose.yaml). To use it, set that address as the tailnet's DNS: [steps](docs/2026-12-24-open-issues.md#9-ad-blocking-away-from-home). |

```mermaid
flowchart LR
  subgraph LAN[Home LAN 192.168.1.0/24]
    Devices[Phones, laptop, TV] -- DNS --> AdGuard
    Devices -- "HTTP: TV page, playlist" --> Homepage
    Devices -- HTTPS --> Caddy
    subgraph NAS[NAS 192.168.1.14]
      Caddy["Caddy (HTTPS, one login)"]
      Caddy --> Homepage & MC & NW & qBt & AB & ST & Glances
      Caddy -. "is this the owner?" .-> Homepage
      AdGuard[AdGuard Home :53 / :8080]
      Homepage[Home :3001]
      qBt[qBittorrent :8888 / peers :6888]
      AB[AutoBangumi :7892]
      Glances[Glances :61208]
      NW[Netwatch :8790]
      ST[Speedtest Tracker :8765]
      Proxy[Docker proxy: read, restart]
      MC[Mission Control :8800]
      Prom[(Prometheus)]
      Homepage --> Prom & NW & AdGuard & qBt
      MC --> Prom
      MC --> NW
      Prom --> Proxy & AdGuard & qBt & ST
      Homepage --> Proxy
      AB --> qBt
    end
  end
  AdGuard -- upstream DNS --> Internet((Internet))
  qBt <-- torrent peers --> Internet
  NW -. GeoIP and blocklists .-> Internet
  Router[ISP router] --- LAN
  Router --- Internet
```

## 3. Services

All stacks live in `/volume1/docker/<stack>/` on the NAS and in [`stacks/`](stacks/) here, except the two UGREEN app-store apps.

| Service | URL | Stack folder | Purpose |
|---|---|---|---|
| AdGuard Home | `https://<nas-name>.<tailnet>.ts.net:8083`, http://192.168.1.14:8080 | `adguard` | Network-wide ad and tracker blocking (DNS) |
| AdGuard away | — (DNS on the NAS's Tailscale address) | `adguard-away` | Passes DNS questions from phones and laptops away from home to AdGuard. A stack of its own, so the DNS at home never depends on it |
| Caddy | `https://<nas-name>.<tailnet>.ts.net`, one port per app (see the rows below and :9943 for UGOS) | `caddy` | HTTPS in front of every app, with a certificate from Tailscale. Home's login opens them all |
| Home | `https://<nas-name>.<tailnet>.ts.net:3443` (guest and admin pages; :3001 redirects there, only the TV page, public news and `/iptv.m3u` stay on http://192.168.1.14:3001) | `home` | Public summary for family and guests, the TV idle page at `/tv` and the clean IPTV playlist at `/iptv.m3u`; the owner's page at `/admin/` (attention with urgent takeover + push, news, arrivals, IPTV lists, dock) needs the admin login (own code, passkeys or password) |
| Homepage (retired) | — | `homepage` | Old gethomepage dashboard; only its docker proxy (`dockerproxy`) still runs |
| Desk display | `https://<nas-name>.<tailnet>.ts.net:3443/api/desk` (bearer token) | `home` + app in [nas-homelab-desk](https://github.com/Achar0/nas-homelab-desk) | Android app on the spare phone next to the desk: today's plan, weather, NAS status, battery reminders via ntfy |
| qBittorrent | `https://<nas-name>.<tailnet>.ts.net:8883`, http://192.168.1.14:8888 | UGREEN app (`@appstore`) | Downloads and seeding |
| AutoBangumi | `https://<nas-name>.<tailnet>.ts.net:7893`, http://192.168.1.14:7892 | `autobangumi` | Anime RSS (Mikan) → qBittorrent, renames for the Theater |
| Paperless | `https://<nas-name>.<tailnet>.ts.net:8013` | `paperless` | Searchable archive of the family documents (Paperless-ngx), filled with copies |
| Speedtest Tracker | `https://<nas-name>.<tailnet>.ts.net:8763`, http://192.168.1.14:8765 | `speedtest-tracker` | Internet speed test every 6 h, 1 year of history |
| Uptime Kuma | `https://<nas-name>.<tailnet>.ts.net:3043`, http://192.168.1.14:3002 | `uptime-kuma` | Uptime monitors and phone alerts (ntfy) |
| Dockge | `https://<nas-name>.<tailnet>.ts.net:5003` only | `dockge` | Web UI for compose stacks in `/volume1/docker` |
| Glances | `https://<nas-name>.<tailnet>.ts.net:61203` only | `glances` | System metrics |
| Netwatch | http://192.168.1.14:8790 (redirects to `https://<nas-name>.<tailnet>.ts.net:8793`) | `netwatch` | Connection map and attacker flags (own code) |
| Mission Control | http://192.168.1.14:8800 (redirects to `https://<nas-name>.<tailnet>.ts.net:8843`) | `mission-control` | Performance history (1 year) + service stats, one screen, needs the admin login (own code + Prometheus) |
| Minecraft | `192.168.1.14:25565` | `minecraft_server` | Fabric server, whitelisted; **normally stopped** |
| iPhone backup | — | `iphone-backup` | Daily encrypted full iPhone backup over Wi-Fi to the owner's home folder, started in the evening with a PIN prompt (usbmuxd + netmuxd + libimobiledevice) |
| quando-esco | — (its own Telegram bot) | `quando-esco` + code in [quando-esco](https://github.com/Achar0/quando-esco) | Says when to leave the house: trips by public transport in any city, delays, strikes, and a message before lessons and exams |
| Tailscale | — | `tailscale` | Remote access: node `nas` plus a subnet route for the home LAN |
| Firefox | http://192.168.1.14:5888 | UGREEN app (`@appstore`) | Browser on the NAS; also used for headless screenshots |
| UGOS / Theater | `https://<nas-name>.<tailnet>.ts.net:9943` (fallback: https://192.168.1.14:9443, self-signed) | built in | NAS admin, 影视中心 (media library) |

Containers are named `name-port` (`autobangumi-7892`), except the ones without a port (such as `tailscale` and `quando-esco`) and the UGOS-managed apps.

Notes per service:

- **iPhone backup**
  - Same kind of backup as Finder/iTunes (apps, settings, messages, photos), encrypted with `BACKUP_PASSWORD` from `.env`. Without that password the backup can't be restored. `BACKUP_DIR` in `.env` sets the target folder.
  - **iOS 27 asks for the iPhone PIN before every encrypted backup**, so it can't run silently at night. Between 21:00 and 23:00 the scheduler starts one backup per evening (if the last good one is ≥ 20 h old and the iPhone is on home Wi-Fi) and pushes an ntfy "enter your PIN"; without the PIN the attempt is dropped after 30 min. If the transfer goes silent for 20 min (`STALL_TIMEOUT_MIN`, the connection froze) the run is stopped too. `idevicebackup2` ignores a normal stop when its connection is dead, so the script forces it. Tests with a fake iPhone: `tests/run.sh`. ntfy also on a failed run and after 72 h without a good backup.
  - USB goes through the standard `usbmuxd` (run with `-p`: its preflight hung on iOS 27). netmuxd runs in shim mode in front of it and only adds Wi-Fi devices found by mDNS (`_apple-mobdev2._tcp`, host networking). netmuxd's own USB driver wedged after long sessions (`Mux error -8`).
  - netmuxd sometimes misses the iPhone's announcement (it shares port 5353 with UGOS's avahi); when the iPhone isn't visible the scripts restart only netmuxd, which finds it again within seconds.
  - One-time setup with the iPhone on the NAS's USB port: `docker exec -it iphone-backup iphone-pair` (pair, turn on Wi-Fi connections, turn on encryption), then a first full backup with `iphone-backup --usb`. `iphone-status` shows the state; `data/status.json` is there for dashboards.

- **quando-esco**
  - A second Telegram bot, separate from Home's ([§5](#5-home-landing-page)): that one is about the NAS, this one is about getting around. Each has its own token, so one can be replaced or switched off without the other.
  - Only its [compose file](stacks/quando-esco/compose.yaml) is mirrored here. The code, its tests and what it can do are in [its own repo](https://github.com/Achar0/quando-esco).
  - It only connects out: to Telegram, [Transitous](https://transitous.org/) (routes and timetables), ViaggiaTreno (train delays), HelloBus (buses in Bologna), the [Ministry of Transport](https://scioperi.mit.gov.it/) (strikes), [Open-Meteo](https://open-meteo.com/) (rain) and the Politecnico di Milano's public page of booked rooms. No port, so nothing for Caddy or Uptime Kuma to watch; Home says so if the container stays stopped.
  - It answers one private chat, the owner's. The token is in `.env`; lessons, saved places and past delays are in `data/`, a folder only the owner can open. Telegram can read the messages, as with any bot.
  - The next time to leave home is also on the [desk display](#5-home-landing-page), through Home: a trip being followed, or the plan written the evening before.
  - If ViaggiaTreno, Transitous, the list of strikes or the forecast says nothing for two days, the bot writes it in the chat: they are free services that can change without notice.
  - **If `data/` is lost:** the log shows a new link to pair the phone (`docker logs quando-esco`), then send the calendar again. There is no separate backup.
  - **Update:** its repo publishes the image, already tested, after every change. The NAS takes it with `scripts/update.sh quando-esco` or with *Update* in Dockge; `.env` and `data/` are not touched.

- **AdGuard Home**
  - Port 53 is bound to `192.168.1.14` only. Binding `0.0.0.0:53` clashes with the dnsmasq that UGOS runs for its VMs.
  - `network_mode: bridge` is set explicitly, because the UGOS project UI created the container without a network.
  - Its own config (`conf/AdGuardHome.yaml`) holds a password hash, so it is **not** in this repo.
  - **Changing its password:** there is no UI for it. Stop the container, put a bcrypt hash in `users[].password` (the file is root-owned: `sudo`), start it, and in the same step update `ADGUARD_PASS` in `home/.env` and `mission-control/.env`, then recreate both. AdGuard sees every client through the bridge gateway, so its login rate limit (5 failures → 15 min) counts Home's and Mission Control's failed polls together with the browser: with a stale password they lock the admin out again and again. A restart clears the lock (it is kept in memory).
  - Filter lists: AdGuard DNS filter, HaGeZi Pro, HaGeZi Threat Intelligence Feeds (malware/phishing, ~1.4 M rules) and CHN: anti-AD (Chinese ad networks). With all four, AdGuard uses ~600 MB RAM. Custom rule: `||imasdk.googleapis.com^` (Google's video pre-roll SDK; olevod still plays with it blocked).
  - **Rate limit off, 64 MB optimistic cache.** AdGuard's default limit (20 lookups/s) counts a whole /24 as one client, so the entire home shared it: in a burst of 60 lookups, 40 were dropped and the devices waited seconds to retry. The limit protects public resolvers; this one answers only the LAN and the tailnet. The optimistic cache answers at once from an expired entry and refreshes it in the background.
  - DNS can't remove first-party banners (e.g. olevod serves ads from the same API as its content); use Brave Shields → Aggressive / *Block element* for those.
- **Paperless**
  - Paperless-ngx with SQLite, plus a small task queue (`paperless-broker`) and a nightly export (`paperless-exporter`). Design: [`docs/superpowers/specs/2026-12-23-paperless-design.md`](docs/superpowers/specs/2026-12-23-paperless-design.md).
  - **Only copies go in.** Paperless deletes a file from its inbox once it is stored, so the shared folders are never mounted and stay the originals.
  - **Adding documents:** upload on the page, use the Swift Paperless app on the iPhone, or copy a file into `consume/<tag>/` (the subfolder becomes a tag). A file that is already in the archive is skipped.
  - Text recognition is `ita+chi_sim+eng`. PDFs that already contain text are not scanned again.
  - Word files can't be read directly (that needs two more services): convert them to PDF first.
  - The stack folder is mode 700, because the `docker` share is open to the other NAS users.
  - The first login is in `paperless/.env`. Changing it there later does nothing: change the password on the page.
  - `PAPERLESS_TRUSTED_PROXIES` is the stack network's gateway, where Caddy's requests come from. If the subnet changes, change both, or logins answer 403.
  - **Backup:** `export/` gets a restorable copy every night at 02:30 (files and `manifest.json`). It never removes files, so deleted documents stay there. Restore into an empty Paperless with `docker exec paperless-8010 document_importer ../export`.
- **qBittorrent (UGREEN app)**
  - Compose file is in `/volume1/@appstore/com.ugreen.docker.qbittorrent/` and owned by root.
  - I added the mount `/volume1/电影-电视剧-番剧:/media` by hand. A UGREEN app update may revert it.
  - Recreate it with `sudo docker compose -p qbittorrent up -d` from that folder.
  - All ratio, seeding-time and inactive-seeding limits are off, so torrents seed indefinitely.
  - It locks an IP out after 5 failed Web UI logins; restarting the app clears the ban.
- **AutoBangumi**
  - Downloader is `192.168.1.14:8888`.
  - Save path is `/media/番剧`, as seen from inside the qBittorrent container.
  - Rename method `pn`. Renaming happens through qBittorrent, so seeding continues after renames.
  - Its `config/config.json` contains the qBittorrent password, so it is **not** in this repo.
- **Speedtest Tracker**
  - `APP_KEY` is in its `.env`.
  - `SESSION_DRIVER: cookie`, as its authors suggest. The image alone keeps the sessions in the database, and Uptime Kuma's check made a new one every minute.
  - Homepage reads results with a token that has the `results:read` ability, stored as `HOMEPAGE_VAR_SPEEDTEST_KEY`.
  - A token stops working when the user who owns it is deleted. If the dashboard card shows *API Error*, recreate the token (see [§8](#8-operations)).
- **Uptime Kuma**
  - Runs v2 (`louislam/uptime-kuma:2`). The pre-upgrade 1.23.17 data is kept in `data.bak-1.23.17`.
  - The Theater monitor needs **Ignore TLS errors**, because `:9999` redirects to `https://…:9443`, which uses a self-signed certificate.
  - Phone alerts go to a private ntfy.sh topic (the same one Netwatch and Home use, `NTFY_URL` in their `.env`).
- **Tailscale**
  - Official `tailscale/tailscale` image, host network, kernel mode (`/dev/net/tun`, `NET_ADMIN`). Node `nas`, with a 100.x Tailscale address and a MagicDNS name `nas.<tailnet>.ts.net`.
  - The entrypoint runs `tailscaled` directly. The image's own start-up script (containerboot) gives up on an interactive login after 60 s and restarts in a loop, so it is bypassed.
  - Settings come from a one-time `tailscale up --hostname=nas --advertise-routes=192.168.1.0/24 --accept-dns=false` and are stored in `state/` with the node identity. Restarts reconnect on their own (tested). If `state/` is lost, run that command again with `docker exec`.
  - Key expiry is disabled and the subnet route is approved in the admin console.
  - IP forwarding is already on, because Docker enables it.
  - The old Homepage also accepted its Tailscale address and MagicDNS name (`HOMEPAGE_ALLOWED_HOSTS`, in its `.env`).
- **Caddy**
  - Official `caddy` image, host network, stack [`stacks/caddy`](stacks/caddy/). It terminates HTTPS and proxies to the apps on `127.0.0.1`.
  - **One login for every app.** Before each request to an app without our own login (qBittorrent, AdGuard, AutoBangumi, Speedtest, Uptime Kuma, Dockge, Glances, Firefox) Caddy asks Home (`/api/internal/check`, `forward_auth`) whether this is the owner. If not, the browser goes to Home's login and comes back to the app. Requests that another site's page tries to send are refused.
    - qBittorrent, AdGuard and Glances then open directly: qBittorrent trusts the NAS itself, Caddy adds AdGuard's login (`ADGUARD_BASIC` in `caddy/.env`), Glances has none. Dockge, Uptime Kuma, AutoBangumi and Speedtest keep their own login as a second lock.
    - Dockge and Glances listen on `127.0.0.1` only, so this is the only way in. The other apps keep their plain port on the home network as the fallback.
    - Home's cookie is removed before the request reaches an app that isn't ours: browsers send it to every port of the same name.
    - If Home is down these addresses stop. Reach Dockge with `ssh -L 5001:127.0.0.1:5001 <user>@192.168.1.14` and open http://localhost:5001.
  - UGOS (:9943) is proxied to its own HTTPS port `127.0.0.1:9443` with `tls_insecure_skip_verify`: UGREEN's certificate is self-signed, and the hop never leaves loopback. The browser sees only the valid Tailscale certificate. The direct ports 9999/9443 stay open (LAN and tailnet only, via the UGOS firewall) as the fallback if Caddy is down.
  - The certificate for `<nas-name>.<tailnet>.ts.net` comes from Tailscale's CA through `tailscaled`'s local socket (the folder `tailscale/run/` is mounted at `/var/run/tailscale`). Caddy renews it by itself; its state is in `data/` and `config/` (not in git).
  - The name is set in `.env` (`NAS_TS_NAME`, see `.env.example`) and also in the Home, Mission Control and Netwatch `.env`, which switches their plain-HTTP ports to redirect/refuse mode.
  - `auto_https disable_redirects`: the apps do the HTTP redirects themselves, because some plain-HTTP paths must keep working.
- **Dockge**
  - Mounts the Docker socket, which is root-equivalent, so its login must stay strong.
  - It does not manage the `@appstore` stacks.

## 4. Storage layout

```
/volume1/
├── docker/                    # all self-managed stacks (one folder each)
├── Torrent-files/             # qBittorrent default download folder (/downloads)
└── 电影-电视剧-番剧/            # organised media (qBittorrent /media)
    ├── 电影/                   # movies   ┐
    ├── 电视剧/                  # TV       ├─ UGOS Theater libraries (share root is NOT scanned)
    ├── 番剧/                   # anime    ┘   AutoBangumi saves here
    └── _Extras/               # BD menus, PVs, SPs, 特典 moved out of the libraries
        ├── moves.log          # tab-separated "original → new" paths (undo log)
        └── _broken_empty_files/
```

Theater conventions:

- **Rescanning:** the Theater rescans live when files move.
- **Pinning a show:** for a title it keeps mismatching, put a `tvshow.nfo` with the TMDB id in the show folder:
  ```xml
  <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
  <tvshow><title>…</title><uniqueid type="tmdb" default="true">ID</uniqueid><tmdbid>ID</tmdbid></tvshow>
  ```
  Already done for three shows that kept mismatching. Look the id up on TMDB; never guess it.
- **File names matter more than the nfo:** the Theater takes the show title from the episode file names. All-bracket names like `[GROUP][SHOW][111].rmvb` get parsed as "Group Show" and split into several unmatched shows, even with a `tvshow.nfo`.
  - Fix: rename to `Season NN/<Show> SNNEMM.ext`, mapping absolute numbers to the TMDB seasons, **through qBittorrent** (`torrents/renameFile`), so seeding continues.
  - A long series was fixed this way (300+ files → 7 seasons), with an undo map saved in `_Extras/`.
  - Renaming orphans the Theater's hidden `.fg.op/.fg.ed` intro-skip markers. Park them in `_Extras`; the Theater regenerates them.
- **Moving finished torrents:** use qBittorrent's *Set location* to `/media/...`, not the File Manager, so seeding continues.
- **Inspecting the index:** the Theater's search index is readable with sqlite: `@appstore/com.ugreen.videomgr/@search/app_idx_data/{video_info,file_info}/content.db`.

## 5. Home (landing page)

The page on **:3001** (own code, stack [`stacks/home`](stacks/home/)). It replaced the gethomepage dashboard on 2026-11-07. Design: [`docs/superpowers/specs/2026-11-07-home-info-flow-design.md`](docs/superpowers/specs/2026-11-07-home-info-flow-design.md).

**Who sees what.** Design: [`docs/superpowers/specs/2026-11-07-public-summary-design.md`](docs/superpowers/specs/2026-11-07-public-summary-design.md).

- **Guests at `/`:** plain-language status (only "Everything is working" when every source could be read), internet speed, free storage, news without the *Opened* tab, new episodes, **Files & photos** (opens UGOS, each person with their own account) and **Admin login**. Recognised episodes appear by name; everything else is only counted ("1 other download"). Intrusion alerts never reach this page. All of it comes from `/api/public/summary` and `/api/news`.
- **TV channels (IPTV check):** every 6 h the NAS downloads a real video segment from each channel of the managed playlists. The rail card shows how many work and opens `/admin/iptv.html`: how many work, are slow (segment under 1.5× real time) or don't answer, the playlist address with a copy button, and the lists, which are added by address or file, removed and checked on demand. `/iptv.m3u` serves only the fast channels. It is also filtered with the iptv-org catalog (kept in `data/iptv-catalog.json`, the last good copy is reused): only English, Italian and recognised Chinese broadcasters stay, religious, kids, music, adult and partisan news channels go, and the menu reads Lingua cinese, Lingua inglese, Lingua italiana, Motorsport, Finanza. Without a catalog the previous playlist is kept. If fewer than 20 pass, the previous playlist is kept. `IPTV_LISTS` in `.env` only fills the first lists; the checker refuses private addresses, so a list can't reach the NAS's own services.
- **TV at `/tv`:** the TV idle screen, public and without buttons. Clock, Milan weather from Open-Meteo (the NAS fetches it every 30 min; hidden after 3 h without data), one what-to-bring tip, rotating news in its original language and recognised episodes. Labels are Simplified Chinese with a small English line. The status line appears only when something is wrong. Data from `/api/public/tv` and `/api/news`. Design: [`docs/superpowers/specs/2026-11-08-tv-idle-screen-design.md`](docs/superpowers/specs/2026-11-08-tv-idle-screen-design.md).
- **Owner at `/admin/`:** everything described below, behind the admin login.

**Admin login.** One password for Home, Mission Control and Netwatch, shared through a signed cookie (`stacks/home/auth.py`, copied into the other two stacks).

- **Where it lives:** `/volume1/docker/admin-auth/auth.json` (mode 600, not in git). Home mounts the folder read-write; Mission Control and Netwatch read-only. The services notice a change straight away, with no restart.
- **Changing it:** Settings → Account. If the password is forgotten: `python3 scripts/set-admin-password.py | ssh <user>@192.168.1.14 'cat > /volume1/docker/admin-auth/auth.json; chmod 600 /volume1/docker/admin-auth/auth.json'`. That logs every device out.
- **Sign-in:** the password, or a **passkey** (Face ID / Touch ID) with *Log in with passkey* on the login dialog. The password stays as the fallback.
- **Passkeys:** added and removed in Home → Settings → Account (only over HTTPS). They are stored in `admin-auth/passkeys.json` (mode 600, not in git, written by Home only) and work for all three services. Home needs the `cryptography` package for this (pinned in its `Dockerfile`).
- **Sessions:** 30 days with "remember", otherwise 12 hours or until the browser closes. Cookies are per hostname, so the LAN address and the Tailscale name each need their own login. Over HTTPS the cookie gets the `Secure` flag.
- **Wrong passwords:** after 5 failures from one address, wait 30 s, doubling up to 15 min. Behind Caddy the address is the real client (the last `X-Forwarded-For` entry).
- **If the file is missing or invalid:** every login is refused, locked routes stay locked, and each service logs why at start-up.

**Owner's page layout.** Desktop fits one screen; phones stack and scroll.

- **Header:** greeting, date and time, **Open or search** and **Settings** (logging out is in Settings → Account).
- **Open or search** (`/` or Ctrl+K, [`quick.js`](stacks/home/static/admin/quick.js)): type part of a name or a word for what you want ("password", "internet", Italian words too) and press Enter. It finds every app, in the dock or not, Settings pages and the TV channels, and can restart an app; the last row searches the text of the documents in Paperless.
- **Alerts:** one card each, in priority order: urgent, urgent but seen (stays red while the problem lasts), warning, solved. With nothing to report it is one line, "Everything is working"; if a source can't be read, the line names it instead of claiming all is well.
  - While the disks are being checked, synced or rebuilt, the same line says so and until about when. It takes most of a day and you can hear them.
  - A card says what happened, what to do, and has one button to the app where it is fixed: Dockge for our own apps, UGOS for disks, space and the apps installed from UGOS.
  - **Hide** takes it away, with 6 seconds to undo. Hidden alerts are stored on the NAS, so they are hidden on every device.
- **News:** two large cards at a time (one on phones). The arrows, the ← → keys or a swipe turn the page; Alt/Ctrl/Shift+arrows are left to the browser.
  - Filter: All / Tech / Markets / Discoveries / **Opened** (stories you opened, last 30 days).
  - The whole card opens the story. It shows the feed's own summary.
- **New episodes:** finished in the last 48 h, plus anything downloading (progress, time left, *stuck*), read from qBittorrent.
- **NAS numbers (right):** processor, memory, temperature, free space, upload, ads blocked, internet speed. Each one opens Mission Control at the matching chart or card; Mission Control itself is reached from the dock (no duplicate link).
- **Dock:** the same apps as Mission Control's dock. Home and Mission Control open in the same tab, the other apps in a new one. Resting the pointer on an icon says what the app is for (`ABOUT` in [`settings.py`](stacks/home/settings.py)).

**Settings** (`/admin/settings`, behind the admin login). Design: [`docs/superpowers/specs/2026-11-07-admin-settings-design.md`](docs/superpowers/specs/2026-11-07-admin-settings-design.md). Every change saves at once; anything that removes something asks first.

- **Apps:** one switch per app for the dock (shared with Mission Control). **Change order** shows only the dock, with rows to drag or move with arrows. A new container appears under "New on the NAS" with **Add to dock**; if Docker doesn't make its port clear, the row asks. One without a page, like a bot, is added without a port: it isn't in the dock, but it can be found and restarted like the others. One whose container is gone leaves the list by itself. **Ignore** moves it to a closed "Ignored" list, from which it can be brought back. Apps with their own settings link to them.
- **Alerts:** the numbers in the table below, and phone notifications on or off. The switch covers Home and Netwatch; Uptime Kuma has its own notification settings.
- **Numbers:** which numbers Home and Mission Control show, and in what order.
- **News:** switch sources on or off, add one by address + topic + language (the NAS test-fetches it first), or remove it.
- **Account:** change the password (other devices are logged out), passkeys, log out here or everywhere.
- **Where it's stored:** `home/data/settings.json`, not in git. [`feeds.json`](stacks/home/feeds.json) is only the first-run list. A file that can't be read is renamed `settings.json.bad-<time>`, Home runs on the defaults, and the page says so.
- **Mission Control and Netwatch** read the dock, cards and phone switch from Home's `/api/internal/layout`, which only answers this machine. If Home is down, they use their built-in defaults, and Netwatch keeps alerting.

**Attention rules.** The numbers below are the defaults; they can be changed in Settings.

| Level | When |
|---|---|
| **Urgent** (full-screen takeover + ntfy push "URGENT: …") | an inbound attack lasting ≥ 3 min (Netwatch); a service down > 2 min (Uptime Kuma); RAID degraded; a drive failing SMART; a container restarting ≥ 3 times in 10 min |
| Normal (pinned) | a service down for less than 2 min; an outgoing connection to a flagged address; free space < 15 %; the last speed test < 50 % of the 30-day median; a drive above 50 °C |

- Incidents clear themselves and stay listed as *solved* for 24 h. If the same problem comes back, it alerts again.
- **Got it**, or opening the app that fixes it, closes the takeover on every device; the item stays pinned while the problem lasts. One push is sent per incident.
- Uptime Kuma and Netwatch keep sending their own alerts.

**News feeds:** managed in Settings. The first-run list, [`feeds.json`](stacks/home/feeds.json), holds 11 English and Italian sources: The Verge, TechCrunch, Ars Technica, MIT Technology Review, Wired Italia, DDay.it, Il Sole 24 Ore (Tecnologia and Finanza), CNBC (Markets and Technology) and ScienceDaily.

- Feeds are fetched every 15 min and kept for 3 days.
- Near-duplicate stories are merged, and each source is limited to 8 stories so busy feeds can't take over.
- Summary text is reduced to plain text on the server.
- **Archive** (`data/news.db`, SQLite): every story shown is kept for 30 days; stories whose *Read more* link you clicked are kept for 90 days from the last click, with an open count. Pruned on every feed refresh.

**How it works.** One Python process (stdlib only, ~20 MB RAM), `server.py`, with pure modules `feeds.py`, `attention.py`, `arrivals.py`, `episodes.py`, `report.py`, `weather.py` and `iptv.py`.

- **Workers:** feeds every 15 min, attention every 30 s, arrivals every 60 s, weather every 30 min, IPTV check every 6 h, missing episodes every 5 min (the feeds themselves once an hour), and the Telegram bot.
- **State:** `data/state.json` (incidents, dismissals, acknowledgements).
- **API:**
  - `GET /api/attention`, `/api/news?topic=`, `/api/arrivals`, and `/api/prom/query` (read-only, instant queries only).
  - `POST /api/attention/<id>/dismiss|ack` (change only the state file) and `POST /api/news/<id>/open` (records a click in the archive).
- **Inputs:** Prometheus, Netwatch, the docker proxy (state and `RestartCount`), qBittorrent, the backup marks and Uptime Kuma `/metrics`. Kuma needs `KUMA_API_KEY` in `home/.env`; without it, those rules are skipped and the API lists `kuma` in `sources_down`.
- **What raises an alert, besides Kuma, the drives, space, speed and Netwatch:** less than 10 % of memory free (names the app that uses the most; urgent after 2 minutes), a container that has stopped or fails its own check, a download that hasn't moved for 12 hours, a backup that is late, an episode that never arrived, damaged data found on the disks (urgent), two disks that aren't identical. Cards about an app have a **Restart** button.
- **Missing episodes:** AutoBangumi remembers what it handed to qBittorrent, not what it failed to. Home reads its database (`/autobangumi/data.db`, read-only) and the same feeds, applies each show's filter, and warns when an episode has been out for 6 hours without arriving. It also warns when AutoBangumi hasn't looked for 6 hours or a feed doesn't answer. What was already missing at the first look is left alone, another version of the same episode counts as arrived, and after a week the warning goes away. State in `data/episodes.json`.
- **Telegram bot** ([`telegram.py`](stacks/home/telegram.py), texts in [`report.py`](stacks/home/report.py)): `/status`, `/services`, `/torrents`, `/speed`, `/dns`, `/net`, `/backups`, `/restart` and an optional summary every morning at 7.
  - Set up in Settings → Alerts → Telegram: paste the token from @BotFather, then open a link that works once, for 15 minutes. Whoever opens it is the owner; everybody else gets no answer.
  - Long polling: Home asks Telegram for messages, so no port is open.
  - A restart needs a second tap within 2 minutes, and never touches Home itself.
  - Telegram can read what the bot writes, so it never mentions documents or the NAS's addresses. Names of downloads and problems do appear.
  - `/status` and the morning summary also say when the disks are busy with a check, and until about when.
  - Token and chat in `data/telegram.json`, readable only by the app's own user, and never shown or logged.
- **Restart:** `POST /api/apps/<id>/restart` (login, JSON and same-origin only), from the card or by typing the app's name in "Open or search". Never Home itself.
- **Backups:** Home only reads the time of the files in `/volume1/docker/backup-marks/`, which each job touches after a success: `pc` (the laptop's daily restic), `documents` (Paperless' export), `disks` (the monthly disk check). The iPhone's is `iphone-backup/data/last_success`. A new job needs one line in [`backups.py`](stacks/home/backups.py) and a `touch` at its end.
- **Busy disks:** Home reads what the RAID is doing from `/sys/block/md1/md`. A hard disk gets slower toward its end (measured here: 45 % of its first speed), so the time left counts that: with the current speed alone, a check that lasts 10 hours seemed to end 3 hours too early. It is measured on all the time Home has seen, so a short slowdown doesn't move it. The first part of the monthly check, when btrfs reads every file, can't be seen from here.
- **Updates:** once a day Home asks the image registries and GitHub if something newer exists ([`updates.py`](stacks/home/updates.py)). It downloads nothing; Settings → Apps lists them with a link to the stack in Dockge.
- **Previews:** `?demo=urgent` shows the takeover and `?demo=many` shows four sample alert cards, without storing or pushing anything. Headless screenshots also need `?static`.
- **Push limits:** one push per incident, the same problem at most once an hour, at most 10 urgent pushes an hour. An attack must still be live on polls ≥ 3 min apart to escalate (a single sighting never takes over).
- **Tests:** `python3 -m unittest discover -s tests` in `stacks/home`, and `node --test *.test.mjs` in `static/`. GitHub runs them, with those of Mission Control and Netwatch, on every pull request that touches a service ([`tests.yml`](.github/workflows/tests.yml)).

**Desk display.** An Android app (own code, its own repo: [Achar0/nas-homelab-desk](https://github.com/Achar0/nas-homelab-desk)) on the spare Xiaomi phone, standing sideways next to the desk. Design: [`docs/superpowers/specs/2026-12-17-desk-display-design.md`](docs/superpowers/specs/2026-12-17-desk-display-design.md).

- **Endpoints** (all three need `Authorization: Bearer <DESK_TOKEN>`; with `DESK_TOKEN` empty in `home/.env` they answer 404, a wrong token gets 401, the admin cookie gives no access):
  - `GET /api/desk` → `{status: {ok, items: [{title, level}]}, weather, trip, now}`: attention titles (urgent first), the TV weather (with Italian copy) and the next time to leave home, with who is on strike at that hour. `trip` is the [file that quando-esco keeps](https://github.com/Achar0/quando-esco#show-it-on-a-display) in `data/share/`, or null. Home sees only that folder, read-only: the calendar and the bot's token are out of its reach. **On a new NAS start quando-esco before Home**, or Docker makes that folder for root and the bot can't write in it.
  - `POST /api/desk/battery` `{level, charging}` → 204. Normal-priority ntfy reminders: "Carica lo schermo" at ≤ 25 % on battery, "Stacca il caricatore" at ≥ 80 % while charging. One per plug/unplug cycle; 23:00–06:00 they are held and sent at 06:00 if still true. The push switch in Settings silences them too. State in `data/state.json` under `desk`.
  - `GET /api/desk/details` → `{now, weather, storage, network, tailscale, lan}`: the app's swipeable screens. It is fetched only while one of them is shown, and cached 15 s. Sources:
    - weather: the hourly Open-Meteo data already fetched;
    - storage and speedtest: the attention loop's Prometheus readings;
    - ping and eth0 traffic: Prometheus;
    - Tailscale: Mission Control's `mc_tailscale_*` metrics;
    - LAN devices: the NAS's ARP table on `eth0`. Names come first from AdGuard persistent clients, then from the router's reverse DNS (`ROUTER_DNS`, default `192.168.1.1`, cached 10 min, domain dropped), otherwise the IP. To name or rename a device, add it in AdGuard → Settings → Clients by IP or MAC; this needs `ADGUARD_USER`/`ADGUARD_PASS` in `home/.env`, the same as Mission Control's, single-quoted so the file can still be sourced.
    - AdGuard's own automatic names don't help here: AdGuard runs on Docker's bridge network, so it sees every LAN query as coming from the bridge gateway (172.17.x), not from the device.

    Each section is `null` when its source fails. Device names never leave the token-protected API.
- **Logic:** [`desk.py`](stacks/home/desk.py) (pure), tests in `tests/test_desk.py` and `tests/test_routes.py` (`Desk`).
- **Token:** generated on the NAS (`echo "DESK_TOKEN=$(openssl rand -hex 32)" >> .env`), never printed or committed; typed once into the app's settings.
- **App** ([nas-homelab-desk](https://github.com/Achar0/nas-homelab-desk)): Kotlin + Jetpack Compose, no third-party libraries. Landscape, black, the layout drifts ≤ 6 dp a minute (AMOLED burn-in). Left: today's calendar (read on the phone from the synced Google account, never sent to the NAS): the block in progress with a progress bar, the next two while a block runs (three otherwise), all-day events on top, tomorrow's after the last one. Right: battery, clock, weather + tip, NAS line ("NAS ✓ tutto ok", the first attention title + count, "NAS non raggiungibile" after 3 failed polls, "Token non valido" on 401). Polls Home every 60 s, reports the battery on plug changes, threshold crossings and every 15 min. Screen kept on 06:00–23:00; at 23:00 the normal timeout turns it off, at 06:00 an alarm clock brings it back. Starts after boot. Long titles, the weather tip and the NAS line wrap to two lines before "…". Holding **two fingers for 2 s** opens Settings (address, token, "Prova"); one finger does nothing, so a brush against the screen can't open them.
- **Build, install on the phone (HyperOS), configure without typing the token:** in the [app repo's README](https://github.com/Achar0/nas-homelab-desk#build).

**Old Homepage.** Its config stays in [`stacks/homepage`](stacks/homepage/). The service is behind the compose profile `old`, so `docker compose up -d` in that folder starts only the `dockerproxy` that Home and Mission Control use. To bring it back: `docker stop home && docker compose --profile old up -d homepage`.

## 6. Netwatch (connection map)

Own code in [`stacks/netwatch`](stacks/netwatch/): Python, using only the standard library plus `maxminddb`. It runs with host networking.

- **Data source:** every 5 s it reads the host's TCP table (`/proc/net/tcp`, `/proc/net/tcp6`) and keeps ESTABLISHED connections. It classifies each remote address as *internet*, *LAN* or *Tailscale* (`100.64.0.0/10`). Loopback and Docker bridge traffic are ignored.
- **Direction:**
  - *Incoming* means the local port is a listening port; the service is named from the local port.
  - *Outgoing* is named from the remote port: HTTPS, DNS, … and "Torrent peer" for high ports.
- **Geolocation:** DB-IP City Lite (CC BY 4.0, attribution shown in the UI).
  - Downloaded monthly to `data/`, falling back to the previous month.
  - Offline: no address is ever sent to a third party.
- **Red flags** (lists refreshed every 12 h):
  1. **Incoming** from the internet to anything other than the torrent port (`TORRENT_PORT`, 6888): always red. On the torrent port never: any peer may connect there.
  2. **Outgoing** to an address on **FireHOL level 1**: hijacked networks and the servers that control infected computers. Its private and bogon ranges are ignored.
  - **blocklist.de** lists computers that attack others. It adds a reason to an incoming connection and isn't used for outgoing ones: torrent peers are often on it, and a single one can bring Home's warning back for weeks.
- **History:** 24 h, saved to `data/history.json` every 15 minutes and when the container stops.
- **Phone alert:** a newly flagged address triggers an ntfy notification (`NTFY_URL`, same topic as Uptime Kuma).
  - One alert per address per 24 h.
  - Flags found in the same poll are grouped into one message.
  - At most 10 alerts per hour.
- **API:** `GET /api/state` returns a summary and up to 400 items, with flagged items first.
- **UI:** `static/index.html`, a d3 Equal Earth map with lines from home (Milan, `HOME_LAT/LON`) plus a side panel. `static/` is mounted read-only, so page edits need no rebuild. `app.py` changes need `docker compose up -d --build`.
- **Limits:**
  - TCP only: uTP/UDP torrent peers and DNS queries are invisible.
  - A torrent peer that listens on port 443 is shown as HTTPS. They are common: about one address in ten.
  - Only the NAS's own connections.
  - City accuracy is approximate; anycast CDNs appear at their registration city.

Verified:

- An address inside a FireHOL CIDR is flagged; `1.1.1.1` and `8.8.8.8` are not. The rules above have their tests in [`test_connections.py`](stacks/netwatch/tests/test_connections.py).

## 7. Mission Control (performance history)

A one-screen page for "what happened?": every chart opens on the last 24 h and goes back up to a year. Design: [`docs/superpowers/specs/2026-11-06-mission-control-design.md`](docs/superpowers/specs/2026-11-06-mission-control-design.md). Stack: [`stacks/mission-control`](stacks/mission-control/).

**Layout** (desktop never scrolls; phones stack and scroll):

- **Main flow (left):** the selected metric large (value, "Average … · highest … at HH:MM", 1H/24H/1W/1M/1Y), a big chart (hover reads any moment in the header line, no floating tooltip), five metric tiles (Processor, Memory, Temperatures, Disk activity, Network: click one to chart it) and a one-line disks strip (RAID 1, Disk 1, Disk 2, NVMe: health dot + temperature, details on hover/click).
- **Rail (right):** qBittorrent, AdGuard, Speedtest, Tailscale and Connections cards, one key number each. **Every card expands** over the main flow (grows out of the card; ✕, Esc or clicking the card again closes it; another card swaps in place). Connections expands into a draggable 3D globe of Netwatch's connections (red = flagged).
- **Dock (bottom):** the same apps as Home's dock, with Home opening in the same tab; icons are stored in `web/static/icons/` (no CDN), so an app added to the seed list in Home needs its icon in both folders. Links use the address the page was opened with, so they also work over Tailscale.
- Each expanded card has an **Open … ↗** button to the service's own web UI (Tailscale opens its admin console, Connections opens Netwatch).
- The globe merges connections to the same place (0.5° grid) into one arc, draws past connections as plain lines and only live/flagged ones as tubes, and pauses the rail preview while the big globe is open, to keep zooming smooth.
- The view lives in the URL (`#temps/1W`, `#card=adguard/24H`), so a reload or a bookmark keeps it.

**Architecture** (all host networking; everything listens on `127.0.0.1` except the page):

| Container | Role | Port |
|---|---|---|
| `mc-prometheus-9090` | Time-series database, scrape every 15 s, retention 365 days, data in `data/prometheus` | 127.0.0.1:9090 |
| `mc-node-exporter-9100` | CPU, memory, load, temperatures (hwmon), disk I/O, network, md RAID | 127.0.0.1:9100 |
| `mc-smartctl-exporter-9633` | SMART for `sda`, `sdb`, `nvme0` (see Security) | 127.0.0.1:9633 |
| `mc-collector-9101` | Own Python (stdlib only): per-container CPU/RAM via the docker proxy, qBittorrent, AdGuard, Tailscale (local API socket), every 15 s. Speedtest Tracker every 5 minutes: its result changes every six hours, and each answer makes it write to the disks. A failing source only sets `mc_up{source=…} 0` | 127.0.0.1:9101 |
| `mc-web-8800` | Own Python: serves the page and vendored JS (uPlot, globe.gl, topojson), proxies only Prometheus `query`/`query_range` and Netwatch `/api/state` | **0.0.0.0:8800** (redirects to HTTPS :8843 when `NAS_TS_NAME` is set) |

- Collector logins are in `mission-control/.env` (keys in `.env.example`).
- Tailscale's socket is shared through `tailscale/run/` (mounted at `/var/run/tailscale`).
- The docker proxy (homepage stack) is reached through a socket file, `homepage/run/docker.sock`, that only the owner's user can open. Its rules are in [`docker-proxy.cfg`](stacks/homepage/docker-proxy.cfg): list containers, read one, its stats and its image, restart one. Everything else is refused.
- Page files (`web/static/`) are mounted read-only: edits need no rebuild. Python changes need `docker compose up -d --build <service>`.
- Tests: `python3 -m unittest discover -s tests` in `collector/` and `web/`; `node --test *.test.mjs` in `web/static/`.
- Cost: ~120 MB RAM for all five containers at start; Prometheus disk grows to a few GB per year.

**Adding a card:** add an entry to `CARDS` in `web/static/metrics.js` (key number, chart series, tiles as PromQL). If the data isn't in Prometheus yet, add a parse function in `collector/sources.py` (with a fixture test) and a fetcher in `collector.py`.

## 8. Media pipeline

```
Mikan RSS ──► AutoBangumi ──► qBittorrent ──► /media/番剧/<Show>/Season N/  ──► UGOS Theater
                              (rename "pn")      (seeds forever)
```

- **RSS feeds:** per-show RSS links with a fixed release group, preferring 1080p with switchable simplified/traditional Chinese subtitles.
- **Episode numbering:** some groups number episodes across seasons (e.g. "29" for S2E4), so use AutoBangumi's episode offset for those.
- **Manual downloads:** they land in `/volume1/Torrent-files`. Move them into the library with qBittorrent *Set location*.

## 9. Operations

Access: `ssh <user>@192.168.1.14`, key login. The user is in the `docker` group, and sudo needs the password.
UGOS sometimes switches SSH off by itself; turn it back on in *Control Panel → Terminal*.

Common tasks:

| Task | Command (on the NAS, in the stack folder) |
|---|---|
| Apply compose changes | `docker compose up -d` |
| Reload `.env` | `docker compose up -d --force-recreate` |
| Update an app or own code | from the PC: `scripts/update.sh <stack>`, see [Updating](#updating) |
| Logs | `docker logs --tail 50 <container>` |

### Updating

[`scripts/update.sh`](scripts/update.sh), from the PC (`NAS=user@host`):

```sh
scripts/update.sh                 # which apps have something newer
scripts/update.sh adguard         # update one
scripts/update.sh adguard back    # undo it
```

It shows what will change and asks. Then it copies the stack's files as in the last commit, downloads or builds the images, and restarts what changed. For twenty seconds it watches the containers, their health checks and their pages: if something is wrong, the files and the images from before go back. If a file was edited on the NAS and never committed, it stops at once.

Where newer versions come from:

| What | Who notices | What to do |
|---|---|---|
| Apps that follow a moving name (`adguardhome:latest`, `uptime-kuma:2`) | Home, every day: Settings → Apps | `scripts/update.sh <stack>` |
| Apps with a fixed version (Prometheus, Caddy, Paperless…) | Home, and a pull request from [Dependabot](.github/dependabot.yml) every month | Read the release notes, merge, `git pull`, `scripts/update.sh <stack>` |
| Python and the libraries of the own code | Dependabot; the tests run inside the new image | Green: merge, `git pull`, `scripts/update.sh <stack>` |
| quando-esco | Home. [Its repo](https://github.com/Achar0/quando-esco#update-it) tests and publishes the image | `scripts/update.sh quando-esco`, or *Update* in Dockge |
| iPhone backup | Nobody: the versions and the checksum are in its [Dockerfile](stacks/iphone-backup/Dockerfile) | When a new iOS breaks it: raise them in a pull request, which tries the image with a made-up iPhone |
| Mission Control's chart libraries | Nobody: `VENDOR` in [`server.py`](stacks/mission-control/web/server.py) | Raise version and checksum; it downloads them again when it starts |
| qBittorrent, Firefox | UGOS | [`scripts/after-app-update.sh`](scripts/after-app-update.sh) afterwards |

- **What going back can't undo:** a database that the newer version already converted (Uptime Kuma, Speedtest, Paperless). If the app complains, take its `data/` from the snapshot of the day before, in UGOS.
- **Space:** the images from before are kept. `docker image prune` on the NAS removes the ones that no longer have a name.

### Files, checks and tokens

Copying files to the NAS:

- `scp`/`sftp` cannot write under `/volume1`. Use `ssh <user>@192.168.1.14 'cat > /path/file' < localfile`, or for folders `tar -C dir -cf - . | ssh … 'tar -C /dest -xf -'`.
- [`scripts/sync-from-nas.sh`](scripts/sync-from-nas.sh) pulls the current configs back into this repo. Run it before committing.
- [`scripts/nas-check.sh`](scripts/nas-check.sh) `install` | `start` | `status` | `remove`: the monthly integrity check, controlled from the PC (`NAS=user@host`, SSH on, sudo password). UGOS's own scheduler refuses the pool ("no eligible storage pools", probably because of the SSD cache), so this replaces it.
  - `install`, once: the NAS then checks itself on the first Sunday of every month at 00:30 (systemd timer, files in [`scripts/nas/`](scripts/nas/)). First a btrfs scrub (every block against its checksum), then the RAID check (both disks compared). About 3 h and 7 h; everything on the disks is slower meanwhile.
  - Home reads the result by itself: btrfs's error counters through Prometheus, the disk comparison from `/sys/block/md1/md`. It also warns if no check has finished for 40 days, for example because a UGOS update removed the timer: run `install` again.
  - `status` shows progress and, if something is damaged, which files. After restoring them from a snapshot, reset the counter: `sudo btrfs device stats -z /volume1`.
  - Runs so far: 2026-11-13 (897 GiB, no errors) and 2026-12-24 (no errors in the files, the two disks are identical).

- [`scripts/busy-disks.sh`](scripts/busy-disks.sh): **the disks never go quiet?** `NAS=user@host scripts/busy-disks.sh` watches one of them for a minute and lists who reads and writes, app by app. It also says if the monthly check is running.

- [`scripts/after-app-update.sh`](scripts/after-app-update.sh): run it after UGOS updates qBittorrent. UGOS recreates the container, so the script puts the memory cap back and checks what an update could have reset:
  - the `/media` folder is still mounted;
  - network interface `eth0` and disk IO type `POSIX-compliant` (*Settings → Advanced*). With "any interface" it announces every torrent from all 23 Docker addresses at once (51,000 announces) and takes several GB of memory;
  - no torrent says "missing files".

Recreate the Speedtest token (read by Mission Control's collector):

1. On the NAS, run a short PHP script inside the container that boots Laravel and calls `User::first()->createToken('homepage', ['results:read'])`. The container has no `artisan tinker`.
2. Write the token to `SPEEDTEST_KEY` in `mission-control/.env`.
3. Recreate the collector: `docker compose up -d --force-recreate collector`.

Screenshots for design checks (headless Firefox inside the UGREEN Firefox app container):

- `scripts/shoot.sh` (run on the NAS) serves `shotserver.py`, a page that iframes the dashboard and delays the `load` event by 9 s, so the data has time to arrive.
- It captures `monitor` 1920×1080, `laptop` 1800×1125 and `phone` 400×860 into `~/shot/`. Other pages and sizes: `sh shoot.sh <URL> name:W,H …`. Captures use dark mode.
- CDN logos don't render in headless captures; real browsers show them.
- Headless Firefox never advances animations and has no WebGL: capture Mission Control with `?static` (no animations); the globe can only be checked in a real browser.

### HTTPS and passkeys

The admin pages are served over HTTPS by Caddy ([§3](#3-services)) on the NAS's Tailscale name, `<nas-name>.<tailnet>.ts.net`. Design: [`docs/superpowers/specs/2026-11-13-https-passkeys-design.md`](docs/superpowers/specs/2026-11-13-https-passkeys-design.md).

**Rollout order** (each step keeps everything reachable). The old code trusted every loopback request, so Caddy in front of it would expose Netwatch without a login; hence the new code goes first:

1. Tailscale admin console: switch on HTTPS Certificates (below, step 1).
2. Deploy the new Home, Mission Control and Netwatch code with `NAS_TS_NAME` empty (loopback narrowing is already active, plain HTTP behaves as before).
3. Deploy Caddy and verify `https://<name>:8793` answers `302` to the login and `/api/internal/layout` on :3443 answers `401`.
4. Add the AdGuard rewrite and the UGOS firewall rule for the tailnet (below, steps 2 and 3).
5. Set `NAS_TS_NAME` in the three `.env` files and recreate the stacks.

**One-time steps by the owner:**

1. Tailscale admin console → DNS → switch on **HTTPS Certificates** (and MagicDNS).
2. AdGuard Home → Filters → DNS rewrites: `<nas-name>.<tailnet>.ts.net` → `192.168.1.14`. At home the name then resolves to the LAN address, so passkeys work without Tailscale; away from home Tailscale's MagicDNS gives the tailnet address.
3. UGOS → Control Panel → Security → Firewall: **allow source `100.64.0.0/255.192.0.0`** (the tailnet), all ports. The UGOS firewall (`UG_INPUT`) only accepts `192.168.1.0/24` on `eth0` and Docker's `172.16.0.0/12`, then drops everything else, so without this rule nothing on the NAS answers on its tailnet address (`100.x`), and with Tailscale on the name resolves exactly there. Add it in the UI, not with `iptables`: UGOS regenerates its chains.
4. Put `NAS_TS_NAME=<nas-name>.<tailnet>.ts.net` in `.env` of `caddy`, `home`, `mission-control` and `netwatch` on the NAS (the name is in `docker exec tailscale tailscale status --json`, `CertDomains`), then `docker compose up -d` in each (`--build` for Home and Mission Control web after code changes).
5. Uptime Kuma: the "Home" monitor (called "Homepage" until 2026-12-17) on `http://192.168.1.14:3001` follows the redirect to the HTTPS address, so it already goes down if Caddy or the certificate fails.

**Plain HTTP once `NAS_TS_NAME` is set.** Ports 3001, 8800 and 8790 on `192.168.1.14` stop serving the admin side: pages answer `301` to the HTTPS address, POST and API calls get `403`. Guest pages included: with `NAS_TS_NAME` set, :3001 redirects to HTTPS too. Exceptions, on Home only, GET/HEAD only: `/tv` and `/tv/…`, `/api/public/tv`, `/api/news` (the public view, not `topic=opened`) and `/iptv.m3u`, so the Fire TV and IPTV players keep working. Without `NAS_TS_NAME` everything stays plain HTTP as before.

**Loopback.** Home, Mission Control and Netwatch read each other over `127.0.0.1`. A loopback request counts as internal only when it carries no `X-Forwarded-*` header, so a request that came through Caddy (which always adds them) never gets the internal exemption.

**Passkeys:**

- **Add:** open `https://<nas-name>.<tailnet>.ts.net:3443/admin/settings` on the device (iPhone, Mac…), Account → type a name (e.g. iPhone) → **Add passkey**, and confirm with Face ID / Touch ID. Each device needs its own.
- **Remove:** same place, remove it from the list. A lost device: remove its passkey **and** use *Log out everywhere* to end its open session (*Log out everywhere* alone keeps the passkeys).
- **Sign in:** *Sign in with passkey* on the login dialog. If a passkey fails, the password still works.
- **Lost everything:** delete `admin-auth/passkeys.json` on the NAS; the password login is unaffected.

Check from the NAS: `curl -sS -o /dev/null -w "%{http_code} %{ssl_verify_result}\n" --resolve "$NAME:3443:127.0.0.1" https://$NAME:3443/` should print `200 0`. `docker logs caddy` shows the certificate being obtained.

Root-only tasks:

- Running root commands through a privileged container is deliberately not done.
- Root steps, such as editing `@appstore` compose files, are run by hand with `sudo`.

## 10. Security

| Area | State |
|---|---|
| Exposure | No automatic port forwards (UPnP silent). Remote access only through Tailscale, which needs your account; nothing is opened on the router. |
| Logins | AdGuard, qBittorrent, Uptime Kuma, Dockge, AutoBangumi, Speedtest Tracker and Paperless each have their own admin account. Defaults (AutoBangumi `admin/adminadmin`, Speedtest `admin@example.com/password`) must be changed. |
| Docker socket | Dockge has full access (root-equivalent). Home and Mission Control get a proxy that can only read lists and stats and restart a container ([`docker-proxy.cfg`](stacks/homepage/docker-proxy.cfg)); it has no network, only a socket file. Before 2026-12-24 it listened on `127.0.0.1:2375`, where every program on the NAS could read the containers' settings, passwords included. |
| Home | The guest page and its APIs need no login (LAN + tailnet only). With HTTPS on, the plain-HTTP port 3001 serves only GET/HEAD for `/tv`, `/api/public/tv`, `/api/news` (public view) and `/iptv.m3u`; everything else redirects or is refused. Feed text is reduced to plain text and escaped before display. |
| Raw disk access | `mc-smartctl-exporter-9633` gets exactly `/dev/sda`, `/dev/sdb`, `/dev/nvme0` with `SYS_RAWIO`/`SYS_ADMIN` to read SMART (approved 2026-11-06). Not privileged. |
| Mission Control | Prometheus, exporters and collector listen on `127.0.0.1` only; the page (served on :8843 over HTTPS; plain :8800 redirects) exposes read-only queries, never Prometheus' admin API. Every path needs the admin login. |
| Admin login | Home's `/admin/` and APIs, Mission Control and Netwatch refuse without the session cookie (HttpOnly, SameSite=Strict). Admin pages are served over HTTPS (Caddy, certificate from Tailscale) and the session cookie is `Secure`. Plain HTTP on the old ports redirects or refuses, so the password no longer travels in clear. Passkeys (Face ID / Touch ID) sign in without typing the password; the password stays as fallback. Loopback is trusted only for internal calls without `X-Forwarded-*` headers. |
| Other apps | On their HTTPS address they open only with Home's login (Caddy asks Home first, [§3](#3-services)). Dockge and Glances have no other address. |
| Telegram bot | Off until a token is added. Answers one private chat, read-only except for restarting an app after a second tap. Setting it up needs Home's login. |
| quando-esco | Own bot and token, answers one private chat. The container has a read-only system, no extra privileges, no port and no access to the shares or to Docker. Calendars are read in a separate process with limits on time and memory, which never sees the token. |
| Limits | Every container of these stacks has a memory limit and at most 30 MB of logs, so one app can't take the whole NAS down. |
| Secrets | `.env` files and app data are never committed. See `.gitignore` and the `.env.example` files. |
| Paperless | Own login, sign-ups off, HTTPS only (it listens on `127.0.0.1:8010`). The folder is readable only by the owner. AI features are off: no document leaves the NAS. |
| Runs as root | The UGREEN qBittorrent app uses `PUID=0`/`PGID=0`. |
| Monitoring | Uptime Kuma (service up/down → ntfy), Netwatch (attacker or unexpected-inbound flags → ntfy), Mission Control (history, SMART health). |
| Backup | **None off-site** (paid cloud dropped, #7). RAID 1 covers one failed disk; UGOS btrfs snapshots (read-only, admin-only to delete) cover deletion and ransomware coming through a share; a monthly check of every file and of both disks finds silent corruption (`scripts/nas-check.sh install`). Theft, fire or an attacker with UGOS admin are not covered. The SSD cache is `writethrough`, so losing the NVMe loses no data. |

## 11. Known issues and next steps

Known limits of HTTPS:

- **Secure DNS / iCloud Private Relay on a device at home:** the device bypasses AdGuard, so the Tailscale name doesn't resolve to the LAN address and HTTPS fails (without Tailscale). Turn them off for the home Wi-Fi, or connect Tailscale.
- **Devices that bypass AdGuard** (secure DNS, Private Relay) also lose the guest page at home, because :3001 now redirects to the HTTPS name they can't resolve. The TV page and playlist still work.
- **Emergency fallback:** if Caddy or the certificate fails, blank `NAS_TS_NAME` in the `.env` of `home`, `mission-control` and `netwatch` and run `docker compose up -d` in each. Plain-HTTP access with the password comes back.
- **Caddy down:** the admin pages are unreachable over HTTPS (plain HTTP no longer serves them). Uptime Kuma's "Home" monitor alerts; fix with `docker compose up -d` in `caddy`. The same goes for Home: the other apps' HTTPS addresses ask it who you are.
- **Stale DNS on a phone:** after switching Tailscale off, iOS may keep the tailnet address for the name for a while. It still works thanks to the firewall rule above; airplane mode on/off clears the cache.

The to-do list lives in **[GitHub Issues](https://github.com/Achar0/nas-homelab/issues)**: planned features, operations (off-site backup, checks after app updates), wishlist items and the small fixes deferred from code reviews.

## 12. Changelog

**2026-12-25**

- **Updates with one command** ([Updating](#updating)): `scripts/update.sh <stack>` updates an app or our own code, checks that it works and otherwise puts back what was running. Dependabot proposes the fixed versions once a month.
- **Every app is on its current version:** AdGuard Home, Uptime Kuma, Speedtest, Glances, Tailscale, the Docker proxy, Prometheus 3.17 with its two exporters, and Caddy 2.11.9, which fixes security problems.
- **Own code** runs on Python 3.14. Its libraries are installed only if their checksums match, and the tests run inside the image that the NAS builds. The iPhone backup's image is also tried on GitHub, with a made-up iPhone.
- **Map:** the flow "Asking the NAS on Telegram" stopped with an error at its last step. The map's data now has a test, which GitHub runs.
- **The time to leave, on the desk display:** quando-esco keeps the next trip in a file, Home passes it on, the display shows it. The bot also says when a timetable service has been silent for two days.
- **Strikes:** quando-esco reads the Ministry of Transport's list and says who stops, and when, in the plan of the evening before, under a trip and with `/scioperi`. The desk display shows it next to the time to leave.
- **Umbrella:** quando-esco adds a line when rain or snow is likely while you're outdoors, there or on the way back. The weather service gets an area of ten kilometres, not the address.
- **Is the lesson really there?** Before a lesson at the Politecnico di Milano, quando-esco checks that its room is booked at that hour, and says which ones are free between two lessons. `/aule` lists the ones free now.
- **quando-esco** comes from the image that its repo publishes, so updating it no longer needs the PC.
- **Quieter disks:** with nobody using the NAS, each disk got 19 writes a second; now 13, and less than a tenth of them come from the apps here. Speedtest wrote at every question and every check (4 a second, now 0.4), and Netwatch rewrote 5 MB every minute (now every 15). `scripts/busy-disks.sh` says who keeps the disks busy.
- **No more warning for ordinary torrent peers** ([Netwatch](#6-netwatch-connection-map)): "Connection to a flagged address" came back every few minutes because a peer was on a list of computers that attack others. That list now counts only for who connects in.
- **Own apps stop at once** (`init: true`): each update or restart waited ten seconds and then killed them.
- **Disk check of December finished:** no errors in the files, and the two disks are identical.

**2026-12-24**

- **quando-esco** joins the NAS: a [Telegram bot](https://github.com/Achar0/quando-esco) that says when to leave the house, with delays, and writes before lessons and exams. Its compose file is mirrored here, the code has its own repo. On the map: a new component and the flow "When to leave for a lesson".
- **One login for every app:** each app now has an HTTPS address that opens with Home's login, and Home's links use it. Dockge and Glances are no longer reachable any other way.
- **qBittorrent froze the NAS** at 14:27 (memory down to 5 %, every page timing out). At each start or network change it announced its 43 torrents from all 23 Docker addresses, about 51,000 requests at once. It now uses only `eth0`, with a memory cap: 61 MB after a restart instead of 3.6 GB.
- **Memory limits and log rotation** on every container.
- **Tests run by themselves** on GitHub when a service changes, before the change reaches `main`. The map is published with the current versions of GitHub's actions: the old ones were being retired.
- **Home, two questions that had no answer:**
  - *"Why have the disks been noisy for hours?"* The status line, the bot's `/status` and the morning summary say that the disks are being checked, and until about when.
  - *"Where is my bot?"* An app without a page can now be added in Settings → Apps: it is listed, "Open or search" finds it, and both the page and the Telegram bot can restart it. The search also finds the apps that aren't in the dock.
- **Home** (#10, #11, #32):
  - New alerts: memory running out, an app that stopped or isn't well, a stuck download, a late backup.
  - **Restart** an app from its alert or from "Open or search".
  - **Backups** tile: when the iPhone, the PC and the documents were last copied and when the disks were last checked.
  - **Updates:** a line when newer versions exist, and the list in Settings.
  - Night icons in the weather. Turning a page of news keeps the story you were reading.
- **Mission Control** (#12): long ranges show the peaks instead of losing them between two points, a line says who uses the most processor and memory, a source that can't be read says so, and the page's libraries are checked against their published checksums.
- **Docker proxy** (#12): own rules and a private socket file instead of an open local port.
- **Uptime Kuma:** AdGuard's monitor now asks a real DNS question instead of opening its page. New monitors for Netwatch, AutoBangumi and Speedtest. Every monitor tries three times before saying something is down: restarting Home used to report Mission Control as down.
- **qBittorrent:** its protection against commands sent by other websites is on.
- **Home, news:** back to two large stories at a time. Six small ones on two rows were too busy.
- **Every open issue** worked through; what was done, what was decided and the steps left for the owner are in [docs/2026-12-24-open-issues.md](docs/2026-12-24-open-issues.md):
  - **Telegram bot** (#8) and the **missing episode** alert (#10) in Home.
  - **Disk check** (#7) that the NAS can run by itself every month, and alerts for damaged data.
  - **Ad blocking away from home** (#9): AdGuard answers over Tailscale through `adguard-away`.
  - **AutoBangumi** downloaded every episode twice, once per kind of subtitles, and the two copies fought over the same name. One kind is now filtered out.
- **Home, small fixes** (part of #11):
  - A paused download says "Paused" instead of showing a time left that never moves.
  - An alert whose app stopped answering disappears after 7 days instead of staying forever. Disk and RAID alerts are kept.
  - Uptime Kuma's "pending" state no longer raises or closes an alert: only up and down count.
  - One badly formed entry no longer hides a whole news feed.
  - The state file is written safely to disk, and an unreadable one is kept as `state.json.bad` instead of being overwritten.

**2026-12-23**

- **Simpler pages** (Home, Settings, TV channels, Mission Control):
  - **Open or search:** `/` opens any app or setting by name and searches the documents.
  - **Alerts** say what to do and have one button to the app that fixes it. Hiding one can be undone.
  - **News** shows six stories instead of two, and turns a page at a time.
  - **Settings** is regrouped into Apps, Alerts, Numbers, News and Account, with one switch per row, and ordering in its own mode.
  - **TV channels** has the playlist address with a copy button and filters by state.
  - Plain words instead of technical ones, the same on every page.
- **Fixed:** the Paperless icon was missing in Mission Control's dock and nearly invisible in Home's. Containers being recreated by Docker (`<12 hex digits>_name`) no longer appear in Settings as new apps, and neither do one-off containers that are gone.
- **AdGuard:** rate limit removed and cache enlarged (4 → 64 MB, optimistic). The default limit was shared by the whole home and dropped lookups during bursts; 60 parallel lookups went from 40 lost to none.
- **iPhone backup:** a frozen transfer no longer hangs forever (it blocked the next backups too), and the 30-minute PIN limit really works: the script had stopped recognising the wait after its own log line, and the backup tool ignored the stop signal.
- **Uptime Kuma:** the "Home" monitor now alerts the phone directly. Home pushes the alerts for every other service, so nothing reported Home itself being down.
- **Paperless** (:8013): searchable archive of the family documents, in Italian and Chinese, filled with copies of the existing files. HTTPS through Caddy, dock entry on Home, Uptime Kuma monitor, map node, nightly restorable export.

**2026-12-18**

- **Desk details:** `GET /api/desk/details` for the desk app's swipeable screens (weather by the hour, NAS space, network, Tailscale and LAN devices). AdGuard is a soft dependency of Home for device names. LAN list: named devices first, then the unnamed ones in numeric IP order (they were sorted as text, before the names).
- **AdGuard password changed**; how to do it without locking yourself out is now under AdGuard Home in section 3.

**2026-12-17**

- **Desk display** (Home side): `GET /api/desk` and `POST /api/desk/battery` behind a bearer token, charge/unplug reminders via ntfy with quiet hours, Italian weather copy. App (Kotlin + Compose, now in [nas-homelab-desk](https://github.com/Achar0/nas-homelab-desk)): landscape desk display with today's plan from the phone's calendar, weather, NAS status and battery; starts on boot, screen on 06:00–23:00. New test `tests/test_dockerfile.py`: every module must be in the Dockerfile's `COPY` (leaving `desk.py` out took Home down for ~2 minutes during this deploy).
- **Desk display restyle:** long titles, weather tip and NAS line wrap to two lines instead of being cut; plan column wider (1.6 : 1), clock 88 sp; two next blocks while one is running; Settings now need a two-finger 2 s hold (a one-finger long press opened them by accident). Review leftovers: timed events of 24 h or more sit with the all-day line instead of staying "ORA"; a non-http address no longer crashes the poll; "Prova" tests what is typed without saving it and shows the HTTP code; the calendar is read off the main thread; a battery broadcast without a level is ignored.
- **Uptime Kuma:** monitor "Homepage" renamed "Home" (it watches Home on :3001, and its alerts read "Homepage is down"). Done in `kuma.db` with a `.backup` copy kept next to it (`kuma.db.bak-2026-12-17-rename`), then a restart.
- **Desk app moved to its own repo** ([Achar0/nas-homelab-desk](https://github.com/Achar0/nas-homelab-desk), history kept with `git subtree split`). This repo keeps the Home side (`desk.py`, the endpoints) and the design docs.

**2026-11-16**

- **Interactive map** ([`site/`](site/)): a static page (plain SVG + JS, no build) with every component from this README, in the same Apple-style system as Home and Mission Control (their tokens, dark first with light following the system, no nested boxes). Click one for its facts, notes and what breaks if it fails; Network / Services / Storage views; guided flows (Home page at home, Mission Control from outside, a new episode, an outage alert); a failure simulator that propagates through the dependencies. Published to GitHub Pages by `.github/workflows/pages.yml`. **Keep `site/js/data.js` in sync with this README** when services change.
- **Map readability:** cards sit on a grid and every line is routed through the gaps between them (horizontal/vertical runs, one lane per line, rounded corners), so each connection can be followed end to end. Secondary links (metrics scrapes, internet egress, Home's stat reads) are hidden in "All" and appear in their own view or when a card is hovered. Each section (Outside, Home network, Edge, Own apps, Media, Monitoring & ops, Storage) is a soft panel.

**2026-11-13**

- **Integrity check** (#7): `scripts/nas-check.sh` for a monthly btrfs scrub + RAID check from the laptop (UGOS's scheduler can't do it on this pool). Backup row in the security table updated.
- **UGOS over HTTPS** (#23): Caddy serves the UGOS web UI on the Tailscale name at :9943 with a valid certificate, so there is no self-signed warning to click through. Direct :9443 kept as fallback.
- **iPhone backup** stack: encrypted daily backup over Wi-Fi (usbmuxd + netmuxd + libimobiledevice). First full backup over USB (93 GB). iOS 27 wants the PIN for every backup, so it runs in the evening with an ntfy PIN prompt.
- **HTTPS and passkeys** (#6): Caddy serves Home (:3443), Mission Control (:8843) and Netwatch (:8793) on the Tailscale name with a Tailscale certificate. Plain-HTTP ports redirect pages and refuse writes, except the TV, public news and playlist paths. The session cookie is `Secure`; loopback is trusted only without `X-Forwarded-*`; the login throttle uses the real client address. Passkeys (Face ID / Touch ID) added in Settings → Account, with the password as fallback. Home now depends on `cryptography`. AdGuard rewrite added. UGOS firewall rule for the tailnet (`100.64.0.0/10`), which it had silently been dropping.

**2026-11-08**

- **IPTV filter:** `/iptv.m3u` keeps only Chinese (recognised broadcasters), English and Italian channels plus motorsport and finance, in a fixed menu order; religious, kids, music, adult and partisan news channels are removed.
- **IPTV:** channel status card, clean playlist at `/iptv.m3u` and a page to add, remove and check lists. Fixes from a code review: private addresses are refused, a slow server can't stall the check, empty answers don't count as online and a list that can't be read keeps its last results.
- **TV idle page** at `/tv`: bilingual clock, weather, tip, news and new episodes on the TV (#4).

**2026-11-07**

- **Screenshots** of the finished pages in [`docs/screenshots`](docs/screenshots/README.md), with the main ones at the top of this README.
- **Settings** at `/admin/settings`: news feeds, alert numbers, phone switch, dock/rail/card order, app links, password and log out everywhere (#3). New containers appear there by themselves. The admin login moved from `admin-auth.env` to `admin-auth/auth.json`, so password changes need no restart.
- **Container names** now carry their port (`autobangumi-7892`), set with `container_name`. `tailscale` has no port, and the UGOS-managed `qbittorrent-app-1` and `firefox-app-1` keep their names. CPU and memory history for AdGuard and Speedtest continues under the new names.
- **Public summary and admin login:** `:3001` is now a plain summary for family and guests with an **Open UGOS** button; the owner's page moved to `/admin/` behind one password, which also locks Mission Control and Netwatch. Glances gets its own password.
- **Home:** alert cards with priority order and acknowledged banners, news archive with an *Opened* tab, plain-arrow keys only, Uptime Kuma connected (5 monitors), duplicate Mission Control link removed.
- **Home** replaces the gethomepage dashboard on :3001: pinned attention with an urgent full-screen takeover and ntfy push, a two-card news carousel (11 EN/IT feeds), episode arrivals, compact Mission Control rail, dock. Old Homepage kept behind a compose profile.

**2026-11-06**

- **Mission Control:** Disk I/O now measures the RAID/NVMe volumes (md1, md2), so mirrored writes count once; 1W/1M/1Y charts read each sample once and don't auto-refresh.
- **Mission Control:** dock bar (same apps as Homepage), *Open ↗* buttons on expanded cards, lighter globe (merged arcs, line arcs, one globe drawing at a time).
- **Mission Control** (:8800): Prometheus + node/SMART exporters + own collector and page. One screen: performance history (24 h default, up to 1 year), disks health, expandable service cards, 3D connections globe. Dock entry on Homepage.
- **Theater:** one remaining unmatched title matched by hand.
- **AdGuard:** added HaGeZi Threat Intelligence Feeds and CHN: anti-AD.
- **AdGuard:** custom rule blocking `imasdk.googleapis.com` (video pre-roll ads); tested on olevod.
- **Netwatch fix:** inbound detection now matches the listening address *and* port. Before, an outgoing qBittorrent connection whose source port happened to equal Tailscale's listener (38071, Tailscale IPv6 only) was flagged as an inbound attack.
- **AdGuard Home** installed and made network-wide through the router's DHCP DNS.
- **Homepage** dashboard set up and redesigned four times. Current version:
  - Overview, Services, Connections and a dock.
  - Follows the Apple HIG.
  - Adapts to the screen.
- **qBittorrent:** library torrents moved into the organised media folders; got the `/media` mount.
- **Theater:** matching cleaned up (52 → 43 titles). Extras moved to `_Extras`, and `tvshow.nfo` pins added for tricky titles.
- **New apps:** AutoBangumi, Dockge and Uptime Kuma installed. Uptime Kuma was then upgraded to v2.
- **Speedtest Tracker** installed (first result about 942 / 512 Mbit/s, 3.5 ms).
- **Glances** and a read-only Docker proxy added for dashboard stats.
- **Netwatch** written and deployed.
- **This repository** created.
- **Docker cleanup:** unused images and build cache removed (2.0 GB freed, including `uptime-kuma:1` and `debian`).
- **Netwatch:** ntfy phone alerts on new red flags.
- **Theater:** a series split into several unmatched entries by all-bracket file names was fixed by renaming its files to `Season NN/<Show> SNNEMM` through qBittorrent and pinning its TMDB id.
- **Tailscale** installed on the NAS (node `nas`, subnet route `192.168.1.0/24`, no key expiry). It runs `tailscaled` directly to avoid containerboot's 60 s login restart loop.
