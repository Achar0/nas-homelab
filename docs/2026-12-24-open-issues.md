# Open issues, worked through (2026-12-24)

Everything that could be done without the owner's accounts and passwords is done and running on the NAS. What is left takes about ten minutes.

## Left for you

| | What | Time | Issue |
|---|---|---|---|
| 1 | [Connect the Telegram bot](#8-telegram-bot) | 3 min | #8 |
| 2 | [Set the NAS as DNS in Tailscale](#9-ad-blocking-away-from-home) | 2 min | #9 |
| 3 | [Switch on the monthly disk check](#7-disk-check-and-permissions) | 1 min | #7 |
| 4 | [Take away write access nobody needs](#7-disk-check-and-permissions) | 5 min | #7 |

In any order; nothing breaks if they wait.

## Where each issue stands

| Issue | State |
|---|---|
| #7 Snapshots, scrub, permissions | Check written and tested, waits for steps 3 and 4. Snapshots were already daily |
| #8 Telegram bot | Running in Home, waits for step 1 |
| #9 Ad blocking away from home | Running and tested over Tailscale, waits for step 2 |
| #10 Missing episode alert | **Done** |
| #11, #12, #32 Small fixes, weather icons | **Done** earlier today ([#35](https://github.com/Achar0/nas-homelab/pull/35)) |
| #13 Checks after app updates | **Done** |

---

## #8 Telegram bot

**What it does.** Ask from anywhere how the NAS is: status, apps, downloads, internet speed, blocked ads, connections, backups. It can restart an app, after a second tap. If you like, a summary every morning at 7.

**Connect it**

1. In Telegram, open [@BotFather](https://t.me/BotFather) and send `/newbot`. Pick a name and a username. It answers with a token.
2. In Home, open **Settings → Alerts → Telegram → Set up** and paste the token.
3. Press **Open Telegram** on the device where you use it, then **Start**.

**Decisions**

- It lives inside Home, which already has all the numbers. A separate container would have needed its own copy of every password.
- The token goes in Settings, not in a `.env` file: no terminal needed, and the page never shows it again.
- Your chat isn't detected but paired, with a link that works once and only for 15 minutes. Whoever finds the bot by name gets no answer.
- Urgent alerts stay on ntfy. Sending them to both would only make the phone buzz twice.
- Telegram can read what a bot writes. Documents and the NAS's addresses are never mentioned; names of downloads are.

**Not tested:** a conversation with the real Telegram, because that needs your bot. Everything else was tested with a pretend one, and the NAS reaches Telegram.

**Undo:** Settings → Alerts → Telegram → Disconnect.

## #9 Ad blocking away from home

**What is there now.** AdGuard answers on the NAS's Tailscale address, through a small forwarder (`adguard-away`). Tested from a laptop over Tailscale: normal names resolve, ad servers are blocked.

**Switch it on**

1. In the Tailscale app, tap the device `nas` and copy its address, the one that starts with `100.`.
2. Open the [DNS page](https://login.tailscale.com/admin/dns) of the Tailscale admin console. Under **Nameservers**, choose **Add nameserver → Custom**, paste the address and save.
3. Switch on **Override DNS servers**.

**Check it:** on the phone, turn Wi-Fi off and Tailscale on, and open a page full of ads.

**Good to know**

- If the NAS is off, devices with Tailscale on can't open any site. Switch Tailscale off on them until it's back.
- iCloud Private Relay goes around it in Safari.

**Decision.** The issue suggested `192.168.1.14` through the subnet route. That would have left Linux laptops without DNS away from home, because they don't use that route unless told to, and it fails on any other network that also uses `192.168.1.x`. The Tailscale address works for every device.

AdGuard doesn't listen there itself on purpose. After a restart of the NAS that address appears late, and AdGuard would fail to start for the whole house.

**Undo:** remove the nameserver from the same page.

## #7 Disk check and permissions

**Today's check.** Every file was read and compared with its checksum: no errors. The comparison of the two disks was still running when this was written, with no differences so far. Home warns you if it finds any.

**Switch on the monthly check.** On the PC, with SSH on and the NAS password at hand:

```fish
env NAS=<user>@192.168.1.14 ~/Projects/nas-homelab/scripts/nas-check.sh install
```

From then on the NAS checks itself on the first Sunday of the month at 00:30. It takes about 10 hours, and apps are slower meanwhile. Home warns you if files are damaged, if the disks differ, or if no check has finished for 40 days. UGOS can't schedule this itself: it refuses this storage pool.

**Permissions.** Everyday accounts should only be able to change what they really work on. In UGOS, open the settings of each shared folder (Control Panel → Shared Folder) and set *Read only* for:

- the photo and document folders, for whoever only looks at them;
- the `docker` folder, for everybody except the account that manages the apps. It holds the apps' settings, and nobody needs it from a phone or PC.

This matters because a virus on a PC can encrypt whatever that PC's account can write. The daily snapshots bring files back, but read-only folders aren't hit at all. It is left to you because only you know who needs to add files where.

**Before going from RAID 1 to RAID 5** (when two more disks arrive): copy photos and documents to another disk first. If the change is interrupted there is no way back. The issue stays open for this.

**Still not covered:** theft, fire, or someone with the UGOS administrator's password. The cheapest answer is a USB disk kept somewhere else.

## #10 Missing episode alert

Home compares each subscription's feed with what AutoBangumi downloaded. An episode that has been out for 6 hours without arriving gets a card with a **Restart** button. Home also notices when AutoBangumi stops looking, or when the site with the episodes doesn't answer.

**Found on the way:** AutoBangumi was downloading every episode twice, in simplified and traditional subtitles, and the two files fought over the same name. It now takes the simplified ones only. Six extra files (about 2.5 GB) are still on the disk: deleting downloads is your call.

**Undo the filter:** in AutoBangumi, open the show and remove `繁日` from its filter.

## #13 Checks after app updates

| Point | Outcome |
|---|---|
| `/media` may disappear from qBittorrent after an update | [`scripts/after-app-update.sh`](../scripts/after-app-update.sh) checks it, along with everything else an update can reset. Run it after UGOS updates qBittorrent |
| qBittorrent's clock is on Amsterdam time | Left as it is. It shows the same time as Rome, and UGOS would put it back at the next update |
| `smbftpd` fails at start | Harmless: FTP is off, as it should be |
| The 3D globe after library updates | Checked today in a real browser with 3D graphics: it draws, with live connections and no errors |

## Go back

The versions from before today are on the NAS in `/volume1/docker/backups-2026-12-24/`, one archive per app. Unpack one in `/volume1/docker` and run `docker compose up -d --build` in its folder.
