# Connecting GitHub: step by step

You have two ways. **Option A is enough for almost everyone.**

## Option A: a personal access token (2 minutes, no hosting needed)

1. Sign in to GitHub. Click your picture, top right, then **Settings**.
2. Left column, bottom: **Developer settings**.
3. **Personal access tokens → Fine-grained tokens → Generate new token**.
4. Name it `issue-triage`. Pick an expiry (90 days is sensible).
5. **Repository access → Only select repositories**, and choose the ones to sort.
6. **Repository permissions**, set:
   - **Issues: Read and write** (needed to read issues and add labels and comments)
   - **Webhooks: Read and write** (optional: instant updates once the site has a public https address)
   - **Metadata: Read** (added automatically)
7. **Generate token**, copy it (it starts with `github_pat_`), and paste it into the dashboard under **GitHub → Save token**.

GitHub shows the token once. The app stores it encrypted. If you lose it, make a new one.
You can revoke it any time at the same GitHub page, and the app stops working on your repositories immediately.

Organisation repositories: the organisation owner may need to approve the token (GitHub shows a banner).

## Option B: "Continue with GitHub" button (needs a public https address)

Only worth it if many people will sign up to your own hosted copy.

1. GitHub → **Settings → Developer settings → OAuth Apps → New OAuth App**.
2. **Application name**: Issue Triage. **Homepage URL**: your site, e.g. `https://issue-triage.onrender.com`.
3. **Authorization callback URL**: your site plus `/auth/github/callback`, e.g. `https://issue-triage.onrender.com/auth/github/callback`.
4. **Register application**, then **Generate a new client secret**.
5. On your host set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` and `PUBLIC_URL`, then restart.
6. The button now appears on the sign-in page and in the dashboard.

Permissions requested: `public_repo` (issues and labels on public repositories) and `admin:repo_hook` (create webhooks).
To use private repositories, set `GITHUB_SCOPES="repo admin:repo_hook"`. Note that this lets the app read private code,
so prefer Option A with a fine-grained token for private work.

## Instant updates (webhooks)

When `PUBLIC_URL` is an https address and your token can manage webhooks, adding a repository creates a webhook automatically,
and new issues are triaged within seconds. Without it, every repository is checked every 2 minutes (`SYNC_SECONDS`).
Webhooks cannot reach `localhost`. For local testing, rely on the timer, or use a tunnel such as `cloudflared`.

## Rate limits

Without a token GitHub allows 60 requests an hour per address. With a token, 5,000. Connect a token for anything beyond a quick look.
