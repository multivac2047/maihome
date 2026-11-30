# Changelog

All notable changes to MAI-Home. Most recent first.

Format loosely based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [1.0.0] - 2026-11-30 - First stable release

### Added
- TU/e Portkey serves the conversation, photo reading and the content check. Azure gpt-4o-2024-11-20 is the primary model and Claude Sonnet on AWS Bedrock (EU) the fallback (ADR-013, ADR-014).
- The content check runs through TU/e Portkey in place of the OpenAI moderation endpoint and returns the same result shape, so the crisis signpost and the logging are unchanged. It classified 15 of 15 test messages in Dutch, English and French correctly.
- The TU/e mail relay smtp.tue.nl on port 587 with STARTTLS is the standard mail route (ADR-012).
- `scripts/watchdog.py` with a systemd timer checks the platform every 5 minutes, recovers failed services and sends alerts.
- `deploy/scripts/status.sh` checks the whole platform in one command.
- `deploy/scripts/migrate.sh prepare` and `go` move the platform to a new server in two commands, with rollback.
- `scripts/fetch_energy_prices.py` and its database migration store day-ahead energy prices.

### Changed
- Both mail senders use STARTTLS on every port other than 465.
- `setup-host.sh` gives the operator Docker access and ownership of the install folders.

### Security
- After a successful move, the new server removes the migration leftovers, which are the bundle copy, the old server's SSH key and its firewall rule.

### Fixed
- A fresh install of the portal schema now accepts the device sources `asserted` and `asked` that the ETL writes. Existing databases are widened by the same file.

### Documentation
- The README explains the knowledge gap the project closes, how advice is personalised, the knowledge base, the privacy pipeline and the architecture, with illustrations and portal screenshots from a demonstration build with invented residents.
- A citation file, the Contributor Covenant code of conduct and a rewritten `docs/ARCHITECTURE.md` that matches the running system.
- The privacy notice names the TU/e AI gateway (Portkey) for advice, the content check and photo analysis, in English and Dutch. Voice stays with OpenAI.

---

## [migration-prep] - 2026-10-26 - Single Compose project and migration bundle

### Added
- `deploy/` holds one Docker Compose project for the whole platform (postgres, portal-db, postgrest, rails, n8n, portal-api, proxy with the built SPA, cloudflared, jobs, etl, adminer). Images are pinned by digest, with health checks, limits and start order.
- `deploy/scripts/backup.sh` writes an encrypted five-item migration bundle with SHA-256 sums. It is read-only against production and took 21 s for 45 MB.
- `deploy/scripts/restore.sh` restores onto an empty server. Rehearsal mode runs with no internet egress, and test-bot mode swaps the Telegram credentials before n8n starts.
- `deploy/scripts/setup-host.sh` installs Docker, the service user and ufw on a fresh Ubuntu.
- `docs/migration/20261026_MAI-HOME-Migration_*.md` covers the manifest, architecture, runbook, file transfer, network request and hosting analysis.

### Verified
- The rehearsal restore of a live bundle on the SURF VM matched every row count. The n8n key hash matched and 9 of 9 credentials decrypted. The guardrail answered from n8n by service name, and the production webhook stayed unchanged.

### Production
- Unchanged. No restart, schema change or configuration edit.

---

## [0.9.0-alpha] — 2026-04-19 — Text-answer gate for button-only questions

### Added
Three new nodes that block free-text answers to button-based questions, enforcing the design intent that Q2–Q16 must be tapped (not typed):
- **`Check Question Type`** (Postgres) — inserted on text-path between `Is Completed?[FALSE]` and `Save Answer`. SELECTs `question_type` for the user's current question plus full user state.
- **`Is Text Answer Allowed?`** (IF) — condition `$json.question_type === 'text'`. TRUE → proceeds to `Save Answer` as before. FALSE → re-send path.
- **`Tap Buttons Prompt`** (Telegram) — bilingual "Please use the buttons" message on the FALSE branch, then routes to `Get Questions` which re-sends the current question with its inline keyboard.

### Rationale
Q1 is intentionally `question_type='text'` (postcode free-text). Q2–Q16 are `choice` or `multi_select` with inline-keyboard buttons. Previously, if a user typed an answer to a button question, the text path accepted and saved the raw text (e.g. `"4"`, `"Djjc"`). Now those typed replies are rejected with a polite nudge and the question is re-sent.

### Flow change
Before: `Is Completed?[F] → Save Answer`
After:  `Is Completed?[F] → Check Question Type → Is Text Answer Allowed? [T: Save Answer | F: Tap Buttons Prompt → Get Questions → Prepare Questions → Build Question Message → Has Options? → Send Question With Buttons]`

Node count 95 → 98.

### User reset
Test user `telegram_id=<telegram_id>` cascade-deleted so the fix can be verified end-to-end on a fresh walkthrough.

---

## [0.8.0-alpha] — 2026-04-19 — Pre-push polish: security + doc refresh

### Security (removed from tracked files)
- **Telegram bot token literal** removed from `CLAUDE.md` (replaced with a credential-ID reference). Secret-scan regex now returns zero hits.
- **5 stale workflow JSON snapshots** with hardcoded tokens removed from project root and (if not already) gitignored under `backups/`:
  - `MAI-Home Telegram v3 (date 09032026).json` (55 nodes, Mar 24)
  - `MAI-Home_Telegram_v3_BACKUP_2026-03-31.json` (49 nodes)
  - `MAI-Home_Telegram_v3_BACKUP_2026-04-02.json` (49 nodes)
  - `MAI-Home_Telegram_v3_BACKUP_2026-04-17_172452.json` (58 nodes, **contained token**)
  - `MAI-Home_Telegram_v3_FIXED_2026-04-02.json` (57 nodes)
- **Fresh 95-node live export** installed at project root as `MAI-Home_Telegram_v3_live.json` — source of truth, zero token literals.

### Documentation refresh
- `README.md` **rewritten** — reflects current reality (16 questions, 95 nodes, full backup system, v0.8.0-alpha). Includes the full features list, slash commands, backup quickstart, updated project layout.
- `CLAUDE.md` — updated question count (31 → 16), node count, DB table count (9 → 10); MASTER_PROMPT reference redirected to the archived legacy doc.
- `docs/ARCHITECTURE.md` — updated 16-question + 95-node references; workflow file pointer updated to `MAI-Home_Telegram_v3_live.json`.
- `docs/SQL_REFERENCE.md` — `>= 31` / `<= 31` → `>= 16` / `<= 16` in all example SQL.
- `docs/DECISIONS.md` — **added ADR-011** (31→16 question switch); refreshed 16-answer profile references.
- `MASTER_PROMPT.md` moved to `docs/legacy/MASTER_PROMPT.md` with archived-banner — preserved for history, no longer confuses readers.

### Grade card
Previous (v0.7): B. Current (v0.8): all categories back to A- or A.

---

## [0.7.0-alpha] — 2026-04-19 — Real 16-question research content

### Changed
- **Questions table** cut from 31 → 16 rows. Content replaced with TU/e ethics-approved research questions (EN + NL + options in both languages).
- q1 is now `question_type='text'` (free-text 4-digit postcode), options NULL. q2–q16 are `choice` (single-select) or `multi_select` with button-option lists.
- Workflow completion threshold changed 31 → 16 in three places:
  - `Check Unanswered Questions` IF → `current_question <= 16`.
  - `Save Answer` SQL CTEs → `WHERE q_num = X AND <= 16` + `CASE WHEN current_question >= 16 THEN 'completed'`.
  - `Advance Question State` SQL → `CASE WHEN q_num >= 16 THEN 'completed'`.

### Removed
- The 15 draft questions q17–q31 (along with user 200's 30 test answers attached to them).

### Reset
- Test user telegram_id=<telegram_id> cascade-deleted so next `/start` onboards cleanly against the new 16-question flow.

---

## [0.6.0-alpha] — 2026-04-19 — Automated backup system

### Added
- `scripts/backup_db.sh` — bash script run every 12h via host cron. `pg_dump -Fc` both DBs → `gzip` → retention 50 per DB → refresh `latest_*` symlinks → POST to n8n webhook on any failure.
- `scripts/workflow_backup_failure_alert.json` — importable n8n workflow. Webhook trigger on `/webhook/maihome-backup-failure` → SendGrid email to `safaee.pa@gmail.com`.
- `scripts/workflow_biweekly_backup_email.json` — importable n8n workflow. Schedule trigger (every 2 weeks, Sunday 03:00 Europe/Amsterdam) → read latest dumps from mounted volume → SendGrid email with attachments. Error workflow set to the failure-alert workflow.
- `scripts/RESTORE_DRILL.md` — 3-step manual verification checklist including a restore drill into a throwaway Postgres container.
- `/backups/db` read-only mount into the n8n container (via docker-compose) so the bi-weekly workflow can read dumps.
- `backups/db/` and `logs/backup/` directories on host.

### Changed
- `docker-compose.yml` — added `- /data/maihomestorage/maihome/backups/db:/backups/db:ro` to n8n's volumes.

### Manual steps (see README-INSTALL below)
User must: create SendGrid credential in n8n UI, import 2 workflow JSONs, install crontab, restart n8n container to pick up new volume mount.

---

## [0.5.0-alpha] — 2026-04-19 — Professional polish (OSS-standard files + docs)

### Added
- `LICENSE` — MIT.
- `CONTRIBUTING.md` — PR workflow, commit style, dev loop.
- `SECURITY.md` — vulnerability reporting, supported versions, known risk classes.
- `docs/ARCHITECTURE.md` — component + workflow diagrams (Mermaid), data-flow table, design decisions.
- `docs/DEPLOYMENT.md` — zero-to-prod runbook, backup strategy, token rotation, SSL renewal.
- `docs/DECISIONS.md` — 10 ADRs from project inception to present.
- `docs/SQL_REFERENCE.md` — every workflow SQL query annotated.
- `.github/ISSUE_TEMPLATE/bug_report.md`, `feature_request.md` — structured issue filing.
- `.github/PULL_REQUEST_TEMPLATE.md` — PR checklist.
- `.github/workflows/ci.yml` — docker-compose validation + required-files check + secret-scan + markdown lint.
- `.github/CODEOWNERS` — auto-assign reviewers.
- Retroactive git tags: `v0.3.0-alpha`, `v0.3.1-alpha`, `v0.4.0-alpha`, `v0.5.0-alpha`.
- README badges (license, version, status, tech stack).
- README 1-line pitch + quickstart section.
- `.env.example` inline comments for every key.

### Changed
- README restructured: added TOC, split Quickstart from Setup (full), added dedicated documentation index section.

---

## [0.4.0-alpha] — 2026-04-19 — Voice guardrail + slash commands + edit-in-place + image privacy

### Added
- **Voice path guardrail** (6 new nodes mirroring the text path layer). `Save User Message (Voice)` → `Rate Limit Check (Voice)` → `Rate Limit Exceeded (Voice)?` → `Moderate Input (Voice)` (OpenAI Moderations on Whisper transcript) → `Input Flagged (Voice)?`. Logs to `guardrail_events` with `path='voice'`. Shared `Refusal Response`.
- **Slash commands** (9 new nodes):
  - `/help` — show bilingual command list.
  - `/reset` — erase user's answers + workflow state + consent_status + clear language; polite confirmation.
  - `/language` — clear users.language and re-show the language picker buttons.
  - `/withdraw` — write `consent_status.status='withdrawn'`, set users.consent=false, send goodbye.
  - Fallback (e.g. `/start`, `/foo`) → pass through to the regular text chain.
  - Inserted after the text-path guardrail, before `Language Selected?`.
- **Edit answer in place** — `Advance Question State` SQL now uses `CASE WHEN current_stage='completed' THEN preserve ELSE advance`. Re-clicking an old button overwrites the answer without rewinding workflow state.

### Changed
- **Image privacy** — `Save User Message (Image)` node removed; image events are no longer logged to `chat_history`. The rest of the image pipeline (download, Vision analysis, AI Agent response) is intact.

### Notes
- Voice and text paths now both have rate-limit (20 msgs / 60 s) + OpenAI Moderations screening.
- Slash commands are processed BEFORE the onboarding IFs, so `/help` and friends work at any stage.
- Node count: 79 → 93 (+14 net: +6 voice guardrail, +9 slash nodes, −1 `Save User Message (Image)`).

---

## [0.3.1-alpha] — 2026-04-19 — Guardrail layer

### Added
- **Guardrail layer** on the text path (7 new nodes). Between `Save User Message (Text)` and `Language Selected?`:
  1. `Rate Limit Check` (Postgres) — counts this user's messages in the last 60 s.
  2. `Rate Limit Exceeded?` (IF) — fires when count > 20.
  3. `Log Rate Limit` (Postgres) — writes `guardrail_events` row (`event_type='rate_limit_exceeded', severity='medium'`).
  4. `Moderate Input` (HTTP Request) — POSTs user's text to OpenAI Moderations API using the existing `openAiApi` credential.
  5. `Input Flagged?` (IF) — fires when `results[0].flagged === true`.
  6. `Log Content Violation` (Postgres) — writes `guardrail_events` row (`event_type='content_flagged', severity='high'`) with full moderation result in `details` jsonb.
  7. `Refusal Response` (Telegram) — bilingual polite refusal; shared leaf for both rate-limit and content-flagged paths.

### Rationale
Minimum responsible guardrail for research-phase use: rejects harmful/abusive content before it reaches the AI Agent, caps per-user spam to prevent OpenAI cost spiral, creates an audit trail in `guardrail_events` for the ethics report. Voice + image paths not yet covered — can extend later with the same pattern.

### Known coverage gap
Voice transcripts + image content are NOT moderated in this version. Only the text path has guardrails. If you want voice/image moderation too, the pattern is identical (Save User Message (Voice/Image) → Rate Limit Check → Rate Limit Exceeded? → Moderate Input → Input Flagged? → ...).

---

## [0.3.0-alpha] — 2026-04-19 — Hygiene & docs pass

### Added
- `README.md` — project overview, stack versions, setup steps, architecture diagram, troubleshooting.
- `CHANGELOG.md` — this file.
- `VERSION` — `0.3.0-alpha`.
- `.gitignore` — excludes secrets, live volumes, logs, backups, Claude Code state.
- `compose/.env.example` — template with all required keys + placeholders.
- Healthchecks on all 4 Docker services (postgres, n8n, postgrest, adminer).
- Resource limits on all 4 services (modest defaults for a 4-core / 32 GB VM).
- `depends_on: condition: service_healthy` so n8n waits for postgres to be ready.

### Changed
- **Pinned image versions:** `postgrest/postgrest:latest` → `:v14.10`, `adminer:latest` → `:4.8.1`.
- **Telegram token de-duplication:** `Send Question With Buttons` + `Acknowledge Button Press` converted from `n8n-nodes-base.httpRequest` (with token in URL) → `n8n-nodes-base.telegram` action nodes using the existing encrypted credential. Token now lives in ONE place (n8n credential store) instead of three.
- `Build Question Message` Code node updated to emit n8n's structured `inlineKeyboard` format for the Telegram action node.

### Removed
- `CF_TUNNEL_TOKEN` from `.env` — Cloudflare Tunnel was never installed or used.
- `compose/.env.bak.20260225_160658` — stale Feb 25 snapshot.
- `compose/docker-compose.yml.bak.20260225_160658` — stale.
- `compose/docker-compose.yml.bak.20260308_200226` — stale.

---

## [0.2.0-alpha] — 2026-04-18 — Second fix pass (session 2)

### Fixed
- **`fetch()` not available in n8n 2.6.3 Code-node sandbox.** Converted `Send Question With Buttons` and `Acknowledge Button Press` from Code+fetch to `n8n-nodes-base.httpRequest`. Also stripped `• bullet` lines from question text (they duplicated buttons).
- **Present Consent Form expression had raw newlines inside JS string literals.** Switched to template literals (backticks) which legally support multi-line.
- **`Get User from API` returned 0 rows for new users → chain halted.** Rewrote SELECT as UPSERT+SELECT CTE so output is always 1 row.
- **`Save User Message` nodes (Text/Callback/Voice/Image) produced empty output.** Wrapped each in CTE that writes `chat_history` AND selects user state — downstream IFs (Language Selected?, Voice Ready?, etc.) now correctly see `$json.language/consent/current_stage`.
- **AI Agent errored "input values have 3 keys".** Set `includeOtherFields=false` on `Input Regulator2 / Input Regulator Voice / Input Regulator1`. Only `{text}` forwarded.
- **AI Agent was stuck in "advisor mode" on every message.** Rebalanced `systemMessage` to allow casual chat; moved profile to secondary context position in `Input Regulator2.text`.
- **Consent text** corrected per user: data-processors list is now `SURF + OpenAI (anonymized)` (was `SURF, Microsoft, OpenAI, Hostinger`).
- **User-side chat_history logging** was missing. Added 4 `Save User Message` nodes (one per path) writing `direction='user'` with `meta={execution_id, path}`.

---

## [0.1.0-alpha] — 2026-04-17 — First fix pass (12 priority items)

### Fixed
- **Item #1:** `Get User Answers` rewritten as profile-aggregating SQL (`string_agg`), wired into Flow B — AI Agent now receives the 31-answer profile.
- **Item #3:** `Text Response` + `Send an audio file` `chatId` → ternary-guarded for both message and callback trigger types.
- **Item #9:** `Save Answer` SQL apostrophe escape (`.replace(/'/g, "''")`) — prevents SQL failure on answers containing `'`.
- **Item #5:** Decline consent button + handler. Decline writes `consent_status.status='declined'` + polite stop message. Next text from declined user re-prompts consent.
- **Item #6:** `current_stage='completed'` after q31 + bilingual completion message. `Is Completed?` IF now uses `current_stage === 'completed'`.
- **Item #2:** q1 (number) converted to `choice`; q11–q31 populated with `options` jsonb. All 31 questions have button options.
- **Item #7:** Consent + language gate on voice + image paths via `Voice Ready? / Image Ready?` IF nodes. Non-onboarded users get a polite nudge.
- **Item #8:** AI Agent tool switched from Google Sheets → Postgres `synthetic_advice` via `n8n-nodes-base.postgresTool` "Search Energy Advice".
- **Item #10:** Deleted 3 orphan nodes (`Carry User Data to Chat Flow`, `Prepare Answer Data`, `Get row(s) in sheet in Google Sheets`).
- **Item #11:** Dutch translations added. `questions` table got `text_nl` + `options_nl` columns populated for all 31 rows. `Get Questions` SQL picks NL variants when `language='nl'`.
- **Item #12:** Multi-select UI with `msopt_<qid>_<idx>` (toggle) + `msdone_<qid>` (submit) callbacks. `Append MS Selection` uses jsonb toggle semantics.

### Skipped
- **Item #4** — language-first-then-consent order kept per user directive.

---

## [0.0.x] — pre-2026-04-17 — Legacy

Prior state (before the April fix passes) is preserved in `backups/` via timestamped workflow JSON and `.env` snapshots. See `CLAUDE.md` for background and `MASTER_PROMPT.md` for the original (stale) MySQL-era design.
