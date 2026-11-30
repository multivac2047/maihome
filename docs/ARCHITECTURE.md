# Architecture

MAI-Home runs as one Docker Compose project ([`deploy/compose.yaml`](../deploy/compose.yaml)) on a university server. No port is open to the internet. Web traffic for both public hostnames arrives through an outbound Cloudflare tunnel, and a proxy routes it by hostname to the conversation engine or the portal. Two internal networks keep resident data and published aggregates apart.

<p align="center"><img src="./img/architecture.svg" alt="Architecture overview" width="100%"></p>

## Components

| Service | Image | Networks | Port | Role |
|---|---|---|---|---|
| `postgres` | postgres 16.11 | app | internal | Two databases. `maihome` holds n8n's state and encrypted credentials, `maihome_data` holds resident data |
| `portal-db` | postgres 16.11 | portal | internal | `maihome_portal` with `portal_auth` (accounts) and `portal_agg` (published aggregates) |
| `postgrest` | postgrest v14.10 | app | internal | REST layer over `maihome_data` |
| `rails` | project Python image | app | 8099, internal | NeMo guardrail, `/rails/decide` for input and `/rails/screen-output` for replies. No internet access |
| `n8n` | n8n 2.6.3 | app, egress | 127.0.0.1:5678 for administration | Conversation engine, the 148-node Telegram workflow and its AI agent |
| `portal-api` | project Python image | portal, egress | 8088, internal | FastAPI service with sign-in and the disclosure gate |
| `proxy` | project nginx image | app, portal, edge | 127.0.0.1:8090 for administration | Routes the bot host's `/webhook/` to n8n, and the portal host's `/` and `/api/` to the web app and portal-api. Anything else is refused |
| `cloudflared` | cloudflared 2026.7.3 | edge | none | Outbound tunnel to Cloudflare (profile `tunnel`) |
| `jobs` | project Python image | app, portal, egress | none | Scheduled tasks, see below |
| `etl` | project Python image | app, portal | none | Builds aggregates on demand (profile `tools`) |
| `adminer` | adminer 4.8.1 | app | 127.0.0.1:8081 | Database tool, off by default (profile `admin`) |

All images are pinned by digest. The networks `app` and `portal` are internal and have no route to the internet. Only `n8n`, `portal-api` and `jobs` join `egress`.

## One message, end to end

```mermaid
flowchart TD
  T["Telegram Trigger"] --> SW{"message type"}
  SW -->|"tap button"| CB["Questionnaire state machine<br/>language, consent, 17 questions"]
  SW -->|"text"| UT["Register user, save message"]
  SW -->|"voice"| UV["Transcribe, register, save"]
  SW -->|"photo"| UI["Register, save"]
  UT & UV & UI --> RL{"rate limit"}
  RL -->|"exceeded"| RF["Polite refusal, logged"]
  RL -->|"ok, text or voice"| MOD["Content check via TU/e Portkey"]
  RL -->|"ok, photo"| AN["Analyse the image via TU/e Portkey"]
  AN --> MOD
  MOD --> FL{"flagged?"}
  FL -->|"self-harm"| CR["Crisis signpost, logged"]
  FL -->|"other harm"| RF
  FL -->|"clean text"| SC{"slash command?"}
  SC -->|"yes"| CMD["/help /reset /language /withdraw /delete"]
  SC -->|"no"| GR["Local guardrail, rails"]
  FL -->|"clean voice or photo"| GR
  GR -->|"refuse"| RR["Fixed reply, logged"]
  GR -->|"allow"| ST{"questionnaire done?"}
  ST -->|"no"| CB
  ST -->|"yes"| AG["AI agent, gpt-4o via TU/e Portkey<br/>profile, memory, weather, price, knowledge base"]
  AG --> SV["Save the reply"] --> OS["Screen the reply, rails"] --> OUT["Send text and spoken audio"]
```

The agent receives the resident's 17 answers with every message and keeps the last 50 messages of the chat as memory. It has three tools. `Search Energy Advice` queries the `synthetic_advice` table by keyword and ranks results by usefulness, then feasibility. `Get Local Weather` and `Get Live Energy Price` are sub-workflows that turn the 4-digit postcode area into current weather and read the day-ahead price for the Netherlands or Belgium. See [how the advice is personalised](./img/how-advice-is-made.svg).

## What is stored

| Event | Stored in | Purpose |
|---|---|---|
| Text message | `chat_history`, direction `user` | conversation and aggregate topics |
| Button tap | `chat_history`, text `[button] <callback>` | the canonical record of answers, read by position |
| Voice note | `chat_history`, the transcript | conversation |
| Photo | `chat_history`, the placeholder `[image]` only. The photo file and its description sit in n8n's execution data on an encrypted volume and are deleted after 14 days | conversation |
| Questionnaire answer | `answers`, label text | profile for the agent |
| AI reply | `chat_history`, direction `assistant` | conversation |
| Rate limit, content check or guardrail refusal | `guardrail_events` | safety record for the ethics report |

Records are pseudonymised. The portal never receives message text, voice notes, photos, names or Telegram identifiers.

## From answers to the portal

The `etl` service is the only component with connections to both databases. It runs eight steps, from consenting residents (S1) and answers read from button positions (S2) to staging a new build (S8). `portal-api` then serves the published build through the disclosure gate, whose thresholds live in [`portal/packages/privacy/thresholds.py`](../portal/packages/privacy/thresholds.py). The API refuses to start if any threshold has been loosened. See the [privacy pipeline](./img/privacy-pipeline.svg).

## Outbound services

| Service | Used for | Receives |
|---|---|---|
| TU/e Portkey AI gateway, OpenAI models with EU data hosting | advice, image analysis, content check | the profile, recent messages and the current input, without names or contact details |
| OpenAI | voice to text, spoken replies | the voice note, the reply text |
| Zippopotam | postcode area to place | the 4-digit postcode area and country |
| Open-Meteo | current weather | approximate coordinates only |
| ENTSO-E | day-ahead electricity prices | a country code only |
| Telegram Bot API | delivering messages | the messages themselves |
| TU/e mail relay | alerts, encrypted backup notices, portal account e-mail | e-mail content |

## Schedules and operations

| When | What | Where |
|---|---|---|
| every 5 minutes | erasure queue for residents who withdrew | `jobs` |
| every 15 minutes | alert on new adversarial guardrail events | `jobs` |
| 02:00 and 14:00 | encrypted database backups | `jobs` |
| Sunday 03:00 | off-site backup e-mail | `jobs` |
| every 5 minutes | health checks, automatic recovery, e-mail alerts | host watchdog, systemd |

`deploy/scripts/status.sh` checks the whole platform in one command. `deploy/scripts/migrate.sh prepare` and `go` move a running installation to a new server.

## Key design decisions

- **Two databases, two networks.** Resident data and published aggregates live in separate databases on separate internal networks, so the portal cannot reach resident data even by mistake.
- **Stateless n8n, stateful Postgres.** Every flow decision reads state from Postgres, so n8n can be redeployed without losing conversation state.
- **Profile through the prompt, not fine-tuning.** The 17 answers travel with every message. No model is trained on resident data.
- **Safety before and after the model.** Input passes a rate limit, a content check and the local guardrail. The reply is screened again before it is sent.
- **Knowledge base in Postgres.** The 5,770 scored measures sit in `synthetic_advice` and are queried as an agent tool.
- **One place for each secret.** Credentials live in n8n's encrypted store or in environment files, never in the workflow JSON.

Every decision is recorded with its context in [`DECISIONS.md`](./DECISIONS.md).

## Further reading

- [`DEPLOYMENT.md`](./DEPLOYMENT.md), production deployment, backups and token rotation
- [`DECISIONS.md`](./DECISIONS.md), architectural decision records
- [`../portal/README.md`](../portal/README.md), the portal, its disclosure controls and the ETL
- [`../CHANGELOG.md`](../CHANGELOG.md), version history
