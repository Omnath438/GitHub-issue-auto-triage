# Putting it online

## What you need to know first

- The app is one Python process plus a database. **Use Postgres online.** SQLite is for your laptop.
- Free hosts sleep and wipe their disks. On Render's free plan the web service **sleeps after 15 minutes without visitors**,
  takes about a minute to wake, its disk is erased on every restart, and the free Postgres database **expires after 30 days**
  ([Render free tier](https://render.com/docs/free), checked December 2026). While it sleeps, nothing is checked and webhooks
  from GitHub are lost. That is fine for a hackathon demo. For real use, pay for a small always-on plan, or use your own server.
- Never share `SECRET_KEY`. If you change it, everyone is signed out and must reconnect GitHub.

## Option 1: Render (easiest)

1. Put this folder in a GitHub repository (keep it private if you like).
2. Render → **New → Blueprint** → pick the repository. `render.yaml` creates the web service and a Postgres database.
3. Wait for the first build (about 5 minutes). Open the address Render gives you and register.
4. Optional: add `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` (see GITHUB_SETUP.md, Option B).

## Option 2: any machine with Docker

    docker build -t issue-triage .
    docker run -d -p 8000:8000 \
      -e SECRET_KEY=$(python -c "import secrets;print(secrets.token_hex(32))") \
      -e PUBLIC_URL=https://triage.yourdomain.com \
      -e DATABASE_URL=postgresql://user:pass@dbhost/triage \
      issue-triage

Put a reverse proxy with https in front (Caddy is the simplest: `triage.yourdomain.com { reverse_proxy localhost:8000 }`).
Without a `DATABASE_URL`, mount a volume at `/app/instance` or you lose data on every redeploy.

## Run only one copy

Background sync, locks and rate limits live in memory, so run **one** process (the Dockerfile does). To scale out,
move those to a job queue and Redis first.

## Backups and updates

- Back up the database (`pg_dump`). The only other state is `SECRET_KEY`.
- Update: pull the new code, rebuild, restart. Tables are created automatically; there are no migrations yet,
  so adding a column later needs a manual `ALTER TABLE` or Alembic.

## Before inviting strangers

- Add email verification and password reset (not included: they need an email service).
- Put the site behind https only, and set `PUBLIC_URL` to the https address (this turns on secure cookies).
- Read the "Known limits" in the README.
