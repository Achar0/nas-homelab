# Working on the NAS

Read README.md first; it is the source of truth for the setup.

- SSH: `ssh <user>@192.168.1.14` (key login, docker group). Never run root commands through a privileged container; ask the user to run `sudo` steps.
- `scp` can't write to `/volume1`: copy with `ssh … 'cat > file' < local` or `tar | ssh tar`.
- Stacks: `/volume1/docker/<name>/`, mirrored in `stacks/<name>/`. Edit here and commit, then `NAS=<user>@192.168.1.14 YES=1 scripts/update.sh <name>`: it copies the last commit, restarts, checks, and goes back by itself if the app isn't well. After a change made on the NAS itself: `scripts/sync-from-nas.sh`, then commit.
- Never commit `.env`, `data/`, AdGuard `conf/`, AutoBangumi `config/`, or any password/token. Don't print secrets in output.
- Homepage: recreate (not restart) after `.env` changes. Check designs with `scripts/shoot.sh` at 1920×1080, 1800×1125 and 400 px; the user wants calm Apple-HIG style (no nested boxes, one key number per card).
- Ask before anything destructive or hard to undo on the NAS (deleting media, changing UGOS system config, router changes).
- Update README.md (services table, known issues, changelog) with every change.
- When a service, port or dependency changes, update the map too: `site/js/data.js` (nodes, links, `needs`/`soft`). It is public, same rules as the README.
- **This repo is public.** Never commit personal data: no `.env`, ntfy topic, Tailscale IP/tailnet name, MAC addresses, usernames, share names, torrent/show names, or real API responses with personal content (scrub fixtures). Secrets and personal hosts go in `.env` on the NAS. Commit as `Achar0 <98092805+Achar0@users.noreply.github.com>`.
- A private backup with the full pre-publication history is `Achar0/nas-homelab-private` (git remote `private`, branch `private-main`); don't push new work there.
- The to-do list is GitHub Issues, not the README.
