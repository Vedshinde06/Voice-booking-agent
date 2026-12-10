# CLAUDE.md

## Project Layout
FastAPI + LangGraph booking backend (`/app`), React UI (`/frontend`), LiveKit voice worker (`/voice`).
Production: backend on Render, database on Neon, voice worker on LiveKit Cloud, UI on Vercel.
Deploy settings live in those platform dashboards — not in code.

## Secrets
Never read, print, copy, or log `.env`, `.env.*`, `voice/.env`, `.env.prod.local`, `*.local` files, or any secret value.
Refer to variables by name only (e.g. `DATABASE_URL`).
Never run commands that dump env vars or container config: `Get-ChildItem Env:`, `printenv`, `set`, `docker inspect`.
Never put real secret values in files, reports, or commit messages.

## PowerShell
Never define a function or variable whose name collides with a built-in alias (`h`, `r`, `ls`, `cat`, `curl`, `sort`, …).
Prefer a short Python script for hashing, parsing, and file work.

## Tests
Backend: `.\.venv\Scripts\python -m pytest tests -q`
Voice: `voice\.venv\Scripts\python -m pytest voice/tests -q`
Tests must only use the local `_test` database; never run against a remote host.
Never run tests against the dev or prod database.

## Task Reports
After each task provide:
- Files changed
- Full pytest summary lines with exit codes
- Dev DB row counts before and after (when the DB is involved)

Never label a failure "pre-existing" without proof: exact error plus the commit that introduced it.
Never edit a test to match code behavior without explicitly stating so and explaining why.

## Workflow
Work in small steps: one focused change per task.
