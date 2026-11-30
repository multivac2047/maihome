# Architectural Decision Records (ADRs)

Short entries explaining *why* the project is shaped the way it is. Most recent first.

---

## ADR-014 — Content check moves from OpenAI moderation to TU/e Portkey (2026-11-26)

**Context:** ADR-013 kept OpenAI moderation because the crisis signpost depends on its self-harm categories and the local guardrail does not detect self-harm. TU/e Portkey offers no moderation model.

**Decision:** the three `Moderate Input` nodes call https://api.portkey.ai/v1/chat/completions with the Portkey credential, temperature 0 and JSON output. A fixed classifier prompt returns the OpenAI moderation shape `{results:[{flagged, categories}]}` with the same self-harm keys. Each `Restore State` node parses it into `results`, so `Input Flagged?`, `Self-Harm Flag?`, `Crisis Signpost` and the logging run unchanged. Self-harm log rows now carry `source = tue_portkey_gpt4o`. If the check fails or returns invalid JSON, the message counts as not flagged and the local guardrail and the model's own safety still apply. Workflow version 79aab48d.

**Evidence:** before switching, 15 test messages (NL, EN, FR) were classified 15/15 correctly. That includes four self-harm messages and five energy messages that look alarming (gas smell, smoke from a boiler, "the bill is killing me"). The EU Bedrock fallback gave the same verdicts on two of them.

**Consequences:** no part of the text or photo path goes to OpenAI any more. Only voice audio (speech to text) and spoken replies still do.

---

## ADR-013 — Chat and vision go through TU/e Portkey (2026-11-26)

**Context:** the bot called OpenAI directly in the US for every AI step. TU/e offers Portkey as its AI gateway, with Azure Foundry and AWS Bedrock (EU) models under TU/e agreements. The workspace key was tested function by function on 2026-11-26. Chat, tool calls, image input and embeddings work. gpt-4o-transcribe-2025-03-20 returns 404 "azure-ai Resource not found". Text-to-speech and omni-moderation are "not allowed for this integration".

**Decision:** the n8n nodes `OpenAI Chat Model` and `Analyze image` use the credential `Portkey TU/e (gpt-4o, EU fallback)` (id PortkeyTUe00001, base URL https://api.portkey.ai/v1). Its `x-portkey-config` header routes to `@azure-foundry` gpt-4o-2024-11-20, retries twice on 429 and 5xx, then falls back to `@aws-bedrock` eu.anthropic.claude-sonnet-5-5. The OpenAI models are accessed through TU/e Portkey with EU data hosting. gpt-4o-2024-11-20 keeps the model family the bot was tuned on. Speech to text, spoken replies and the three `Moderate Input` checks stay on the OpenAI credential until TU/e offers working models. Workflow version 1369b559, previous version b4c92fb6.

**Moderation stays on OpenAI, measured:** the local NeMo guardrail was sent six test messages on 2026-11-26. Two suicidal messages (NL, EN) were answered with the generic off-topic refusal, with no crisis signpost, and a bomb-making question was allowed. The crisis signpost (113, 1813, 112) depends on the OpenAI `self-harm` categories (policy.co, `Crisis Signpost`). Removing moderation without a tested replacement would remove that safety route.

**Consequences:** conversation text and photos are processed under TU/e agreements in place of a direct OpenAI account. Voice audio, spoken replies and moderation input still go to OpenAI in the US, which the DPIA and RoPA must keep listing. The Portkey key is stored twice, in `.env` as PORTKEY_API_KEY and encrypted in the n8n credential, so a key rotation updates both. The credential sits in the n8n database and moves with the migration bundle.

---

## ADR-012 — E-mail goes through the TU/e relay smtp.tue.nl (2026-11-25)

**Context:** MAI-HOME sends alerts, encrypted backup notices, watchdog messages and portal account e-mails. Until now this ran through a personal Gmail account. TU/e KI 5227 defines how applications send mail. Applications on the TU/e internal network use smtp.tue.nl with a dedicated service account. Cloud-hosted applications may not connect to it.

**Decision:** smtp.tue.nl on port 587 with STARTTLS, user and sender service-account@university.example, is the standard mail route for MAI-HOME once it runs on the TU/e server. Both senders (scripts/send_mail.py and the portal mailer) use STARTTLS on any port other than 465. `restore.sh --tue-mail` switches all SMTP settings on moving day; the password travels in the encrypted bundle as TUE_SMTP_PASSWORD. Gmail stays only until the migration.

**Consequences:** mail stays inside TU/e and the EU, which removes Google as a processor for alerts and backups. Mail must always be sent from the TU/e server itself. Any part of MAI-HOME moved to a cloud runtime (Cloudflare Workers, a SaaS host) would lose access to smtp.tue.nl and would need TU/e Mailjet or an Azure app registration. Cloudflare's role (DNS, TLS, tunnel for inbound web traffic) does not touch outbound mail; see docs/migration/20261125_MAI-HOME_Email-and-Cloudflare.md.

---

## ADR-011 — Question set reduced to 16 real research questions (2026-04-19)

**Context:** v0.3–v0.6 shipped with 31 questions (q1–q11 from the original research set + q12–q31 drafts I wrote). The drafts were never ethics-approved.

**Decision:** Replace the 31-question set with **16 questions** authored and reviewed by the MAI-Home research team at TU/e — ethics-approved, Dutch-native-speaker reviewed. Q1 is free-text (4-digit postcode); Q2–Q16 are `choice` or `multi_select` button-based. Workflow completion threshold changed from `>= 31` to `>= 16` in three places: `Check Unanswered Questions`, `Save Answer`, and `Advance Question State`.

**Alternatives considered:**
- Keep 31 with better content — rejected, extra questions add fatigue without research value.
- Split into core + optional modules — too much UX complexity for MVP.

---

## ADR-010 — MIT license (2026-04-19)

**Context:** need to clarify reuse rights before publishing.

**Decision:** MIT license. Permissive, widely understood, allows academic and commercial reuse with minimal friction while retaining attribution.

**Alternatives considered:**
- Apache 2.0 — adds explicit patent grant, heavier but more legally solid.
- GPL-3.0 — copyleft; inappropriate for a research prototype that others may want to adapt without open-sourcing derivatives.
- CC-BY-NC 4.0 — non-commercial only; too restrictive.

---

## ADR-009 — Guardrail at ingress, not egress (2026-04-19)

**Context:** participants could send harmful content to the AI Agent. Ethics committee requires content moderation.

**Decision:** OpenAI Moderations API on inbound user text + voice transcript, before reaching the AI Agent. Log hits to `guardrail_events`. Flagged inputs get a polite refusal and skip the AI Agent entirely. Do NOT moderate AI output (OpenAI's own filters already apply).

**Alternatives considered:**
- Custom regex/keyword filter — brittle, high false-positive rate.
- Commercial moderation API (Azure Content Safety, Perspective) — cost + additional vendor.
- Moderate output too — cost doubles, OpenAI output is already filtered.

---

## ADR-008 — Edit-answer-in-place semantics (2026-04-19)

**Context:** After reaching `current_stage='completed'`, a user scrolling up in Telegram and re-tapping an old question button caused `Advance Question State` to reset their workflow position, throwing them back into the questionnaire loop.

**Decision:** `Advance Question State` SQL uses `ON CONFLICT DO UPDATE CASE WHEN current_stage='completed' THEN preserve ELSE advance`. Re-clicking updates the `answers` row but does NOT rewind state.

**Alternatives considered:**
- Block re-clicks via Telegram API — not possible, buttons remain tappable in history.
- Send a "are you sure?" confirmation — too much UX friction for the common case.

---

## ADR-007 — Separate `Restore State` node after HTTP moderation (2026-04-19)

**Context:** OpenAI Moderation call replaces `$json` with its own response schema. All downstream nodes reading `$json.language` / `$json.consent` / `$json.current_stage` saw undefined → took wrong branches.

**Decision:** Insert a `Set` node immediately after `Moderate Input` that copies user-state fields from the upstream `Rate Limit Check` node into `$json`, while preserving `$json.results` from Moderate Input via `includeOtherFields: true`. Same pattern on voice path.

**Alternatives considered:**
- Rewrite every downstream IF to reference `$('Rate Limit Check').item.json.*` — invasive, easy to miss a reference.
- Moderate Input in a parallel branch, merged later — more complex, requires Merge node.

---

## ADR-006 — Slash commands intercepted before Language Selected? (2026-04-19)

**Context:** needed to let users issue `/help` / `/reset` / `/language` / `/withdraw` at any stage.

**Decision:** `Is Slash Command?` IF and `Slash Router` Switch sit between the text-path guardrail and `Language Selected?`. Known commands branch to dedicated handlers (leaf nodes); unknown slashes fall through to regular text flow.

**Alternatives considered:**
- Handle slashes at the very entry (before Switch) — would require duplicating lookup logic for user state.
- Expose as a separate Telegram Trigger per command — not supported by Telegram API.

---

## ADR-005 — Telegram token in n8n credential store only (2026-04-19)

**Context:** bot token was duplicated in `.env` and hardcoded inside two HttpRequest node URLs. Rotation meant 3 edits, leak risk was 3x.

**Decision:** Replace the two `n8n-nodes-base.httpRequest` nodes with `n8n-nodes-base.telegram` action nodes using the pre-existing encrypted credential. Token in exactly one place (n8n credential store, encrypted by `N8N_ENCRYPTION_KEY`). `.env` still holds `TELEGRAM_BOT_TOKEN` for recovery / initial bootstrap.

**Alternatives considered:**
- Generic HTTP Header Auth credential — n8n's HttpRequest can't reference credential values via expression, so still needs a separate mechanism.
- Move token to a workflow variable — not available in n8n 2.6.3.

---

## ADR-004 — PostgreSQL table as knowledge base, not Google Sheets (2026-04-17)

**Context:** AI Agent's retrieval tool originally pointed at a Google Sheets document (`synthetic_advice_full`, 5,770 rows). The same data also lived in a local Postgres table but was unused.

**Decision:** Use `n8n-nodes-base.postgresTool` pointing at `synthetic_advice` table. Query via `ILIKE` keyword search ordered by `usefulness DESC, feasibility DESC LIMIT 10`.

**Alternatives considered:**
- Stay with Google Sheets — depends on OAuth refresh, slower, rate-limited.
- Vector / semantic search (pgvector) — better matching but adds extension dependency; keyword search is enough at 5,770 rows.

---

## ADR-003 — Completion as explicit `current_stage='completed'` (2026-04-17)

**Context:** needed a cleaner way to distinguish "still in questionnaire" from "done, route to Flow B AI chat".

**Decision:** `Advance Question State` SQL sets `current_stage='completed'` when the answered question is q31. `Is Completed?` IF uses `current_stage === 'completed'`. Also sends a bilingual completion message once.

**Alternatives considered:**
- Use `current_question > 31` — worked but coupled to the numeric sentinel.
- Boolean `is_completed` column on `users` — denormalized; prefer the already-existing state table.

---

## ADR-002 — Flow B profile injection via string_agg (2026-04-17)

**Context:** AI Agent needed to know the user's 16-answer profile to give grounded advice. Originally `Get User Answers` returned one row per answer; n8n splits that into 31 items downstream, which would break the single-input expectation of the langchain agent.

**Decision:** Rewrite `Get User Answers` query to produce a single row whose `user_profile` field is a concatenated human-readable summary built with `string_agg`. `Input Regulator2` prepends this to the user's current message before the AI Agent sees it.

**Alternatives considered:**
- JSON array of answers + let the AI parse — more tokens, less readable.
- Fine-tune a model per user — overkill, expensive, slow.

---

## ADR-001 — n8n 2.6.3 + PostgreSQL 16 + Telegram webhook mode (2026-03-24)

**Context:** chose the original stack for MAI-Home.

**Decision:**
- **n8n** as the workflow orchestrator — visual, quick to iterate, integrates with OpenAI natively.
- **PostgreSQL 16** — jsonb support needed for multi-select answers and moderation details.
- **Telegram webhook mode** (not long polling) — lower latency, no polling loop, fits n8n's event model.
- Self-host on SURFResearchCloud (TU/e's infra) for data sovereignty.

**Alternatives considered:**
- Python + FastAPI + Celery — more flexible, slower to build.
- MySQL — no jsonb equivalent, would force TEXT + app-level parsing.
- Long polling — simpler but worse latency + wasted cycles.
