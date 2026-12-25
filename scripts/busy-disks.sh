#!/usr/bin/env bash
# Who keeps the hard disks busy? Watches one of them for a while and lists the apps, most active first.
#
#   NAS=<user>@192.168.1.14 scripts/busy-disks.sh [SECONDS]     a minute if not given
#
# The two disks are a mirror, so one is enough. Needs no root and changes nothing.
set -euo pipefail
NAS=${NAS:?set NAS=user@nas-address, e.g. NAS=me@192.168.1.14}

ssh "$NAS" bash -s -- "${1:-60}" <<'REMOTE'
set -euo pipefail
seconds=$1
for disk in /sys/block/sd*; do
    if [[ $(cat "$disk/queue/rotational") == 1 ]]; then break; fi
done
number=$(cat "$disk/dev")

# Since the start, for the whole disk ("cgroup") and for each app and service: name, reads, writes, bytes written
look() {
    local f line
    for f in /sys/fs/cgroup/io.stat /sys/fs/cgroup/system.slice/*/io.stat /sys/fs/cgroup/user.slice/io.stat; do
        if line=$(grep "^$number " "$f" 2>/dev/null); then echo "$(basename "$(dirname "$f")") $line"; fi
    done | awk '{ split("", v); for (i = 3; i <= NF; i++) { split($i, a, "="); v[a[1]] = a[2] }
                  print $1, v["rios"] + 0, v["wios"] + 0, v["wbytes"] + 0 }' | sort
}

apps=$(docker ps --no-trunc --format 'docker-{{.ID}}.scope {{.Names}}')
before=$(look); sleep "$seconds"; after=$(look)

# One "how many|name|reads|writes|MB" for each app that did something, and one for what is left over
rows=$(join <(echo "$before") <(echo "$after") | awk -v apps="$apps" '
    BEGIN { n = split(apps, l, "\n"); for (i = 1; i <= n; i++) { split(l[i], a, " "); name[a[1]] = a[2] }
            name["user.slice"] = "UGOS databases (photos, video)" }
    { r = $5 - $2; w = $6 - $3; mb = ($7 - $4) / 1e6 }
    $1 == "cgroup" { R += r; W += w; MB += mb; next }
    { R -= r; W -= w; MB -= mb }
    r + w { print r + w "|" ($1 in name ? name[$1] : $1 " (UGOS)") "|" r "|" w "|" mb }
    END { print R + W "|file system, RAID and the rest|" R "|" W "|" MB }' | sort -rn)

echo "$rows" | awk -F'|' -v disk="${disk##*/}" -v t="$seconds" '
    { r += $3; w += $4; table = table sprintf("%-36s %8d %8d %10.1f\n", $2, $3, $4, $5) }
    END { printf "%s, %d seconds: %.1f reads and %.1f writes per second\n\n", disk, t, r / t, w / t
          printf "%-36s %8s %8s %10s\n%s", "", "reads", "writes", "MB written", table }'

if grep -qE "(check|resync|recovery) =" /proc/mdstat; then
    printf '\nThe RAID is being checked: that is what you hear.\n'
    grep -E "(check|resync|recovery) =" /proc/mdstat
fi
REMOTE
