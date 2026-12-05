# LifeOS

LifeOS is an agentic AI personal assistant. You describe a goal in plain language, and LifeOS turns it into a structured plan, carries it out with tools, and checks the result. It works as a closed loop: **plan, execute, verify, adapt**. A task counts as completed only when independent evidence confirms the outcome. An attempted action is never treated as a completed one.

Built for the Kiroween 2026 hackathon (Frankenstein category).

**Demo scenario:** "I'm attending a job interview next Thursday. Help me prepare everything." LifeOS researches the company, writes a preparation document, proposes a calendar schedule (with your approval), flags a blocked portfolio review caused by missing links, verifies each outcome, and shows a final dashboard. The scenario runs in under 3 minutes.

## Features

- **Intent to plan:** converts an objective into a versioned plan of tasks with dependencies.
- **Autonomous research:** gathers information and records evidence.
- **Artifact generation:** produces documents stored in the Document Store.
- **Tool execution:** Google Calendar events, Gmail drafts (sending is not possible), web search.
- **Human approval:** actions are risk-tiered, and risky ones wait for your decision.
- **Closed-loop verification:** a separate agent confirms each outcome before a task is marked complete.
- **Replanning:** failed or blocked tasks trigger a revised plan.
- **Demo mode:** runs the full scenario on fallback data and a deterministic demo LLM, with no external keys.

Out of scope for the MVP: purchasing, unrestricted browser automation, OS control, autonomous email sending, WhatsApp, voice, multi-user collaboration, and a mobile app.

## Architecture

| Part | Stack | Location |
| --- | --- | --- |
| Backend | Python 3.11+, FastAPI, Pydantic, psycopg 3 | `backend/` |
| Frontend | Next.js 16, React 19, Tailwind CSS 4, shadcn/ui | `frontend/` |
| Database | PostgreSQL (in-memory store outside production) | `backend/lifeos/persistence/` |
| Deployment | Docker, Render Blueprint | `render.yaml` |

Backend layout (`backend/lifeos/`):

- `agents/`: intent interpreter, planning, research, execution, verification, replanning.
- `orchestrator/`: state machine, scheduler, verification gate, recovery.
- `api/`: REST routes and the event stream.
- `persistence/`: repository, row stores, schema, token encryption.
- `approval.py`, `tools.py`, `demo_llm.py`, `fallback_data.py`, `google_scopes.py`, `config.py`.

Frontend pages (`frontend/src/app/`): command center, objectives, live view, approvals, artifacts, history.

Design documents are in `.kiro/specs/lifeos-core-platform/` (`requirements.md`, `design.md`, `tasks.md`).

## Prerequisites

- Python 3.11 or newer
- Node.js 22 and npm
- PostgreSQL (only needed for production mode)

## Quick start (local, demo mode)

Local development uses in-memory storage, so no database is needed.

### 1. Backend

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn lifeos.main:app --reload --port 8000
```

To run the demo with no API keys, set `LIFEOS_DEMO_MODE_DEFAULT=true` in `backend/.env`.

The API is at <http://localhost:8000>. Health check: <http://localhost:8000/health>. Interactive docs: <http://localhost:8000/docs>.

### 2. Frontend

In a second terminal:

```sh
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open <http://localhost:3000>.

## Configuration

### Backend (`backend/.env`)

| Variable | Description |
| --- | --- |
| `LIFEOS_ENVIRONMENT` | `development` uses in-memory storage. `production` uses PostgreSQL. |
| `LIFEOS_DATABASE_URL` | PostgreSQL connection string. |
| `LIFEOS_FRONTEND_ORIGIN` | Allowed frontend origin for CORS. Default `http://localhost:3000`. |
| `LIFEOS_DEMO_MODE_DEFAULT` | `true` makes demo mode the default. |
| `LIFEOS_TOKEN_ENCRYPTION_KEY` | Fernet key that encrypts stored OAuth tokens. |
| `LIFEOS_LLM_API_KEY` | Optional. LLM provider key. |
| `LIFEOS_WEB_SEARCH_API_KEY` | Optional. Web search key. |
| `LIFEOS_GOOGLE_CLIENT_ID` | Optional. Google OAuth client ID. |
| `LIFEOS_GOOGLE_CLIENT_SECRET` | Optional. Google OAuth client secret. |

Generate an encryption key:

```sh
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Frontend (`frontend/.env.local`)

| Variable | Description |
| --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Backend URL. Default `http://localhost:8000`. This value is public and applied at build time. |

Keep secrets in environment variables only. `.env` files are git-ignored, and only `.env.example` templates are committed.

## Google integration (optional)

Calendar and Gmail drafts need a Google OAuth client. Configure the consent screen with only these scopes:

- `https://www.googleapis.com/auth/calendar.events`
- `https://www.googleapis.com/auth/gmail.compose`

Then set `LIFEOS_GOOGLE_CLIENT_ID` and `LIFEOS_GOOGLE_CLIENT_SECRET`. Without them, use demo mode.

## Running against PostgreSQL

```sh
createdb lifeos
psql lifeos -f backend/lifeos/persistence/schema.sql
psql lifeos -c "ALTER ROLE lifeos_app PASSWORD '<password>'"
```

Then set these in `backend/.env`:

```sh
LIFEOS_ENVIRONMENT=production
LIFEOS_DATABASE_URL=postgresql://lifeos_app:<password>@localhost:5432/lifeos
LIFEOS_TOKEN_ENCRYPTION_KEY=<generated key>
```

Run the app as the `lifeos_app` role. It has no UPDATE or DELETE rights on the append-only tables (plan versions, artifact versions, audit records, verification records, execution events). Triggers also block changes to those tables for every role. See `backend/lifeos/persistence/README.md`.

## API overview

| Area | Endpoints |
| --- | --- |
| Health | `GET /health` |
| Objectives | `POST /objectives`, `GET /objectives`, `GET /objectives/{id}` |
| Plans | `GET` and `PUT /objectives/{id}/plan`, `GET /objectives/{id}/plan/versions`, `POST /objectives/{id}/plan/start` |
| Tasks | `GET /objectives/{id}/tasks`, `GET /tasks/{id}`, verification and audit records per task |
| Blockers | `GET /objectives/{id}/blockers` |
| Approvals | `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/decision` |
| Artifacts | `GET /objectives/{id}/artifacts`, `GET /artifacts/{id}`, `GET /artifacts/{id}/verification-record` |
| Dashboard | `GET /dashboard` |
| Settings | `GET` and `PUT /preferences`, `GET` and `PUT /settings/demo-mode` |

The full, current list is at `/docs` while the backend runs.

## Testing

```sh
# Backend (pytest and Hypothesis)
cd backend && source .venv/bin/activate && pytest

# Frontend (Vitest and fast-check)
cd frontend && npm test

# Frontend lint
cd frontend && npm run lint
```

CI (`.github/workflows/ci.yml`) runs a gitleaks secret scan, backend tests, and frontend tests on every push to `main` and every pull request.

## Docker

Each service has its own Dockerfile. Both read `PORT` and default to 8000 (backend) and 3000 (frontend).

```sh
docker build -t lifeos-backend ./backend
docker build -t lifeos-frontend ./frontend \
  --build-arg NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

The frontend URL is inlined at the build time, so rebuild the image if the backend URL changes.

## Deployment

The repo includes a Render Blueprint (`render.yaml`) that creates the Postgres database, backend, and frontend over HTTPS.

1. Push the repo to GitHub. In Render, choose **New > Blueprint** and select the repo.
2. Apply the schema once as the database owner: `psql "<external connection string>" -f backend/lifeos/persistence/schema.sql`. Set a password for `lifeos_app` and use that role in `LIFEOS_DATABASE_URL`.
3. Set `LIFEOS_TOKEN_ENCRYPTION_KEY` in the Render dashboard.
4. If Render assigned different service URLs, update `LIFEOS_FRONTEND_ORIGIN` (backend) and `NEXT_PUBLIC_API_BASE_URL` (frontend), then redeploy.

The Blueprint sets `LIFEOS_DEMO_MODE_DEFAULT=true`, so the public URL runs the demo with no Google account or API keys. Full details are in [`docs/DEPLOY.md`](docs/DEPLOY.md).

## Security notes

- Secrets come from environment variables only and are never committed.
- Gmail access is limited to creating and reading drafts. LifeOS cannot send email.
- Stored OAuth tokens are encrypted with Fernet.
- Audit and verification records are append-only.

## Troubleshooting

- **Browser shows CORS errors:** `LIFEOS_FRONTEND_ORIGIN` must exactly match the frontend URL.
- **Frontend cannot reach the API:** check `NEXT_PUBLIC_API_BASE_URL`. Restart `npm run dev` after changing it.
- **Data disappears on restart:** this is expected outside `production`, because storage is in-memory.
- **Database errors in production:** confirm the schema was applied and the app connects as `lifeos_app`.
