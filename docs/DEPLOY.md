# Hosting it yourself, for free

Three pieces, each on a free plan. The first two deploy from the same GitHub
repository on every push.

| Piece | Host | What it is | Sleeps? |
|---|---|---|---|
| The site (`web/`) | **GitHub Pages** | The front end: static HTML, CSS and JavaScript | No |
| The API (`sluice/api.py`) | **Render**, free web service | The backend: model endpoints, SQL over the evaluation database, request log, corrections | After 15 idle minutes; the next request takes about a minute |
| The live database | **Neon**, free PostgreSQL | What the API writes at run time: the request log and the records people confirm or fix | Pauses when idle, resumes in under a second |

The evaluation database (`artifacts/sluice.db`, SQLite) is a fixed file in the
repository. It is deployed with the API and opened read-only.

**Can it all run on GitHub?** No. GitHub Pages only serves files; it cannot run
Python or hold a database. That is why the backend is on Render.

**Why is the database not on Render too?** A free Render service has no
permanent disk (files written at run time are lost at every restart), and
Render's own free PostgreSQL expires after 30 days. Neon's free plan has no
time limit.

**What happens while the API is asleep?** The site loads at once regardless,
shows "API waking" at the top right, and a JavaScript copy of the model in the
page does the extraction until the API answers. Nothing on the site is broken
during that minute; corrections and the live-database view wait for the API.

Time needed: about 20 minutes. You need a GitHub account; you can sign in to
Render and Neon with it.

---

## 1. Put your name on it

From the project folder (on macOS the command is `python3`):

```bash
python3 scripts/configure_site.py --name "Your Name" --github-user YOUR-GITHUB-USER --repo sluice
```

This writes your name and repository link into `web/config.js`, sets the
link-preview addresses in `web/index.html`, and puts your name in `LICENSE`.

## 2. Push the project to GitHub

Create an empty **public** repository named `sluice` at <https://github.com/new>
(no README, no licence: the project has both). Then:

```bash
git init -b main
git add .
git commit -m "Sluice: log-to-record extraction transformer"
git remote add origin https://github.com/YOUR-GITHUB-USER/sluice.git
git push -u origin main
```

## 3. Turn on GitHub Pages

1. In the repository: **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **GitHub Actions**. Do not
   press either "Configure" button; the project has its own workflow.
3. Open the **Actions** tab, select `pages`, press **Run workflow**.
4. When it is green, the site is at `https://YOUR-GITHUB-USER.github.io/sluice/`.

The site works at this point, with the model running in the page and "No API"
at the top right. The next steps give it its backend.

## 4. Create the database on Neon

1. Go to <https://neon.com>, sign up (GitHub login works), and create a
   project. Name it `sluice`; any region is fine.
2. In the project, press **Connect**. Leave **Connection pooling** on.
3. Copy the connection string. It starts with `postgresql://` and ends with
   something like `?sslmode=require&channel_binding=require`.

Treat that string like a password: it goes into Render in the next step and
nowhere else. Do not commit it, and do not paste it into chats or issues.

You do not create any tables. The API creates `requests` and `corrections`
the first time it starts.

## 5. Deploy the API on Render

1. Go to <https://dashboard.render.com>, sign in with GitHub.
2. **New → Blueprint**, connect GitHub if asked, pick the `sluice` repository.
3. Render reads `render.yaml`, shows one service, `sluice-api`, on the **Free**
   plan, and asks for a value for **DATABASE_URL**. Paste the Neon connection
   string. Press **Apply**.
4. Wait for the first build, two to three minutes. The service page shows its
   address, of the form `https://sluice-api-xxxx.onrender.com`.
5. Check it from your computer:

   ```bash
   python3 scripts/smoke_api.py https://sluice-api-xxxx.onrender.com
   ```

   The last line should read `live db  ok: PostgreSQL (kept across restarts)`.
   You can also open `https://sluice-api-xxxx.onrender.com/docs`.

If you created the service before you had a database, add the variable
afterwards: Render dashboard → `sluice-api` → **Environment** → **Add
environment variable** → key `DATABASE_URL`, value the Neon string → **Save**.
Render redeploys by itself.

What the Blueprint sets, if you prefer to create the service by hand
(**New → Web Service**):

| Setting | Value |
|---|---|
| Runtime | Python 3 |
| Build command | `pip install -r requirements-serve.txt` |
| Start command | `uvicorn sluice.api:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Environment variables | `PYTHON_VERSION` = `3.12.11`, `DATABASE_URL` = the Neon string, optionally `LLM_API_KEY` (see below) |
| Instance type | Free |

## 6. Tell the site where the API is

```bash
python3 scripts/configure_site.py --api https://sluice-api-xxxx.onrender.com
git commit -am "Point the site at the API"
git push
```

The `pages` workflow redeploys in about a minute. Reload the site: the pill at
the top right goes from "API waking" to "API online", and then

* extraction and whole-log mining run on the server (the "Run on" control on
  the Try it tab switches back to the browser);
* "Is this record right?" appears under each record and saves confirmations
  and corrections to PostgreSQL;
* **Data → Live database** shows the request log and the corrections;
* the SQL console queries the server's full evaluation database.

Put the site address in the README (`> Live demo:` line) and on your CV.

---

## Before an interview

* Open the site a few minutes early. Loading the page wakes the API.
* A free Render service stops after 15 minutes without traffic, and each
  account gets a monthly allowance of free instance hours. One small service
  that sleeps when idle stays inside it.
* If the API is down for any reason, the site still works from the model in
  the page, and says so. That is a design decision; say it out loud.

## Optional: a live language model

Two features use a hosted language model: **Ask a bigger model** on Try it and
**ask in your own words** on Data. They stay hidden until the API has a key.

1. Create a free API key at a service that speaks the OpenAI chat protocol.
   The defaults in `sluice/assist.py` are for Groq (console.groq.com → API
   Keys). Free tiers are small and change often: check the service's own
   limits page.
2. Render → your service → **Environment** → **Add environment variable** →
   key `LLM_API_KEY`, value the key → **Save**. Render restarts the API.
   Never put the key in the repository or in a chat.
3. Reload the site. `/health` now reports `"llm": {"enabled": true, ...}` and
   the two features appear.

To use another service or model, also set `LLM_BASE_URL` (for example
`https://api.groq.com/openai/v1`) and `LLM_MODEL` (one model id, or several
separated by commas; they are tried in order when one is busy or gone).

What to know: the text of a request to these two features is sent to that
service. The API never trusts the answer: a record is checked against the
schema and the text, and a query runs only on the read-only test database.
The API also keeps its own limits (6 calls a minute per address, 10 a minute
and 250 a day in total). This model is a general one and is not the
fine-tuned model in the measured results; the site says so.

## Getting the corrections out

Corrections are not shown publicly. To read them, or to turn them into
training data, run these on your computer with the Neon string in the
environment for that one command:

```bash
DATABASE_URL='postgresql://...' python3 -m sluice.cli feedback export > corrections.jsonl
DATABASE_URL='postgresql://...' python3 -m sluice.cli feedback pull     # adds them to artifacts/sluice.db as split 'feedback'
```

## Limits on the public API

The API is public, so every endpoint bounds the work one request can ask for
(`sluice/api.py`, `sluice/live.py`):

* 256 texts per batch; 2,000 warning-or-worse lines per `/mine` call;
* SQL is read-only, one statement, cut off after three seconds;
* a correction must satisfy the schema and its copied values must occur in
  its text; 30 per address per hour; 2,000 characters; 5,000 rows in all;
* the request log keeps the newest 20,000 rows and never stores request text.

## Updating

Every `git push` to `main` redeploys both: GitHub Actions publishes `web/`, and
Render rebuilds the API. The database is untouched by a deploy.

## Running everything locally

```bash
pip install -r requirements-serve.txt
python3 -m sluice.cli serve          # site and API together on http://localhost:7860
```

On `localhost` the page finds the API at its own address. Without
`DATABASE_URL` the live tables go to `artifacts/live.db` (SQLite).

## Other free hosts

The site is plain static files with relative paths and no build step, so any
static host works: point it at the `web/` folder with an empty build command
(Cloudflare Pages: output directory `web`; Azure Static Web Apps: app location
`web`, no build).

The API is a standard ASGI app; anything that can run
`uvicorn sluice.api:app --host 0.0.0.0 --port $PORT` works, and the `Dockerfile`
builds a small container. Any PostgreSQL works as the live database: set
`DATABASE_URL` to its connection string.

If you move the API, run `configure_site.py --api NEW-ADDRESS` again. CORS is
open on the API (`allow_origins=["*"]`) because it serves public data; tighten
it in `sluice/api.py` if you add anything private.

## What was and was not tested

Tested in the build environment:

* the API started from a clean virtual environment containing only
  `requirements-serve.txt`, and every endpoint called by `scripts/smoke_api.py`;
* the live-database code and its endpoints, by the test suite, against SQLite
  and against a real PostgreSQL 16 server;
* the site served as static files from a sub-path (as on GitHub Pages) in
  headless Chromium, light and dark, desktop and phone widths, with no API and
  with the API on a different origin.

Not tested, because the build environment cannot reach these services: the
GitHub Actions workflows, the Render Blueprint, and a connection to Neon
itself (TLS and its connection pooler). All three follow the providers'
current documentation. If a step fails, the workflow log (Actions tab) or the
Render deploy log names the line; if only the database is wrong, the API still
runs and `smoke_api.py` prints `live db  NOT REACHABLE`.
