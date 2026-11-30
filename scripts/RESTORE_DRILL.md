# Backup verification + restore drill

Run this the **first time** after installing the backup system, and again every ~3 months to make sure the backups actually work. Proving you can restore is the whole point — a backup that never restores is worthless.

> ## ⚠️ The backups are ENCRYPTED — the passphrase is the single point of failure
>
> Every dump is written as `*.dump.gz.gpg` (gpg symmetric, AES256). You **cannot** restore
> without the passphrase in `/etc/maihome/backup-passphrase` (root, mode 0600).
>
> **This passphrase file MUST be backed up somewhere OFF the VM** — a password manager, a
> sealed envelope in a safe, an org secrets vault. If this VM's disk is lost/corrupted **and**
> the passphrase was only ever on the VM, then **every backup is permanently unrecoverable**.
> This is the same failure class as the n8n binary-data LUKS key (`/etc/maihome/n8n-binary.key`):
> the key must live somewhere the data it protects does not.
>
> Do **not** commit the passphrase to git, paste it into a doc, or store it on the data disk
> (`/dev/vdb1`) it protects.

## 🧪 Step 1 — Verify the dump produces a readable file

Run the script manually, confirm files appear.

```bash
# Run the backup once, by hand (should take <60 seconds)
sudo /data/maihomestorage/maihome/scripts/backup_db.sh

# Confirm you have two fresh ENCRYPTED dumps + two symlinks
ls -l /data/maihomestorage/maihome/backups/db/ | tail -20

# Expected (your timestamp will differ):
#  maihome_data_2026-04-19T12-00-00Z.dump.gz.gpg
#  maihome_2026-04-19T12-00-00Z.dump.gz.gpg
#  latest_maihome_data.dump.gz.gpg -> maihome_data_2026-04-19T12-00-00Z.dump.gz.gpg
#  latest_maihome.dump.gz.gpg      -> maihome_2026-04-19T12-00-00Z.dump.gz.gpg

# And confirm NO plaintext dump was left behind (must print nothing):
find /data/maihomestorage/maihome/backups/db -maxdepth 1 -type f \
  \( -name '*.dump' -o -name '*.dump.gz' \) -print

# Sanity-check the artifact really is encrypted (expect: GPG symmetrically encrypted data (AES256 cipher)):
file "$(readlink -f /data/maihomestorage/maihome/backups/db/latest_maihome_data.dump.gz.gpg)"
```

**PASS if:** two `.dump.gz.gpg` files exist, two `latest_*.dump.gz.gpg` symlinks point to them, the `find` prints nothing (no plaintext), `file` reports AES256, the script exited 0, and no failure email arrived.

---

## 🧪 Step 2 — Verify the failure alert works (without actually breaking anything)

Send a fake failure payload to the webhook:

```bash
curl -X POST http://127.0.0.1:5678/webhook/maihome-backup-failure \
  -H "Content-Type: application/json" \
  -d '{
    "step": "test:drill",
    "error": "This is a scheduled drill — no actual failure",
    "host": "drill.maihome.local",
    "timestamp": "'"$(date -u +%Y-%m-%dT%H-%M-%SZ)"'",
    "logfile": "(drill)"
  }'
```

**PASS if:** `safaee.pa@gmail.com` receives an email with subject `[MAI-Home] Backup FAILED: test:drill` within 2 minutes.

If nothing arrives: check the n8n execution log for the `MAI-Home Backup Failure Alert` workflow, and verify your SendGrid credential in n8n is valid.

---

## 🧪 Step 3 — Decrypt + restore drill into a scratch database

This is the crucial one: prove the **encrypted** dump actually decrypts and restores to a working DB.
We stream `gpg -d | gunzip | pg_restore` so the cleartext dump never touches disk, and load it into a
throwaway database (`restore_drill_enc`) inside the existing `maihome-postgres` container.

```bash
LATEST=/data/maihomestorage/maihome/backups/db/latest_maihome_data.dump.gz.gpg

# a) Fresh scratch DB
docker exec maihome-postgres psql -U maihome -d postgres -c "DROP DATABASE IF EXISTS restore_drill_enc;"
docker exec maihome-postgres psql -U maihome -d postgres -c "CREATE DATABASE restore_drill_enc;"

# b) Decrypt → decompress → restore, all streamed (needs root to read the passphrase file).
#    --pinentry-mode loopback + --passphrase-file = no interactive prompt, nothing in argv/ps.
sudo gpg --batch --quiet --pinentry-mode loopback \
      --passphrase-file /etc/maihome/backup-passphrase -d "$LATEST" \
  | gunzip \
  | docker exec -i maihome-postgres pg_restore -U maihome -d restore_drill_enc --no-owner --no-privileges
# Check the exit codes of every stage — all must be 0:
echo "pipe status (gpg gunzip pg_restore): ${PIPESTATUS[*]}"

# c) Sanity-check: row counts should match production
SQL="SELECT 'users' t, count(*) c FROM users UNION ALL
     SELECT 'chat_history', count(*) FROM chat_history UNION ALL
     SELECT 'answers', count(*) FROM answers UNION ALL
     SELECT 'guardrail_events', count(*) FROM guardrail_events UNION ALL
     SELECT 'synthetic_advice', count(*) FROM synthetic_advice ORDER BY t;"
echo "=== PROD ===";     docker exec maihome-postgres psql -U maihome -d maihome_data      -c "$SQL"
echo "=== RESTORED ==="; docker exec maihome-postgres psql -U maihome -d restore_drill_enc -c "$SQL"

# d) Prove the encryption is REAL: a wrong passphrase must fail (prints an error, recovers nothing)
printf '%s' 'definitely-wrong' \
  | sudo gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 0 -d "$LATEST" >/dev/null \
  && echo "PROBLEM: decrypted with the wrong passphrase" \
  || echo "OK: wrong passphrase correctly refused"

# e) Clean up the scratch DB (ALWAYS — it holds a full copy of participant data)
docker exec maihome-postgres psql -U maihome -d postgres -c "DROP DATABASE restore_drill_enc;"
```

**PASS if:** the pipe status is `0 0 0`, row counts match between PROD and RESTORED, and the wrong-passphrase
step prints `OK: wrong passphrase correctly refused`. Small variance is OK for `chat_history` if you have live
traffic — use `≤ 60 seconds of skew` as tolerance.

> To restore the **n8n backend** DB instead, use `latest_maihome.dump.gz.gpg` and target database `maihome`.
> For a real disaster recovery (not a drill), stop the stack first and restore into the live databases:
> `sudo gpg … -d <file>.dump.gz.gpg | gunzip | docker exec -i maihome-postgres pg_restore -U maihome -d maihome_data --clean --if-exists`.

**FAIL if:** pg_restore errors, row counts differ substantially, or the restored DB is missing tables. The most common cause is a mismatched Postgres version (dump from 16 restored into 15 — always restore into the same major version).

---

## ✅ Drill results template — paste this into a note

```
Date: ________________
Operator: ________________

Step 1 (encrypted dump created, no plaintext left):  [ PASS / FAIL ]
Step 2 (failure alert email):                        [ PASS / FAIL ]
Step 3 (decrypt + restore row count match):          [ PASS / FAIL ]
Step 3 (wrong passphrase correctly refused):         [ PASS / FAIL ]

Notes:
  …
```

Sign + date, keep the last 3 drill results in a folder. Part of your ethics audit trail.

---

## Appendix — n8n workflow manual trigger (for the bi-weekly email)

You don't need to wait 2 weeks to test the email. Open the workflow in the n8n UI and click **Execute Workflow** manually. You should receive a backup email within 30 seconds.

## Appendix — what breaks the drill and how to fix

| Symptom | Cause | Fix |
|---|---|---|
| `gpg: decryption failed: Bad session key` | Wrong passphrase, or `/etc/maihome/backup-passphrase` was changed/rotated after this backup was written | Confirm the passphrase file matches the one used at backup time. A rotated passphrase does **not** re-encrypt old dumps — keep the old passphrase to read old backups |
| `gpg: … No such file or directory` / `can't open` | Passphrase file missing, or running the decrypt without `sudo` (file is root-only 0600) | Restore `/etc/maihome/backup-passphrase` from your **off-VM** copy; run the decrypt with `sudo` |
| `pg_restore: error: could not open input file` | Gunzip skipped or file corrupted | Decrypt first (`gpg -d … \| gunzip`); if `gzip -t` on the decrypted stream errors, the dump is corrupt — look at earlier backups |
| `ERROR: role "maihome" does not exist` | Disposable container didn't create the role | Pass `-e POSTGRES_USER=maihome` when starting it (we do — check) |
| Row counts differ wildly | Dump is from before a migration | Confirm `maihome_data` schema version matches; restore schema.sql first |
| SendGrid mail never arrives | API key expired / daily limit exceeded / sender unverified | Check SendGrid dashboard → Activity Feed; rotate key if needed |
| Webhook returns 404 | `MAI-Home Backup Failure Alert` workflow not active | Toggle "Active" in n8n UI |
