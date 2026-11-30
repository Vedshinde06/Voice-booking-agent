# AGENTS.md

## How We Work
- I direct the build step by step. Do exactly what I ask in each step. Nothing more.
- Do not add features, files, dependencies, or refactors I didn't ask for. If you think something is needed, suggest it in one line and wait.
- If my instruction is ambiguous or conflicts with good practice, say so briefly and ask before proceeding.
- Never rewrite working code unprompted. Make the smallest change that solves the task.
- After each step, give a 2-3 line summary: what changed, which files, how to verify.

## Code Quality
- Keep it simple and readable. Prefer boring, standard solutions over clever ones.
- Small functions, one responsibility each. Clear names. No dead code, no commented-out code.
- Type hints (Python) / strict types (TypeScript) everywhere.
- Comments explain *why*, not *what*.
- No hardcoded secrets, URLs, or magic values. Use env vars and a single config module.
- Handle errors explicitly. No bare `except`, no silent failures. Return meaningful error messages.
- Validate all external input (request bodies, env vars, LLM outputs) with Pydantic/Zod.
- Log with the `logging` module (structured where possible). No stray `print`.

## Project Structure
- Separate layers: `api/` (routes) → `services/` (business logic) → `core/` (config, clients, utils). Routes stay thin.
- Keep AI/LLM logic isolated (e.g. `services/llm/`, `agents/`) so it can be swapped or tested without the API layer.
- Prompts live in their own files/module, not inline in logic.
- Tests mirror the source structure under `tests/`.

## Backend Defaults (override per project)
- Python 3.11+, FastAPI, Pydantic v2, async where it matters.
- Dependency management with `uv` or `pip` + pinned `requirements.txt`.
- Tests with `pytest`. Lint/format with `ruff`.
- Dockerfile for anything deployable. `.env.example` always up to date; `.env` never committed.

## AI/LLM Rules
- Wrap every LLM call with timeout, retry, and error handling.
- Use structured outputs (schemas) instead of parsing free text.
- Never trust model output. Validate before using it.
- Keep model name, temperature, and limits in config.
- For RAG/agents: keep retrieval, prompting, and orchestration as separate, testable pieces.

## Testing & Verification
- Add tests for core logic and every endpoint as we build them, not at the end.
- Run tests and the linter before saying a step is done. Report real results; never claim something works without running it.
- If something fails, show the actual error and fix the root cause.

## Git
- One logical change per commit. Conventional commits (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`).
- Don't commit unless I ask.

## Documentation
- `README.md` must cover: what it does, architecture (short diagram or bullets), setup, env vars, how to run, how to test, and live demo link when deployed.
- Keep it accurate. Update docs only when I ask or when a step changes setup/usage.

## Don'ts
- Don't install packages without telling me why.
- Don't delete or overwrite files without confirmation.
- Don't invent APIs, library functions, or config options. If unsure, check the docs or say so.
- Don't over-engineer. No premature abstractions, no unnecessary patterns.