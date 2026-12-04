"""Native website API. Reuses the existing prediction engine; no Streamlit UI."""
from pathlib import Path
import os
from secrets import compare_digest
from datetime import datetime
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import app as engine

api = FastAPI(title="Dinh Predictions", docs_url=None, redoc_url=None, openapi_url=None)
WEB = Path(__file__).parent / "native"
api.mount("/assets", StaticFiles(directory=WEB), name="assets")

@api.middleware("http")
async def authorize_backend(request: Request, call_next):
    expected = os.environ.get("NATIVE_BACKEND_TOKEN")
    if expected or os.environ.get("PREDICTIONS_REQUIRE_AUTH") == "1":
        supplied = request.headers.get("authorization", "").encode("utf-8")
        if not expected or not compare_digest(supplied, f"Bearer {expected}".encode("utf-8")):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)

@api.get("/")
def home():
    return FileResponse(WEB / "index.html")

def rounds_for(league):
    if league not in engine.LEAGUES:
        raise HTTPException(400, "Unsupported league")
    return engine.schedule_rounds(league)

def get_games(league, week):
    rounds = rounds_for(league)
    if week not in rounds:
        raise HTTPException(400, "Unknown schedule week")
    start, end = rounds[week]
    games, issues = engine.schedule(league, str(start), str(end))
    games = engine.round_games(games, (start, end), week)
    return sorted(games, key=lambda g: g["date"]), issues

@api.get("/api/rounds")
def rounds(league: str = "College Football"):
    values = rounds_for(league)
    today = engine.pd.Timestamp.now(tz=engine.CENTRAL).date()
    default = next((label for label, (_, end) in values.items() if today <= end), list(values)[-1])
    return {"rounds": list(values), "default": default}

@api.get("/api/games")
def games(league: str, week: str):
    try:
        rows, issues = get_games(league, week)
        return {"games": rows, "issues": issues}
    except RuntimeError:
        raise HTTPException(503, "Schedule feed is unavailable")

@api.get("/api/matchup")
def matchup(league: str, week: str, game_id: str = Query(pattern=r"^[0-9]+$")):
    try:
        games, issues = get_games(league, week)
    except RuntimeError:
        raise HTTPException(503, "Schedule feed is unavailable")
    game = next((g for g in games if str(g["id"]) == game_id), None)
    if game is None:
        raise HTTPException(404, "Matchup not found in this schedule")
    game = dict(game, sport_slug=engine.LEAGUES[league])
    warnings = list(issues)
    try:
        detail = engine.summary(league, game_id)
    except RuntimeError:
        detail = {}
        warnings.append("ESPN matchup details unavailable.")
    year = game.get("season") or (int(game["date"][:4]) - (int(game["date"][5:7]) < 3))
    teams, logs = [], []
    for tid in (game["aid"], game["hid"]):
        try:
            stats, results = engine.stats(engine.team_games(league, tid, year), tid, game["date"])
        except RuntimeError:
            stats, results = engine.stats([], tid, game["date"])
            warnings.append("One team history feed is unavailable.")
        teams.append(stats)
        logs.append(results)
    score = engine.projection(*teams, league, neutral=game.get("neutral") or game_id == engine.ACC_TITLE_GAME)
    score_source = "Gridiron scoring baseline using season scoring and points allowed."
    if score is None and game_id == engine.ACC_TITLE_GAME:
        score = (27, 31)
        score_source = "Published Oddschecker score forecast (snapshot)"
    elif score is None and league == "College Football":
        school, same_order, _ = engine.championship_match(game)
        if school:
            published = engine.CHAMPIONSHIP_SCORES[school]
            score = published if same_order else published[::-1]
            score_source = "Published Covers model score projection (snapshot)"
    live_rows = []
    key = os.environ.get("ODDS_API_KEY", "")
    if key:
        try:
            feed, _, fetched = engine.odds_feed(league, key)
            live_rows = engine.odds_rows(feed, game)
        except (RuntimeError, engine.requests.RequestException, ValueError, KeyError):
            warnings.append("Odds API feed unavailable.")
    else:
        warnings.append("Odds API is not configured on this server.")
    splits, splits_url, splits_live = engine.betting_splits(game, league)
    existing = {r["Market"] for r in live_rows if r["Book"] == "DraftKings"}
    dk_rows = [dict(r, Book="DraftKings", Feed="DraftKings Network", Source=splits_url) for r in splits] if splits_live else []
    live_rows.extend(r for r in dk_rows if r["Market"] not in existing)
    books, _ = engine.sportsbook_table(game, detail, live_rows)
    picks = engine.analyst_picks("Live", game)
    analysts = [{"Analyst": name, "Market": market, "Pick": engine.pick_description(game, market, side, line),
                 "Notes": notes, "Publisher": engine.publisher(url), "Source": url}
                for (name, market), (side, line, notes, url) in picks.items()]
    recent = [{"Team": game[side], "Opponent": g["away"] if is_home else g["home"],
               "Date": g["date"][:10], "Score": f"{p}–{q}", "Result": "Win" if p > q else "Loss" if p < q else "Tie"}
              for side, log in zip(("away", "home"), logs) for p, q, is_home, g in reversed(log[-5:])]
    injuries = [{"Team": group.get("team", {}).get("displayName"), "Player": (item.get("athlete") or {}).get("displayName"), "Status": item.get("status")}
                for group in detail.get("injuries") or [] for item in group.get("injuries") or []]
    try:
        history = [{"Book": b, "Feed": f, "Observed": obs, "Home spread": line, "Last checked": checked}
                   for b, f, obs, line, checked in engine.record_spreads(game, detail, live_rows)]
    except engine.sqlite3.Error:
        history = []
        warnings.append("Spread history storage unavailable.")
    return {"game": game, "score": score, "score_source": score_source, "books": books,
            "analysts": analysts, "analyst_records": engine.reviewed_analysts(game, picks),
            "probabilities": engine.probability_rows(game, score, logs, books),
            "ranked": engine.ranked_picks(game, detail, books, picks), "teams": teams, "recent": recent,
            "injuries": injuries, "history": history, "splits": splits, "splits_source": splits_url,
            "splits_live": splits_live, "warnings": warnings, "retrieved": engine.now()}

