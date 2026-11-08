#!/bin/sh
# Background worker: webhook retries on an interval, daily reminders + retention purge.
set -eu

WEBHOOK_INTERVAL="${WORKER_WEBHOOK_INTERVAL_SECONDS:-60}"
REMINDER_HOUR="${WORKER_REMINDER_HOUR:-9}"
MARKER_DIR="${WORKER_MARKER_DIR:-/data/uploads}"
TZ="${TZ:-Europe/Brussels}"
export TZ

echo "Worker starting (webhook every ${WEBHOOK_INTERVAL}s, daily jobs at ${REMINDER_HOUR}:00 ${TZ})"

last_daily_date=""

run_daily_jobs() {
  today="$(date +%F)"
  marker="${MARKER_DIR}/.worker-daily-${today}"
  if [ -f "$marker" ]; then
    return 0
  fi
  echo "Running daily jobs for ${today}…"
  flask notify-reminders || echo "notify-reminders failed (continuing)"
  flask purge-retention || echo "purge-retention failed (continuing)"
  touch "$marker"
  # Drop yesterday's marker so the volume does not accumulate forever.
  yesterday="$(date -d yesterday +%F 2>/dev/null || date -v-1d +%F 2>/dev/null || true)"
  if [ -n "${yesterday}" ] && [ -f "${MARKER_DIR}/.worker-daily-${yesterday}" ]; then
    rm -f "${MARKER_DIR}/.worker-daily-${yesterday}"
  fi
  last_daily_date="$today"
}

while true; do
  flask webhooks-retry || echo "webhooks-retry failed (continuing)"

  hour="$(date +%H)"
  # Strip leading zero for numeric compare (08 -> 8).
  hour_num=$((10#$hour))
  reminder_num=$((10#$REMINDER_HOUR))
  if [ "$hour_num" -ge "$reminder_num" ]; then
    run_daily_jobs
  fi

  sleep "$WEBHOOK_INTERVAL"
done
