# Local setup: database, sign-in and GitHub PR reviews

Everything needed to run the app locally after the December 2026 changes (Postgres, Clerk sign-in, workspaces, GitHub App, notifications). Steps 1–4 are required; step 5 is only for automatic pull request reviews and step 6 only for Slack / Discord notifications.

## 1. Start Postgres

From the repo root:

```bash
docker compose up -d db          # Postgres 16 on localhost:5433 (a system Postgres on 5432 is left alone)
cd backend
pip install -r requirements.txt
alembic upgrade head             # creates the tables
```

`backend/.env` needs:

```
DATABASE_URL=postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite
CORS_ORIGINS=http://localhost:3000
```

## 2. Create the Clerk application

1. Sign in at <https://dashboard.clerk.com> and create an application. Turn on the sign-in methods you want (email, Google, GitHub).
2. Open **Configure → API keys** and copy the **publishable key** (`pk_test_…`) and the **secret key** (`sk_test_…`).
3. Put them in **both** env files:

`frontend/.env.local`

```
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_test_...
CLERK_SECRET_KEY=sk_test_...
```

`backend/.env`

```
CLERK_PUBLISHABLE_KEY=pk_test_...     # same value as the frontend's
CLERK_SECRET_KEY=sk_test_...          # same value as the frontend's
ADMIN_EMAILS=you@example.com          # verified emails that can open /admin
```

The backend derives Clerk's issuer from the publishable key and checks every request's token against Clerk's public keys. Without these values, every API call returns 503 and every page returns 500 ("Publishable key not valid").

## 3. Run the app

```bash
# terminal 1
cd backend && uvicorn app.main:app --reload --port 8000
# terminal 2
cd frontend && pnpm dev
```

Open <http://localhost:3000>, sign up, and you land in your personal workspace. `GET /api/py/me` shows your user id, workspace and role.

## 4. Import the old SQLite history (optional)

The old `backend/data/chat_history.db` (12 conversations, 44 messages, 5 prompts, 13 prompt runs) has no real owners, so it is imported into one user's workspace. Sign in once first, then:

```bash
cd backend
python -m scripts.import_sqlite --owner user_XXXX --dry-run   # shows what would be imported
python -m scripts.import_sqlite --owner user_XXXX
```

`user_XXXX` is your id from `/api/py/me` or the Clerk dashboard. Running it twice does not duplicate anything.

## 5. GitHub App for pull request reviews

The app is created from inside the product; there is nothing to register by hand or paste into `.env`.

1. Make sure `SECRETS_ENCRYPTION_KEY` is set in `backend/.env` (step 6). The app's private key is stored encrypted with it.
2. Be a platform admin: add your verified email to `ADMIN_EMAILS` in `backend/.env` and restart the backend (or set `users.is_admin = true` in the database).
3. Open **Code Reviewer → Connect GitHub**. Fill in the **Set up the GitHub App** form:
   - **App name**: unique on GitHub. Reviews are posted as `name[bot]`.
   - **Owned by**: your account or an organization.
   - **Webhook URL**: on a server, its public address (`https://your-domain/api/py/github/webhook`). Locally, click **Create a smee.io channel**.
4. Click **Create GitHub App** and confirm on GitHub. You come back to a success page; the backend starts using the app immediately.
5. Click **Connect repositories → Install on GitHub**, pick repositories, approve. The installation is linked to your current workspace.

### Forward webhooks to your machine (local only)

GitHub can't reach `localhost`. Keep this running while you test (the PR reviews page shows it with your channel filled in):

```bash
npx smee-client --url https://smee.io/YOUR_CHANNEL --target http://localhost:8000/api/py/github/webhook
```

### Alternative: configure it with environment variables

For deployments where configuration must live in the environment, register the app by hand at <https://github.com/settings/apps/new> (permissions: **Pull requests: Read and write**, **Contents: Read-only**, Metadata: Read-only; event: **Pull request**; check **Request user authorization (OAuth) during installation**; callback URL `<site>/modules/code-reviewer/github`), then set:

```
GITHUB_APP_ID=123456
GITHUB_APP_SLUG=prodsuite-reviewer-dev
GITHUB_APP_PRIVATE_KEY_PATH=secrets/github-app.pem
GITHUB_WEBHOOK_SECRET=the-random-string
GITHUB_CLIENT_ID=Iv23...
GITHUB_CLIENT_SECRET=...
GITHUB_MAX_REVIEWS_PER_HOUR=30
```

When `GITHUB_APP_ID` is set, these variables win and the in-app setup is disabled.

### What happens on a pull request

- Opened, reopened, marked ready, or a new push: one review per commit. A newer push replaces a review still in progress; closing the PR cancels it.
- Drafts are skipped. Pull requests from forks are only reviewed when the author is an owner, member or collaborator, so strangers can't spend your model budget on public repos.
- The bot posts one GitHub review: a summary with the health score and every finding, plus inline comments on critical and high findings whose line it can confirm in the diff. When a fix quotes the exact changed code, the comment includes a one-click ```suggestion```.
- Progress and results show on the PR reviews page.

### Security notes

- Webhooks are accepted only with a valid `X-Hub-Signature-256`.
- The `installation_id` GitHub puts in redirect URLs can be faked, so it is never trusted. Linking exchanges the OAuth code and links only installations GitHub says that user can access, within 15 minutes of that user clicking Connect.
- An installation linked to one workspace is never moved to another.
- The GitHub user token used for linking is not stored. Installation tokens are kept in memory for under an hour.

## 6. Team workspaces and notifications

### Team workspaces

Everyone starts in a personal workspace that only they can use. To work with others:

1. Open the workspace menu at the top of the sidebar → **New team workspace**. You become its owner.
2. **Settings → Members** → enter an email and a role → **Invite**. No email is sent; tell the person.
3. They sign in with that address. Once Clerk has **verified** it, the invite shows in their workspace menu, and **Join** switches them into the workspace.

Roles: **owner** (everything, plus members and notification settings), **editor** (run agents, create and edit), **reviewer** (read-only for now) and **viewer** (read-only). A workspace always keeps at least one owner. Invites expire after 14 days; inviting the same address again renews it.

The switcher stores the chosen workspace per browser tab and sends it as `X-Workspace-Id` on every API call. Conversations, prompts, GitHub installations and notification settings all belong to the workspace.

### Slack / Discord notifications

Webhook URLs are encrypted before they are stored, so the backend needs a key. In `backend/.env`:

```
SECRETS_ENCRYPTION_KEY=...    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep this key safe and stable: without it, saved webhooks can't be read and must be pasted again. To rotate it, put the new key first and keep the old one after a comma (`new,old`) until each workspace has re-saved its webhook.

Then in **Settings → Notifications** (owners only), paste a webhook URL:

- **Slack:** create a Slack app → **Incoming Webhooks** → **Add New Webhook to Workspace** → pick a channel. The URL starts with `https://hooks.slack.com/services/`.
- **Discord:** **Server Settings → Integrations → Webhooks → New Webhook** → pick a channel → **Copy Webhook URL** (`https://discord.com/api/webhooks/...`).

Choose the events, click **Connect**, then **Send test message**. Messages are sent when a GitHub PR review is posted and when a web research report finishes. "A workflow run ends" is listed as coming soon, because workflows still run only in the browser.

Only Slack and Discord webhook URLs are accepted, so a saved URL can't make the server call anywhere else. The API never returns the URL, only a short hint, and text from PR titles or research queries can't @-mention anyone. If a delivery fails (for example, the webhook was deleted), the reason appears on the card.

## 7. AI models: included models and your own keys

Every workspace chooses its models in **Settings → AI models**. There are two sources:

- **Included models:** the server's own key from `backend/.env` (`OPENROUTER_API_KEY`, or `GEMINI_API_KEY` if that isn't set). Set `PLATFORM_LLM_ENABLED=false` to stop offering them; every workspace then needs its own key.
- **Your own keys (bring your own key):** an owner adds API keys for Anthropic (Claude), OpenAI (GPT and Codex models), Google Gemini, Mistral, DeepSeek, OpenRouter, Groq, xAI, Together, or any OpenAI-compatible endpoint (LiteLLM, OmniRoute, vLLM and other routers). The provider bills the key's own account.

Owners then pick a default model and, if they want, a different model for each module (Research Assistant, Code Reviewer, Web Research, Workflows). The Prompt Library lists the keys' models in its model picker. GitHub PR reviews use the Code Reviewer model of the workspace the repository is linked to.

What to know:

- `SECRETS_ENCRYPTION_KEY` must be set: keys are stored encrypted and never returned by the API; the page shows only the last four characters.
- A key is checked against the provider's model list before it is saved. A rejected key is not saved.
- **Fallback:** with "If your key fails, use the included models" on, a request whose key is rejected, out of credit, rate limited or whose provider is down runs on the included models instead. A wrong model name or a bad request still fails, so the mistake is visible.
- Document indexing for the Research Assistant uses Gemini embeddings: the workspace's own Gemini key if it added one, otherwise the server's `GEMINI_API_KEY`.
- **Custom endpoints** must be public `https` URLs. The address is checked on every call, so an endpoint can't be pointed at the server's own network later. For a single-user server that talks to a local model (Ollama, LM Studio), set `LLM_ALLOW_PRIVATE_ENDPOINTS=true`.
- Claude Pro/Max and ChatGPT subscriptions can't be used: the providers only allow API keys in other apps.

## Running the tests

```bash
PGPASSWORD=prodsuite_dev psql -h localhost -p 5433 -U prodsuite prodsuite -c "CREATE DATABASE prodsuite_test"   # once
cd backend
DATABASE_URL=postgresql+psycopg://prodsuite:prodsuite_dev@localhost:5433/prodsuite_test alembic upgrade head
python -m pytest tests -q
```

The tests sign their own tokens and fake GitHub, so they need no Clerk or GitHub keys.
