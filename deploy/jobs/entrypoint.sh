#!/bin/sh
# Jobs container start-up. Materialises the two root-only files the ops scripts
# read on the live host (/etc/maihome/*) from environment variables, exports
# then runs the scheduler (supercronic passes this environment to every job).
set -eu
umask 077
mkdir -p /etc/maihome \
         /data/maihomestorage/maihome/logs/backup \
         /data/maihomestorage/maihome/logs/erasure \
         /data/maihomestorage/maihome/backups/db \
         /data/maihomestorage/maihome/archive/data/exports \
         /data/maihomestorage/maihome/archive/exports

: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE must be set}"
printf '%s' "$BACKUP_PASSPHRASE" > /etc/maihome/backup-passphrase

for k in SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASSWORD SMTP_FROM_EMAIL SMTP_FROM_NAME SMTP_REPLY_TO; do
  eval "v=\${$k:-}"
  printf '%s=%s\n' "$k" "$v"
done > /etc/maihome/smtp.env

if [ "${JOBS_DISABLED:-0}" = 1 ]; then
  echo "jobs: JOBS_DISABLED=1, scheduler not started (rehearsal mode)"
  exec sleep infinity
fi
exec /usr/local/bin/supercronic -passthrough-logs /app/jobs/crontab
