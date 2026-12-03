# Deploying LifeOS

Platform: **Render** (Blueprint in `render.yaml`). It gives HTTPS on `*.onrender.com`, a managed Postgres, and Docker builds from `backend/Dockerfile` and `frontend/Dockerfile`. Any Docker host works the same way.

## Steps

1. Push the repo to GitHub, then in Render choose **New > Blueprint** and select it. This creates `lifeos-db` (Postgres), `lifeos-backend` and `lifeos-frontend`.
2. Apply the schema once, as the database owner:
   `psql "<external connection string>" -f backend/lifeos/persistence/schema.sql`
   Then set a password for the `lifeos_app` role and use that role in the backend's `LIFEOS_DATABASE_URL` (see `backend/lifeos/persistence/README.md`). The app role has no UPDATE/DELETE on append-only tables.
3. Set the backend secret in the Render dashboard (never in the repo):
   `LIFEOS_TOKEN_ENCRYPTION_KEY` = output of
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
4. If Render assigned different service URLs, update `LIFEOS_FRONTEND_ORIGIN` (backend) and `NEXT_PUBLIC_API_BASE_URL` (frontend, build-time) to match, then redeploy.

With `LIFEOS_ENVIRONMENT=production` the backend uses Postgres; otherwise it uses in-memory storage.

## Demo access (Req 22.3)

`LIFEOS_DEMO_MODE_DEFAULT=true` makes Demo_Mode the default on the public URL. The demo scenario runs on Fallback_Data and the deterministic demo LLM, so visitors do not connect a Google account and no LLM or Google keys are needed. Optional keys (`LIFEOS_LLM_API_KEY`, `LIFEOS_WEB_SEARCH_API_KEY`, `LIFEOS_GOOGLE_CLIENT_ID`, `LIFEOS_GOOGLE_CLIENT_SECRET`) are `sync: false` and stay unset for a demo-only deployment.

## Google OAuth scopes (Req 13.6)

Defined in `backend/lifeos/google_scopes.py` and exposed as `Settings.google_oauth_scopes`:

- `https://www.googleapis.com/auth/calendar.events` (create/read events)
- `https://www.googleapis.com/auth/gmail.compose` (create/read drafts; the narrowest Gmail scope covering drafts. Sending is not exposed by the tool layer.)

Configure the OAuth consent screen with only these scopes.

## Secrets (Req 13.5)

Secrets come from environment variables only. `.env` files are git-ignored; only `.env.example` templates are committed. CI runs gitleaks on every push and pull request (`.github/workflows/ci.yml`), alongside the backend (`pytest`) and frontend (`npm test`) test jobs.
