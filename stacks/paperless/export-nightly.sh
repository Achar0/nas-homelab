#!/bin/bash
# Every night at 02:30: a consistent copy of the archive (files + database) in export/
# that a new Paperless can import. It only adds and updates files, never removes any.
while true; do
  now=$(date +%s)
  next=$(date -d "today 02:30" +%s)
  if [ "$next" -le "$now" ]; then
    next=$(date -d "tomorrow 02:30" +%s)
  fi
  sleep $((next - now))
  if python3 manage.py document_exporter ../export --no-progress-bar; then
    echo "$(date '+%F %T') export OK"
    touch /backup-marks/documents
  else
    echo "$(date '+%F %T') export FAILED"
  fi
done
