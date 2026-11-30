# Security policy

MAI-Home is a research prototype handling participant data. We take security seriously even in the research phase.

## Supported versions

| Version | Supported |
|---------|-----------|
| 0.4.x   | ✅ Active |
| 0.3.x   | ✅ Security fixes only |
| < 0.3   | ❌ No support |

## Reporting a vulnerability

**Do NOT open a public GitHub issue for security vulnerabilities.**

Email **p.safaee@tue.nl** with:

- A clear description of the vulnerability.
- Steps to reproduce (or a proof-of-concept).
- Which version of MAI-Home is affected.
- Your assessment of severity (low / medium / high).

### What to expect

- Acknowledgement within **3 business days**.
- A remediation plan or question for clarification within **10 business days**.
- A fix released in the next patch version with acknowledgement (if you'd like credit).

## Known classes of risk

MAI-Home stores participant data in plaintext in PostgreSQL with volume-level encryption expected at the host level. Known sensitivities:

- **PII in `chat_history`** — user messages are logged verbatim. If a participant shares their name, address, etc., it is stored.
- **Consent records** in `consent_status` and `users.consent` — timestamps and status transitions.
- **Telegram bot token** — stored encrypted in n8n's credential store (`volumes/n8n/database.sqlite`). The `.env` copy is a recovery fallback; both are excluded from git via `.gitignore`.
- **No end-to-end encryption** — Telegram transport is encrypted (HTTPS); at-rest encryption of the DB depends on your host OS.
- **Resident media is encrypted at rest; the databases are not.** Since 2026-08-08 the photographs and voice recordings n8n writes to disk live in a LUKS2 volume (`volumes/n8n-binary.img`) whose key sits on a different disk (`/etc/maihome/n8n-binary.key`). That protects an offline copy of the data disk. It does **not** protect against anyone who can already run `docker exec` on the host or log into the n8n UI — both read plaintext. See `docs/DPIA.md` §2.3.5a.

## Participant rights

Full participant-facing privacy information is in [`docs/PRIVACY_NOTICE.md`](docs/PRIVACY_NOTICE.md). Operator-side handling of rights requests:

- **Access / Portability (GDPR Arts. 15, 20)** — run `scripts/export_user.sh <telegram_id>` to produce a JSON bundle of every row tied to that participant. Read-only.
- **Erasure (Art. 17)** — run `scripts/erase_user.sh <telegram_id>` for a complete, transactional delete across every table that references the user. The script prints a per-table pre-count and requires explicit confirmation before deleting. Since 2026-08-08 it also purges the participant's n8n execution rows (a *separate* `maihome` database) and their media files on the encrypted volume; the in-chat `/delete` reaches the same stores within ~15 minutes via `maihome-erasure-drain.timer`.
- **Withdrawal** — participants can also self-serve via `/withdraw` (revokes consent) or `/reset` (clears answers + workflow state) in the chat.
- **Backups** — note that deleted data persists in DB backups until the backup retention window (currently ~25 days) expires. Disclose this to participants in line with the Privacy Notice.
- **Response time** — GDPR requires a response within one calendar month of the request.

## Scope

In scope:
- Authentication / authorization bypass in the bot flow.
- SQL injection in the workflow queries.
- Telegram webhook spoofing / replay.
- Secrets leak in logs / git history / workflow JSON exports.

Out of scope:
- n8n platform vulnerabilities (report to n8n directly).
- PostgreSQL / Telegram / OpenAI vulnerabilities (report upstream).
- Social-engineering attacks against participants.
