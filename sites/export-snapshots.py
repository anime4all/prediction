"""Export the source-attributed snapshots embedded in app.py for Sites."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import app as engine


def snapshot(game_id, date, away, home, *, mode):
    game = {"id": game_id, "date": date + "T22:00:00Z", "away": away, "home": home}
    with_no_local_picks = [*(
        engine.PUBLISHED_PICKS.get(game_id)
        or engine.championship_match(game)[2]
        or engine.nfl_week13_picks(game)
    ), *engine.extra_picks(game), *engine.draftkings_picks(game),
        *engine.cbs_college_picks(game), *engine.cbs_nfl_pick(game)]
    picks = {(name, market): (side, line, note, url)
             for name, market, side, line, note, url in with_no_local_picks}
    books = {}
    engine.add_published_books(game, books, {})
    return {
        "type": mode, "id": game_id or None, "date": date, "away": away, "home": home,
        "analysts": [
            {"Analyst": name, "Market": market, "Side": side, "Line": line,
             "Notes": notes, "Publisher": engine.publisher(url), "Source": url}
            for (name, market), (side, line, notes, url) in picks.items()
        ],
        "records": engine.reviewed_analysts(game, picks),
        "estimates": [[key, models] for key, models in engine.researched_probabilities(game, {}).items()],
        "books": list(books.values()),
    }


rows = [
    snapshot(engine.ACC_TITLE_GAME, "2026-12-05", "Wake Forest", "Miami Hurricanes", mode="id"),
    *[snapshot(engine.LIBERTY_GAME if first == "Jacksonville State" else "", f"2026-12-{day}",
               first, second + (" Flames" if second == "Liberty" else ""), mode="college")
      for day, first, second, *_ in engine.CHAMPIONSHIP_PICKS],
    *[snapshot("", "2026-12-06", "Team " + other, "Team " + favorite, mode="nfl")
      for other, favorite, _ in engine.NFL_WEEK13],
]
output = root / "sites" / "worker" / "snapshots.mjs"
output.write_text("// Generated from app.py by sites/export-snapshots.py.\n"
                  "export default [\n" +
                  ",\n".join("  " + json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                              for row in rows) + "\n];\n")
