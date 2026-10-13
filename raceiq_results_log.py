"""
raceiq_results_log.py — log each day's Race IQ top pick and score it against
the real Racing TV result, building a durable multi-week strike-rate.

Why a new module (vs results_tracker.py)?
  results_tracker.py is AMR/market-oriented and resolves winners from The
  Racing API (free key = delayed/limited). The Race IQ automation already
  crawls Racing TV through the residential proxy, so this logger reuses THAT
  same source for both the picks (from raceiq_cache.json) and the results
  (from the Racing TV results pages), keeping one consistent data path.

Flow (run once per day by the GitHub Action, AFTER the cache is built):
  1. log_from_cache(cache_path)   — read today's raceiq_cache.json, append one
     row per race: the top Race IQ pick (+ its score, run-count, race
     coverage/confidence). Idempotent per (date, race) key.
  2. resolve_results(fetch)       — for any unresolved past row, fetch the
     Racing TV result page and record the actual winner + our pick's finishing
     position; mark win / top-3 placed.
  3. summary()                    — strike-rate (win %, place %), split by
     race confidence (high/medium/low) so we can SEE whether the low-coverage
     races are the ones dragging accuracy down.

Storage: raceiq_results_log.jsonl (one JSON row per race), committed by the
Action so history accrues in the repo. Each row:
  {date, race, course, time, pick, pick_score, pick_runs, coverage,
   confidence, resolved, winner, pick_pos, field, won, placed}
"""
from __future__ import annotations
import os
import re
import json
import datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
LOG_PATH = os.path.join(HERE, "raceiq_results_log.jsonl")
BASE = "https://www.racingtv.com"


# ---------------------------------------------------------------------------
# name normalisation (match cache names <-> result-page names)
# ---------------------------------------------------------------------------
def _norm(name: str) -> str:
    s = str(name or "").lower()
    s = re.sub(r"\((?:ire|gb|usa|fr|ger|jpn|aus|nz|can|saf|uae)\)", "", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*\d+[a-z]{0,3}$", "", s).strip()   # trailing form token
    return s


# ---------------------------------------------------------------------------
# 1. LOG TODAY'S PICKS FROM THE CACHE
# ---------------------------------------------------------------------------
def log_from_cache(cache_path: str) -> int:
    """Append one row per race (top Race IQ pick) from a built cache. Returns
    the number of new rows added. Idempotent on (date, race)."""
    if not os.path.exists(cache_path):
        print(f"[results] no cache at {cache_path}", flush=True)
        return 0
    with open(cache_path, encoding="utf-8") as fh:
        cache = json.load(fh)
    horses = cache.get("horses", {}) or {}
    date = cache.get("date") or _dt.date.today().isoformat()
    race_conf = cache.get("race_confidence", {}) or {}

    # group horses by race -> pick the top RaceIQ_Speed per race
    by_race: dict[str, list] = {}
    for key, rec in horses.items():
        if key == "__race_confidence__":
            continue
        race = rec.get("race")
        if not race:
            continue
        by_race.setdefault(race, []).append(rec)

    existing = _load_keys()
    added = 0
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        for race, recs in by_race.items():
            rkey = f"{date}|{race}"
            if rkey in existing:
                continue
            top = max(recs, key=lambda r: r.get("RaceIQ_Speed", -1))
            # race looks like "kempton-park 16:12"
            parts = race.rsplit(" ", 1)
            course = parts[0] if parts else race
            tm = parts[1] if len(parts) == 2 else ""
            conf = race_conf.get(race, {})
            row = {
                "date": date, "race": race, "course": course, "time": tm,
                "pick": top.get("name"),
                "pick_score": top.get("RaceIQ_Speed"),
                "pick_runs": top.get("iq_runs"),
                "coverage": conf.get("coverage"),
                "confidence": conf.get("confidence"),
                "resolved": False, "winner": None, "pick_pos": None,
                "field": conf.get("field"), "won": None, "placed": None,
            }
            f.write(json.dumps(row) + "\n")
            added += 1
    print(f"[results] logged {added} new race rows for {date}", flush=True)
    return added




# ---------------------------------------------------------------------------
# 2. RESOLVE RESULTS FROM RACING TV
# ---------------------------------------------------------------------------
def resolve_results(fetch, max_days_back: int = 14) -> int:
    """For each unresolved row within max_days_back, fetch its Racing TV result
    page and record winner + our pick's finishing position. `fetch(url)->text`
    is the same Playwright fetcher the crawler uses. Returns rows resolved."""
    rows = _load_all()
    if not rows:
        return 0
    today = _dt.date.today()
    resolved = 0
    for r in rows:
        if r.get("resolved"):
            continue
        try:
            d = _dt.date.fromisoformat(r["date"])
        except Exception:
            continue
        if (today - d).days > max_days_back:
            continue
        order = _fetch_finish_order(fetch, r["date"], r["course"], r["time"])
        if not order:
            continue
        pick = _norm(r.get("pick"))
        norm_order = [_norm(x) for x in order]
        pos = norm_order.index(pick) + 1 if pick in norm_order else None
        r["winner"] = order[0]
        r["pick_pos"] = pos
        r["field"] = r.get("field") or len(order)
        r["won"] = (pos == 1)
        r["placed"] = (pos is not None and pos <= 3)
        r["resolved"] = True
        resolved += 1
    if resolved:
        _rewrite(rows)
    print(f"[results] resolved {resolved} races", flush=True)
    return resolved


def _fetch_finish_order(fetch, date, course, tm):
    """Return finishing order (list of horse names) for one race, or []."""
    hhmm = str(tm).replace(":", "")
    url = f"{BASE}/results/{date}/{course}/{hhmm}"
    txt = fetch(url)
    if not txt:
        return []
    # The result page lists finishers as /profiles/horse/<slug> anchors in
    # finishing order. The crawler's fetcher appends hrefs after the innerText,
    # so pull them from the whole blob in order, de-duped.
    slugs = re.findall(r"/profiles/horse/([a-z0-9-]+)", txt)
    seen, order = set(), []
    for s in slugs:
        if s in seen:
            continue
        seen.add(s)
        order.append(s.replace("-", " "))
    return order


# ---------------------------------------------------------------------------
# 3. SUMMARY (split by confidence)
# ---------------------------------------------------------------------------
def summary() -> dict:
    rows = [r for r in _load_all() if r.get("resolved")]
    n = len(rows)
    if n == 0:
        return {"resolved_races": 0,
                "note": "No resolved races yet — fills as results come in."}

    def _rate(subset, key):
        s = [r for r in subset if r.get(key)]
        return round(len(s) / len(subset) * 100, 1) if subset else None

    out = {
        "resolved_races": n,
        "win_rate": _rate(rows, "won"),
        "place_rate": _rate(rows, "placed"),
        "by_confidence": {},
    }
    for conf in ("high", "medium", "low"):
        sub = [r for r in rows if r.get("confidence") == conf]
        if sub:
            out["by_confidence"][conf] = {
                "races": len(sub),
                "win_rate": _rate(sub, "won"),
                "place_rate": _rate(sub, "placed"),
            }
    return out


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _load_all():
    if not os.path.exists(LOG_PATH):
        return []
    out = []
    with open(LOG_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def _load_keys():
    return {f"{r.get('date')}|{r.get('race')}" for r in _load_all()}


def _rewrite(rows):
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(HERE, "raceiq_cache.json"))
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    if a.summary:
        print(json.dumps(summary(), indent=2))
    else:
        log_from_cache(a.cache)
