# Contributing to MAI-Home

Thank you for your interest in improving MAI-Home. This project is a research prototype at TU/e — contributions from developers, researchers, translators, and subject-matter experts are welcome.

## How to contribute

### 🐛 Report a bug

Open a GitHub issue using the **Bug report** template. Include:
- What you expected to happen.
- What actually happened.
- Steps to reproduce (ideally: message text, button clicked, exact time).
- n8n execution ID if you can see it.

### ✨ Propose a feature

Open a GitHub issue using the **Feature request** template. Describe the use case before the implementation — we want to understand the "why" first.

### 🔧 Submit a pull request

1. Fork the repo, create a branch from `main` (e.g. `fix/voice-gate`, `feat/mood-survey`).
2. Make your changes. Keep commits small and focused.
3. Run the local CI checks (`docker compose config`, markdown lint if set up).
4. Open a PR using the template. Link it to any relevant issue.
5. A maintainer will review within 1–2 weeks during the research term.

### 📝 Translations

Dutch and English are the primary languages. Other translations are welcome — add a `docs/README.<lang>.md` or `questions/<lang>.sql` file and PR it.

### 🗣️ Non-code contributions

- **Question content review** — a researcher or practitioner reviewing the 31 question texts for scientific validity.
- **Ethics review feedback** — improvements to the consent flow, data processors list, or withdrawal mechanism.
- **UX feedback** — a session of user-testing with written notes.

## Development setup

See [`README.md`](./README.md#setup) for the full boot procedure.

Quick dev loop:

```bash
# 1. Edit docker-compose.yml / schema.sql / docs
# 2. Apply
cd compose && docker compose up -d
# 3. Edit the n8n workflow via the UI or REST API
# 4. Export the workflow JSON back to the project root so git tracks it
```

## Commit style

Conventional commits (not strict): `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`. A short scope in parens is appreciated: `fix(guardrail): restore state after moderation`.

## Questions

Email **p.safaee@tue.nl** or open an issue.
