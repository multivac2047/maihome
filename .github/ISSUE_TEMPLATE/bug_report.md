---
name: Bug report
about: Something isn't working as expected
title: '[BUG] '
labels: bug
assignees: ''
---

## What happened

A clear, concise description of the bug.

## Expected behaviour

What you thought would happen.

## Steps to reproduce

1. Message sent: `<exact text or "pressed button X">`
2. ...
3. ...

## Environment

- MAI-Home version: [e.g. 0.4.0-alpha — see `VERSION`]
- n8n version: [e.g. 2.6.3]
- Deployment: [local dev / SURFResearchCloud / other]

## n8n execution ID (if known)

`<id>` — findable via `SELECT id, status, "startedAt" FROM execution_entity WHERE "workflowId" = 'sPM7wqdD5XfGZN7q' ORDER BY id DESC LIMIT 5;`

## Logs / screenshots

Paste relevant n8n execution output, Telegram screenshots, or DB query results. Redact PII.

## Additional context

Anything else we should know.
