# OnCall

The AI front desk that picks up every call.

Live demo: [voice-booking-agent-azure.vercel.app](https://voice-booking-agent-azure.vercel.app)

The provider portal asks for a passcode. The passcode is shown on the login screen. It is a public demo passcode and protects no real data.

## What it does

A caller gives their name and phone number. The agent reads the doctors to them, checks availability for the chosen doctor and date, offers slots, and books one. The booking is saved as `pending`. It stays pending until the doctor approves or declines it in the provider portal.

The same agent works by voice (a browser call through LiveKit) and by text chat.

## Architecture

```mermaid
flowchart LR
    caller["Caller (browser)"] -->|audio| lk["LiveKit Cloud"]
    lk --> worker["Voice worker (voice/)"]
    worker -->|"STT: Deepgram nova-3<br/>TTS: Inworld<br/>(via LiveKit Inference)"| lk
    worker -->|"POST /agent/chat<br/>channel=voice"| api["FastAPI + LangGraph agent (app/)"]
    chat["Chat UI (frontend/)"] -->|"POST /agent/chat<br/>channel=text"| api
    api -->|"primary"| nim["NVIDIA NIM"]
    api -.->|"fallback on 429, 5xx,<br/>timeout, connection error"| groq["Groq"]
    api --> db[("Postgres<br/>bookings + LangGraph checkpoints")]
    portal["Provider portal (frontend/)"] -->|"passcode-gated proxy<br/>(Vercel function)"| api
```

The voice worker has no LLM of its own. It overrides the LiveKit `llm_node`, sends the caller's transcribed text to the backend, and speaks the reply. All conversation logic lives in the backend, so voice and chat run the same graph.

The LangGraph graph is one `chat_node` (LLM with tools bound, parallel tool calls off) looping with a `ToolNode`, capped at 6 tool calls per user turn (`app/agents/graph.py`). The five tools are in `app/tools/booking_tools.py`:

| Tool | What it does |
|---|---|
| `register_user` | Validates name and a 10-digit phone, looks up or creates the user |
| `list_providers` | Lists active doctors and their service |
| `check_availability` | Parses the date text and returns open slots for a doctor |
| `propose_booking` | Records the slot the user picked and returns a recap |
| `confirm_booking` | Creates the appointment (status `pending`) |

Production: backend on Render, Postgres on Neon, voice worker on LiveKit Cloud, UI on Vercel.

## Engineering decisions

**The LLM cannot confirm a booking on its own.** `confirm_booking` refuses unless `propose_booking` ran on an earlier turn (`proposed_at_turn > 0` and `turn_count > proposed_at_turn`) and the caller's latest message is a plain affirmation (`is_affirmation` in `app/utils/consent.py`). Both checks are in code in `app/tools/booking_tools.py`. Tests: `tests/test_confirm_guard.py`.

**Doctor-name hallucination guard.** Every text reply is scanned for "Dr. Name" patterns and checked against the doctor list from the database. If a name is invented, the whole reply is replaced with a fallback that lists the real doctors. If the doctor list cannot be loaded, the guard fails open. `_validate_and_fix_response` in `app/agents/graph.py`, `app/services/doctor_cache.py`. Tests: `tests/test_doctor_guard.py`.

**One agent, separate rules per channel.** Requests carry `channel: "text" | "voice"`. Voice appends `VOICE_CALL_RULES` to the system prompt (two short sentences, no lists, at most 3 slots, spoken date formats) in `app/prompts/booking.py`. The worker also caps spoken slot lists at 3 and strips markdown before TTS (`voice/agent.py`, `voice/speech_text.py`). Tests: `tests/test_channel.py`, `voice/tests/test_speech_text.py`.

**Readback gate.** On voice, the first `register_user` call does not register. It stores a pending identity and returns `READBACK_REQUIRED` with the exact sentence to say, built in code with the phone grouped 3-3-4. Registration happens only on a later turn, with the same name and phone, after a "yes". `register_user` in `app/tools/booking_tools.py`. Tests: `tests/test_voice_identity_flow.py`.

**`end_call` flag.** After a voice booking the reply asks "anything else?" and sets `awaiting_anything_else`. If the next message is only a decline, thanks or goodbye (`is_closing_reply`), `chat_node` returns a fixed goodbye with `end_call=True` and does not call the LLM. The worker waits for the goodbye to finish playing, closes the session, and deletes the room. If the caller talks over the goodbye, the call stays open. `app/agents/graph.py`, `voice/agent.py` (`hang_up_after_goodbye`). Tests: `tests/test_voice_end_call.py`, `voice/tests/test_end_call.py`.

**Masked patient phone numbers.** The provider portal shows only the last 4 digits (`frontend/src/provider/utils/phone.ts`). A test scans every portal component and fails if `patient.phone` is rendered without `maskPhone` (`frontend/tests/phoneMaskingUsage.test.ts`). Masking happens in the browser: the portal API response still contains the full number.

**Tests run only on a separate test database.** `tests/conftest.py` sets `DATABASE_URL` to a `_test` database before any app import, then fails the run if the engine's database name does not end in `_test` or its host is not local (`localhost`, `127.0.0.1` or a compose service name).

## Bugs found in real calls

**Double readback.** Callers were asked to confirm their name and number twice. The voice prompt told the model to read the details back before calling `register_user`, and the tool's gate then asked for a second readback. Fix (commit `02b9f67`): the prompt now tells the model to call `register_user` as soon as it has both values, and only the gate asks, with a sentence built in code. A phone already confirmed in the call is not read back again.

**Calls that never ended.** After a booking the agent said goodbye, but nothing closed the call. It stayed open until the idle nudges ran out or the 300-second call limit was hit. Fix (commit `b1ac846`): the `end_call` flag described above, plus the worker waiting for the goodbye to finish playing before it closes the session and deletes the room.

## What I measured on real calls

These are baseline numbers, measured before the latency work and not re-measured. They come from LiveKit Agent insights exports for 6 calls and 66 agent replies. They are not reproducible from this repo.

| Metric | Baseline |
|---|---|
| Caller silence before agent speaks (median) | ~3.2 s |
| Caller silence (worst) | 7.6 s |
| LLM first token | ~1.5 s |
| Backend round trip (median) | 1.4 s |
| TTS start | 0.38 s |
| Turns with a 2 s end-of-turn wait | 19 of 77 |

Speech recognition problems seen in the same calls: Indian names misheard, and phone numbers returned with 9 or 11 digits.

## Status

### Done

- Text and voice booking through one LangGraph agent with five tools
- Bookings saved as `pending`, approved or declined in the provider portal
- Provider portal behind a passcode-gated Vercel proxy that only allows `GET` and `PATCH` on appointment routes (`frontend/api/_lib/proxy.ts`)
- NVIDIA NIM primary LLM with Groq fallback (`app/services/llm/client.py`)
- Postgres LangGraph checkpointer with a self-repairing pool (`app/agents/checkpointer.py`)
- Confirm guard, doctor-name guard, readback gate, `end_call` hang-up
- Deterministic doctor-choice resolver: "the second one", "the dentist", "number 3" or a fuzzy name match is resolved in code, and `check_availability` is forced to use that doctor (`app/services/provider_resolver.py`, `tests/test_provider_resolver.py`)
- Phone readback sentence built in code (3-3-4 grouping), and phones must be exactly 10 digits
- Production limits: daily chat, voice-turn and voice-session caps, per-session turn cap, per-IP chat rate limit (`app/routers/agent.py`, `app/routers/voice_token.py`)
- Masked patient phones in the portal

### In progress

- Phone digits extracted from the transcript by code. Today the LLM pulls the number out of what the caller said; code only validates the length and builds the readback.
- Latency work (no improvement measured yet)
- Per-visitor call cap and recruiter invite link (current caps are global per day, not per visitor)
- Langfuse tracing and a scripted eval set of about 15 scenarios
- Mobile-responsive booking app
- Patient OTP login: backend endpoints exist (`app/routers/patient.py`, demo mode, no SMS), no UI yet

## Run locally

### Prerequisites

- Python 3.12 (the Dockerfiles use `python:3.12-slim`)
- Node.js and npm
- Docker (for local Postgres)
- API keys for NVIDIA NIM and/or Groq
- A LiveKit Cloud project (voice only; STT and TTS go through LiveKit Inference, so no separate Deepgram or Inworld key)

### Environment variables

Names and purpose only. Templates: `.env.example`, `frontend/.env.example`, `voice/.env.example`, `deploy/prod.env.template`, `voice/cloud-secrets.env.template`.

**Backend** (root `.env`, read by `app/core/config.py`)

| Variable | Purpose |
|---|---|
| `ENVIRONMENT` | `development` or `production`; production turns on startup checks, limits and auth guards |
| `DATABASE_URL` | Postgres connection string |
| `USE_MEMORY_CHECKPOINTER` | In-memory or Postgres LangGraph checkpointer |
| `LLM_PROVIDER` | `nvidia` or `groq` |
| `NVIDIA_API_KEY`, `NVIDIA_MODEL`, `NVIDIA_BASE_URL` | NVIDIA NIM access |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq access |
| `LLM_FALLBACK_PROVIDER` | `groq` or `none` |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Issue LiveKit session tokens |
| `LIVEKIT_TOKEN_TTL_SECONDS` | Session token lifetime |
| `INTERNAL_API_KEY` | Shared key for CRUD routes and voice requests in production |
| `SECRET_KEY` | HMAC key for OTP codes (production) |
| `OTP_MODE` | `demo` or `disabled` |
| `CORS_ORIGINS` | Allowed browser origins |
| `TRUST_PROXY_HEADERS` | Trust `X-Forwarded-For` for per-IP limits |
| `DAILY_CHAT_TURN_CAP`, `DAILY_VOICE_TURN_CAP`, `DAILY_VOICE_SESSION_CAP`, `MAX_TURNS_PER_SESSION`, `CHAT_RATE_PER_MINUTE`, `TOKEN_RATE_PER_10_MIN` | Production limits |
| `TEST_DATABASE_URL` | Optional; test database for pytest (must be local and end in `_test`) |

**Voice worker** (`voice/.env`, read by `voice/config.py`)

| Variable | Purpose |
|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit connection (injected automatically on LiveKit Cloud) |
| `BACKEND_BASE_URL` | Backend URL |
| `INTERNAL_API_KEY` | Must match the backend's |
| `BACKEND_TIMEOUT_SECONDS` | Backend request timeout |
| `STT_MODEL`, `STT_LANGUAGE` | Speech-to-text model and language |
| `TTS_MODEL`, `TTS_VOICE` | Text-to-speech model and voice |
| `ENDPOINTING_MIN_DELAY`, `ENDPOINTING_MAX_DELAY` | End-of-turn wait bounds |
| `FILLER_AFTER_SECONDS` | Say "One moment" if the backend is slower than this |
| `USER_AWAY_TIMEOUT`, `IDLE_NUDGE_COUNT` | Idle nudges before hanging up |
| `MAX_CALL_SECONDS` | Hard call length limit |

**Frontend** (`frontend/.env` for Vite, Vercel settings for the function)

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Backend URL |
| `VITE_DEMO_PASSCODE` | Passcode shown on the portal login screen |
| `PROVIDER_PIN` | Passcode checked by the Vercel proxy function |
| `BACKEND_URL` | Backend URL for the Vercel proxy function |
| `INTERNAL_API_KEY` | Sent upstream by the Vercel proxy function |

### Start the services (PowerShell, from the repo root)

1. Database:

   ```powershell
   docker compose up -d postgres
   ```

2. Backend:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip install -r requirements.txt
   # copy .env.example to .env and fill in your own values
   .\.venv\Scripts\python -m scripts.seed_if_empty
   .\.venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```

   `seed_if_empty` creates the tables and inserts 3 doctors, each with one service, only if the providers table is empty.

3. Voice worker (needs LiveKit credentials):

   ```powershell
   python -m venv voice\.venv
   voice\.venv\Scripts\pip install -r voice/requirements-dev.txt
   # copy voice/.env.example to voice/.env and fill in your own values
   voice\.venv\Scripts\python -m voice.agent dev
   ```

4. Frontend:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

   Opens on http://localhost:5173. Routes: `#/` landing, `#/book` booking app (chat and voice), `#/provider` provider portal.

### Tests

Create the local test database once (connects to the compose Postgres on localhost):

```powershell
.\.venv\Scripts\python setup_test_db.py
```

| Suite | Command | Tests |
|---|---|---|
| Backend | `.\.venv\Scripts\python -m pytest tests -q` | 292 |
| Voice worker | `voice\.venv\Scripts\python -m pytest voice/tests -q` | 124 |
| Frontend | `cd frontend; npm test` | 93 |

All 509 passed on the last run.

## Repo structure

```
app/            FastAPI backend: routers, LangGraph agent, tools, prompts, models, LLM client
tests/          Backend pytest suite (runs only on a local _test database)
voice/          LiveKit voice worker, its Dockerfile and tests
voice/tests/    Voice worker pytest suite
voice/web/      Older standalone voice test page (dev only)
voice/v1_reference/  Earlier worker version, kept for reference, not deployed
frontend/       React + Vite UI: landing page, booking app, provider portal
frontend/api/   Vercel function: passcode-gated proxy for the provider portal
frontend/tests/ Vitest suite
scripts/        Seeding, DB checks, secret generation, latency and model benchmarks
deploy/         Production env template for the backend
```

The repo root also has older ad hoc scripts and request fixtures (`test_*.py`, `test_*.json`). They are not part of the pytest suite, which only collects from `tests/`.

## Contact

vedantshinde501@gmail.com | [linkedin.com/in/vedant-shinde-66531a346](https://linkedin.com/in/vedant-shinde-66531a346) | [github.com/Vedshinde06](https://github.com/Vedshinde06)
