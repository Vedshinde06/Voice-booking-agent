# Voice Worker & Web Client

## Install (dev venv, PowerShell from repo root)

```powershell
python -m venv voice\.venv
voice\.venv\Scripts\pip install -r voice/requirements-dev.txt
```

## Run the three processes (PowerShell from repo root)

**1. Backend** (terminal 1)
```powershell
python -m uvicorn app.main:app --port 8000
```
Env: root `.env` with `NVIDIA_API_KEY`, `DATABASE_URL`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`

**2. Worker** (terminal 2)
```powershell
voice\.venv\Scripts\Activate.ps1
python -m voice.agent dev
```
Env: `voice/.env` with `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `BACKEND_BASE_URL=http://localhost:8000`

**3. Web** (terminal 3)
```powershell
cd voice\web
npm install
npm run dev
```
Opens http://localhost:5174. Proxies `/api` to backend on port 8000.

## Notes
- Do not run V1's worker simultaneously — both register with the same LiveKit project.
- The web dev server runs on port 5174 with strictPort enabled.