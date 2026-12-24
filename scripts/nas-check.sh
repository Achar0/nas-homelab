#!/usr/bin/env bash
# Monthly integrity check of the NAS volume, controlled from the PC.
#   nas-check.sh install   once: the NAS then checks itself on the first Sunday of every month
#   nas-check.sh start     check now (about 3 h for the files, then 7 h to compare the disks)
#   nas-check.sh status    progress, result, and which files are damaged if there are any
#   nas-check.sh remove    undo "install"
# Needs SSH on and the NAS sudo password. Everything runs on the NAS, so the PC can be switched off.
set -euo pipefail
NAS=${NAS:?set NAS=user@nas-address, e.g. NAS=me@192.168.1.14}
HERE=$(cd "$(dirname "$0")" && pwd)
UNITS=/etc/systemd/system

case "${1:-}" in
install)
    # The files travel inside the command itself: root never runs something another user of the NAS could swap
    files=$(tar -C "$HERE/nas" --owner=0 --group=0 --mode=u=rwX,go=rX \
        --transform 's,^nas-disk-check$,usr/local/sbin/nas-disk-check,;s,^nas-disk-check[.],etc/systemd/system/nas-disk-check.,' \
        -czf - nas-disk-check nas-disk-check.service nas-disk-check.timer | base64 -w0)
    ssh -t "$NAS" "sudo sh -c 'echo $files | base64 -d | tar -C / -xzf - && systemctl daemon-reload && systemctl enable --now nas-disk-check.timer' \
        && systemctl list-timers nas-disk-check.timer --no-pager | head -2"
    echo "Done. Home warns you if a check finds damage, or if none has run for 40 days."
    ;;
start)
    ssh -t "$NAS" 'systemctl cat nas-disk-check.service >/dev/null 2>&1 || { echo "Not installed yet: run nas-check.sh install first."; exit 1; }
        sudo systemctl start --no-block nas-disk-check.service && echo "Started. See how it goes with: nas-check.sh status"'
    ;;
status)
    ssh -t "$NAS" 'M=/sys/block/md1/md
        sudo btrfs scrub status /volume1 | grep -E "started|Status|Duration|Error summary"
        echo "Disks compared: $(cat $M/sync_action), progress $(cat $M/sync_completed), sectors that differ $(cat $M/mismatch_cnt)"
        systemctl list-timers nas-disk-check.timer --no-pager 2>/dev/null | sed -n "1,2p" | grep nas-disk || echo "Not scheduled: run nas-check.sh install."
        echo "Damaged files since the NAS was started:"
        sudo journalctl -k -b --no-pager 2>/dev/null | grep -oE "checksum error .*path: [^)]*" | grep -oE "path: .*" | sort -u | grep . || echo "  none"'
    echo
    echo "Good: scrub finished with no errors found; disks idle, 0 sectors that differ."
    ;;
remove)
    ssh -t "$NAS" "sudo sh -c 'systemctl disable --now nas-disk-check.timer; rm -f $UNITS/nas-disk-check.service $UNITS/nas-disk-check.timer /usr/local/sbin/nas-disk-check; systemctl daemon-reload'"
    ;;
*)
    echo "usage: $0 install|start|status|remove" >&2
    exit 1
    ;;
esac
