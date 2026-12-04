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
