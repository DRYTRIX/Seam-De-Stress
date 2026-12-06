#!/bin/sh
# Background worker: webhook retries on an interval, daily reminders + retention purge.
set -eu

WEBHOOK_INTERVAL="${WORKER_WEBHOOK_INTERVAL_SECONDS:-60}"
REMINDER_HOUR="${WORKER_REMINDER_HOUR:-9}"
TZ="${TZ:-Europe/Brussels}"
export TZ

DEPLOYMENT_MODE="${DEPLOYMENT_MODE:-selfhosted}"

echo "Worker starting (mode=${DEPLOYMENT_MODE}, webhook every ${WEBHOOK_INTERVAL}s, daily jobs at ${REMINDER_HOUR}:00 ${TZ})"

# POSIX sh (dash/busybox) has no bash 10# prefix; strip a leading zero instead.
to_int() {
  v="$1"
  v="${v#0}"
  v="${v#0}"
  echo "${v:-0}"
}

run_daily_jobs_selfhosted() {
  if flask daily-jobs-done; then
    return 0
  fi
  echo "Running daily jobs…"
  flask notify-reminders || echo "notify-reminders failed (continuing)"
  flask purge-retention || echo "purge-retention failed (continuing)"
  flask send-census || echo "send-census failed (continuing)"
  flask mark-daily-jobs || echo "mark-daily-jobs failed (continuing)"
}

run_daily_jobs_saas() {
  flask tenants run-daily || echo "tenants run-daily failed (continuing)"
}

while true; do
  if [ "$DEPLOYMENT_MODE" = "saas" ]; then
    flask tenants run webhooks-retry || echo "tenants webhooks-retry failed (continuing)"
  else
    flask webhooks-retry || echo "webhooks-retry failed (continuing)"
  fi

  hour="$(date +%H)"
  hour_num="$(to_int "$hour")"
  reminder_num="$(to_int "$REMINDER_HOUR")"
  if [ "$hour_num" -ge "$reminder_num" ]; then
    if [ "$DEPLOYMENT_MODE" = "saas" ]; then
      run_daily_jobs_saas
    else
      run_daily_jobs_selfhosted
    fi
  fi

  sleep "$WEBHOOK_INTERVAL"
done
