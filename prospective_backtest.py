"""
prospective_backtest.py — frozen, immutable, pre-race prospective back-test.

Implements the "Race IQ Edge — Back-testing Procedure":
  * FREEZE one row per DECLARED RUNNER before racing (never backfilled).
  * SETTLE results afterwards into a per-race summary (frozen file untouched).
  * REPORT ranking metrics with uncertainty + a FIELD-ADJUSTED random baseline
    (avg of 1/field, NOT a flat 10%). ROI only when real pre-race odds exist.

Why a NEW module (vs raceiq_results_log.py): the procedure requires things the
old logger does not do — a row for EVERY runner (not just the top pick), an
auto-derived model-version stamp, a prediction timestamp, THREE models logged
in parallel (Candidate A + two baselines), and the field-adjusted baseline. It
also writes to the structured workbook log tabs, not a one-pick-per-race JSONL.

The 219-race historical holdout is BURNED (used to pick the 0.50 weight), so it
is development data now. This module gathers an UNTOUCHED prospective test on
future races only.

Models logged in parallel every day (same races, head-to-head):
  A: fsp_led       — RaceIQ_Speed from raceiq_amr (last-run FSP primary, w=0.50)
  B: last_fsp      — pure last-run FSP
  C: topspd        — pure Top Speed rank (lower = better)
  D: stride        — mean stride length (raw figure, higher=better)
  E: fsprank       — mean within-race FSP rank (lower=better); stress-tested challenger
  F: fsprank_padj  — PACE-ADJUSTED FSP: mean(prior fsp_pct - 3*vs_par_s), higher=better.
                     Added 2026-10-16. Best signal in the 285-day study (beat raw FSP
                     +4.7pp paired, 5/5 walk-forward folds). Reviewer-audited: under the
                     pre-race-eligible definition the paired CI is [+0.0,+9.1] — a PROMISING
                     challenger to confirm prospectively, NOT a confirmed edge. Depends on
                     iq_fsp_pace_adj, now captured by the live pipeline (vs_par via
                     raceiq_pipeline.parse_vspar -> raceiq_amr aggregate -> cache -> data_feed).

Storage (committed by the Action so history accrues):
  predictions/predictions_YYYY-MM-DD.jsonl   immutable per-runner freeze
  prospective_race_log.jsonl                 one settled row per (race, model)
No value is ever written back into a predictions_*.jsonl after creation.
"""
from __future__ import annotations
import os
import re
import json
import glob
import datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
PRED_DIR = os.path.join(HERE, "predictions")
RACE_LOG = os.path.join(HERE, "prospective_race_log.jsonl")
BASE = "https://www.racingtv.com"

# ---- model version: auto-derived so the record stays honest on any change ----
# Bump pieces here when the model config changes; the string is stamped on every
# frozen row and recorded in the Change Log.
MODEL_CONFIG = {
    "primary": "last_fsp",      # primary signal
    "fsp_primary_w": 0.50,      # blend weight (raceiq_amr LAST_FSP_PRIMARY_W)
    "full_trust_runs": 3,       # sparse-history shrinkage
    "ncl_flag": False,          # Newcastle flag REMOVED 2026-10-14 (CI overlapped, 39 races)
}

# ---- FROZEN selection hypothesis (declared 2026-10-14, before forward data) -----
# The ONLY signal that survived the winners+losers test on the 549-race historical
# set: FSP's top pick is a conditional edge in SMALL-FIELD STAYING races, NOT a
# universal one (full-pop held-out: ALL races -0.7 vs baseline; staying&field<=10
# +15.7 held-out / +7.4 full-sample, proper per-race baseline). n is small (24
# held-out) so this is a HYPOTHESIS under forward test, not a validated edge.
# bet_eligible(race) marks the races this rule says to act on, so report() can
# track its FORWARD strike rate separately from the all-races population. Frozen:
# do not re-tune on data already seen; evaluate only on new races.
BET_RULE = {"name": "staying_smallfield_v1", "band": "staying", "max_field": 10}

def _furlongs(dist):
    import re as _re
    if not dist:
        return None
    f = 0.0
    for pat, mult in ((r"(\d+)\s*m\b", 8.0), (r"(\d+)\s*f\b", 1.0), (r"(\d+)\s*y\b", 1/220.0)):
        mm = _re.search(pat, str(dist))
        if mm:
            f += float(mm.group(1)) * mult
    return f or None

def bet_eligible(distance, field_size):
    """True if the race matches the frozen staying & small-field selection rule."""
    fl = _furlongs(distance)
    band = "staying" if (fl is not None and fl >= 10) else ("sprint" if (fl is not None and fl <= 6.5) else "mile")
    try:
        fs = int(field_size)
    except (TypeError, ValueError):
        return False
    return band == BET_RULE["band"] and fs <= BET_RULE["max_field"]
def model_version() -> str:
    c = MODEL_CONFIG
    return (f"fsp-primary-{c['fsp_primary_w']:.2f}+shrink{c['full_trust_runs']}"
            + ("+ncl-flag" if c["ncl_flag"] else ""))


def _norm(name: str) -> str:
    s = str(name or "").lower()
    s = re.sub(r"\((?:ire|gb|usa|fr|ger|jpn|aus|nz|can|saf|uae)\)", "", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s*\d+[a-z]{0,3}$", "", s).strip()
    return s


# ==========================================================================
# 1. FREEZE — one immutable row per declared runner, three models in parallel
# ==========================================================================
def freeze_predictions(cache_path: str) -> int:
    """Snapshot every runner in every race in today's cache, with each model's
    score+rank. Writes an immutable predictions/predictions_<date>.jsonl. Refuses
    to overwrite an existing freeze for that date (immutability). Returns rows."""
    if not os.path.exists(cache_path):
        print(f"[freeze] no cache at {cache_path}", flush=True)
        return 0
    with open(cache_path, encoding="utf-8") as fh:
        cache = json.load(fh)
    horses = {k: v for k, v in (cache.get("horses") or {}).items()
              if k != "__race_confidence__"}
    date = cache.get("date") or _dt.date.today().isoformat()
    race_conf = cache.get("race_confidence", {}) or {}

    os.makedirs(PRED_DIR, exist_ok=True)
    out_path = os.path.join(PRED_DIR, f"predictions_{date}.jsonl")
    if os.path.exists(out_path):
        print(f"[freeze] {out_path} already exists — immutable, not overwriting.", flush=True)
        return 0

    # group runners by race
    by_race: dict[str, list] = {}
    for key, rec in horses.items():
        race = rec.get("race")
        if race:
            r = dict(rec); r["_key"] = key
            by_race.setdefault(race, []).append(r)

    ts = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    ver = model_version()
    n = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for race, recs in by_race.items():
            field = len(recs)
            conf = race_conf.get(race, {})
            # ----- three model scores per runner -----
            # A: fsp_led — the cache's RaceIQ_Speed (already last-FSP-primary)
            # B: last_fsp — iq_fsp_last; C: topspd — iq_topspd_rank_avg (asc)
            def rank_by(key, higher_better=True):
                vals = [(r, r.get(key)) for r in recs if r.get(key) is not None]
                if not vals:
                    return {}
                vals.sort(key=lambda t: t[1], reverse=higher_better)
                return {id(r): i + 1 for i, (r, _) in enumerate(vals)}
            rk_A = rank_by("RaceIQ_Speed", True)
            rk_B = rank_by("iq_fsp_last", True)
            rk_C = rank_by("iq_topspd_rank_avg", False)   # lower rank = better
            rk_D = rank_by("iq_stride_avg", True)          # D: stride (raw figure, higher=better)
            rk_E = rank_by("iq_fsp_rank_avg", False)       # E: avg FSP-rank (lower=better) — stress-tested challenger
            rk_F = rank_by("iq_fsp_pace_adj", True)        # F: pace-adjusted FSP (higher=better) — mean(prior fsp_pct - 3*vs_par_s)
            parts = race.split(" ")
            course = " ".join(parts[:-1]) if len(parts) > 1 else race
            off = parts[-1] if len(parts) > 1 else ""
            for r in recs:
                row = {
                    "race_id": f"{date}|{race}", "date": date, "course": course,
                    "off_time": off, "field_size": field,
                    "surface": conf.get("surface"), "distance": conf.get("distance"),
                    "horse": r.get("name") or r.get("_key"),
                    "declared": True, "model_version": ver, "prediction_ts": ts,
                    "score_fsp_led": r.get("RaceIQ_Speed"),
                    "rank_fsp_led": rk_A.get(id(r)),
                    "score_last_fsp": r.get("iq_fsp_last"),
                    "rank_last_fsp": rk_B.get(id(r)),
                    "score_topspd": r.get("iq_topspd_rank_avg"),
                    "rank_topspd": rk_C.get(id(r)),
                    "score_stride": r.get("iq_stride_avg"),
                    "rank_stride": rk_D.get(id(r)),
                    "score_fsprank": r.get("iq_fsp_rank_avg"),
                    "rank_fsprank": rk_E.get(id(r)),
                    "score_fsp_padj": r.get("iq_fsp_pace_adj"),
                    "rank_fsp_padj": rk_F.get(id(r)),
                    "iq_runs": r.get("iq_runs"),
                    "confidence": conf.get("confidence"),
                    "bet_rule": BET_RULE["name"],
                    "bet_eligible": bet_eligible(conf.get("distance"), field),
                    # odds unknown pre-race from a reliable source -> MISSING, never backfilled
                    "pre_race_odds": None, "odds_ts": None, "market_favourite": None,
                }
                f.write(json.dumps(row) + "\n")
                n += 1
    print(f"[freeze] {date}: froze {n} runner rows ({len(by_race)} races), model={ver} -> {out_path}", flush=True)
    return n


# ==========================================================================
# 2. SETTLE — append finishing positions to the per-race log (frozen file kept)
# ==========================================================================
def settle_results(fetch, max_days_back: int = 10) -> int:
    """For each frozen predictions file whose races are unsettled, fetch the
    Racing TV result, and append one settled row PER MODEL to prospective_race_log.
    Returns number of (race,model) rows settled."""
    done = _settled_keys()
    settled = 0
    today = _dt.date.today()
    for pf in sorted(glob.glob(os.path.join(PRED_DIR, "predictions_*.jsonl"))):
        date = os.path.basename(pf)[len("predictions_"):-len(".jsonl")]
        try:
            d = _dt.date.fromisoformat(date)
        except ValueError:
            continue
        if (today - d).days > max_days_back:
            continue
        rows = [json.loads(l) for l in open(pf, encoding="utf-8") if l.strip()]
        by_race: dict[str, list] = {}
        for r in rows:
            by_race.setdefault(r["race_id"], []).append(r)
        for race_id, runners in by_race.items():
            for model in ("fsp_led", "last_fsp", "topspd", "stride", "fsprank", "fsprank_padj"):
                if f"{race_id}|{model}" in done:
                    continue
            # fetch result once per race
            any_unsettled = any(f"{race_id}|{m}" not in done
                                for m in ("fsp_led", "last_fsp", "topspd", "stride", "fsprank", "fsprank_padj"))
            if not any_unsettled:
                continue
            course = runners[0]["course"]; off = runners[0]["off_time"]
            order = _fetch_finish_order(fetch, date, course, off)
            if not order:
                continue
            norm_order = [_norm(x) for x in order]
            winner = order[0]
            field = runners[0]["field_size"]
            with open(RACE_LOG, "a", encoding="utf-8") as f:
                for model, rk_key in (("fsp_led", "rank_fsp_led"),
                                      ("last_fsp", "rank_last_fsp"),
                                      ("topspd", "rank_topspd"),
                                      ("stride", "rank_stride"),
                                      ("fsprank", "rank_fsprank"),
                                      ("fsprank_padj", "rank_fsp_padj")):
                    if f"{race_id}|{model}" in done:
                        continue
                    ranked = [r for r in runners if r.get(rk_key)]
                    if not ranked:
                        continue
                    top = min(ranked, key=lambda r: r[rk_key])
                    pick = _norm(top["horse"])
                    pos = norm_order.index(pick) + 1 if pick in norm_order else None
                    wrow = next((r for r in runners if _norm(r["horse"]) == _norm(winner)), None)
                    winner_rank = wrow.get(rk_key) if wrow else None
                    row = {
                        "race_id": race_id, "date": date, "course": course,
                        "off_time": off, "field_size": field, "model": model,
                        "model_version": runners[0]["model_version"],
                        "winner": winner, "top_pick": top["horse"],
                        "top_pick_won": 1 if pos == 1 else 0,
                        "top_pick_pos": pos,
                        "winner_model_rank": winner_rank,
                        "winner_in_top3": 1 if (winner_rank and winner_rank <= 3) else 0,
                        "field_adj_random": round(1.0 / field, 4) if field else None,
                        "bet_eligible": bool(runners[0].get("bet_eligible")),
                        "bet_rule": runners[0].get("bet_rule"),
                        "locked_before_off": True,
                        "roi_note": "no pre-race odds captured",
                    }
                    f.write(json.dumps(row) + "\n")
                    settled += 1
    print(f"[settle] appended {settled} (race,model) settled rows", flush=True)
    return settled


def _fetch_finish_order(fetch, date, course, off):
    slug = _norm(course).replace(" ", "-")
    hhmm = str(off).replace(":", "")
    txt = fetch(f"{BASE}/results/{date}/{slug}/{hhmm}")
    if not txt:
        return []
    slugs = re.findall(r"/profiles/horse/([a-z0-9-]+)", txt)
    seen, order = set(), []
    for s in slugs:
        if s not in seen:
            seen.add(s); order.append(s.replace("-", " "))
    return order


# ==========================================================================
# 3. REPORT — ranking metrics with uncertainty + field-adjusted baseline
# ==========================================================================
def _wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = (z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)) / denom
    return (round(p, 4), round(max(0, centre - half), 4), round(min(1, centre + half), 4))


def report() -> dict:
    rows = [json.loads(l) for l in open(RACE_LOG, encoding="utf-8")] if os.path.exists(RACE_LOG) else []
    out = {"settled_race_model_rows": len(rows), "by_model": {}}
    if not rows:
        out["note"] = "No settled prospective races yet. Build the sample first."
        return out
    for model in ("fsp_led", "last_fsp", "topspd", "stride", "fsprank", "fsprank_padj"):
        mr = [r for r in rows if r["model"] == model]
        if not mr:
            continue
        n = len(mr)
        wins = sum(r["top_pick_won"] for r in mr)
        top3 = sum(r["winner_in_top3"] for r in mr)
        base = sum(r["field_adj_random"] or 0 for r in mr) / n
        p, lo, hi = _wilson(wins, n)
        out["by_model"][model] = {
            "races": n, "win_rate": p, "win_ci95": [lo, hi],
            "winner_top3_rate": round(top3 / n, 4),
            "field_adj_baseline": round(base, 4),
            "edge_vs_baseline": round(p - base, 4),
            "roi": None, "roi_note": "no pre-race odds captured",
        }

    # FROZEN BET-RULE tracking (fsp_led model, bet-eligible races only) — the
    # staying/small-field hypothesis under forward test. Reported separately so a
    # high strike on a small subset never hides overall coverage/performance.
    elig = [r for r in rows if r["model"] == "fsp_led" and r.get("bet_eligible")]
    if elig:
        n = len(elig); wins = sum(r["top_pick_won"] for r in elig)
        base = sum(r["field_adj_random"] or 0 for r in elig) / n
        p, lo, hi = _wilson(wins, n)
        out["bet_rule"] = {
            "rule": elig[0].get("bet_rule"),
            "eligible_races": n,
            "all_races": len([r for r in rows if r["model"] == "fsp_led"]),
            "win_rate": p, "win_ci95": [lo, hi],
            "field_adj_baseline": round(base, 4),
            "edge_vs_baseline": round(p - base, 4),
            "note": "Hypothesis under forward test (historical: +15.7 held-out, n=24). "
                    "Needs ~50-100 eligible forward races for a verdict.",
        }
    else:
        out["bet_rule"] = {"eligible_races": 0,
                           "note": "No bet-eligible (staying & field<=10) races settled yet."}
    return out


# ---- helpers ----
def _settled_keys():
    if not os.path.exists(RACE_LOG):
        return set()
    out = set()
    for l in open(RACE_LOG, encoding="utf-8"):
        l = l.strip()
        if l:
            try:
                r = json.loads(l); out.add(f"{r['race_id']}|{r['model']}")
            except json.JSONDecodeError:
                continue
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(HERE, "raceiq_cache.json"))
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        print(json.dumps(report(), indent=2))
    elif a.freeze:
        freeze_predictions(a.cache)
    else:
        print("use --freeze (before racing) or --report")
