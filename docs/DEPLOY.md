# Hosting it yourself, for free

Two pieces, both on free plans, both deployed from the same GitHub repository:

| Piece | Host | What it serves | Sleeps? |
|---|---|---|---|
| The site (`web/`) | **GitHub Pages** | The datasheet page, the model that runs in the visitor's browser, the fonts, the evaluation database as JSON | No. Static files on a CDN |
| The API (`sluice/api.py`) | **Render**, free web service | `/extract`, `/mine`, `/sql`, `/schema`, `/docs` for programs and for the "Live API" panel on the site | Yes, after 15 idle minutes; the first request then takes about a minute |

Why split it. The page is what an interviewer opens, so it must load at once
and can never be "waking up". Everything on it runs without a server. The API
is the proof that there is a real backend behind the same model, and it is
allowed to be slow on first contact: the page pings it as soon as it loads,
shows "Waking the API" in section 9.1, and does not wait for it.

The API needs only `numpy`, `fastapi`, `uvicorn` and `pydantic`
(`requirements-serve.txt`). It loads the same exported int8 weights the browser
uses (`web/model.json`). Measured in a clean environment with only those four
packages installed: about one second from process start to the first answer,
and a peak of 83 MB of memory after loading the base model and the audio
adapter, mining a 400-line log and running SQL. A free Render instance has
512 MB.

Time needed: about 15 minutes. You need a GitHub account and a Render account
(you can sign in to Render with GitHub).

---

## 1. Put your name on it

From the project folder:

```bash
python scripts/configure_site.py --name "Your Name" --github-user YOUR-GITHUB-USER --repo sluice
```

This writes your name and repository link into `web/config.js`, sets the
link-preview addresses in `web/index.html`, and puts your name in `LICENSE`.
The API address stays empty for now.

## 2. Push the project to GitHub

Create an empty **public** repository named `sluice` at <https://github.com/new>
(no README, no licence: the project has both). GitHub Pages is free for public
repositories. Then:

```bash
git init -b main
git add .
git commit -m "Sluice: log-to-record extraction transformer"
git remote add origin https://github.com/YOUR-GITHUB-USER/sluice.git
git push -u origin main
```

The repository is about 37 MB, mostly the evaluation database
(`artifacts/sluice.db`, 20 MB) and the exported data.

## 3. Turn on GitHub Pages

1. In the repository: **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **GitHub Actions**.
3. Open the **Actions** tab. The `pages` workflow (`.github/workflows/pages.yml`)
   runs on every push to `main`; if it has not started, select it and press
   **Run workflow**.
4. When it is green, the site is at
   `https://YOUR-GITHUB-USER.github.io/sluice/`.

Open it. The board should show a record within a second or two, and section
9.1 should say "No API configured". That is the complete site; the next two
steps add the backend.

## 4. Deploy the API on Render

1. Go to <https://dashboard.render.com>, sign in with GitHub.
2. **New → Blueprint**.
3. Connect your GitHub account if asked, and pick the `sluice` repository.
4. Render reads `render.yaml` and shows one service, `sluice-api`, on the
   **Free** plan. Press **Apply** (or **Deploy Blueprint**).
5. Wait for the first build, two to three minutes. The service page shows its
   address, of the form `https://sluice-api-xxxx.onrender.com` (Render adds
   a suffix if the name is taken).
6. Check it:

   ```bash
   python scripts/smoke_api.py https://sluice-api-xxxx.onrender.com
   ```

   or open `https://sluice-api-xxxx.onrender.com/docs` in a browser.

What the Blueprint sets, in case you prefer to create the service by hand
(**New → Web Service**):

| Setting | Value |
|---|---|
| Runtime | Python 3 |
| Build command | `pip install -r requirements-serve.txt` |
| Start command | `uvicorn sluice.api:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Environment variable | `PYTHON_VERSION` = `3.12.11` |
| Instance type | Free |

## 5. Tell the site where the API is

```bash
python scripts/configure_site.py --api https://sluice-api-xxxx.onrender.com
git commit -am "Point the site at the live API"
git push
```

The `pages` workflow redeploys in under a minute. Reload the site: section 9.1
now goes from "Waking the API" to "API is up", and three things appear:

* **Send the board's input to the API** compares the server's record with the
  one computed in the tab (they should be identical: same weights, two runtimes).
* Whole-log mode gets a **Run on the API server** option.
* The SQL console gets an **on the API server** option, which queries the full
  20 MB database, with every run's predictions, instead of the copy in the tab.

Put the site address in the README (`> Live demo:` line) and on your CV.

---

## Before an interview

* Open the site a few minutes early. Loading the page wakes the API, so by the
  time you reach section 9 it is up.
* Free Render services stop after 15 minutes without traffic and each account
  gets a monthly allowance of free instance hours. One small service that
  sleeps when idle stays far inside it.
* If the API is down for any reason, nothing on the page breaks. Section 9.1
  says so and the rest runs in the browser. Say that out loud: it is a design
  decision, not an accident.
* The API is public, so each endpoint limits the work one request can ask
  for: 256 texts per batch, 2,000 warning-or-worse lines per `/mine` call, and
  SQL is read-only, one statement, cut off after three seconds
  (`sluice/api.py`).

## Updating

Every `git push` to `main` redeploys both: GitHub Actions publishes `web/`, and
Render rebuilds the API. After retraining, `python -m sluice.export` rewrites
`web/model.json` and `web/data/`; commit and push.

## Running everything locally

```bash
pip install -r requirements-serve.txt
python -m sluice.cli serve          # site and API together on http://localhost:7860
```

On `localhost` the page finds the API at its own address without any
configuration.

## Other free hosts

The site is plain static files with relative paths and no build step, so any
static host works: point it at the `web/` folder with an empty build command.

* **Cloudflare Pages**: Workers & Pages → Create → Pages → connect the
  repository; build command empty, output directory `web`.
* **Render static site**: New → Static Site, publish directory `web`. Static
  sites on Render do not sleep.
* **Azure Static Web Apps** (free plan): app location `web`, no API location,
  no build.

The API is a standard ASGI app. Anything that can run
`uvicorn sluice.api:app --host 0.0.0.0 --port $PORT` works, and the `Dockerfile`
builds a small container (API plus site) for hosts that want one.

If you move the API, run `configure_site.py --api NEW-ADDRESS` again. CORS is
open on the API (`allow_origins=["*"]`), because it serves only public,
read-only data; tighten it in `sluice/api.py` if you add anything private.

## What was and was not tested

Tested in the build environment: the API started from a clean virtual
environment containing only `requirements-serve.txt`, and every endpoint
called by `scripts/smoke_api.py`; the site served as static files from a
sub-path (as on GitHub Pages) in headless Chromium at desktop and phone
widths, with no API and with the API on a different origin (cross-origin
extraction, whole-log mining and SQL all returned the same results as the
tab); `scripts/configure_site.py` on a copy of the files.

Not tested, because the build environment cannot reach either service: the
GitHub Actions workflows and the Render Blueprint themselves. Both follow the
providers' current documentation. If a step fails, the workflow log (Actions
tab) or the Render deploy log names the line.
