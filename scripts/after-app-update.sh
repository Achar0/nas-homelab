#!/usr/bin/env bash
# After UGOS updates the qBittorrent app: puts back what the update takes away, and checks the rest. Safe to run any time.
#   NAS=user@nas-address scripts/after-app-update.sh
set -euo pipefail
NAS=${NAS:?set NAS=user@nas-address, e.g. NAS=me@192.168.1.14}
ssh "$NAS" 'bash -s' <<'REMOTE'
app=qbittorrent-app-1
docker update --memory 1536m --memory-swap 2048m "$app" >/dev/null && echo "ok     memory cap: 1.5 GB"
if docker inspect "$app" --format '{{range .Mounts}}{{println .Destination}}{{end}}' | grep -qx /media
then echo "ok     /media is there"
else echo "LOOK   /media is missing: add it back in the app's compose file (README, Media pipeline)"; fi
curl -s -m 20 http://127.0.0.1:8888/api/v2/app/preferences | python3 -c '
import json, sys
p = json.load(sys.stdin)
for key, want, name in (("current_network_interface", "eth0", "network interface: eth0"), ("disk_io_type", 2, "disk IO type: POSIX-compliant"),
                        ("web_ui_csrf_protection_enabled", True, "Web UI: CSRF protection")):
    print("ok    " if p.get(key) == want else "LOOK  ", name, "" if p.get(key) == want else f"(now {p.get(key)!r}; change it in the settings of qBittorrent)")
'
curl -s -m 20 http://127.0.0.1:8888/api/v2/torrents/info | python3 -c '
import json, sys
bad = [t for t in json.load(sys.stdin) if t["state"] in ("missingFiles", "error")]
print("LOOK  " if bad else "ok    ", f"{len(bad)} torrents with missing files or errors")
'
REMOTE
