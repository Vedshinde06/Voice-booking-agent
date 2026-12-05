# Booking Assistant Frontend

React + TypeScript + Vite app with two tabs: Voice call and Chat.

## Setup

```bash
cd frontend
npm install
```

## Configuration

Copy `.env.example` to `.env` and adjust:

```bash
cp .env.example .env
```

Variables:
- `VITE_API_BASE_URL` - Backend API URL (default: `http://localhost:8000`)

## Development

```bash
npm run dev
```

Opens at `http://localhost:5173`.

## Required Services

- **Chat tab**: Backend running on `http://localhost:8000`
- **Voice tab**: Backend on `http://localhost:8000` AND voice agent: `python -m voice.agent dev`

## Build

```bash
npm run build
```

Output in `dist/`.