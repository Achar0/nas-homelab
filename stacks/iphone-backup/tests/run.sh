#!/bin/bash
# Tests for bin/iphone-backup with a fake iPhone. Run from this folder's parent, on a machine with the image:
#   tar -cf - bin tests | docker run --rm -i --network none --entrypoint bash iphone-backup:local -c \
#     'mkdir /t && tar -C /t -xf - && bash /t/tests/run.sh <case>'
# Cases: frozen (data, then silence) | nopin (PIN never typed) | slow (only progress bars, longer than the limit)
# A run still going after 50 s counts as hung.
case=$1
cp /t/bin/* /usr/local/bin/ && chmod +x /usr/local/bin/*
sed -i 's/_MIN:-\([0-9]*\)} \* 60 ))/_MIN:-\1} * 10 ))/' /usr/local/bin/iphone-backup   # a "minute" lasts 10 s here
[ "$(grep -c '} \* 10 ))' /usr/local/bin/iphone-backup)" -ge 1 ] || { echo "FAIL: couldn't shorten the timeouts"; exit 1; }
mkdir -p /data /backup && echo TEST-UDID > /data/udid && chmod 777 /backup

cat > /usr/local/bin/idevice_id <<'F'
#!/bin/bash
echo TEST-UDID
F
# Like the real one when its connection dies: it doesn't react to a normal stop
cat > /usr/local/bin/idevicebackup2 <<F
#!/bin/bash
trap '' TERM
echo "Starting backup..."
echo "*** Waiting for passcode to be entered on the device ***"
case $case in
  nopin) while :; do sleep 1; done ;;
  frozen) sleep 6; echo "Sending 'x/Manifest.db' (383.0 MB)"; while :; do sleep 1; done ;;
  slow) sleep 6; echo "Receiving files"
        for i in \$(seq 12); do printf '\r[====      ] %s%% (1/2 GB)' "\$i"; sleep 2; done
        printf '\nBackup Successful.\n' ;;
esac
F
chmod +x /usr/local/bin/idevice_id /usr/local/bin/idevicebackup2

export BACKUP_PASSWORD=test PIN_TIMEOUT_MIN=1 STALL_TIMEOUT_MIN=1 NTFY_URL=
timeout -k 1 50 iphone-backup > /tmp/out 2>&1
rc=$?
result=$(grep -o '"result":"[a-z]*"' /data/status.json 2>/dev/null | cut -d'"' -f4)
case $case in frozen) want=failed ;; nopin) want=skipped ;; slow) want=ok ;; esac
if [ "$rc" -ne 124 ] && [ "$rc" -ne 137 ] && [ "$result" = "$want" ]; then
  echo "PASS $case: $(tail -1 /tmp/out)"
else
  echo "FAIL $case: wanted $want, got '${result:-nothing}' (exit $rc; 124/137 = hung)"; tail -3 /tmp/out; exit 1
fi
