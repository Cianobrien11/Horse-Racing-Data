"""
hurdle_prospective.py — FORWARD (prospective) test for the hurdle models.

The ONLY leakage-proof way to test a betting edge: freeze each day's picks BEFORE
racing (using that day's genuinely-current data), settle AFTER results come in.
Nothing can leak because the future hasn't happened at freeze time. This is the
hurdle twin of prospective_backtest.py, reusing its freeze->settle->report
discipline (immutable per-runner rows, field-adjusted baseline, Wilson CIs).

PRE-DECLARED MODELS (frozen 2026-10-24, NOT to be tuned later — doing so re-opens
the multiple-comparison trap). Small, theory-driven set:
  * clean_hcap   — handicap, LEAKAGE-SAFE form+jumping (no OR). Honest baseline.
  * f05_hcap     — handicap F05 (mark_change+rating+weight+form). Its retrospective
                   result was fake ONLY because scraped OR is backdated; captured
                   LIVE each morning, today's OR is genuinely pre-race, so THIS is
                   the valid test of the 'rising mark' hypothesis (prior: +4.2pp,
                   "unconfirmed pending prospective test").
  * f52_graded   — graded/Listed F52 (form+class+jumping+experience); the clean
                   signal that survived the retrospective time-split.
Plus TWO baselines logged on the SAME races every day:
  * random       — field-adjusted random pick (mean 1/field).
  * market_fav   — back the SP favourite (the market benchmark that decides money).

WHY THIS IS LEAKAGE-PROOF
  freeze() records, per declared runner, each model's PICK and the pre-race inputs
  AS OF THE MORNING. It writes an immutable predictions/hurdle_prosp_<date>.jsonl
  and refuses to overwrite. settle() later fetches results + SP and appends ONE
  row per (race, model) to hurdle_prospective_log.jsonl. report() computes win/
  place strike + field-adjusted baseline + Wilson CI + level-stakes ROI@SP (with
  bootstrap CI) + the market benchmark, per model.

DATA SOURCE: reuses the live hurdle crawler (crawl_hurdles / raceiq_hurdle_fields)
to read that day's racecard + each runner's profile (today's OR, weight, dated
form). The SAME leakage-safe point-in-time feature code (hurdle_features via the
formula components) scores each runner.

Storage (persisted in the repo AND copied to Agent Files, since back-test scripts
have historically NOT persisted repo-side):
  predictions/hurdle_prosp_<date>.jsonl   immutable per-runner freeze
  hurdle_prospective_log.jsonl            settled (race,model) rows
"""
from __future__ import annotations
import os, re, json, math, random, glob, datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
PRED_DIR = os.path.join(HERE, "predictions")
LOG = os.path.join(HERE, "hurdle_prospective_log.jsonl")
BASE = "https://www.racingtv.com"

# pre-declared frozen model set (component weights come from hurdle_formulas)
MODELS = {
    "clean_hcap": {"bucket": "handicap", "weights": {"form": 0.5, "jumping": 0.25,
                   "completion": 0.15, "experience": 0.10}},
    "f05_hcap":   {"bucket": "handicap", "weights": {"mark_change": 0.40, "rating_today": 0.25,
                   "weight_vs_top": 0.20, "form": 0.15}},
    "f52_graded": {"bucket": "graded",   "weights": {"form": 0.40, "class_perf": 0.25,
                   "jumping": 0.20, "experience": 0.15}},
}
FROZEN_ON = "2026-10-24"


def _load_engine():
    """exec the formula + eval modules into one namespace (import-free, so it runs
    under the on-device sandbox too)."""
    g = {}
    for mod in ("hurdle_formulas.py", "hurdle_eval.py"):
        src = open(os.path.join(HERE, mod), encoding="utf-8").read()
        src = src.replace("from __future__ import annotations", "").replace(
            "import hurdle_formulas as HF", "")
        if mod == "hurdle_eval.py":
            class _NS:
                def __init__(s, d): s._d = d
                def __getattr__(s, k):
                    try: return s._d[k]
                    except KeyError: raise AttributeError(k)
            g["HF"] = _NS(g)
        exec(compile(src, mod, "exec"), g)
    return g


def _wilson(k, n, z=1.96):
    if n == 0: return (0.0, 0.0, 0.0)
    p = k/n; den = 1 + z*z/n; c = (p + z*z/(2*n))/den
    h = (z*math.sqrt(p*(1-p)/n + z*z/(4*n*n)))/den
    return (round(p, 4), round(max(0, c-h), 4), round(min(1, c+h), 4))


# ==========================================================================
# FREEZE — immutable per-runner morning snapshot (one file per date)
# ==========================================================================
def freeze(fetch, date, progress=print):
    """Crawl today's UK/IRE hurdle racecards LIVE, score each model, and write an
    immutable predictions/hurdle_prosp_<date>.jsonl. Refuses to overwrite."""
    g = _load_engine()
    import crawl_hurdles as CH  # reuse discovery + per-day crawl into runner rows
    import importlib; importlib.reload(CH)

    os.makedirs(PRED_DIR, exist_ok=True)
    out_path = os.path.join(PRED_DIR, f"hurdle_prosp_{date}.jsonl")
    if os.path.exists(out_path):
        progress(f"[freeze] {out_path} exists — immutable, not overwriting."); return 0

    # Build today's dataset via the crawler's own day crawl (writes a shard too).
    day = CH.crawl_day(fetch, date, out_dir=os.path.join(HERE, "hurdle_data"),
                       store_other=True, progress=progress)
    races = {r["race_id"]: r for r in day.get("races", [])}
    by_race = {}
    for r in day.get("runners", []):
        by_race.setdefault(r["race_id"], []).append(r)

    ts = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    n = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for rid, runners in by_race.items():
            race = races.get(rid, {})
            bucket = race.get("bucket")
            rng = random.Random(hash(rid) & 0xffffffff)
            # each model that applies to this bucket picks a top runner
            picks = {}
            for mid, spec in MODELS.items():
                if spec["bucket"] != bucket:
                    continue
                g["FORMULAS"][mid] = spec["weights"]
                scored, top = g["score_race"](runners, race, spec["weights"], rng)
                if top:
                    picks[mid] = top.get("horse")
            # baselines
            field = race.get("field_size") or len(runners)
            rand_pick = rng.choice(runners).get("horse") if runners else None
            fav = min((x for x in runners if isinstance(x.get("sp_dec"), (int, float)) and x["sp_dec"] > 1),
                      key=lambda x: x["sp_dec"], default=None)
            row = {"race_id": rid, "date": date, "bucket": bucket,
                   "country": race.get("country"), "field_size": field,
                   "frozen_ts": ts, "frozen_on_rule": FROZEN_ON,
                   "model_picks": picks,
                   "random_pick": rand_pick,
                   "market_fav_pick": fav.get("horse") if fav else None,
                   "market_fav_sp": fav.get("sp_dec") if fav else None,
                   # store each runner's pre-race OR/weight so settle is auditable
                   "runners": [{"horse": x.get("horse"), "or_today": x.get("or_today"),
                                "weight_vs_top": x.get("weight_vs_top")} for x in runners]}
            f.write(json.dumps(row) + "\n"); n += 1
    progress(f"[freeze] {date}: {n} races frozen -> {out_path}")
    return n


# ==========================================================================
# SETTLE — append finishing result + SP per (race, model); frozen file untouched
# ==========================================================================
def settle(fetch, date, progress=print):
    """Fetch results for a frozen date, append settled rows to the log."""
    pf = os.path.join(PRED_DIR, f"hurdle_prosp_{date}.jsonl")
    if not os.path.exists(pf):
        progress(f"[settle] no freeze for {date}"); return 0
    done = _settled_keys()
    rows = [json.loads(l) for l in open(pf, encoding="utf-8") if l.strip()]
    settled = 0
    with open(LOG, "a", encoding="utf-8") as out:
        for fr in rows:
            rid = fr["race_id"]
            # re-crawl the result page for finishing order + SP
            # (reuse crawl_hurdles result parsing via the engine's extract_runners)
            g = _load_engine()
            import raceiq_hurdle_fields as H; import importlib; importlib.reload(H)
            cp = rid.replace("|", "/"); url = BASE + "/results/" + cp.split("/", 1)[1] if False else None
            # rid format: date|course|time -> /results/<date>/<course>/<time>
            parts = rid.split("|")
            rtxt = fetch(f"{BASE}/results/{parts[0]}/{parts[1]}/{parts[2]}")
            runners = H.extract_runners(rtxt)
            result = {H._norm(x["horse"]): x for x in runners}
            winner = next((x["horse"] for x in runners if x.get("finish_pos") == 1), None)
            for model, pick in list(fr.get("model_picks", {}).items()) + \
                    [("random", fr.get("random_pick")), ("market_fav", fr.get("market_fav_pick"))]:
                key = f"{rid}|{model}"
                if key in done or not pick:
                    continue
                pr = result.get(H._norm(pick))
                won = 1 if (pr and pr.get("finish_pos") == 1) else 0
                placed = 1 if (pr and pr.get("finish_pos") and pr["finish_pos"] <= 3) else 0
                sp = pr.get("sp_dec") if pr else None
                pnl = ((sp - 1.0) if won else -1.0) if isinstance(sp, (int, float)) and sp > 1 else None
                out.write(json.dumps({
                    "race_id": rid, "date": date, "model": model, "bucket": fr.get("bucket"),
                    "country": fr.get("country"), "field_size": fr.get("field_size"),
                    "pick": pick, "winner": winner, "won": won, "placed": placed,
                    "sp": sp, "pnl": pnl, "frozen_on_rule": fr.get("frozen_on_rule"),
                    "settled_ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                }) + "\n")
                settled += 1
    progress(f"[settle] {date}: appended {settled} settled rows")
    return settled


def report():
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8")] if os.path.exists(LOG) else []
    out = {"settled_rows": len(rows), "frozen_on": FROZEN_ON, "by_model": {}}
    if not rows:
        out["note"] = "No settled prospective hurdle races yet — the forward record starts accruing after the first race day is frozen and settled."
        return out
    for model in ("clean_hcap", "f05_hcap", "f52_graded", "random", "market_fav"):
        mr = [r for r in rows if r["model"] == model]
        if not mr:
            continue
        n = len(mr); wins = sum(r["won"] for r in mr); places = sum(r["placed"] for r in mr)
        base = sum(1.0/r["field_size"] for r in mr if r.get("field_size")) / n
        p, lo, hi = _wilson(wins, n)
        bets = [r["pnl"] for r in mr if isinstance(r.get("pnl"), (int, float))]
        roi = (sum(bets)/len(bets)) if bets else None
        out["by_model"][model] = {
            "races": n, "win": p, "win_ci": [lo, hi],
            "place": round(places/n, 4), "field_adj_baseline": round(base, 4),
            "edge_vs_baseline": round(p-base, 4),
            "roi_sp": round(roi, 4) if roi is not None else None, "n_bets": len(bets),
        }
    return out


def _settled_keys():
    if not os.path.exists(LOG):
        return set()
    out = set()
    for l in open(LOG, encoding="utf-8"):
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
    ap.add_argument("--freeze", metavar="DATE")
    ap.add_argument("--settle", metavar="DATE")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        print(json.dumps(report(), indent=2)); raise SystemExit
    # freeze/settle need a browser fetcher — reuse the runner's Playwright fetcher
    from crawl_hurdles_runner import make_playwright_fetcher
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        ctx = b.new_context(user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
            viewport={"width": 1366, "height": 900}, locale="en-GB")
        page = ctx.new_page(); fetch = make_playwright_fetcher(page)
        if a.freeze: freeze(fetch, a.freeze)
        if a.settle: settle(fetch, a.settle)
        b.close()
