# Putting Kaeru online (Render)

Kaeru runs on [Render](https://render.com) from `render.yaml` (a Render "Blueprint"). It makes:

- **kaeru-db**: a Postgres database for trips, accounts and sessions. The app makes its own
  tables on first start. The reference tables in `db/init/` are only for local Docker: the
  agents read the CSV files in `data/clean/` directly.
- **kaeru**: one web service that runs the API and the screens together
  (`scripts/render_start.sh`). The API listens only inside the service, so the internet sees just
  the screens. If either part stops, Render restarts the service.

## The free plan (chosen Nov 20)

- The service sleeps after 15 minutes with no visitors. The first visit after that takes about a
  minute. **While it sleeps, the late-hiker timer does not run.** Before a demo that relies on the
  timer, open the service in Render, go to **Settings > Instance Type**, and pick **Starter**
  (about $7 a month).
- The free database expires 30 days after it is made. That is after the Dec 3 deadline.
- There is no disk, but nothing needs one: the Notifier's sent-alert log lives in Postgres when
  `DATABASE_URL` is set (#104), so it survives a redeploy.
- Free web services can't send email (Render blocks outgoing ports 25, 465 and 587). Starter
  fixes that and the sleeping timer, so the team may pick Starter for the demo. Send one test
  email from the deployed service before relying on it.
- The Availability Monitor replays saved answers (`MONITOR_REPLAY_DIR=data/snapshots`) with one
  demo cancellation (`MONITOR_DEMO_CANCELLATION`, set in `render.yaml`). It polls every 5
  minutes, so the campsite email can take up to about 10 minutes after a trip starts watching.

## First deploy

1. The repo owner lets Render see the repo once: on GitHub, install the **Render** app
   (github.com/apps/render) and give it access to this repository.
2. Sign in at dashboard.render.com with GitHub.
3. Click **New > Blueprint**, pick this repository and the branch, and click **Connect**.
4. Render asks for the secret values (`sync: false` in `render.yaml`). Paste them from your own
   `.env`. Never commit a real value.
   - **`NPS_API_KEY` is required** while `CONDITIONS_SOURCE=live` (the default in `render.yaml`).
     Without it the closures lookup fails, every trip shows "data may be out of date", and no trip
     reaches a plan. If you have no NPS key, set `CONDITIONS_SOURCE=stub` instead.
   - **Email is our only live alert channel** (a free Twilio trial can't send our own text, PR
     #83). Fill all five `SMTP_*` values (a Gmail address with a Gmail app password works:
     `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`) and leave the three `TWILIO_*` values **blank**,
     so the Notifier doesn't try SMS first. Note that the free plan blocks outgoing mail ports, so
     emails only really go out on **Starter** (the same upgrade the late-hiker timer needs).
   - No `ANTHROPIC_API_KEY`: the Reader uses its backup rules.
   - With no `SMTP_*` and no `TWILIO_*`, alerts only go to the log, not to people (`/health`
     says so).
5. Click **Apply**. The first build takes about 5 to 10 minutes.
6. Open the service's URL (shown at the top of its page, for example `https://kaeru.onrender.com`).

After that, every merge to the branch Render watches deploys by itself.

## Checking it

- The page loads and you can create an account.
- Render's **Logs** tab shows `Uvicorn running on http://127.0.0.1:8000` and Streamlit's
  `You can now view your Streamlit app`.
- The Render **Shell** tab (paid plans only) can run
  `python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/health').read())"`.
