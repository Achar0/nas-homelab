#!/usr/bin/env bash
# Brings a stack on the NAS up to date: its files as in the last commit here, the newest images, own code built again.
# If it isn't well within four minutes, it goes back by itself to what was running before.
#
#   scripts/update.sh                 which apps have something newer (Home looks once a day)
#   scripts/update.sh <stack>         update it, after showing what changes
#   scripts/update.sh <stack> back    go back to what was running before its last update
#
# Needs NAS=user@nas-address. YES=1 doesn't ask.
set -euo pipefail
NAS=${NAS:?set NAS=user@nas-address, e.g. NAS=me@192.168.1.14}
cd "$(dirname "$0")/.."
stack=${1:-}

# ---- What runs on the NAS: remote save | apply <files changed: yes or no> | back ----
remote() {
    ssh "$NAS" bash -s -- "$stack" "${NAS#*@}" "$@" <<'REMOTE'
set -euo pipefail
stack=$1 address=$2 keep=~/rollback/$1 why=
cd "/volume1/docker/$stack"

containers() { docker compose ps -a --format '{{.Name}}'; }
started() { containers | xargs -r docker inspect -f '{{.Name}} {{.State.StartedAt}}'; }
# container, the image it asked for, the image it got
images() { containers | xargs -r docker inspect -f '{{slice .Name 1}} {{.Config.Image}} {{.Image}}'; }

# A page on this port, whatever it says, as long as it isn't an error of the app
answers() {
    local host code
    for host in 127.0.0.1 "$address"; do
        code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$host:$1/" || true)
        if [[ $code == [1-4]?? ]]; then return 0; fi
    done
    return 1
}

# All running, health checks passed, and an answer from every page: the port is in the container's name
well() {
    local name state
    for name in $(containers); do
        state=$(docker inspect -f '{{.State.Status}}{{if .State.Health}} {{.State.Health.Status}}{{end}}' "$name")
        case $state in running | "running healthy") ;; *) why="$name is $state"; return 1 ;; esac
        if [[ $name =~ -([0-9]{4,5})$ ]] && ! answers "${BASH_REMATCH[1]}"; then why="$name doesn't answer on its port"; return 1; fi
    done
}

# Well, and still well after 20 seconds without having restarted
settled() {
    local until=$((SECONDS + 240)) before
    while ((SECONDS < until)); do
        if well; then
            before=$(started)
            sleep 20
            if [ "$before" != "$(started)" ]; then why="it keeps restarting"
            elif well; then return 0; fi
        fi
        sleep 3
    done
    return 1
}

restore() {
    [ -s "$keep/images" ] || { echo "Nothing was saved for $stack: this script never updated it."; exit 1; }
    tar -xf "$keep/files.tar"
    while read -r _ asked got; do docker tag "$got" "$asked"; done < "$keep/images"
    docker compose up -d --no-build --pull never --force-recreate 2>&1 | grep -iE "recreated|error" || true
    if settled; then echo "Back to what was running before."; else echo "LOOK: gone back, but $why"; exit 1; fi
}

case $3 in
save)
    mkdir -p "$keep" && chmod 700 ~/rollback
    images > "$keep/images"
    # With a name of their own, a cleanup of old images doesn't take them
    while read -r name _ got; do docker tag "$got" "rollback/$stack:$name"; done < "$keep/images"
    ;;
apply)
    was_on=$(docker compose ps --status running -q | wc -l)
    # Own code has images called something:local, the others come from a registry
    read -r own < <(docker compose config --format json | python3 -c '
import json, sys
print(*(n for n, s in json.load(sys.stdin)["services"].items() if s.get("image", "").endswith(":local")))')
    others=$(docker compose config --services | grep -vxF "$(tr ' ' '\n' <<< "$own")" || true)
    # shellcheck disable=SC2086
    if ! { [ -z "$others" ] || docker compose pull --quiet $others; } || ! { [ -z "$own" ] || docker compose build --pull --quiet $own; }; then
        tar -xf "$keep/files.tar"
        echo "Not updated: an image couldn't be downloaded or built. Nothing was restarted."
        exit 1
    fi
    if [ "$was_on" = 0 ]; then echo "$stack is switched off: the new images are ready, nothing was started."; exit 0; fi
    # A changed configuration file is only read by a new container
    if [ "$4" = yes ]; then again=--force-recreate; else again=; fi
    said=$(docker compose up -d --remove-orphans $again 2>&1) || true
    grep -iE "recreated|error" <<< "$said" || echo "Nothing to restart: it already runs the newest."
    if settled; then echo "$stack is well."; exit 0; fi
    echo "LOOK: $why. Its last words:"
    docker compose logs --no-color --tail 15
    echo "Going back."
    restore
    exit 1
    ;;
back) restore ;;
esac
REMOTE
}

if [ -z "$stack" ]; then
    # Home's list, without the apps that run another image since then: those have been updated
    ssh "$NAS" 'cat /volume1/docker/home/data/updates.json; echo; docker ps -q | xargs docker inspect -f "{{slice .Name 1}} {{.Image}}"' | python3 -c '
import json, sys, time
data = json.loads(sys.stdin.readline())
now = dict(line.split() for line in sys.stdin if line.strip())
items = [i for i in data["items"] if now.get(i["container"]) == i["image"]]
print("Looked at", time.strftime("%d %b, %H:%M", time.localtime(data["checked"])))
for i in items:
    print(" ", i["stack"].ljust(20), i["container"].ljust(27), " -> ".join(filter(None, (i["current"], i["latest"]))) or "newer image")
print("A version with a number is raised in its compose file first: see README, Updating." if items else "  nothing newer")'
    exit
fi
[ -d "stacks/$stack" ] || { echo "No stack called $stack. There are: $(cd stacks && echo *)" >&2; exit 1; }
[ "$stack" != qbittorrent ] || { echo "UGOS updates qBittorrent. Run scripts/after-app-update.sh after it does." >&2; exit 1; }
if [ "${2:-}" = back ]; then remote back; exit; fi

# ---- What will change ----
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/nas" "$tmp/here"
git archive HEAD "stacks/$stack" | tar -xf - -C "$tmp/here" --strip-components=2
(cd "$tmp/here" && find . -type f -print0) |
    ssh "$NAS" "cd /volume1/docker/$stack && tar --null --ignore-failed-read -T - -cf - 2>/dev/null" | tar -xf - -C "$tmp/nas"

# A file edited on the NAS and never committed would be lost
lost=$(cd "$tmp/nas" && find . -type f | while read -r file; do
    git -C "$OLDPWD" cat-file -e "$(git hash-object --no-filters "$file")" 2>/dev/null || echo "  $file"
done)
if [ -n "$lost" ]; then
    printf 'Changed on the NAS and not in git:\n%s\nRun scripts/sync-from-nas.sh and commit them first.\n' "$lost" >&2
    exit 1
fi
if [ -n "$(git status --porcelain "stacks/$stack")" ]; then echo "Not committed, so not copied:"; git status --short "stacks/$stack"; fi
# The NAS marks every file executable: that isn't a change
(cd "$tmp/nas" && find . -type f -exec chmod --reference="$tmp/here/{}" "{}" \;)
changed=yes
if git -C "$tmp" --no-pager diff --no-index --stat nas here; then
    changed=no
    echo "The files on the NAS are already these. Newer images are looked for anyway."
fi
if [ -z "${YES:-}" ]; then
    read -rp "Update $stack on the NAS? [y/N] " answer
    [[ $answer == [yY]* ]] || exit 0
fi

# ---- Do it ----
# Only files: some of the folders on the NAS belong to root
pack() { (cd "$tmp/$1" && find . -type f -print0 | tar --null -T - -cf -); }
remote save
pack nas | ssh "$NAS" "cat > ~/rollback/$stack/files.tar"
if [ $changed = yes ]; then pack here | ssh "$NAS" "tar --no-same-permissions -C /volume1/docker/$stack -xf -"; fi
remote apply $changed
