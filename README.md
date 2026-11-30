# MAI-Home

**Ask residents what their homes are actually like, then show housing associations what groups of them said, without ever showing who said it.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Version](https://img.shields.io/badge/version-1.0.0-blue)](./VERSION)
[![Status](https://img.shields.io/badge/status-research%20prototype-lightgrey)](#)
[![n8n](https://img.shields.io/badge/n8n-2.6.3-EA4B71)](https://n8n.io)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)](https://www.postgresql.org/)
[![Docker Compose](https://img.shields.io/badge/docker--compose-v2-2496ED)](https://docs.docker.com/compose/)
[![Developer: Ir. Parsa Safaee](https://img.shields.io/badge/developer-Ir.%20Parsa%20Safaee-0A66C2?logo=linkedin)](https://www.linkedin.com/in/parsa-safaee-65132011b/)
[![TU/e EngD profile](https://img.shields.io/badge/TU%2Fe-EngD%20profile-0f5c63)](https://www.tue.nl/studeren/studentenverhalen-engd/parsa-safaee)

**Designed and built by [Ir. Parsa Safaee](https://www.tue.nl/studeren/studentenverhalen-engd/parsa-safaee), EngD candidate at Eindhoven University of Technology (TU/e).**
[LinkedIn](https://www.linkedin.com/in/parsa-safaee-65132011b/) · [TU/e EngD profile](https://www.tue.nl/studeren/studentenverhalen-engd/parsa-safaee) · [safaee.pa@gmail.com](mailto:safaee.pa@gmail.com) · [p.safaee@tue.nl](mailto:p.safaee@tue.nl)

Work Package 6 of the Interreg Flanders–Netherlands project MAI-HOME.

<p>
  <a href="https://www.tue.nl/en/"><img src="portal/apps/web/public/assets/logos/tue.png" alt="Eindhoven University of Technology (TU/e)" height="40"></a>
  &nbsp;&nbsp;&nbsp;
  <a href="https://interregvlaned.eu/"><img src="portal/apps/web/public/assets/logos/interreg.png" alt="Interreg Vlaanderen-Nederland, co-funded by the European Union" height="48"></a>
</p>

> **Use at your own risk.** This work is provided as is. All risk of its use, reproduction and distribution lies with the user. See the [Disclaimer](#disclaimer).

<p align="center"><img src="docs/img/knowledge-gap.svg" alt="Residents know how a home is lived in, housing associations decide how it is renovated, and MAI-Home connects the two: personalised advice to residents, aggregated anonymous insight to associations" width="100%"></p>

---

## Contents

- [Why MAI-Home exists](#why-mai-home-exists)
- [What it is](#what-it-is)
- [How the advice is personalised](#how-the-advice-is-personalised)
- [The knowledge base and the dataset](#the-knowledge-base-and-the-dataset)
- [What housing associations see](#what-housing-associations-see)
- [Privacy by construction](#privacy-by-construction)
- [Architecture](#architecture)
- [Research and publications](#research-and-publications)
- [The MAI-HOME project](#the-mai-home-project) · [Developer](#developer) · [Credits](#credits)
- [Quickstart](#quickstart) · [Setup (full)](#setup-full) · [Project layout](#project-layout) · [Troubleshooting](#troubleshooting)
- [Documentation](#documentation) · [Contributing](#contributing) · [License](#license) · [Disclaimer](#disclaimer)

---

## Why MAI-Home exists

Homes do not perform as designed, and much of the gap comes from how they are used. Residents of renovated dwellings often struggle with systems that run against their habits, such as low-temperature heating, heat pumps and balanced ventilation. The usual causes are a lack of information on how the systems work, interfaces that give no feedback, and configurations that do not fit the household. Climate change adds to it, with heatwaves and cold snaps that call for new everyday habits.

In social housing the people with this knowledge and the people with the decision power are not the same. Tenants live with the consequences of a renovation, while the housing association plans and pays for it. Earlier tools served one side only. Renovation planners advised homeowners on physical measures, and energy-poverty kits asked a lot of effort from users and recommended retrofits tenants cannot carry out. None of them turned residents' everyday questions into insight for the organisation that houses them.

MAI-Home is built as a **mediator** between the two. A resident talks to it privately and gets advice that fits their own home. From the same conversations, the housing association receives an aggregated picture of needs, without access to any individual. The design and the pilot results are published in two peer-reviewed papers, listed under [Research and publications](#research-and-publications).

## What it is

**A Telegram assistant that talks to residents.** It walks a participant through 17 questions about their home, household, systems and habits, in Dutch or English, mostly with tap buttons. After that it keeps talking. An AI agent grounded in the participant's own answers, a library of expert-structured measures, the local weather and the day-ahead electricity price gives advice about *their* home rather than about homes in general. Residents can type, send a voice note or send a photo, and every reply also comes as spoken audio, which helps residents who find reading or typing hard.

<p align="center"><img src="docs/img/telegram-screens.jpg" alt="Three Telegram screens from a test account: a tap-button onboarding question, a personalised reply offered as text and voice, and advice grounded in the resident's profile" width="100%"></p>

**A portal that shows associations the aggregate, and only the aggregate.** The answers become a cube of pre-computed figures, and the portal reads the cube, never the raw table. Every figure passes a disclosure gate before it is drawn. A cell about too few residents is withheld rather than rounded, a panel that cannot be shown safely is withdrawn whole, and the page says which of the two happened instead of quietly rendering a zero. An association sees "what do residents in these postcodes need", never "what did the person at number 14 say".

The interesting engineering is mostly in the second half. The constraint is not "build a dashboard" but "build a dashboard that is still useful once it is forbidden from showing you anyone".

### What is in this repository

| | |
|---|---|
| **The assistant** | The complete n8n workflow (148 nodes) in [`workflow/`](./workflow), plus the Postgres schema it runs on |
| **The portal** | A FastAPI service and a React front end in [`portal/`](./portal), with the disclosure rules as their own tested package |
| **The ETL** | The build that turns answers into a published cube, including the semantic matching that picks an example measure per need |
| **The guardrails** | A NeMo Guardrails service and the deterministic screens around it, with the audit that explains what each rail is for |
| **The deployment** | One Docker Compose project in [`deploy/`](./deploy) with migration, health and recovery scripts |
| **The data structure** | Schema, migrations, roles and grants in [`compose/schema.sql`](./compose/schema.sql), [`migrations/`](./migrations), [`portal/db/`](./portal/db) |
| **The tests** | About 1,000 of them, weighted heavily toward the privacy properties rather than the happy path |

### What is deliberately absent

No credentials, no participant data, and no database contents. That includes data *derived* from participants. `portal/apps/web/src/map/places.ts` ships empty, because in a running deployment it lists every postcode area the study reached, and naming a village alongside the fact that one person there is in a housing-and-health study is a re-identification risk in a village of a few thousand. Generate it against your own database with `make places`. The built web bundle in `dist/` is not published either, since it is a compiled copy of the same thing. Every secret is read from an environment file that is not in this repository. `compose/.env.example`, `deploy/.env.example` and `portal/.env.portal.example` list every key you must supply, with empty values. The n8n workflow references its credentials by name only.

---

## How the advice is personalised

<p align="center"><img src="docs/img/how-advice-is-made.svg" alt="The path of one message: the resident writes, safety checks run, context is assembled from the home profile, conversation memory, local weather, electricity price and the knowledge base, the AI agent answers, the answer is screened and sent as text and audio" width="100%"></p>

Four sources of context make an answer specific.

- **The home profile.** All 17 answers are attached to every message the agent sees. They cover the country and 4-digit postcode area, home type, household, health needs, thermostat habits, heating system, windows, ventilation, electricity contract and solar panels, what holds the resident back, and who decides about improvements.
- **Conversation memory.** The agent keeps the last 50 messages of each chat, so a follow-up such as "and in the bedroom?" keeps its thread.
- **Place and moment.** The postcode area is turned into coordinates for the current local weather, and the day-ahead electricity price for the Netherlands or Belgium comes from ENTSO-E in 15-minute periods. A resident on a dynamic contract can ask when to run the washing machine and get a concrete time window. The agent never names the resident's town.
- **The knowledge base.** The agent searches 5,770 scored measures and ranks what it finds by usefulness, then feasibility, so the clearest and most doable advice comes first.

Weather, prices and the knowledge base are tools the agent calls when it needs them. The model is OpenAI's gpt-4o, accessed through the TU/e Portkey AI gateway with EU data hosting, and Claude in the EU as an automatic fallback. Voice notes are transcribed and replies are spoken. Photos are analysed for the conversation, kept encrypted and deleted automatically after 14 days.

Safety runs before and after the model. Every message passes a rate limit, a content check and a local guardrail that refuses off-topic requests, prompt injection and questions about other participants. A message that signals a crisis gets a fixed reply with the Dutch and Belgian crisis lines (113, 1813) and 112, and no energy advice. The agent's answer is screened again before it is sent.

## The knowledge base and the dataset

<p align="center"><img src="docs/img/knowledge-base.svg" alt="Domain experts defined a nested structure of locations, systems and hazards, challenges and sub-challenges, ending in 577 situations; ten measures were generated per situation, 5,770 in total, scored by two experts and three AI judges, and 5,405 passed validation" width="100%"></p>

A flat list of energy tips cannot cover the variety of dwellings, installations and habits in social housing. Domain experts therefore defined the structure first, from rooms, systems and hazards down to specific sub-challenges, ending in 577 situations. A language model drafted ten low-cost everyday measures for each situation, and every one of the 5,770 measures was then scored from 1 to 10 for feasibility and usefulness by two domain experts, with three AI judges from other providers as a second track. 5,405 measures passed the acceptance threshold. The scores travel with every record and rank what the assistant offers first.

The measures are published as the open **[MAI-Home Dataset](https://github.com/multivac2047/mai-home-dataset)**, under the same licence.

## What housing associations see

The portal at [maihometools.com](https://maihometools.com) is for staff of the participating housing associations, who sign in with an allowlisted work e-mail address. It shows where residents live at postcode-area level, what they ask about, what holds them back, which devices cause trouble, what they need and how stated needs compare with what the home actually has.

> The screenshots below come from a **demonstration build filled with invented residents**. No real participant data is shown. The portal's own "Demonstration data" banner is visible at the top.

<p align="center"><img src="docs/img/portal-overview-map.jpg" alt="Portal overview with headline figures, a map of postcode areas and what residents ask for" width="100%"></p>

<p align="center"><img src="docs/img/portal-what-we-see.jpg" alt="What holds residents back, devices causing trouble, sentiment, topic analysis and guardrail activity" width="100%"></p>

<p align="center"><img src="docs/img/portal-needs-and-gap.jpg" alt="Household needs, each with an example measure from the library, and stated versus revealed needs" width="100%"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/img/portal-voice-and-participation.jpg" alt="Topics residents raise and participation over time"></td>
    <td width="50%"><img src="docs/img/portal-groups.jpg" alt="Resident groups and where each differs from the rest"></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/img/portal-measures.jpg" alt="The measures library with feasibility and usefulness scores"></td>
    <td width="50%"><img src="docs/img/portal-method.jpg" alt="The method page with the disclosure rules in force"></td>
  </tr>
</table>

## Privacy by construction

<p align="center"><img src="docs/img/privacy-pipeline.svg" alt="Resident data passes one build pipeline and a disclosure gate before the portal API, which has no credential for the resident database, serves the dashboard" width="100%"></p>

Stored records are pseudonymised, and the portal never receives messages, voice notes, photos, names or Telegram identifiers. The build pipeline is the only component that can read resident data and write aggregates, so everything that crosses that line crosses in one reviewable file. The disclosure thresholds live in one module, and the portal API refuses to start if any of them has been loosened. The Method page prints the rules in force, so an association can see why a figure is withheld.

---

## Architecture

<p align="center"><img src="docs/img/architecture.svg" alt="Residents and association staff reach the server through Telegram and Cloudflare; a tunnel feeds the proxy, which routes to n8n or the portal; two internal networks keep resident data and aggregates apart; outbound calls go to TU/e Portkey, OpenAI for voice, Open-Meteo, ENTSO-E and the TU/e mail relay" width="100%"></p>

### In detail, every service

```mermaid
flowchart LR
  classDef res fill:#e3f1e8,stroke:#2f7a4f,color:#14232f
  classDef por fill:#e3edf6,stroke:#2c5f8a,color:#14232f
  classDef inf fill:#e1f0f0,stroke:#0f6e74,color:#14232f
  classDef ext fill:#f4f7f7,stroke:#9aa9b0,color:#14232f
  classDef db fill:#ffffff,stroke:#0f6e74,color:#14232f

  R["Resident<br/>Telegram app"]:::res
  S["Association staff<br/>web browser"]:::por
  TG["Telegram Bot API"]:::ext
  CF["Cloudflare<br/>DNS, TLS, HTTPS only<br/>bot host and portal host"]:::ext
  R --> TG --> CF
  S --> CF

  subgraph HOST["University server, one Docker Compose project"]
    direction LR
    subgraph EDGE["network edge"]
      CFD["cloudflared<br/>outbound tunnel"]:::inf
      PX["proxy, nginx :8080<br/>bot host /webhook/ to n8n<br/>portal host / to the web app<br/>portal host /api/ to portal-api<br/>anything else refused"]:::inf
    end
    subgraph APP["network app, internal"]
      N8N["n8n 2.6.3 :5678<br/>Telegram workflow, 148 nodes<br/>AI agent with 3 tools"]:::res
      RAILS["rails :8099<br/>NeMo guardrail<br/>/rails/decide<br/>/rails/screen-output"]:::res
      PG[("postgres 16<br/>maihome: n8n state<br/>maihome_data: residents")]:::db
      PGR["postgrest v14<br/>REST over maihome_data"]:::res
    end
    subgraph PORTAL["network portal, internal"]
      API["portal-api :8088<br/>FastAPI, sign-in<br/>disclosure gate"]:::por
      PDB[("portal-db, postgres 16<br/>portal_auth<br/>portal_agg")]:::db
    end
    ETL["etl, on demand<br/>steps S1 to S8"]:::inf
    JOBS["jobs, supercronic<br/>backups 02:00 and 14:00<br/>erasure queue every 5 min<br/>attack alert every 15 min<br/>backup e-mail Sunday 03:00"]:::inf
    WD["host watchdog, systemd<br/>checks every 5 min<br/>recovers and alerts"]:::inf
  end

  CF --> CFD --> PX
  PX -->|"/webhook/"| N8N
  PX -->|"/api/"| API
  N8N -->|"screen input and output"| RAILS
  N8N --> PG
  PGR --> PG
  API --> PDB
  ETL -->|"reads consented residents"| PG
  ETL -->|"writes aggregates only"| PDB
  JOBS --> PG
  JOBS --> PDB
  WD -.->|"health checks"| N8N
  WD -.->|"health checks"| API

  subgraph OUT["Outbound services"]
    PK["TU/e Portkey AI gateway<br/>OpenAI gpt-4o, EU data hosting<br/>Claude on AWS Bedrock EU<br/>chat, vision, content check"]:::ext
    OAI["OpenAI<br/>voice to text<br/>spoken replies"]:::ext
    ZIP["Zippopotam<br/>postcode area to place"]:::ext
    OM["Open-Meteo<br/>current weather"]:::ext
    EN["ENTSO-E<br/>day-ahead prices NL and BE"]:::ext
    SMTP["TU/e mail relay<br/>smtp.tue.nl :587"]:::ext
  end
  N8N --> PK & OAI & ZIP & OM & EN
  N8N -->|"replies"| TG
  API --> SMTP
  JOBS --> SMTP
  WD --> SMTP
```

### In detail, one message through the workflow

```mermaid
flowchart TD
  classDef step fill:#e1f0f0,stroke:#0f6e74,color:#14232f
  classDef safe fill:#e3edf6,stroke:#2c5f8a,color:#14232f
  classDef out fill:#e3f1e8,stroke:#2f7a4f,color:#14232f
  classDef tool fill:#f4f7f7,stroke:#9aa9b0,color:#14232f

  T["Telegram Trigger"]:::step --> SW{"message type"}:::step
  SW -->|"tap button"| CB["Questionnaire state machine<br/>language, consent, 17 questions<br/>single and multi select"]:::step
  SW -->|"text"| UT["Register user, save message"]:::step
  SW -->|"voice"| UV["Transcribe, register, save"]:::step
  SW -->|"photo"| UI["Register, save"]:::step
  UT & UV & UI --> RL{"rate limit"}:::safe
  RL -->|"exceeded"| RF["Polite refusal, logged"]:::safe
  RL -->|"ok, text or voice"| MOD["Content check via TU/e Portkey"]:::safe
  RL -->|"ok, photo"| AN["Analyse the image via TU/e Portkey<br/>photo kept encrypted for 14 days"]:::step
  AN --> MOD
  MOD --> FL{"flagged?"}:::safe
  FL -->|"self-harm"| CR["Crisis signpost<br/>113, 1813, 112, logged"]:::safe
  FL -->|"other harm"| RF
  FL -->|"clean text"| SC{"slash command?"}:::step
  SC -->|"yes"| CMD["/help /reset /language<br/>/withdraw /delete"]:::step
  SC -->|"no"| GR["Local guardrail, rails"]:::safe
  FL -->|"clean voice or photo"| GR
  GR -->|"refuse"| RR["Fixed reply in the<br/>resident's language, logged"]:::safe
  GR -->|"allow"| ST{"questionnaire done?"}:::step
  ST -->|"no"| CB
  ST -->|"yes"| CTX["17-answer profile<br/>place: weather and price"]:::step
  CTX --> AG["AI Agent<br/>gpt-4o via TU/e Portkey"]:::step
  MEM["Memory, last 50 messages"]:::tool -.-> AG
  KB["Tool: search energy advice<br/>ranked by usefulness, feasibility"]:::tool -.-> AG
  WX["Tool: local weather<br/>sub-workflow"]:::tool -.-> AG
  PR["Tool: live energy price<br/>sub-workflow"]:::tool -.-> AG
  AG --> SV["Save the reply"]:::step --> OS["Screen the reply, rails"]:::safe
  OS --> OUT["Send text and spoken audio"]:::out
```

### Tech stack

| Layer | Tool | Version |
|---|---|---|
| Conversation engine | [n8n](https://n8n.io), self-hosted | **2.6.3** |
| Workflow | single file, 148 nodes, bilingual | 1.0.0 |
| Language model | OpenAI gpt-4o through the TU/e Portkey AI gateway, hosted in the EU region, with Claude on AWS Bedrock (EU) as fallback | |
| Vision and content check | OpenAI gpt-4o through TU/e Portkey, EU data hosting | |
| Voice | OpenAI speech to text and text to speech | |
| Guardrail | [NeMo Guardrails](https://github.com/NVIDIA/NeMo-Guardrails), local, no cloud calls | 0.23.0 |
| Databases | [PostgreSQL](https://www.postgresql.org/) | **16** |
| Portal | FastAPI and React, served by nginx | |
| Context data | Open-Meteo weather, ENTSO-E day-ahead prices, Zippopotam postcode lookup | |
| Messaging | [Telegram Bot API](https://core.telegram.org/bots/api), webhook mode | |
| Edge | Cloudflare DNS, TLS and an outbound tunnel | |
| Mail | TU/e mail relay, STARTTLS on 587 | |
| Deployment | Docker Compose, images pinned by digest | v2 |

---

## Research and publications

MAI-Home is described and evaluated in two peer-reviewed papers.

1. Guerra-Santin, O. and Safaee, P. (2026). **Development of an AI-based tool for personalised recommendations for healthy homes.** In M. Mohammadi, L. van Buuren, C. Hammink, T. van Lieshout and DEEL Academy (eds.), *Book of Proceedings SHE2026, Living adaptations, housing and care innovation*. Zenodo. ISBN 978-90-386-6054-7. [doi.org/10.5281/zenodo.21373391](https://doi.org/10.5281/zenodo.21373391)
2. Guerra-Santin, O. and Safaee, P. (2026). **An AI tool for healthier, more energy-efficient social housing: personalised advice for residents, aggregated insight for housing associations.** EEDAL 2026, Energy Efficiency in Domestic Appliances and Lighting. Published and presented. [eedal2026.com](https://www.eedal2026.com/)

The EEDAL paper reports on seven pilots in the Netherlands and Belgium. 81 people answered a product-design questionnaire, and the most frequent topics in residents' conversations were thermostat and heating control, cooling and heat stress, appliance running costs, and ventilation, damp and mould.

```bibtex
@inproceedings{guerrasantin2026she,
  author    = {Guerra-Santin, Olivia and Safaee, Parsa},
  title     = {Development of an AI-based tool for personalised recommendations for healthy homes},
  booktitle = {Book of Proceedings SHE2026: Living adaptations, housing and care innovation},
  editor    = {Mohammadi, Masi and van Buuren, Leonie and Hammink, Coosje and van Lieshout, Toine},
  publisher = {Zenodo},
  year      = {2026},
  isbn      = {978-90-386-6054-7},
  doi       = {10.5281/zenodo.21373391}
}

@inproceedings{guerrasantin2026eedal,
  author    = {Guerra-Santin, Olivia and Safaee, Parsa},
  title     = {An AI tool for healthier, more energy-efficient social housing: personalised advice for residents, aggregated insight for housing associations},
  booktitle = {EEDAL 2026, Energy Efficiency in Domestic Appliances and Lighting},
  year      = {2026},
  url       = {https://www.eedal2026.com/}
}
```

---

## The MAI-HOME project

This repository is Work Package 6 of the MAI-HOME project.

MAI-HOME is a cross-border Interreg Flanders–Netherlands project that uses artificial intelligence (AI) and behavioural insights to combat energy poverty and reduce CO₂ emissions in homes. It is coordinated by the Open Universiteit and ran from 1 September 2023 to 31 August 2026, across Belgian Limburg, Dutch Limburg, Antwerp and North Brabant.

## Developer

**Ir. Parsa Safaee**, EngD candidate at Eindhoven University of Technology (TU/e), designed and built MAI-Home as part of research into AI-assisted sustainable and healthy living.

- LinkedIn: [linkedin.com/in/parsa-safaee-65132011b](https://www.linkedin.com/in/parsa-safaee-65132011b/)
- TU/e EngD profile: [tue.nl/studeren/studentenverhalen-engd/parsa-safaee](https://www.tue.nl/studeren/studentenverhalen-engd/parsa-safaee)
- E-mail: [safaee.pa@gmail.com](mailto:safaee.pa@gmail.com) · [p.safaee@tue.nl](mailto:p.safaee@tue.nl)

## Credits

Co-funded by **Interreg Vlaanderen-Nederland** (European Union), with research
and delivery partners across Belgium and the Netherlands: Open Universiteit,
Saamo, Calculus Groep and Van de Kreeke Leidingtechniek, working with the housing
associations Leef Goed, Tiwos, Wonen in Limburg, Wonen Zuid and Weller.

**Project partners**

<p>
  <img src="portal/apps/web/public/assets/logos/open-universiteit.png" alt="Open Universiteit" height="44">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/saamo.png" alt="Saamo" height="40">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/calculusgroep.png" alt="Calculus Groep" height="32">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/van-de-kreeke.png" alt="Van de Kreeke Leidingtechniek" height="36">
</p>

**Housing associations**

<p>
  <img src="portal/apps/web/public/assets/logos/leefgoed.png" alt="Leef Goed" height="48">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/tiwos.png" alt="Tiwos, Tilburgse Woonstichting" height="34">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/wonen-in-limburg.png" alt="Wonen in Limburg" height="50">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/wonen-zuid.png" alt="Wonen Zuid" height="38">
  &nbsp;&nbsp;
  <img src="portal/apps/web/public/assets/logos/weller.png" alt="Weller" height="50">
</p>

**Funded by**

<p>
  <a href="https://interregvlaned.eu/"><img src="portal/apps/web/public/assets/logos/interreg.png" alt="Interreg Vlaanderen-Nederland, co-funded by the European Union" height="48"></a>
</p>

---

## Quickstart

The full platform runs as one Docker Compose project in [`deploy/`](./deploy). The smaller original stack (Postgres, n8n, PostgREST) is still in [`compose/`](./compose).

```bash
git clone https://github.com/multivac2047/maihome.git
cd maihome/compose
cp .env.example .env            # fill in real values (see docs/DEPLOYMENT.md)
docker compose up -d
docker exec -i maihome-postgres psql -U maihome -d maihome_data < schema.sql
# Import workflow/MAI-Home_Telegram.json via the n8n UI and activate it
```

Full deployment procedure (SSL, Telegram webhook registration, backup system, token rotation) in [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md).

---

## Setup (full)

### Prerequisites

- Ubuntu 22.04 or 24.04 with Docker 24+ and Docker Compose v2+ ([`deploy/scripts/setup-host.sh`](./deploy/scripts/setup-host.sh) installs both)
- 2+ CPU cores, 4+ GB RAM, 50+ GB disk
- A hostname on Cloudflare for the tunnel, or a public hostname with TLS
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- An OpenAI-compatible endpoint for chat, vision and the content check (TU/e Portkey in the reference deployment), and an OpenAI key for voice
- An SMTP account for alerts and portal e-mail

### Steps

```bash
# 1. Clone
git clone https://github.com/multivac2047/maihome.git
cd maihome

# 2. Environment. Fill every key in compose/.env (inline comments explain each)
cp compose/.env.example compose/.env
nano compose/.env    # generate N8N_ENCRYPTION_KEY via `openssl rand -base64 32`

# 3. Boot the stack
cd compose && docker compose up -d
docker compose ps                       # verify postgres + n8n report (healthy)

# 4. Apply database schema
docker exec -i maihome-postgres psql -U maihome -d maihome_data < schema.sql

# 5. Import workflow via n8n UI
#    Import: workflow/MAI-Home_Telegram.json
#    Activate the workflow and note the auto-generated webhook UUID.

# 6. Register Telegram webhook
curl "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook?url=https://your-host/webhook/<n8n-uuid>/webhook"

# 7. Install the automated backup system (see docs/DEPLOYMENT.md for detail)
chmod +x scripts/backup_db.sh
crontab -e
#   add: 0 2,14 * * * /path/to/maihome/scripts/backup_db.sh >> /path/to/maihome/logs/backup/cron.log 2>&1

# 8. Run the restore drill (scripts/RESTORE_DRILL.md) to prove backups actually restore.
```

Moving a running installation to a new server takes two commands from the old server, `deploy/scripts/migrate.sh prepare` and `deploy/scripts/migrate.sh go`. Both check every requirement first and roll back on failure.

---

## Project layout

```
maihome/
├── README.md, LICENSE (MIT), CHANGELOG.md, VERSION (1.0.0)
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md, SECURITY.md, CITATION.cff, TEST_LOG.md
├── workflow/MAI-Home_Telegram.json   # the 148-node n8n workflow, credentials by name only
├── compose/                          # original single-host stack: postgres, n8n, postgrest, schema.sql
├── deploy/                           # the full platform as one Docker Compose project
│   ├── compose.yaml                  # 11 services, pinned images, health checks, internal networks
│   ├── proxy/  python/  jobs/  cloudflared/
│   └── scripts/                      # setup-host, backup, restore, migrate, status, watchdog install
├── portal/
│   ├── apps/web/                     # React portal for housing associations
│   ├── apps/api/                     # FastAPI service with sign-in and the disclosure gate
│   ├── apps/rails/                   # NeMo guardrail service
│   ├── guardrails/                   # rails, intents and fixed replies
│   ├── etl/                          # the S1 to S8 build from answers to aggregates
│   ├── packages/privacy/             # disclosure thresholds, rounding, suppression
│   ├── db/                           # portal schema, roles and grants
│   └── tests/                        # API, ETL, guardrail, privacy and end-to-end tests
├── scripts/                          # backups, alerts, watchdog, erasure, energy prices, mail
├── migrations/                       # database migrations for the resident database
└── docs/                             # architecture, deployment, decisions, privacy notice, images
```

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Bot doesn't reply at all | Workflow deactivated OR webhook not registered | `docker compose ps` shows n8n `(healthy)`; `curl .../getWebhookInfo` confirms the URL |
| Anything at all | Run the one-command health check | `deploy/scripts/status.sh` |
| New user never gets language prompt | `Get User from API` returning 0 rows (very old workflow) | Node should be the UPSERT+SELECT CTE, see `docs/SQL_REFERENCE.md` |
| Language button click does nothing | `Present Consent Form` expression has raw newlines inside `"..."` JS strings | Must use backticks (template literals), ADR-006 |
| AI only replies in advisor mode | `systemMessage` or `Input Regulator2` too directive | Rebalance, ADR-009 |
| Voice / image is blocked for consented user | `Save User Message` INSERT w/o RETURNING leaves downstream `$json` empty | Wrap as CTE returning user state, ADR-007 |
| Backup script fails | See `logs/backup/` and the failure e-mail in the alerts inbox | Check `docker exec maihome-postgres pg_isready` |

---

## Documentation

| File | Purpose |
|---|---|
| [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) | System and workflow diagrams, data-flow tables |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Production deploy, backup strategy, token rotation, SSL renewal |
| [`docs/DECISIONS.md`](./docs/DECISIONS.md) | Architectural Decision Records (ADRs), every big design choice explained |
| [`docs/SQL_REFERENCE.md`](./docs/SQL_REFERENCE.md) | Annotated Postgres queries from every workflow node |
| [`CHANGELOG.md`](./CHANGELOG.md) | Version history |
| [`docs/PRIVACY_NOTICE.md`](./docs/PRIVACY_NOTICE.md) | The notice participants receive, in English and Dutch |
| [`scripts/RESTORE_DRILL.md`](./scripts/RESTORE_DRILL.md) | Backup verification and restore drill |
| [`portal/README.md`](./portal/README.md) | The housing-association portal, disclosure controls, ETL, architecture |

**Not in this repository.** The GDPR governance pack (the Data Protection
Impact Assessment, the Record of Processing Activities and the go-live
checklist) is maintained privately by the controller and is available to
researchers, partners and supervisory authorities on request. Those documents
assess a live system that holds real participants' data, and parts of them
describe controls that are still being strengthened; publishing that detail
while the study is running would not serve the participants it is meant to
protect. Other documents in this repository refer to them by name, and those
references are deliberate rather than broken links.

---

## Contributing

See [`CONTRIBUTING.md`](./CONTRIBUTING.md). Everyone taking part is expected to follow the [Code of Conduct](./CODE_OF_CONDUCT.md).

Security issues: email **p.safaee@tue.nl** and do **not** open a public issue. See [`SECURITY.md`](./SECURITY.md).

---

## License

**MIT**, see [`LICENSE`](./LICENSE).

This is fully open source and deliberately permissive. You may use, copy, modify,
merge, publish, distribute, sublicense and sell this software, **including for
commercial purposes**, in closed-source products, with no royalty and no
obligation to publish your changes. The only requirement is that the copyright
notice and the licence text travel with it.

If you build on this for academic work, please cite the papers under [Research and publications](#research-and-publications). GitHub's **Cite this repository** button gives the citation for the software itself, from [`CITATION.cff`](./CITATION.cff).

---

## Disclaimer

MAI-Home is a research prototype. It is provided as is, without warranty of any kind, express or implied.

You use, reproduce, modify and distribute this work entirely at your own risk. All risk of damage or loss that arises from it lies with you, the user. The developer, Eindhoven University of Technology (TU/e), the Open Universiteit, the project partners and the funders accept no responsibility or liability for any use, reproduction, modification or distribution of this work, or for its results. That includes the energy and comfort advice it gives, content generated by AI models, service interruptions, data loss, security incidents and any direct or indirect damage.

Anyone who deploys or adapts MAI-Home is solely responsible for that deployment. This covers compliance with the GDPR and other privacy law, ethics approval for research with people, the terms of the AI and messaging services they connect, and the security of their servers.

Nothing in this repository is professional, financial, medical or legal advice.

The binding terms are those of the MIT licence in [`LICENSE`](./LICENSE). This section explains them and does not replace them.
