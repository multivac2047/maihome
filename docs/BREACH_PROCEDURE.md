# MAI-Home — Personal-Data Breach Response Procedure

> **Status: DRAFT — to be approved by TU/e Privacy Office.**
> GDPR Arts. 33 & 34 require notification to the Autoriteit Persoonsgegevens (AP)
> within **72 hours** of becoming aware of a personal-data breach that is likely
> to result in a risk to the rights and freedoms of natural persons. If the risk
> is *high*, affected participants must also be notified directly.

---

## 1. Definitions

**Personal-data breach** — any breach of security leading to the accidental or
unlawful destruction, loss, alteration, unauthorised disclosure of, or access
to, personal data transmitted, stored or otherwise processed.

In the MAI-Home context, examples include:

| Example | Severity hint |
|---|---|
| Database backup file uploaded to a public bucket | High |
| Telegram bot token leaked publicly (allows reading any participant chat) | High |
| Server compromised; attacker has shell access | High |
| Single workflow log line with one participant's full message text leaks | Medium |
| A research collaborator is given read access who shouldn't have been | Medium |
| n8n credential store decrypted with wrong key (data unreadable but exposure occurred) | Low–Medium |
| Lost VM with encrypted disk (key intact) | Low |
| Phishing attempt against the researcher that did NOT succeed | Not a breach — log as security event only |

---

## 2. Roles

| Role | Who | What they do |
|---|---|---|
| **Discoverer** | Anyone | Reports as soon as they spot anything |
| **Incident Lead** | Parsa Safaee | Coordinates response, owns the 72-hour timer |
| **Controller representative** | TU/e Privacy Office | Files AP notification if required |
| **DPO** | TU/e DPO (`privacy@tue.nl`) | Advises throughout |
| **Technical lead** | Parsa Safaee | Containment + forensics on the VM |

---

## 3. The 72-hour clock

The clock starts the moment the Incident Lead becomes aware that the event
**is likely** a personal-data breach — not when investigation begins. Awareness
includes credible reports from external parties, monitoring alerts, or self-discovery.

If full information is not available within 72 hours, GDPR allows notification
in **phases** — file what you know on time, then update.

---

## 4. Response steps

### Step 0 — Within minutes of awareness

1. Open a new entry in `logs/incidents/YYYY-MM-DD-<slug>.md` with:
   - Time of awareness
   - How it was discovered
   - First-cut description
2. Notify Incident Lead via the fastest reliable channel.

### Step 1 — Contain (within 1 hour)

Goal: stop the bleeding without destroying evidence.

| Action | Command / where |
|---|---|
| Rotate the relevant secret (bot token, DB password, API key) | Update `compose/.env`, restart affected container |
| Revoke leaked tokens at the source | Telegram (`/revoke`), OpenAI dashboard, SendGrid dashboard |
| If VM is compromised: isolate from network | `sudo ufw deny outgoing` then `sudo ufw deny incoming` (NB: this also blocks your SSH — coordinate with SURF first) |
| Take a forensic snapshot of the affected service before cleanup | `docker commit <container> incident-YYYYMMDD` + `pg_dump` |
| Pause the bot from accepting new traffic | Telegram: `setWebhook` to empty URL via Bot API |

### Step 2 — Assess (within 24 hours)

Answer in writing in the incident log:

- [ ] **What** data categories are involved? (general / special-category Art. 9)
- [ ] **How many** data subjects are affected? (exact count if possible, range otherwise)
- [ ] **What** kind of breach? (confidentiality / integrity / availability)
- [ ] **What harm** is likely? (reputational, financial, discriminatory, distress, identity theft)
- [ ] **Is it likely to result in a risk** to data subjects?
- [ ] **Is it likely to result in a HIGH risk?** (drives whether participants must be told directly)

### Step 3 — Notify the AP (within 72 hours, if risk likely)

If the answer to "likely to result in risk" is **yes** or **unclear**, notify.

- Mechanism: `https://datalekken.autoriteitpersoonsgegevens.nl` (online form)
- Filed by: TU/e Privacy Office (via Incident Lead)
- Content required:
  1. Nature of the breach (data categories, number of subjects, number of records)
  2. Name + contact of the DPO / responsible
  3. Likely consequences
  4. Measures taken / proposed to address it
  5. Measures to mitigate adverse effects

### Step 4 — Notify participants (without undue delay, if HIGH risk)

If the breach is **likely to result in a HIGH risk** to participants:

- Channel: Telegram message to affected `chat_id`s (we have it in `users.chat_id`)
- Wording: clear, plain language, NL + EN
- Content:
  1. Nature of breach
  2. Likely consequences for them
  3. Measures taken
  4. Contact for questions (`p.safaee@tue.nl`)
  5. Where to lodge a complaint (`autoriteitpersoonsgegevens.nl`)

Telegram message template (NL + EN) lives in `docs/templates/breach_notification.md`. *(To be added.)*

### Step 5 — Remediate (within 30 days)

- Root-cause analysis written in the incident log
- Long-term fix designed + implemented
- Lessons recorded in `docs/DECISIONS.md`
- This procedure updated if a gap was found

---

## 5. Decision tree

```
Event discovered
    ↓
Is personal data involved?
    NO → security event, log + close
    YES ↓
Is data confidentiality / integrity / availability compromised?
    NO → near-miss, log + close
    YES ↓
Could this cause any risk to participants?
    NO → log; AP notification NOT required; document the reasoning
    YES ↓
→ Start 72-hour clock
→ Notify AP
    ↓
Is the risk HIGH?
    NO → AP only
    YES → AP + notify each affected participant directly
```

---

## 6. Pre-breach hygiene (do these now)

| Action | Status |
|---|---|
| Researcher knows AP notification URL & DPO email | ✅ documented above |
| Bot-token rotation procedure rehearsed | ⬜ pending — see SECURITY.md |
| Backup decryption tested on a clean machine | ⬜ pending — see snapshot plan |
| Participant Telegram chat_ids retrievable from DB | ✅ `SELECT chat_id FROM users WHERE consent = true` |
| Incident-log folder exists | ⬜ create `logs/incidents/.gitkeep` |

---

## 7. Templates

### 7.1 Incident log opening

```
# Incident YYYY-MM-DD — <short title>

- Discovered: <UTC timestamp> by <who>
- How: <link / monitoring alert / report>
- 72h deadline: <UTC timestamp>
- Lead: Parsa Safaee
- DPO informed: <yes / no — when>

## Timeline

- HH:MM — discovery
- HH:MM — containment action
- ...

## Assessment

- Data categories:
- Subjects affected:
- Risk to subjects:

## Decision

- AP notify: yes / no — reason
- Participants notify: yes / no — reason

## Root cause

## Remediation

## Lessons / process changes
```

---

## Document control

| Field | Value |
|---|---|
| Version | 0.1 (draft) |
| Created | 2026-06-01 |
| Owner | Parsa Safaee (Incident Lead) |
| Review | Annual or after any incident |
