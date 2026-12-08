"""predicted_odds.py - our chance and fair odds for every runner, and an overpriced / short label.

Method (walk-forward tested 8 Dec 2026 on 1,080 unseen runners):
  1. start from the MORNING price with the bookmaker margin removed (the market's fair chance)
  2. each factor tag nudges it by its shrunk log A/E in that race type (flat / hurdle / chase),
     fitted ONLY on races already settled:  w = ln((winners + 8) / (expected + 8))
  3. strength ALPHA = 0.3 (best on unseen races; stronger made predictions worse)
  4. re-normalise per race -> our chance; fair odds = 1 / chance
Labels (pre-declared, tests T19/T20):
  Looks overpriced          ratio 1.15-1.40, morning price 4/1-10/1 (5.0-11.0 dec), not a hurdle
  Shorter than it should be ratio < 0.80
  Fair                      otherwise     (ratio = our chance / market chance)
Ratio > 1.40 is capped and shown as Fair: on unseen races those big disagreements won 0 of 22.

Usage:  python predicted_odds.py --fit     (nightly, after settle: writes odds_model.json)
        imported by handicap_breakdown --freeze: apply_race(race) adds runner["odds"] to the LOCKED card.
"""
import json, math, os, sys, datetime as dt
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "odds_model.json")
ALPHA, K, MIN_RUNNERS = 0.3, 8, 40
SKIP = ("m: ", "reliability", "verdict: ", "o: ")
VERSION = "odds-v1-2026-12-08"


def _fair(race_runners, key="morning_price"):
    pr = [h for h in race_runners if isinstance(h.get(key), (int, float)) and h[key] > 1]
    if len(pr) < 0.7 * len(race_runners) or len(race_runners) < 4: return None
    bk = sum(1 / h[key] for h in pr); miss = len(race_runners) - len(pr)
    return {id(h): ((1 / h[key]) / bk * (1 - 0.03 * miss)) if h in pr else 0.03 for h in race_runners}


def fit():
    import factor_tracker as FT
    races, cards = FT.load()
    rows = FT.runner_rows(races, cards)
    # morning-price fair chance per settled runner
    mp = {(rid, h["horse"]): h.get("morning_price") for rid, c in cards.items() for h in c.get("runners", [])}
    by = {}
    for r in races:
        for h in r.get("runners", []): pass
    for x in rows:
        by.setdefault(x["race_id"], []).append(x)
    # rows lack horse names: rebuild via log order (runner_rows keeps log order and skips no-SP runners)
    logh = {r["race_id"]: [h["horse"] for h in r.get("runners", []) if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1] for r in races}
    W = {}
    for code in ("flat", "hurdle", "chase"):
        sub = []
        for rid, rs in by.items():
            if rs[0]["code"] != code: continue
            names = logh.get(rid, [])
            if len(names) != len(rs): continue
            tmp = [dict(morning_price=mp.get((rid, n))) for n in names]
            f = _fair(tmp)
            if not f: continue
            for x, t in zip(rs, tmp): sub.append((x, f[id(t)]))
        tc = Counter(t for x, _ in sub for t in x["tags"] if not t.startswith(SKIP))
        w = {}
        for t, c in tc.items():
            if c < MIN_RUNNERS: continue
            hit = [(x, q) for x, q in sub if t in x["tags"]]
            a = sum(1 for x, _ in hit if x["fp"] == 1); e = sum(q for _, q in hit)
            w[t] = round(math.log((a + K) / (e + K)), 4)
        W[code] = dict(weights=w, runners=len(sub))
    out = dict(version=VERSION, alpha=ALPHA, fitted=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
               races=len(by), by_code=W)
    json.dump(out, open(MODEL, "w", encoding="utf-8"), indent=1)
    return out


def load_model():
    try: return json.load(open(MODEL, encoding="utf-8"))
    except Exception: return None


def runner_tags(h, race):
    tags = set(h.get("tags") or [])
    try:
        import handicap_assess as HA
        tags |= set(HA.learn_tags(h, race) or [])
    except Exception: pass
    try:
        import factor_tracker as FT
        tags |= set(FT.new_tags(h, race))
    except Exception: pass
    if h.get("verdict"): tags.add("verdict: " + h["verdict"])
    return tags


def label(ratio, mp, code):
    if ratio is None: return None
    if ratio < 0.80: return "Shorter than it should be"
    if 1.15 <= ratio <= 1.40 and mp and 5.0 <= mp <= 11.0 and code != "hurdle": return "Looks overpriced"
    return "Fair"


_STD = [(1.2, "1/5"), (1.25, "1/4"), (1.33, "1/3"), (1.4, "2/5"), (1.5, "1/2"), (1.62, "8/13"), (1.67, "4/6"), (1.73, "8/11"),
        (1.8, "4/5"), (1.91, "10/11"), (2.0, "Evs"), (2.1, "11/10"), (2.25, "5/4"), (2.38, "11/8"), (2.5, "6/4"), (2.62, "13/8"),
        (2.75, "7/4"), (3.0, "2/1"), (3.25, "9/4"), (3.5, "5/2"), (3.75, "11/4"), (4.0, "3/1"), (4.33, "10/3"), (4.5, "7/2"),
        (5.0, "4/1"), (5.5, "9/2"), (6.0, "5/1"), (6.5, "11/2"), (7.0, "6/1"), (7.5, "13/2"), (8.0, "7/1"), (8.5, "15/2"),
        (9.0, "8/1"), (10.0, "9/1"), (11.0, "10/1"), (12.0, "11/1"), (13.0, "12/1"), (15.0, "14/1"), (17.0, "16/1"), (19.0, "18/1"),
        (21.0, "20/1"), (26.0, "25/1"), (34.0, "33/1"), (41.0, "40/1"), (51.0, "50/1"), (67.0, "66/1"), (101.0, "100/1"), (151.0, "150/1"), (201.0, "200/1")]


def _frac(d):
    """Nearest standard bookmaker price (by implied chance)."""
    if not d: return ""
    return min(_STD, key=lambda z: abs(1 / z[0] - 1 / d))[1]


def apply_race(race, model=None):
    """Add runner['odds'] = {chance, market, ratio, fair_dec, fair, label, version} using the morning price.
    Called at lock time so the prediction is frozen before the off."""
    model = model or load_model()
    run = [h for h in race.get("runners", []) if not (h.get("card") or {}).get("nr")]
    if not model or not run: return race
    f = _fair(run)
    if not f: return race
    w = (model.get("by_code", {}).get(race.get("code")) or {}).get("weights", {})
    a = model.get("alpha", ALPHA)
    s = {id(h): f[id(h)] * math.exp(a * sum(w.get(t, 0) for t in runner_tags(h, race))) for h in run}
    tot = sum(s.values()) or 1
    for h in run:
        m, q = s[id(h)] / tot, f[id(h)]
        ratio = m / q if q else None
        mp = h.get("morning_price")
        h["odds"] = dict(chance=round(100 * m, 1), market=round(100 * q, 1), ratio=round(ratio, 2) if ratio else None,
                         fair_dec=round(1 / m, 2) if m else None, fair=_frac(1 / m) if m else "",
                         label=label(ratio, mp, race.get("code")), version=model.get("version", VERSION))
    return race


if __name__ == "__main__":
    if "--fit" in sys.argv or len(sys.argv) == 1:
        m = fit()
        print(f"[odds] fitted {m['races']} races: " + ", ".join(f"{k} {v['runners']} runners / {len(v['weights'])} factors" for k, v in m["by_code"].items()))
