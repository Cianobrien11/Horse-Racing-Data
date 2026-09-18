"""
results_tracker.py — record predictions and score them against real results.

Flow:
  1. log_predictions(races)  — append today's per-race top AMR pick + market fav
     to predictions_log.jsonl (one row per race).
  2. update_results()        — fetch finished results from The Racing API,
     match each logged (unresolved) race by race_id, record the actual winner,
     and mark whether the AMR top pick and the market favourite won.
  3. performance_summary()   — aggregate hit-rates + a simple level-stakes P/L
     for the AMR top pick vs "back the market favourite".

Storage: a JSONL file next to the app (predictions_log.jsonl). Each line:
  {race_id, date, course, time, amr_pick, amr_pick_odds, market_fav,
   resolved(bool), winner, amr_correct(bool), market_correct(bool)}

Honest limits:
  * On a free API key, results are delayed (a day to ~a week), so races won't
    resolve immediately — that's expected.
  * Level-stakes P/L uses the AMR pick's decimal odds when available; if odds
    are missing (free tier), P/L is not computed (hit-rate still is).
"""

import os
import re
import json
import datetime as _dt

LOG_PATH = os.path.join(os.path.dirname(__file__), "predictions_log.jsonl")
RACING_API_BASE = "https://api.theracingapi.com/v1"


def _today():
    return _dt.date.today().isoformat()


# ==============================================================================
# 1. LOG PREDICTIONS
# ==============================================================================
def log_predictions(races):
    """races: list of dicts from the API route (each has race_id, course, time,
    runners[] sorted by amr_prob desc). Appends one row per race if not already
    logged for that race_id."""
    logged = _load_logged_ids()
    added = 0
    with open(LOG_PATH, "a", encoding="utf-8") as f:   # utf-8 for Windows safety
        for race in races:
            rid = str(race.get("race_id"))
            if not rid or rid in logged:
                continue
            runners = race.get("runners", [])
            if not runners:
                continue
            amr_pick = runners[0]                       # top AMR-rated
            # market favourite = lowest decimal odds among runners with odds
            with_odds = [r for r in runners if r.get("odds")]
            market_fav = min(with_odds, key=lambda r: r["odds"]) if with_odds else None
            row = {
                "race_id": rid,
                "date": _today(),
                "course": race.get("course"),
                "time": race.get("time"),
                "amr_pick": amr_pick.get("name"),
                "amr_pick_odds": amr_pick.get("odds"),
                "market_fav": market_fav.get("name") if market_fav else None,
                "resolved": False,
                "winner": None,
                "amr_correct": None,
                "market_correct": None,
            }
            f.write(json.dumps(row) + "\n")
            added += 1
    return added


# ==============================================================================
# 2. UPDATE RESULTS
# ==============================================================================
def update_results():
    """Fetch results and resolve any unresolved logged races. Returns count resolved."""
    rows = _load_all()
    unresolved = [r for r in rows if not r.get("resolved")]
    if not unresolved:
        return 0

    winners = _fetch_result_winners()   # {race_id: winning_horse_name}
    if not winners:
        return 0

    resolved = 0
    for r in rows:
        if r.get("resolved"):
            continue
        w = winners.get(str(r["race_id"]))
        if not w:
            continue
        r["winner"] = w
        r["amr_correct"] = (_norm(r.get("amr_pick")) == _norm(w))
        r["market_correct"] = (_norm(r.get("market_fav")) == _norm(w)) if r.get("market_fav") else None
        r["resolved"] = True
        resolved += 1

    if resolved:
        _rewrite(rows)
    return resolved


def _fetch_result_winners():
    """Return {race_id: winner_name} from The Racing API results endpoints."""
    import requests
    user = os.environ.get("RACING_API_USER")
    pw = os.environ.get("RACING_API_PASS")
    if not (user and pw):
        return {}
    auth = (user, pw)
    winners = {}
    for ep in ("standard", "free"):           # try richer first, fall back
        try:
            resp = requests.get(f"{RACING_API_BASE}/results/today/{ep}",
                                auth=auth, timeout=30)
            if resp.status_code in (401, 403, 404):
                continue
            resp.raise_for_status()
            data = resp.json()
            for res in data.get("results", []) or []:
                rid = str(res.get("race_id"))
                for run in res.get("runners", []) or []:
                    pos = str(run.get("position") or run.get("pos") or "")
                    if pos == "1":
                        winners[rid] = run.get("horse")
                        break
            if winners:
                break
        except Exception:
            continue
    return winners


# ==============================================================================
# 3. PERFORMANCE SUMMARY
# ==============================================================================
def performance_summary():
    rows = [r for r in _load_all() if r.get("resolved")]
    n = len(rows)
    if n == 0:
        return {"resolved_races": 0, "note": "No resolved races yet. "
                "Predictions log fills daily; results resolve once the API "
                "returns finishing positions (delayed on a free key)."}
    amr_hits = sum(1 for r in rows if r.get("amr_correct"))
    mkt_rows = [r for r in rows if r.get("market_correct") is not None]
    mkt_hits = sum(1 for r in mkt_rows if r.get("market_correct"))

    # level-stakes P/L for AMR pick (1 unit per race) where odds known
    pl_rows = [r for r in rows if r.get("amr_pick_odds")]
    pl = 0.0
    for r in pl_rows:
        if r.get("amr_correct"):
            pl += float(r["amr_pick_odds"]) - 1.0     # win: (odds-1) profit
        else:
            pl -= 1.0                                  # lose: -1 stake

    return {
        "resolved_races": n,
        "amr_hit_rate": round(amr_hits / n * 100, 1),
        "market_hit_rate": round(mkt_hits / len(mkt_rows) * 100, 1) if mkt_rows else None,
        "amr_level_stakes_pl": round(pl, 2) if pl_rows else None,
        "amr_level_stakes_races": len(pl_rows),
    }


# ==============================================================================
# HELPERS
# ==============================================================================
def _norm(name):
    """Normalise a horse name for robust matching between racecards and results.

    Handles the common mismatch sources: country suffixes like "(IRE)"/"(GB)",
    punctuation/apostrophes, and inconsistent whitespace/case.
    """
    s = str(name or "").lower().strip()
    s = re.sub(r"\s*\([a-z]{2,3}\)\s*$", "", s)   # drop trailing country code e.g. "(ire)"
    s = re.sub(r"[^a-z0-9 ]", "", s)               # drop apostrophes/punctuation
    s = re.sub(r"\s+", " ", s).strip()            # collapse whitespace
    return s


def _load_all():
    if not os.path.exists(LOG_PATH):
        return []
    out = []
    with open(LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def _load_logged_ids():
    return {str(r["race_id"]) for r in _load_all()}


def _rewrite(rows):
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
