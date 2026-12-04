# Dinh Predictions — native website migration

This branch is a first-stage native frontend and Python API, not a published site. The production Streamlit branch remains main.

## Local development

Run from the repository root:

```sh
python -m pip install -r requirements-native.txt
python -m uvicorn native_api:api --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Set ODDS_API_KEY in the server environment if live odds are required. Never put API keys in browser JavaScript, repository files, or query parameters.

## Implementation

- Responsive native HTML/CSS/JS, no Streamlit browser interface or iframe.
- FastAPI adapter reuses the existing Python calculations, source snapshots, data feeds and SQLite history logic from app.py.
- NFL and college football schedules, matchup forecast, sportsbook odds, model comparisons, ranked selections, analyst records, team statistics, injuries, betting splits, observed line history.
- Missing feeds remain labeled; stored historical records and source snapshots are not automatically current.
- The server still imports Streamlit for existing engine functions and cached decorators. A later phase should extract the engine into framework-independent modules.

## Before production publishing

- Run syntax checks, automated tests with mocked providers and end-to-end live feed tests.
- Confirm ChatGPT Sites supports this Python runtime, secrets, outbound requests, and persistent storage. If not, adapt the server to the supported runtime before publishing.
- Configure persistent SQLite storage or migrate historical data to the site's database; existing Streamlit-hosted database contents are not transferred by this branch.
- Protect public endpoints with rate limits, cache controls and usage quotas; add authentication if needed.
- Restore and verify remaining feature parity: full roster, detailed weather, Kalshi/Robinhood market views, source-specific model links and automated refresh. Validate mobile and desktop in real browsers.
- Do not change or retire main until deployment and feature parity are verified.

Proposed hostname: dinhpredictions.chatgpt.site (availability unverified).


## ChatGPT Sites deployment using a separate Python host

Build the Python service with `Dockerfile.native` and deploy it on an HTTPS
container host. Mount a writable persistent volume at `/data` for SQLite and
run one replica. Set `ODDS_API_KEY` and a strong random
`NATIVE_BACKEND_TOKEN` using the Python host's secret settings. The container
requires the token for all routes.

Configure the ChatGPT Sites Worker with `NATIVE_BACKEND_ORIGIN` pointing at
the Python host's HTTPS origin and store the same `NATIVE_BACKEND_TOKEN` as a
runtime secret. Package `sites/index.js` at `dist/server/index.js`.
Keep the Site owner-private while testing authenticated access, upstream odds,
and persistence after a backend restart.

## Sites-native Worker

The Sites-native implementation lives in `sites/worker`. It serves the native
dashboard, schedule and matchup endpoints without the separate Python host.
The tracked Python service and Docker setup remain available as a separate
deployment option.

Set the Sites project ID and D1 binding `DB` in the local hosting manifest.
Install with `npm --prefix sites ci` and build with
`npm --prefix sites run build`. Sites applies the tracked initial D1 migration
from `drizzle/`. Configure `ODDS_API_KEY` as a Sites runtime secret to enable
The Odds API. The key stays on the Worker and is never included in responses.
Published analyst and sportsbook snapshots come from the tracked Python
source and can be regenerated with `python sites/export-snapshots.py`.
