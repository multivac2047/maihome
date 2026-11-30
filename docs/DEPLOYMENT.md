# Deployment

Production-ish deployment on a single VM. For dev loop, see [`../README.md`](../README.md).

## Prerequisites

- Ubuntu 22.04 or similar
- 2+ CPU cores, 4+ GB RAM, 50+ GB disk
- Public IP + DNS A-record pointing to VM
- Docker 24+ and Docker Compose v2+
- A Telegram bot token (from [@BotFather](https://t.me/BotFather))
- An OpenAI API key with billing enabled
- Let's Encrypt or equivalent SSL cert for your hostname

## Fresh deploy from zero

```bash
# 1. Clone
git clone https://github.com/<you>/maihome.git
cd maihome

# 2. Environment
cp compose/.env.example compose/.env
# Edit compose/.env — fill every placeholder; generate N8N_ENCRYPTION_KEY with
# openssl rand -base64 32

# 3. SSL certs (Let's Encrypt)
sudo certbot certonly --nginx -d your.domain.example.com
# Copy cert into postgres-ssl (postgres container also uses SSL)
sudo cp /etc/letsencrypt/live/your.domain.example.com/fullchain.pem \
        volumes/postgres-ssl/server.crt
sudo cp /etc/letsencrypt/live/your.domain.example.com/privkey.pem \
        volumes/postgres-ssl/server.key
sudo chown 999:999 volumes/postgres-ssl/server.{crt,key}

# 4. Boot the stack
cd compose
docker compose up -d
docker compose ps   # wait for all services (healthy)

# 5. Apply schema
docker exec -i maihome-postgres \
  psql -U maihome -d maihome_data < schema.sql

# 6. Import workflow via n8n UI
# Open https://your.domain.example.com/n8n/ (OAuth2-gated)
# Settings → Workflows → Import from File → pick:
#   MAI-Home Telegram v3 (date 09032026).json
# Activate the workflow. Note the webhook UUID it generates.

# 7. Register Telegram webhook
curl "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook?url=https://your.domain.example.com/webhook/<n8n-webhook-uuid>/webhook"
```

## Backup strategy

### Automated encrypted backup

Backups are produced by `scripts/backup_db.sh`, which dumps both DBs and streams each through
`pg_dump | gzip | gpg --symmetric --cipher-algo AES256` so the artifact on disk is
`backups/db/<db>_<ts>.dump.gz.gpg` — **encrypted at rest**. No plaintext dump is ever written.
It keeps `latest_<db>.dump.gz.gpg` symlinks, prunes to the newest 50 per DB, and POSTs to an n8n
webhook (which emails `safaee.pa@gmail.com`) on any failure.

Cron entry (runs 02:00 + 14:00 Europe/Amsterdam):

```cron
0 2,14 * * * /data/maihomestorage/maihome/scripts/backup_db.sh
```

**Passphrase:** the symmetric key lives in `/etc/maihome/backup-passphrase` (root, mode 0600),
read by the script via `--passphrase-file` (never on the command line, so it can't leak via `ps`).
The script **fails loudly** (and fires the failure webhook) if that file is missing/empty/unreadable,
rather than writing an unencrypted backup.

> ### ⚠️ Back the passphrase up OFF the VM
> `/etc/maihome/backup-passphrase` is the **only** thing that can decrypt these backups. Store a
> copy off the VM (password manager / org secrets vault / sealed envelope). If the VM disk is lost
> and the passphrase was only ever on it, **every backup is permanently unrecoverable** — the same
> failure class as the n8n binary-data key (`/etc/maihome/n8n-binary.key`). Do **not** commit it to
> git, write it into any doc, or store it on the data disk it protects. Rotating it does **not**
> re-encrypt existing dumps, so keep old passphrases as long as you keep backups made with them.

Also snapshot the n8n volume weekly:

```cron
0 4 * * 0 tar czf /data/maihomestorage/maihome/backups/weekly/n8n_volume_$(date -u +\%Y\%m\%d).tgz \
  -C /data/maihomestorage/maihome/volumes n8n
```

### Workflow JSON snapshot

Export once a week and commit:

```bash
N8N_API_KEY=$(docker exec maihome-postgres psql -U maihome -d maihome -t -A -c \
  'SELECT "apiKey" FROM user_api_keys LIMIT 1;')
curl -s -H "X-N8N-API-KEY: $N8N_API_KEY" \
  http://127.0.0.1:5678/api/v1/workflows/sPM7wqdD5XfGZN7q > \
  "MAI-Home Telegram v3 (date 09032026).json"
git add "MAI-Home Telegram v3 (date 09032026).json"
git commit -m "chore(workflow): weekly snapshot"
```

### Restore

```bash
# 1. Stop stack
cd compose && docker compose down

# 2. Restore postgres — decrypt → decompress → pg_restore (dumps are gpg-encrypted, -Fc custom format).
#    Needs root to read /etc/maihome/backup-passphrase. Nothing is written to disk in cleartext.
sudo gpg --batch --quiet --pinentry-mode loopback \
      --passphrase-file /etc/maihome/backup-passphrase \
      -d ../backups/db/latest_maihome_data.dump.gz.gpg \
  | gunzip \
  | docker exec -i maihome-postgres pg_restore -U maihome -d maihome_data --clean --if-exists
# (repeat with latest_maihome.dump.gz.gpg → database `maihome` for the n8n backend DB)
# See scripts/RESTORE_DRILL.md for a non-destructive drill into a scratch DB.

# 3. Restore n8n volume
tar xzf ../backups/weekly/n8n_volume_YYYYMMDD.tgz -C ../volumes/

# 4. Boot
docker compose up -d
```

## Token rotation

### Telegram bot token

1. Message [@BotFather](https://t.me/BotFather) → `/revoke` → pick your bot → new token issued.
2. Update `.env`:
   ```bash
   sed -i "s|^TELEGRAM_BOT_TOKEN=.*|TELEGRAM_BOT_TOKEN=<new_token>|" compose/.env
   docker compose up -d n8n    # restart n8n so it picks up env change
   ```
3. Update the credential inside n8n:
   - Open https://your.domain/n8n/ → Credentials → "Telegram account" → paste new token → Save.
4. Re-register the webhook with the new token:
   ```bash
   curl "https://api.telegram.org/bot<new_token>/setWebhook?url=https://your.domain/webhook/<uuid>/webhook"
   ```

### Postgres passwords

Coordinate carefully — changing `POSTGRES_PASSWORD` requires updating several places:

1. Change role password inside Postgres:
   ```sql
   ALTER USER maihome WITH PASSWORD '<new>';
   ```
2. Update `.env` → `POSTGRES_PASSWORD`.
3. Restart n8n + postgrest (they read from `.env`).
4. Update `PGRST_DB_URI` if it embeds the password separately (we use `${API_USER_PASS}`, a different role — rotate that independently).

### OpenAI API key

1. Generate new key in OpenAI dashboard; revoke old.
2. In n8n UI → Credentials → "OpenAi account" → paste new key → Save. No `.env` change needed (n8n manages this).

### n8n encryption key

**Dangerous — changing this invalidates all stored credentials.** Only do on fresh install. If you must rotate:

1. Export all credentials (they'll be decrypted in memory).
2. Stop stack, change `N8N_ENCRYPTION_KEY`, wipe `volumes/n8n/.n8n`, restart.
3. Re-import credentials manually.

## Monitoring (minimal)

- `docker compose ps` — live healthcheck status.
- `docker logs -f maihome-n8n` — n8n runtime logs.
- SQL audit:
  ```sql
  SELECT status, count(*) FROM execution_entity
  WHERE "startedAt" > now() - interval '24 hours' GROUP BY 1;
  ```
- `guardrail_events` table — moderation + rate-limit events for ethics reporting.

## Updating n8n

Pin n8n to a specific version in `docker-compose.yml` (we use `2.6.3`). To upgrade:

1. Back up the n8n volume + postgres DB first.
2. Change `image: n8nio/n8n:X.Y.Z` in compose.
3. `docker compose pull && docker compose up -d`.
4. n8n automatically runs migrations on boot. Watch `docker logs maihome-n8n`.
5. Smoke-test a workflow run.
6. **Re-verify the media retention guarantee.** The 14-day deletion of residents'
   photographs and voice recordings depends on n8n's own hard-deletion calling
   `BinaryDataService.deleteMany()` before it deletes the execution rows. That is upstream
   code, and an upgrade can change it. Run:
   ```bash
   sudo /data/maihomestorage/maihome/scripts/verify_binary_prune.sh
   ```
   It must print `RESULT: PASS`. A failure here means the DPIA's retention claim is no longer
   true — treat it as blocking, not cosmetic.

## Encrypted media store (n8n binary data)

Residents' photographs (image path) and voice recordings (voice path) are written by n8n to a
**LUKS2-encrypted volume**, not to the plain data disk. See `docs/DPIA.md` §2.3.5a.

```
volumes/n8n-binary.img              4 GiB LUKS2 container, on /dev/vdb1
  → /dev/mapper/maihome-n8n-binary  dm-crypt (aes-xts-plain64, 512-bit)
    → volumes/n8n-binary            ext4 mountpoint
      → bind-mounted into maihome-n8n at /home/node/.n8n/binaryData
```

- **Key**: `/etc/maihome/n8n-binary.key`, mode 0400 root, on the **root disk `/dev/vda1`** —
  deliberately not on the data disk it protects.
- **Unlocked at boot** by `maihome-n8n-binary.service`, ordered `Before=docker.service` so n8n
  can never start ahead of the mount.
- **Created / re-created** by `scripts/setup_binarydata_encryption.sh` (idempotent, needs root).

### On a fresh deploy

Run the setup script **before** the first `docker compose up`:

```bash
sudo /data/maihomestorage/maihome/scripts/setup_binarydata_encryption.sh
sudo systemctl enable --now maihome-n8n-binary.service
sudo systemctl enable --now maihome-erasure-drain.timer   # Art. 17, see below
```

### If the volume fails to mount

n8n will start, but every photo and voice message will fail to save, loudly. It will **not**
silently write plaintext: the directory under the mountpoint is root-owned mode `0000`, and the
old path `volumes/n8n/binaryData` is a root-owned `0000` tripwire. Recover with:

```bash
sudo systemctl start maihome-n8n-binary.service
sudo systemctl status maihome-n8n-binary.service
docker restart maihome-n8n
```

### If the key is lost

The volume is unrecoverable — by design. This is an **acceptable** loss: the only thing on it
is media that is deleted after 14 days anyway, and nothing else references it. Recover by
discarding the container and building a new one:

```bash
sudo systemctl stop maihome-erasure-drain.timer
docker compose -f compose/docker-compose.yml stop n8n
sudo umount /data/maihomestorage/maihome/volumes/n8n-binary || true
sudo cryptsetup close maihome-n8n-binary || true
sudo rm -f /etc/maihome/n8n-binary.key /data/maihomestorage/maihome/volumes/n8n-binary.img
sudo /data/maihomestorage/maihome/scripts/setup_binarydata_encryption.sh
docker compose -f compose/docker-compose.yml up -d n8n
```

Do **not** back the key up onto `/dev/vdb1` — that would defeat the whole control.

### Backups

The media volume is **not** in `scripts/backup_db.sh` and must not be. Media is transient by
policy (14 days) and putting it in a dump would move residents' home interiors into gzipped
files that the bi-weekly backup-email workflow mails off the VM.

## Erasure reaching n8n (GDPR Art. 17)

`/delete` in chat and `scripts/erase_user.sh` erase the participant from `maihome_data`. n8n's
own stores are separate and are reached like this:

- `migrations/2026-08-08_erasure_reaches_n8n_media.sql` installs an AFTER DELETE trigger on
  `chat_history` that queues affected execution ids into `erasure_pending_executions`.
- `maihome-erasure-drain.timer` runs `scripts/drain_erasure_queue.sh` every 5 minutes, which
  removes the media directory and then the execution row.
- `scripts/erase_user.sh` does the same thing synchronously, so the operator path needs no wait.

Check it is running:

```bash
systemctl list-timers maihome-erasure-drain.timer
sudo /data/maihomestorage/maihome/scripts/drain_erasure_queue.sh --dry-run
```

## SSL certificate renewal

Let's Encrypt certs expire every 90 days. If you used certbot:

```bash
sudo certbot renew
# After renewal, copy cert into postgres-ssl and restart postgres:
sudo cp /etc/letsencrypt/live/your.domain/fullchain.pem \
        /data/maihomestorage/maihome/volumes/postgres-ssl/server.crt
sudo chown 999:999 /data/maihomestorage/maihome/volumes/postgres-ssl/server.crt
docker restart maihome-postgres
```

Consider a cron entry that runs this monthly.
