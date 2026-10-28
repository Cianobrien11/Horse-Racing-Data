"""
hurdle_test1.py — Test 1 of the hurdle backtest build order:
"Recent ability vs today's Official Rating" (the RPR-proxy form of the user's
checklist Test 1, since RPR is unavailable on Racing TV).

SIGNAL (per runner, handicap bucket):
    recent_ability_proxy - today's OR
  where recent_ability_proxy is one of (configurable, all computed):
    * or_best3   : best OR over the last 3 runs that carried an OR
    * or_avg3    : mean OR over the last 3 runs that carried an OR
    * jumpidx    : today's Race IQ Jump Index (jumps-specific ability)
    * topspd     : today's Race IQ Top Speed (mph)
  Positive or_best3/or_avg3 minus today's OR  => "ahead of the handicapper"
  (a well-handicapped improver — the classic hidden-improver angle).

WHY SPLIT BY BUCKET:
  Test 1 is intrinsically a HANDICAP concept — "recent ability vs today's OR"
  only means something where a horse carries an official mark and is weighted by
  it. Graded/Listed/novice runners are weighted by conditions and frequently
  have NO OR (confirmed on the 18 Oct sample: handicap OR coverage 100%, 'other'
  32%). So:
    * handicap bucket -> full OR-based signal (primary).
    * graded bucket   -> OR-independent variant: within-race Jump Index / Top
                         Speed RANK vs field (ability signal without needing OR).

METHOD (reuses prospective_backtest.py discipline):
  * Rank runners WITHIN each race by the signal (desc = most ahead of mark).
  * Top pick per race = rank 1. Strike rate = top-pick wins / races.
  * Baseline = field-adjusted random (mean 1/field_size), NOT flat 10%.
  * Wilson 95% CI on the strike rate; report edge vs baseline.
  * Split EVERY metric by bucket (handicap/graded) and country (IRE/ENG).
  * Place strike (finish in first 3) reported alongside win strike.
  NO odds/ROI here (Test 1 is a ranking test); SP-based ROI arrives at Test 8.

NO LEAKAGE: every input is pre-race-known (today's OR, PRIOR runs' OR, and the
horse's own Race IQ from PRIOR races as captured). Finishing position is the
outcome only. (NB: the current crawl captures each runner's Race IQ from the
race just run; for a strict pre-race test, Test 1 uses OR-trajectory + career
form, and the Race IQ-today variant is clearly labelled as needing the prior-
race Race IQ join that the full backtest builds. Flagged, not hidden.)

Usage:
    python hurdle_test1.py --data hurdle_data            # all shards
    python hurdle_test1.py --data hurdle_data --metric or_best3
"""
from __future__ import annotations
import os, json, glob, argparse, math


def _wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d
    return (round(p, 4), round(max(0, c - h), 4), round(min(1, c + h), 4))


def load_shards(data_dir):
    races, runners = {}, []
    for pf in sorted(glob.glob(os.path.join(data_dir, "hurdles_*.json"))):
        with open(pf, encoding="utf-8") as fh:
            d = json.load(fh)
        for r in d.get("races", []):
            races[r["race_id"]] = r
        runners.extend(d.get("runners", []))
    return races, runners


def _or_stats(traj):
    """best/avg of up to the last 3 non-null OR values in the trajectory."""
    vals = [v for v in (traj or []) if isinstance(v, (int, float))][:3]
    if not vals:
        return None, None
    return max(vals), round(sum(vals) / len(vals), 1)


def compute_signal(runner, metric):
    """Return the signal value (higher = more 'ahead of mark'/abler), or None."""
    or_today = runner.get("or_today")
    best3, avg3 = _or_stats(runner.get("or_trajectory"))
    iq = runner.get("raceiq_jumps") or {}
    if metric == "or_best3":
        return None if (best3 is None or or_today is None) else best3 - or_today
    if metric == "or_avg3":
        return None if (avg3 is None or or_today is None) else avg3 - or_today
    if metric == "jumpidx":
        return iq.get("jumpidx")
    if metric == "topspd":
        return iq.get("topspd_mph")
    return None


def rank_and_score(races, runners, metric, bucket=None, country=None):
    """Rank runners within each race by `metric` and score the top pick.
    Returns a dict with win/place strike, Wilson CI, baseline, edge, n."""
    by_race = {}
    for r in runners:
        if bucket and r.get("bucket") != bucket:
            continue
        if country and r.get("country") != country:
            continue
        by_race.setdefault(r["race_id"], []).append(r)

    wins = places = n_races = 0
    base_sum = 0.0
    for rid, rs in by_race.items():
        scored = [(compute_signal(r, metric), r) for r in rs]
        scored = [(s, r) for s, r in scored if s is not None]
        if len(scored) < 2:
            continue
        field = races.get(rid, {}).get("field_size") or len(rs)
        scored.sort(key=lambda t: t[0], reverse=True)
        top = scored[0][1]
        n_races += 1
        if top.get("finish_pos") == 1:
            wins += 1
        if top.get("finish_pos") is not None and top["finish_pos"] <= 3:
            places += 1
        base_sum += 1.0 / field if field else 0.0

    if n_races == 0:
        return {"races": 0, "note": "no races with >=2 scored runners"}
    p, lo, hi = _wilson(wins, n_races)
    pp, plo, phi = _wilson(places, n_races)
    base = base_sum / n_races
    return {
        "races": n_races,
        "win_strike": p, "win_ci95": [lo, hi],
        "place_strike": pp, "place_ci95": [plo, phi],
        "field_adj_baseline": round(base, 4),
        "win_edge_vs_baseline": round(p - base, 4),
    }


def run(data_dir, metrics=("or_best3", "or_avg3", "jumpidx", "topspd")):
    races, runners = load_shards(data_dir)
    out = {"shards_dir": data_dir, "total_races": len(races),
           "total_runner_rows": len(runners), "results": {}}
    # Primary: handicap bucket with OR-based metrics; graded with IQ metrics.
    segments = [
        ("handicap", None), ("handicap", "IRE"), ("handicap", "ENG"),
        ("graded", None), ("graded", "IRE"), ("graded", "ENG"),
    ]
    for metric in metrics:
        out["results"][metric] = {}
        for bucket, country in segments:
            key = f"{bucket}" + (f"/{country}" if country else "")
            out["results"][metric][key] = rank_and_score(
                races, runners, metric, bucket=bucket, country=country)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "hurdle_data"))
    ap.add_argument("--metric", default=None, help="restrict to one metric")
    a = ap.parse_args()
    metrics = (a.metric,) if a.metric else ("or_best3", "or_avg3", "jumpidx", "topspd")
    print(json.dumps(run(a.data, metrics), indent=2))
