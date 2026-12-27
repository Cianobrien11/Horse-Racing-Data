"""
app.py — Flask backend for the horse racing predictions website.

Endpoints:
    GET  /                       -> serves the web page (templates/index.html)
    GET  /api/predictions/today  -> JSON: today's races with model predictions
    GET  /api/health             -> health check (shows data source)

Run locally:
    pip install flask numpy pandas requests
    python app.py
    # open http://127.0.0.1:5000

REAL DATA: set env vars RACING_API_USER / RACING_API_PASS (in Render's
Environment tab). data_feed.fetch_todays_races() then returns real cards;
with no key it falls back to synthetic data so the app always runs.

IMPORTANT (deploy): the model trains LAZILY on the first prediction request,
NOT at import time. Training the from-scratch model at startup on a small
free instance took longer than the platform's port-bind timeout, causing
"no open ports detected" deploy failures. Lazy init lets gunicorn bind the
port immediately.
"""

import os
import re
import threading
import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template, request

from model import PredictionService, FEATURES, generate_data
from data_feed import fetch_todays_races as feed_fetch  # real feed (auto-detects key)
import results_tracker  # log predictions + score vs real results

app = Flask(__name__)

# ---- Lazy, thread-safe model init (do NOT train at import time) -------------
_SERVICE = None
_SERVICE_LOCK = threading.Lock()


def get_service():
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = PredictionService().train()
    return _SERVICE


# Synthetic display names — ONLY used when the feed provides no real names.
_rng = np.random.default_rng(7)
PREFIX = ["Thunder","Silent","Royal","Midnight","Golden","Lucky","Storm","Native","Flying","Diamond",
          "Northern","Celtic","Rapid","Bold","Shadow","Emerald","Crimson","Silver","Iron","Swift"]
SUFFIX = ["Runner","Star","Dancer","Bullet","Spirit","Legend","Arrow","Blaze","Whisper","Empire",
          "Crown","Comet","Baron","Fury","Knight","Breeze","Quest","Rebel","Saint","Wind"]
JOCKEYS = ["R. Moore","W. Buick","O. Murphy","T. Marquand","H. Doyle","C. Soumillon","J. Crowley","K. Shoemark"]
TRAINERS = ["A. O'Brien","J. Gosden","W. Mullins","C. Appleby","A. Balding","R. Varian","K. Burke","M. Johnston"]
COURSES = ["Leopardstown","Ascot","The Curragh","Newmarket","Cheltenham","Goodwood","York","Sandown"]


def _val(row, *keys, default=None):
    for k in keys:
        if k in row.index and pd.notna(row[k]):
            return row[k]
    return default


_COURSE_SLUG_RE = re.compile(r"/results/(\d{4}-\d{2}-\d{2})/([a-z0-9-]+)/(\d{3,4})")


def _prior_runs(finishes):
    """Turn the cache's `finishes` (a list of Racing TV result URLs, newest
    first) into structured prior-run objects for the 'where' evidence view:
    {date, course, time, url}. Returns [] when absent/unparseable. This is the
    provenance of each horse's Race IQ score — the actual past races measured."""
    if not isinstance(finishes, list):
        return []
    out = []
    for u in finishes:
        m = _COURSE_SLUG_RE.search(str(u))
        if not m:
            continue
        date, course, hhmm = m.group(1), m.group(2), m.group(3)
        out.append({
            "date": date,
            "course": course.replace("-", " ").title(),
            "time": f"{hhmm[:2]}:{hhmm[2:]}",
            "url": "https://www.racingtv.com" + str(u) if str(u).startswith("/") else str(u),
        })
    return out


def _decorate(race_id, group):
    group = group.sort_values("amr_prob", ascending=False)
    runners = []
    for _, row in group.iterrows():
        name = _val(row, "horse", "name")
        # Clean a trailing days/flags token that can leak from the racecard
        # anchor text, e.g. "Fram Castle (IRE)30CD" -> "Fram Castle (IRE)".
        disp_name = str(name) if name is not None else f"{_rng.choice(PREFIX)} {_rng.choice(SUFFIX)}"
        disp_name = re.sub(r"(?<=[a-z\)])\d+[A-Z]{0,3}$", "", disp_name).strip()
        runners.append(dict(
            name=disp_name,
            jockey=str(_val(row, "jockey", default=_rng.choice(JOCKEYS))),
            trainer=str(_val(row, "trainer", default=_rng.choice(TRAINERS))),
            odds=round(float(row["odds"]), 2) if pd.notna(row.get("odds")) else None,
            opening_odds=round(float(row["opening_odds"]), 2) if pd.notna(row.get("opening_odds")) else None,
            model_prob=round(float(row["model_prob"]) * 100, 1),
            market_prob=round(float(row["market_prob"]) * 100, 1) if pd.notna(row.get("market_prob")) else None,
            amr_prob=round(float(row["amr_prob"]) * 100, 1) if pd.notna(row.get("amr_prob")) else None,
            raceiq_speed=(round(float(row["RaceIQ_Speed"]), 1)
                          if pd.notna(row.get("RaceIQ_Speed"))
                          else (round(float(row["raceiq_speed"]), 1) if pd.notna(row.get("raceiq_speed")) else None)),
            iq_fsp_avg=round(float(row["iq_fsp_avg"]), 1) if pd.notna(row.get("iq_fsp_avg")) else None,
            iq_topspd_rank_avg=round(float(row["iq_topspd_rank_avg"]), 1) if pd.notna(row.get("iq_topspd_rank_avg")) else None,
            iq_runs=int(row["iq_runs"]) if pd.notna(row.get("iq_runs")) else None,
            iq_trust=round(float(row["iq_trust"]), 2) if pd.notna(row.get("iq_trust")) else None,
            iq_fsp_rank_avg=round(float(row["iq_fsp_rank_avg"]), 1) if pd.notna(row.get("iq_fsp_rank_avg")) else None,
            iq_topspd_avg=round(float(row["iq_topspd_avg"]), 1) if pd.notna(row.get("iq_topspd_avg")) else None,
            iq_stride_avg=round(float(row["iq_stride_avg"]), 2) if pd.notna(row.get("iq_stride_avg")) else None,
            iq_stride_rank_avg=round(float(row["iq_stride_rank_avg"]), 1) if pd.notna(row.get("iq_stride_rank_avg")) else None,
            iq_accel_avg=round(float(row["iq_accel_avg"]), 2) if pd.notna(row.get("iq_accel_avg")) else None,
            iq_accel_rank_avg=round(float(row["iq_accel_rank_avg"]), 1) if pd.notna(row.get("iq_accel_rank_avg")) else None,
            iq_fsp_last=round(float(row["iq_fsp_last"]), 2) if pd.notna(row.get("iq_fsp_last")) else None,
            iq_fsp_pace_adj=round(float(row["iq_fsp_pace_adj"]), 1) if pd.notna(row.get("iq_fsp_pace_adj")) else None,
            finishes=(str(row["finishes"]) if isinstance(row.get("finishes"), str) and row.get("finishes") else None),
            prior_runs=_prior_runs(row.get("finishes")),
            spark=(row["spark"] if isinstance(row.get("spark"), list) else None),
        ))
    # race_id may be a string (real API, e.g. 'rac_32297905458') or int (synthetic).
    try:
        i = int(race_id)
    except (ValueError, TypeError):
        i = abs(hash(str(race_id))) % 100000   # stable numeric fallback for display defaults
    course = _val(group.iloc[0], "course")
    time = _val(group.iloc[0], "time", "race_time")
    dist = _val(group.iloc[0], "distance")
    going = _val(group.iloc[0], "going")
    _r0 = group.iloc[0]
    iq_cov = _r0.get("iq_coverage") if hasattr(_r0, "get") else None
    iq_conf = _r0.get("iq_confidence") if hasattr(_r0, "get") else None
    iq_conf_reason = _r0.get("iq_confidence_reason") if hasattr(_r0, "get") else None
    return dict(
        race_id=str(race_id),
        iq_coverage=round(float(iq_cov), 3) if pd.notna(iq_cov) else None,
        iq_confidence=str(iq_conf) if (iq_conf is not None and pd.notna(iq_conf)) else None,
        iq_confidence_reason=(str(iq_conf_reason)
                              if (iq_conf_reason is not None and pd.notna(iq_conf_reason))
                              else None),
        course=str(course) if course is not None else str(_rng.choice(COURSES)),
        time=str(time) if time is not None else f"{13 + i // 2}:{'00' if i % 2 == 0 else '30'}",
        distance=str(dist) if dist is not None else f"{_rng.choice([5,6,7,8,10,12,14,16])}f",
        going=str(going) if going is not None else str(_rng.choice(["Good","Good to Firm","Good to Soft","Soft","Heavy"])),
        field_size=len(runners),
        runners=runners,
    )



# ==============================================================================
# AMR RATING (value-weighted) — same weights as the daily schedule / live page
# ==============================================================================
AMR_WEIGHTS = dict(market=.15, speed=.25, form=.22, suitability=.22,
                   connections=.11, handicap=.05)


def _add_amr(df):
    """Add an 'amr_prob' column: value-weighted rating normalised per race.

    Components use the feature columns already on df (from data_feed). Missing
    signals sit at a neutral 0.5 so they don't distort. Market component comes
    from market_prob when present, else from the model's odds-implied prob.
    """
    import numpy as _np
    d = df.copy()

    def _norm(s):
        s = _np.asarray(s, float)
        rng = _np.nanmax(s) - _np.nanmin(s)
        if not _np.isfinite(rng) or rng == 0:
            return _np.full(len(s), 0.5)
        return (s - _np.nanmin(s)) / rng

    # form: lower recent_form (avg finish pos) is better -> invert
    form = 1.0 - _norm(d.get("recent_form", 5.0))
    speed = _np.full(len(d), 0.5)  # neutral unless a speed feed is wired
    suit = _norm(d.get("sire_sr_distance", 0.5)) if "sire_sr_distance" in d else _np.full(len(d), 0.5)
    conn = _norm(d.get("trainer_sr", 0.5)) if "trainer_sr" in d else _np.full(len(d), 0.5)
    hcap = _np.full(len(d), 0.5)
    mkt = d["market_prob"].fillna(1.0 / d["odds"]) if "market_prob" in d else 1.0 / d["odds"]
    mkt = _np.asarray(mkt, float)

    raw = (AMR_WEIGHTS["market"] * _np.nan_to_num(mkt, nan=0.1) +
           AMR_WEIGHTS["speed"] * speed +
           AMR_WEIGHTS["form"] * _np.nan_to_num(form, nan=0.5) +
           AMR_WEIGHTS["suitability"] * _np.nan_to_num(suit, nan=0.5) +
           AMR_WEIGHTS["connections"] * _np.nan_to_num(conn, nan=0.5) +
           AMR_WEIGHTS["handicap"] * hcap)
    d["_amr_raw"] = raw
    # normalise per race to sum to 1
    d["amr_prob"] = d.groupby("race_id")["_amr_raw"].transform(lambda x: x / x.sum())
    return d


# ==============================================================================
# ROUTES
# ==============================================================================
# ---- Hurdle scorecards: the site's main (and only visible) page -------------
# Old model pages are HIDDEN, not deleted: they now live under /legacy and /legacy/results.
import json as _json, glob as _glob, datetime as _dt
from best_bet import pick_best_bet
import handicap_review as _HR
import handicap_assess as _HA
_CB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "course_bias.json")
_CB = _json.load(open(_CB_PATH, encoding="utf-8"))["courses"] if os.path.exists(_CB_PATH) else {}


def _course_bias(course, going):
    c = _CB.get(re.sub(r"[^a-z]", "", str(course or "").lower()))
    if not c:
        return None
    g = str(going or "").lower()
    gk = "Heavy" if "heavy" in g else "Good to Soft" if ("good to soft" in g or "good to yielding" in g) \
        else "Soft" if ("soft" in g or "yield" in g) else "Good" if ("good" in g or "firm" in g) else None
    if gk and c.get(gk) and c[gk]["races"] >= 12:
        b = dict(c[gk]); b["scope"] = f"{gk} at this course"
    elif c.get("ALL"):
        b = dict(c["ALL"]); b["scope"] = "this course, all going"
    else:
        return None
    b["label"] = ("Front-runner bias" if b["led"] >= 55 else "Hold-up friendly" if b["led"] <= 42 else "Fair")
    b["cls"] = "fr" if b["led"] >= 55 else "hu" if b["led"] <= 42 else "fair"
    return b
_PRED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "predictions")
_FWD_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scorecard_forward_log.jsonl")


def _uk_today():
    try:
        import zoneinfo
        return _dt.datetime.now(zoneinfo.ZoneInfo("Europe/London")).date().isoformat()
    except Exception:
        return _dt.date.today().isoformat()


def _scorecard_dates():
    out = []
    for p in _glob.glob(os.path.join(_PRED_DIR, "scorecard_*.json")):
        m = re.search(r"scorecard_(\d{4}-\d{2}-\d{2})\.json$", p)
        if m:
            out.append(m.group(1))
    return sorted(out, reverse=True)


def _forward_rows():
    rows = []
    if os.path.exists(_FWD_LOG):
        for line in open(_FWD_LOG, encoding="utf-8"):
            try:
                rows.append(_json.loads(line))
            except Exception:
                pass
    return rows


def _record(rows):
    if not rows:
        return None
    n = len(rows)
    pnl = [r["pnl"] for r in rows if r.get("pnl") is not None]
    fp = [r["fav_pnl"] for r in rows if r.get("fav_pnl") is not None]
    rules = []
    for key, label in (("rule_fav_narrowed", "Rule bet: top pick = fav 6/4 or shorter (not UK hcap, 7+ runners, under 3m)"),
                       ("rule_skip4", "Top pick at 4/1 or shorter"),
                       ("rule_ire_skip3", "Ireland: top pick at 3/1 or shorter"),
                       ("rule_bias_prominent", "Top pick races prominently at a front-runner-bias course (recorded only)")):
        rs = [r for r in rows if r.get(key)]
        p = [r["pnl"] for r in rs if r.get("pnl") is not None]
        rules.append(dict(label=label, bets=len(rs),
                          win=round(100 * sum(1 for r in rs if r.get("won")) / len(rs), 1) if rs else None,
                          roi=round(100 * sum(p) / (10 * len(p)), 1) if p else None))
    for key, label in (("rule_holdup_fair", "Hold-up types at fairer courses (recorded only, every qualifying runner)"),
                       ("rule_holdup_3m", "Hold-up types at 3m+ (recorded only, every qualifying runner)"),
                       ("rule_drop_1to4", "Handicap: dropped 1-4 lbs since last run (recorded only)"),
                       ("rule_drop_5plus", "Handicap: dropped 5+ lbs - warning group (recorded only)")):
        b = [x for r in rows for x in r.get("holdup_bets", []) if x.get("rule") == key and isinstance(x.get("sp"), (int, float))]
        p = [(x["sp"] - 1) * 10 if x.get("finish") == 1 else -10 for x in b]
        rules.append(dict(label=label, bets=len(b), win=round(100 * sum(x.get("finish") == 1 for x in b) / len(b), 1) if b else None,
                          roi=round(100 * sum(p) / (10 * len(p)), 1) if p else None))
    return dict(races=n, days=len({r["date"] for r in rows}),
                top_half=round(100 * sum(1 for r in rows if r.get("top_half")) / n, 1),
                random_half=round(100 * sum((r["runners"] // 2) / r["runners"] for r in rows if r.get("runners")) / n, 1),
                win=round(100 * sum(1 for r in rows if r.get("won")) / n, 1),
                pl=round(sum(pnl)), roi=round(100 * sum(pnl) / (10 * len(pnl)), 1) if pnl else None,
                fav_win=round(100 * sum(1 for r in rows if r.get("fav_won")) / n, 1),
                fav_roi=round(100 * sum(fp) / (10 * len(fp)), 1) if fp else None, rules=rules)


def _best_bet_record(fwd):
    """Forward record of the best bet: for each locked day, the best bet is that day's
    rule-qualifying top pick, so its result is the top-pick row in the forward log."""
    by = {r["race_id"]: r for r in fwd}
    out = []
    for d in _scorecard_dates():
        try:
            rows = _json.load(open(os.path.join(_PRED_DIR, f"scorecard_{d}.json"), encoding="utf-8"))
        except Exception:
            continue
        b = pick_best_bet(rows)
        if b and b["race_id"] in by:
            out.append(by[b["race_id"]])
    if not out:
        return None
    p = [r["pnl"] for r in out if r.get("pnl") is not None]
    return dict(bets=len(out), win=round(100 * sum(1 for r in out if r.get("won")) / len(out), 1),
                pl=round(sum(p)), roi=round(100 * sum(p) / (10 * len(p)), 1) if p else None)


def _frac(dec):
    if not dec:
        return ""
    if abs(dec - 2.0) < 0.01:
        return "Evs"
    best = None
    for den in (1, 2, 3, 4, 5, 6, 8, 10, 11, 13, 20):
        num = round((dec - 1) * den)
        if num <= 0:
            continue
        err = abs((num / den + 1) - dec)
        if best is None or err < best[0] - 1e-9:
            best = (err, num, den)
    return f"{best[1]}/{best[2]}" if best else f"{dec:.2f}"


def _build_cards(rows, results):
    races = {}
    for r in rows:
        races.setdefault(r["race_id"], []).append(r)
    cards = []
    for rid, hs in races.items():
        hs.sort(key=lambda h: h.get("rank", 99))
        h0 = hs[0]
        _pr = [h.get("morning_price") for h in hs if h.get("morning_price")]
        _book = sum(1 / p for p in _pr) if len(_pr) == len(hs) else None   # needs every runner priced
        horses = []
        for h in hs:
            flags = [f for f in (h.get("flags") or "").split(", ") if f and not f.startswith(("AGREE", "WARNING: favourite"))]
            mp = h.get("morning_price")
            horses.append(dict(rank=h.get("rank"), horse=h.get("horse"), score=h.get("score"),
                               adj=h.get("adj_score") if h.get("country") == "ENG" and mp else None,
                               win_pct=h.get("win_pct"), fair=h.get("fair_odds"), price=_frac(mp),
                               mkt=round(100 / mp / _book, 1) if (mp and _book) else None,
                               mkt_raw=h.get("market_pct"), top=h.get("rank") == 1, fav=bool(h.get("is_fav")),
                               rule=bool(h.get("rule_fav_narrowed")),
                               agree="AGREE" in (h.get("flags") or ""),
                               warn="WARNING" in (h.get("flags") or ""), flags=flags,
                               rtv_pace=h.get("rtv_pace")))
        cards.append(dict(race_id=rid, time=h0.get("time") or "", course=h0.get("course"), country=h0.get("country"),
                          type=h0.get("type"), grade=h0.get("grade"), going=h0.get("going"),
                          distance=h0.get("distance"), n=h0.get("runners") or len(hs), horses=horses,
                          book=round(100 * _book, 1) if _book else None,
                          bias=_course_bias(h0.get("course"), h0.get("going")),
                          rule_bet=any(x["rule"] for x in horses), result=results.get(rid)))
    cards.sort(key=lambda c: c["time"])
    return cards


@app.route("/")
def home():
    from flask import redirect
    q = request.query_string.decode()
    return redirect("/racecards" + (("?" + q) if q else ""))


@app.route("/scores")
def index():
    tab = "tomorrow" if request.args.get("tab") == "tomorrow" else "today"
    today = _uk_today()
    dates = _scorecard_dates()

    def _load(name):
        p = os.path.join(_PRED_DIR, name)
        return _json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None

    is_preview = False
    if tab == "tomorrow":
        want = request.args.get("date") or (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat()
        rows = _load(f"scorecard_{want}.json")
        if rows is None:
            rows = _load(f"preview_{want}.json"); is_preview = rows is not None
    else:
        want = request.args.get("date") or today
        rows = _load(f"scorecard_{want}.json")
        if rows is None and want == today:
            rows = _load(f"preview_{want}.json"); is_preview = rows is not None
        if rows is None and not request.args.get("date") and dates:
            want = dates[0]; rows = _load(f"scorecard_{want}.json")
    rows = rows or []
    fwd = _forward_rows()
    results = {}
    for r in fwd:
        if r.get("date") == want:
            results[r["race_id"]] = dict(finish=r.get("finish"), won=r.get("won"), sp=r.get("sp"))
    cards = _build_cards(rows, results)
    frozen = min((r.get("frozen_ts") for r in rows if r.get("frozen_ts")), default=None)
    best = pick_best_bet(rows) if rows else None
    if best:
        best["price"] = _frac(best["morning_price"])
        best["result"] = results.get(best["race_id"])
    return render_template("scorecards.html", tab=tab, is_preview=is_preview, best=best,
                           best_record=_best_bet_record(fwd),
                           card_date=(want if rows or tab == "today" else None),
                           is_today=(want == today), dates=dates[:14], frozen_ts=frozen,
                           record=_record(fwd) if tab == "today" else None,
                           uk=[c for c in cards if c["country"] == "ENG"],
                           ire=[c for c in cards if c["country"] == "IRE"],
                           other=[c for c in cards if c["country"] not in ("ENG", "IRE")])


_AMAP_P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "course_abbrev_map.json")
_AMAP = _json.load(open(_AMAP_P, encoding="utf-8")) if os.path.exists(_AMAP_P) else {}


@app.route("/sw.js")
def service_worker():
    from flask import send_from_directory
    r = send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), "sw.js", mimetype="application/javascript")
    r.headers["Cache-Control"] = "no-cache"; return r


@app.route("/winners")
def winners_page():
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = [_json.loads(l) for l in open(logp, encoding="utf-8") if l.strip()] if os.path.exists(logp) else []
    # older settled rows: fill course / going / type from the frozen card if the review lacks them
    cache = {}
    for r in log:
        v = r.get("review")
        if not v or v.get("course"): continue
        d = r.get("date") or r["race_id"].split("|")[0]
        if d not in cache:
            fp = os.path.join(_PRED_DIR, f"handicap_{d}.json")
            cache[d] = {x["race_id"]: x for x in _json.load(open(fp, encoding="utf-8"))} if os.path.exists(fp) else {}
        rc = cache[d].get(r["race_id"]) or {}
        v.update(course=rc.get("course") or r["race_id"].split("|")[1].replace("-", " ").title(), code=rc.get("code") or r.get("code"),
                 going=rc.get("going"), going_grp=_HA.going_group(rc.get("going")), cls=rc.get("cls"), distance=rc.get("distance"),
                 trip=_HA.trip_band(rc.get("distance"), rc.get("code") or r.get("code")), time=rc.get("time"), date=d, race_id=r["race_id"])
    a_ = request.args
    data = _HA.winners_page_data(log, a_.get("course", ""), a_.get("code", ""), a_.get("going", ""), a_.get("trip", ""))
    bt_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_new_measures.json")
    bt = _json.load(open(bt_p, encoding="utf-8")) if os.path.exists(bt_p) else None
    return render_template("winners.html", d=data, pace=_HR.pace_record(), bt=bt, f=dict(course=a_.get("course", ""), code=a_.get("code", ""),
                                                          going=a_.get("going", ""), trip=a_.get("trip", "")))


@app.route("/whats-working")
def whats_working_page():
    """Every factor x race type: A/E vs fair SP, both halves, status; plus the locked forward tests."""
    import factor_tracker as FT
    races, cards = FT.load()
    rows = FT.runner_rows(races, cards)
    ft = FT.factor_table(rows); fw = FT.forward_tests(rows)
    code = request.args.get("code", "all")
    if code not in ft: code = "all"
    grp = request.args.get("group", "")
    status = request.args.get("status", "")
    tab = [r for r in ft[code]["rows"] if (not grp or r["group"] == grp) and (not status or r["status"] == status)]
    groups = sorted({r["group"] for r in ft[code]["rows"]})
    cp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "combo_table.json")
    try: ct = _json.load(open(cp, encoding="utf-8")) if os.path.exists(cp) else {}
    except Exception: ct = {}
    return render_template("whats_working.html", ft=ft, fw=fw, code=code, tab=tab, groups=groups, grp=grp, status=status,
                           ct=ct.get(code), ct_built=ct.get("_built"))


@app.route("/race-results")
def race_results_page():
    """Every settled handicap: actual finishing order 1st -> last, with our pre-race review for each horse."""
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = {}
    if os.path.exists(logp):
        for l in open(logp, encoding="utf-8"):
            if l.strip():
                r = _json.loads(l); log[r["race_id"]] = r
    dates = sorted({r["race_id"].split("|")[0] for r in log.values()}, reverse=True)
    want = request.args.get("date") or (dates[0] if dates else "")
    code = request.args.get("code", "")
    fp = os.path.join(_PRED_DIR, f"handicap_{want}.json")
    cards = {x["race_id"]: x for x in _json.load(open(fp, encoding="utf-8"))} if os.path.exists(fp) else {}
    _relabel(cards.values())
    races = []
    for rid, r in log.items():
        if not rid.startswith(want + "|"): continue
        if code and r.get("code") != code: continue
        c = cards.get(rid, {}); pred = c.get("prediction") or {}
        rev = {h["horse"]: h for h in c.get("runners", [])}
        rows = []
        for h in r.get("runners", []):
            ch = rev.get(h["horse"], {})
            fpos = h.get("fp") if isinstance(h.get("fp"), int) else None
            rows.append(dict(horse=h["horse"], fp=fpos, sp=h.get("sp"), price=_frac(h.get("sp")) if h.get("sp") else "-",
                             rank=h.get("rank"), verdict=h.get("verdict"), review=ch.get("review", ""),
                             positives=ch.get("positives") or [], negatives=ch.get("negatives") or [],
                             morning=_frac(ch.get("morning_price")) if ch.get("morning_price") else "",
                             or_today=(ch.get("mark") or {}).get("today"), trainer=ch.get("trainer"),
                             odds=ch.get("odds") or {},
                             bsp=_bsp_for(rid, h["horse"]),
                             sel=h["horse"] == (pred.get("selection") or r.get("top")),
                             danger=h["horse"] in (pred.get("dangers") or [])))
        rows.sort(key=lambda q: (q["fp"] is None, q["fp"] or 99))
        sel = next((q for q in rows if q["sel"]), None)
        # where did our review top 3 finish, and did the verdicts line up with the result
        top3 = sorted([q for q in rows if q["rank"]], key=lambda q: q["rank"])[:3]
        races.append(dict(race_id=rid, anchor=rid.replace("|", "-"), time=c.get("time") or rid.split("|")[2],
                          course=c.get("course") or rid.split("|")[1].replace("-", " ").title(), title=c.get("title", ""),
                          code=r.get("code"), cls=c.get("cls"), distance=c.get("distance"), going=c.get("going"),
                          ran=r.get("ran"), rows=rows, sel=sel, confidence=r.get("confidence") or pred.get("confidence"),
                          post_race=r.get("post_race"), winner=r.get("winner"), winner_sp=_frac(r.get("winner_sp")) if r.get("winner_sp") else "",
                          fav=r.get("fav"), fav_won=r.get("fav_won"), top3=top3,
                          top3_hit=any(q["fp"] == 1 for q in top3), why=(r.get("review") or {}).get("stood") or []))
    races.sort(key=lambda x: (x["course"], x["time"]))
    # day summary
    n = len(races); sw = sum(1 for x in races if x["sel"] and x["sel"]["fp"] == 1)
    pl = sum(((x["sel"]["sp"] or 0) - 1) * 10 if x["sel"]["fp"] == 1 else -10 for x in races if x["sel"] and x["sel"]["sp"])
    _bs = [x["sel"] for x in races if x["sel"] and (x["sel"].get("bsp") or {}).get("bsp")]
    pl_bsp = sum(((s_["bsp"]["bsp"] - 1) * 10 * (1 - BSP_COMMISSION)) if s_["fp"] == 1 else -10 for s_ in _bs)
    summ = dict(races=n, sel_won=sw, top3=sum(1 for x in races if x["top3_hit"]), fav_won=sum(1 for x in races if x["fav_won"]), pl=pl,
                pl_bsp=pl_bsp if _bs else None, n_bsp=len(_bs))
    return render_template("race_results.html", races=races, dates=dates[:30], want=want, code=code, summ=summ)


_STD = [1.2, 1.25, 1.33, 1.4, 1.44, 1.5, 1.57, 1.62, 1.67, 1.73, 1.8, 1.83, 1.91, 2.0, 2.1, 2.2, 2.25, 2.38, 2.5, 2.62, 2.75, 2.88, 3.0,
        3.25, 3.5, 3.75, 4.0, 4.33, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0, 11.0, 12.0, 13.0, 15.0, 17.0, 19.0,
        21.0, 23.0, 26.0, 29.0, 34.0, 41.0, 51.0, 67.0, 81.0, 101.0, 126.0, 151.0, 201.0]


def _snap(dec):
    """Nearest standard bookmaker price, shown as a fraction (the checker reads decimals)."""
    try: return _frac(min(_STD, key=lambda p: abs(p - dec)))
    except Exception: return _frac(dec)


def _site_status():
    p = os.path.join(_PRED_DIR, "status.json")
    try: s = _json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    except Exception: s = {}
    def g(*ks):
        best = None
        for k in ks:
            v = s.get(k)
            if v and (best is None or v.get("at", "") > best.get("at", "")): best = v
        return best
    return dict(lock=g("lock-handicaps", "lock-scorecards"), settle=g("settle-handicaps", "settle-scorecards"),
                preview=g("preview-handicaps", "preview-scorecards"), today=_uk_today())


@app.context_processor
def _inject_status():
    try: return dict(site_status=_site_status())
    except Exception: return dict(site_status=None)


def _fwd_compare(log):
    morning = {}
    for f in _glob.glob(os.path.join(_PRED_DIR, "handicap_2*.json")):
        try:
            for r in _json.load(open(f, encoding="utf-8")):
                morning[r["race_id"]] = {re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", h["horse"]).lower()): h.get("morning_price")
                                         for h in r.get("runners", [])}
        except Exception:
            pass
    try: return _HA.forward_compare(log, morning)
    except Exception: return None


@app.route("/racecards")
def racecards_page():
    return combined_page()


@app.route("/reviews")
def reviews_page():
    return handicaps_page()


@app.route("/results")
def results_tab():
    return winners_page()


@app.route("/combined")
def combined_page():
    import blended as _BL
    today = _uk_today(); tomorrow = (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat()
    want = request.args.get("date") or (tomorrow if request.args.get("tab") == "tomorrow" else today)
    def _ld(*names):
        for nm in names:
            p = os.path.join(_PRED_DIR, nm)
            if os.path.exists(p): return _json.load(open(p, encoding="utf-8")), nm.startswith(("preview", "handicap_preview"))
        return [], False
    srows, sprev = _ld(f"scorecard_{want}.json", f"preview_{want}.json")
    hraces, hprev = _ld(f"handicap_{want}.json", f"handicap_preview_{want}.json")
    hraces = _relabel([r for r in hraces if not _HA.is_foreign(r)])
    for r_ in hraces:
        for h in r_.get("runners", []):
            h["price"] = _frac(h.get("morning_price"))
            try:
                h["style_info"] = _HR.running_style(h)
                h["review_paras"] = _HR.write_review(h, r_, _AMAP)
            except Exception:
                h["review_paras"] = [h.get("review", "")] if h.get("review") else []
        try: r_["overview"] = _HR.race_overview(r_, _AMAP)
        except Exception: r_["overview"] = None
        try: _cached_enrich(r_, want)
        except Exception as e: print("racecard assess failed", r_.get("race_id"), e)
    races = _BL.merge([], hraces)          # scorecard hidden (28 Nov 2026): handicaps + review only
    _ov = {r_["race_id"]: r_.get("overview") for r_ in hraces}
    _hr = {r_["race_id"]: r_ for r_ in hraces}
    def _rec3(s_):
        m_ = re.match(r"(\d+) runs?, (\d+) wins?, (\d+) placed", s_ or "")
        return f"{m_.group(2)}/{m_.group(1)}" if m_ else "-"
    def _rec3p(s_):
        m_ = re.match(r"(\d+) runs?, (\d+) wins?, (\d+) placed", s_ or "")
        return f"{m_.group(3)}/{m_.group(1)}" if m_ else "-"
    _pc = sorted(_glob.glob(os.path.join(_PRED_DIR, f"prices_handicap_{want}_*.json")))
    _last = {}
    if _pc:
        try: _last = _json.load(open(_pc[-1], encoding="utf-8"))
        except Exception: _last = {}
    _pmeta = _last.get("_meta") or {}
    _pk = lambda s_: re.sub(r"[^a-z0-9]", "", re.sub(r"\((?:ire|gb|fr|ger|usa|uk|aus|nz|saf|ity|jpn)\)", "", str(s_).lower()))
    for r in races:
        lp = _last.get(r["race_id"]) or {}
        for x in r["runners"]:
            now_p = lp.get(_pk(x["horse"])); mp = x.get("price")
            x["now_price"] = now_p; x["now_txt"] = _snap(now_p) if now_p else ""
            if now_p and mp and mp > 1 and now_p > 1:
                d_ = 100 / now_p - 100 / mp       # change in implied chance, points
                x["move"] = round(d_, 1)
                x["move_lab"] = "Shortened" if d_ >= 2 else "Drifted" if d_ <= -2 else "Steady"
            else:
                x["move"], x["move_lab"] = None, None
        r["price_meta"] = _pmeta
    for r in races:
        src = _hr.get(r["race_id"]) or {}
        r["shape"] = src.get("shape") or {}
        r["v8_view"] = src.get("v8_view"); r["live_version"] = (src.get("prediction") or {}).get("version")
        r["summary"] = src.get("summary"); r["pace_story"] = src.get("pace_story") or {}; r["three"] = src.get("three") or {}
        r["unconfirmed"] = src.get("unconfirmed") or []
        r["sect_cov"] = src.get("sect_cov") or 0
        r["active"] = src.get("active") or r.get("n")
        r["ew_terms"] = src.get("ew_terms")
        for x in r["runners"]:
            h = x.get("h") or {}; cd = h.get("card") or {}; A_ = h.get("assess") or {}; mk = h.get("mark") or {}
            figs = [round(f_["perf"]) for f_ in ((A_.get("ability") or {}).get("figs") or [])[:3]]
            wc = cd.get("weight_carried") or ((cd.get("weight_lbs") - (cd.get("claim") or 0)) if cd.get("weight_lbs") else None)
            x["c"] = dict(OR=mk.get("today"), wt=wc, wt_txt=(f"{wc // 14}-{wc % 14}" if wc else "-"), form=h.get("form_string") or "-",
                          days=(h.get("last_run") or {}).get("days"), figs=", ".join(str(f_) for f_ in figs) or "-",
                          hiwin=mk.get("highest_win"), bestpl=mk.get("best_placed_12m"), course=_rec3(h.get("course_record")),
                          trip=_rec3(h.get("trip_record")), going=_rec3(h.get("going_record")), price=x.get("price") or 999,
                          course_p=_rec3p(h.get("course_record")), trip_p=_rec3p(h.get("trip_record")), going_p=_rec3p(h.get("going_record")),
                          unconf=bool(h.get("_unconfirmed")), draw=cd.get("draw"), style=((h.get("style_info") or {}).get("label") or "-"),
                          style_n=(h.get("style_info") or {}).get("n"), mark6=((A_.get("ability") or {}).get("trend") if False else (A_.get("hcap") or {}).get("trend6")),
                          trend=(A_.get("ability") or {}).get("direction"),
                          s1=((A_.get("sect") or {}).get("runs") or [{}])[0],
                          vrank={"Leading claims": 0, "Each-way claims": 1, "Needs to improve": 2, "Opposable": 3}.get(x.get("verdict"), 4),
                          nr=bool(cd.get("nr")) or bool(h.get("_unconfirmed")), hidden=bool((A_.get("hidden") or {}).get("call")),
                          limited=(A_.get("evid") or {}).get("label") in ("Low", "Very low"),
                          hconcern=(A_.get("hcap") or {}).get("cat_cls") == "r" or (A_.get("ability") or {}).get("cls") == "r")
        paras = ((_ov.get(r["race_id"]) or {}).get("paras") or [])
        r["overview_info"] = [p for p in paras if not p.startswith(("Selection", "Dangers"))]
    for r in races:
        for x in r["runners"]:
            x["price_txt"] = _frac(x.get("price")); x["spot"] = _BL.spotlight(x)
        # blend retired (28 Nov 2026): racecard order, picks shown separately from each system
        def _sc(x):
            c = ((x.get("h") or {}).get("card") or ((x.get("s") or {}).get("card")) or {})
            v = str(c.get("saddle") or "")
            return (1, 0) if v == "NR" else (0, int(v)) if v.isdigit() else (0, 99)
        r["runners"].sort(key=_sc)
        r["score_pick"] = next((x for x in r["runners"] if x.get("score_rank") == 1), None)
        r["review_pick"] = next((x for x in r["runners"] if x.get("review_rank") == 1), None)
    dates = sorted({m_.group(1) for m_ in (re.search(r"_(\d{4}-\d{2}-\d{2})\.json$", p) for p in
                    _glob.glob(os.path.join(_PRED_DIR, "scorecard_*.json")) + _glob.glob(os.path.join(_PRED_DIR, "handicap_2*.json"))) if m_}, reverse=True)[:14]
    # forward record over every frozen day
    hlp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    hlog = [_json.loads(l) for l in open(hlp, encoding="utf-8") if l.strip()] if os.path.exists(hlp) else []
    fb = {}
    for d in dates:
        s_ = os.path.join(_PRED_DIR, f"scorecard_{d}.json"); h_ = os.path.join(_PRED_DIR, f"handicap_{d}.json")
        fb[d] = _BL.merge(_json.load(open(s_, encoding="utf-8")) if os.path.exists(s_) else [],
                          _json.load(open(h_, encoding="utf-8")) if os.path.exists(h_) else [])
    rec = None
    card_lock = min((r_.get("frozen_ts") for r_ in hraces if r_.get("frozen_ts")), default=None)
    if request.environ.get("ftg.data_only"):    # used by the /app mobile view (same data, different template)
        return dict(card_lock=card_lock, races=races, card_date=want, today=today, tomorrow=tomorrow, dates=dates, is_preview=hprev)
    return render_template("combined.html", card_lock=card_lock, glossary=_HA.GLOSSARY, races=races, short=_BL.shortlist(races), rec=rec, version=_BL.VERSION,
                           card_date=want, today=today, tomorrow=tomorrow, dates=dates, is_preview=hprev,
                           best=None)



_REVIEW_CACHE = {}


def _review_stamp(date):
    srcs = [os.path.join(_PRED_DIR, f) for f in (f"handicap_{date}.json", f"handicap_preview_{date}.json")]
    srcs.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl"))
    return tuple(os.path.getmtime(x) if os.path.exists(x) else 0 for x in srcs)


def _prep_review_race(r, date, res):
    """Full per-horse review analysis for one race, built once and kept until the card or results log changes."""
    import copy
    key = (date, r.get("race_id")); stamp = _review_stamp(date)
    _relabel([r])
    hit = _REVIEW_CACHE.get(key)
    if hit and hit[0] == stamp:
        return hit[1]          # read-only after this point (Reviews page and horse detail never change it): no copy needed
    r["result"] = res.get(r["race_id"])
    for h in r["runners"]:
        h["price"] = _frac(h.get("morning_price"))
        try:
            h["style_info"] = _HR.running_style(h)
            h["review_paras"] = _HR.write_review(h, r, _AMAP)
            h["stats"] = _HR.explain_stats(h, r, _AMAP)
        except Exception:
            h["review_paras"] = [h.get("review", "")]; h["stats"] = []
    try:
        r["overview"] = _HR.race_overview(r, _AMAP)
    except Exception:
        r["overview"] = None
    try:
        _HA.enrich_race(r, _AMAP)
    except Exception as e:
        print("assess failed", r.get("race_id"), e)
    try: _market_pos(r)
    except Exception as e: print("market pos failed", r.get("race_id"), e)
    if len(_REVIEW_CACHE) > 300: _REVIEW_CACHE.clear()
    _REVIEW_CACHE[key] = (stamp, r)
    return r


def _review_log_index():
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = [_json.loads(l) for l in open(logp, encoding="utf-8") if l.strip()] if os.path.exists(logp) else []
    return {r["race_id"]: r for r in log}


@app.route("/reviews/runner")
def review_runner():
    """Full analysis for one horse, loaded when the horse is opened on the Reviews page."""
    date = request.args.get("date") or ""; rid = request.args.get("rid") or ""; horse = request.args.get("horse") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date): return "bad date", 400
    races = []
    for f in (f"handicap_{date}.json", f"handicap_preview_{date}.json"):
        fp = os.path.join(_PRED_DIR, f)
        if os.path.exists(fp):
            races = _json.load(open(fp, encoding="utf-8")); break
    race = next((r for r in races if r.get("race_id") == rid), None)
    if race is None: return "race not found", 404
    hit = _REVIEW_CACHE.get((date, rid))
    if hit and hit[0] == _review_stamp(date):
        race = hit[1]
    else:
        race = _prep_review_race(race, date, _review_log_index())
    h = next((x for x in race["runners"] if x.get("horse") == horse), None)
    if h is None: return "horse not found", 404
    return render_template("_review_runner.html", h=h, r=race, card_date=date)


@app.route("/handicaps")
def handicaps_page():
    dates = sorted({m_.group(1) for m_ in (re.search(r"handicap_(\d{4}-\d{2}-\d{2})\.json$", p)
                    for p in _glob.glob(os.path.join(_PRED_DIR, "handicap_2*.json"))) if m_}, reverse=True)
    today = _uk_today()
    tomorrow = (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat()
    pv = sorted({m_.group(1) for m_ in (re.search(r"handicap_preview_(\d{4}-\d{2}-\d{2})\.json$", p)
                 for p in _glob.glob(os.path.join(_PRED_DIR, "handicap_preview_*.json"))) if m_}, reverse=True)
    pv = [d for d in pv if d >= today and d not in dates]
    dates = sorted(set(dates) | set(pv), reverse=True)
    want = request.args.get("date") or (today if today in dates else (dates[0] if dates else None))
    if request.args.get("tab") == "tomorrow": want = tomorrow
    code = request.args.get("code") or ""
    races = []; is_preview = False
    if want and os.path.exists(os.path.join(_PRED_DIR, f"handicap_{want}.json")):
        races = _json.load(open(os.path.join(_PRED_DIR, f"handicap_{want}.json"), encoding="utf-8"))
    elif want and os.path.exists(os.path.join(_PRED_DIR, f"handicap_preview_{want}.json")):
        races = _json.load(open(os.path.join(_PRED_DIR, f"handicap_preview_{want}.json"), encoding="utf-8")); is_preview = True
        races = [r for r in races if not _HA.is_foreign(r)]
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = [_json.loads(l) for l in open(logp, encoding="utf-8") if l.strip()] if os.path.exists(logp) else []
    res = {r["race_id"]: r for r in log}
    races = [_prep_review_race(r, want, res) for r in races]
    _has_v7 = any(r.get("rules") == "v7" for r in log)
    rules = request.args.get("rules") or ("v7" if _has_v7 else "v1")
    if rules == "v7": log = [r for r in log if r.get("rules") == "v7"]
    elif rules == "v1": log = [r for r in log if r.get("rules") != "v7"]
    if code: races = [r for r in races if r.get("code") == code]
    races.sort(key=lambda r: r.get("time") or "")
    rec = []
    for lab, g in (("All", None), ("Flat", "flat"), ("Hurdles", "hurdle"), ("Chases", "chase")):
        rs = [r for r in log if g is None or r.get("code") == g]
        if not rs: continue
        p = [((r["top_sp"] - 1) if r["top_won"] else -1) for r in rs if isinstance(r.get("top_sp"), (int, float))]
        rec.append(dict(label=lab, races=len(rs), win=round(100 * sum(r["top_won"] for r in rs) / len(rs), 1),
                        rand=round(100 * sum(1 / r["ran"] for r in rs) / len(rs), 1),
                        placed=round(100 * sum(r["top_placed"] for r in rs) / len(rs), 1),
                        roi=round(100 * sum(p) / len(p), 1) if p else None,
                        fav=round(100 * sum(r["fav_won"] for r in rs) / len(rs), 1)))
    frozen = races[0].get("frozen_ts") if races else None
    lp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_lessons.json")
    lessons = _json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else None
    conf = []
    for c_ in ("strong", "open race", "no selection"):
        rs = [r for r in log if r.get("confidence") == c_]
        if rs:
            p = [((r["top_sp"] - 1) if r["top_won"] else -1) for r in rs if isinstance(r.get("top_sp"), (int, float))]
            conf.append(dict(label=c_, races=len(rs), win=round(100 * sum(r["top_won"] for r in rs) / len(rs), 1),
                             placed=round(100 * sum(r["top_placed"] for r in rs) / len(rs), 1), roi=round(100 * sum(p) / len(p), 1) if p else None))
    return render_template("handicap.html", card_date=want, dates=dates[:14], races=races, code=code, record=rec, frozen_ts=frozen,
                           lessons=lessons, conf=conf, show_lessons=request.args.get("view") == "lessons",
                           opps=_HA.opportunities(races), box_rec=_load_box_record(), dash=_HA.dashboard(log), wt=_HA.winner_tracker(log),
                           is_preview=is_preview, today=today, tomorrow=tomorrow,
                           fresh=_HA.data_freshness(want, today, frozen, is_preview), card_lock=frozen,
                           fwd=_fwd_compare(log), rules=rules, has_v7=_has_v7)


@app.route("/api/scorecards")
def api_scorecards():
    want = request.args.get("date") or _uk_today()
    p = os.path.join(_PRED_DIR, f"scorecard_{want}.json")
    rows = _json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []
    return jsonify(date=want, races=_build_cards(rows, {}), record=_record(_forward_rows()))


@app.route("/legacy")
def legacy_index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    # Must respond instantly (no training) so the platform sees the port bound.
    has_key = bool(os.environ.get("RACING_API_USER") and os.environ.get("RACING_API_PASS"))
    return jsonify(status="ok", model_trained=_SERVICE is not None,
                   racing_api_key_set=has_key)


@app.route("/api/predictions/today")
def predictions_today():
    day = request.args.get("day", "today")
    if day not in ("today", "tomorrow"):
        day = "today"
    try:
        races = feed_fetch(day)
        source = races.attrs.get("source", "unknown")
    except Exception as e:
        races = generate_data(n_races=6, seed=int(np.random.randint(0, 10_000)))
        source = f"synthetic (feed error: {type(e).__name__})"

    predicted = get_service().predict(races)   # trains on first call only
    predicted = _add_amr(predicted)            # add value-weighted AMR rating
    out = [_decorate(rid, g) for rid, g in predicted.groupby("race_id")]
    # record today's picks for later scoring (best-effort; never break the response)
    try:
        results_tracker.log_predictions(out)
    except Exception:
        pass
    return jsonify(
        generated_at=pd.Timestamp.now().isoformat(timespec="seconds"),
        data_source=source,
        day=day,
        n_races=len(out),
        races=out,
    )


@app.route("/api/performance")
def performance():
    """Update results (best-effort) and return the model's tracked performance."""
    try:
        results_tracker.update_results()
    except Exception:
        pass
    return jsonify(results_tracker.performance_summary())


@app.route("/legacy/results")
def results_page():
    return render_template("results.html")



# ---------------------------------------------------------------- mobile app view (/app) - 9 Dec 2026
# A separate phone layout. The desktop / Safari pages above are unchanged; this reuses their data.
def _app_data(fn):
    request.environ["ftg.data_only"] = True
    try: return fn()
    finally: request.environ.pop("ftg.data_only", None)


@app.route("/app")
@app.route("/app/")
def app_home():
    d = _app_data(combined_page)
    if not isinstance(d, dict): return d
    rid = request.args.get("race")
    race = next((r for r in d["races"] if r.get("race_id") == rid), None) if rid else None
    trend = None
    if race:
        try:
            ct = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "course_trends.json"), encoding="utf-8"))
            slug = race["race_id"].split("|")[1]
            trend = (ct.get("courses") or {}).get(f"{slug}|{race.get('code')}") or (ct.get("courses") or {}).get(f"{slug}|hurdle" if race.get("code") == "hurdle" else "")
            if trend: trend = dict(trend, note=(ct.get("meta") or {}).get("note"))
        except Exception:
            trend = None
    return render_template("app.html", screen="race" if race else "cards", race=race, trend=trend, **d)


@app.route("/app/reviews")
def app_reviews():
    """Phone 'Reviews' tab: every race on the card with our selection, dangers and one-line summary; tap opens the full race review."""
    d = _app_data(combined_page)
    if not isinstance(d, dict): return d
    for r in d.get("races") or []:
        act = [x for x in r.get("runners") or [] if x.get("h") and not ((x["h"].get("card") or {}).get("nr"))]
        r["_ranked"] = sorted(act, key=lambda x: x["h"].get("rank") if isinstance(x["h"].get("rank"), int) else 99)
    boxes = {}
    try:   # same selection boxes as the web Reviews page, built from the same enriched horses
        src = [dict(race_id=r.get("race_id"), time=r.get("time"), course=r.get("course"), code=r.get("code"),
                    runners=[x["h"] for x in r.get("runners") or [] if x.get("h")]) for r in d.get("races") or []]
        rid_of = {(r.get("race_id") or "").replace("|", "-"): r.get("race_id") for r in src}
        for title, items in (_HA.opportunities(src) or {}).items():
            boxes[title] = [dict(it, race_id=rid_of.get(it.get("rid"), it.get("rid"))) for it in items or []]
    except Exception as e:
        print("app boxes failed", e)
    return render_template("app.html", screen="reviews", race=None, trend=None, boxes=boxes, box_rec=_load_box_record(), **d)


@app.route("/app/results")
def app_results():
    """Settled races, finishing order, our pre-race verdict, and 'what did we get wrong'."""
    import post_mortem as _PM
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = {}
    if os.path.exists(logp):
        for l in open(logp, encoding="utf-8"):
            if l.strip():
                r = _json.loads(l); log[r["race_id"]] = r
    log = {k: v for k, v in log.items() if not _HA.is_foreign({"race_id": k, "course": k.split("|")[1]})}
    dates = sorted({k.split("|")[0] for k in log}, reverse=True)
    want = request.args.get("date") or (dates[0] if dates else _uk_today())
    fp = os.path.join(_PRED_DIR, f"handicap_{want}.json")
    cards = {x["race_id"]: x for x in _json.load(open(fp, encoding="utf-8"))} if os.path.exists(fp) else {}
    _relabel(cards.values())
    races = []
    for rid, r in sorted(log.items()):
        if not rid.startswith(want + "|"): continue
        c = cards.get(rid, {})
        rows = sorted(r.get("runners") or [], key=lambda h: (h.get("fp") if isinstance(h.get("fp"), int) else 99))
        ch = {h["horse"]: h for h in c.get("runners", [])}
        for h in rows:
            h["price"] = _frac(h.get("sp")) if h.get("sp") else "-"
            h["ours"] = ((ch.get(h["horse"]) or {}).get("odds") or {}).get("fair")
            h["call"] = ((ch.get(h["horse"]) or {}).get("odds") or {}).get("label")
            _b = _bsp_for(rid, h["horse"]); h["bsp"] = _b.get("bsp"); h["bsp_txt"] = (f"{_b['bsp']:.2f}" if _b.get("bsp") else "")
        try: pm = _PM.explain(r, c)
        except Exception: pm = None
        races.append(dict(race_id=rid, time=c.get("time") or rid.split("|")[2], course=c.get("course") or rid.split("|")[1].replace("-", " ").title(),
                          code=r.get("code"), cls=c.get("cls"), distance=c.get("distance"), going=c.get("going"), rows=rows, sel=r.get("top"),
                          pm=pm, post=r.get("post_race")))
    races.sort(key=lambda x: (x["course"], x["time"]))
    return render_template("app.html", screen="results", races=races, card_date=want, dates=dates[:10], today=_uk_today(),
                           tomorrow="", card_lock=None, is_preview=False, race=None)


@app.route("/app/performance")
def app_performance():
    """Model performance: verdicts, selection, rank vs finish, by race type / field size / price, against the market."""
    logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handicap_forward_log.jsonl")
    log = {}
    if os.path.exists(logp):
        for l in open(logp, encoding="utf-8"):
            if l.strip():
                r = _json.loads(l); log[r["race_id"]] = r
    R = [r for k, r in log.items() if not _HA.is_foreign({"race_id": k, "course": k.split("|")[1]})]
    fpos = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99
    def grp(rows):
        rows = [h for h in rows if h and isinstance(h.get("sp"), (int, float)) and h["sp"] > 1]
        n = len(rows)
        if not n: return None
        w = sum(1 for h in rows if fpos(h) == 1); e = sum(h.get("_p", 1 / h["sp"]) for h in rows)
        pl = sum((h["sp"] - 1) if fpos(h) == 1 else -1 for h in rows)
        return dict(n=n, w=w, win=round(100 * w / n, 1), exp=round(100 * e / n, 1), ae=round(w / e, 2) if e else None, roi=round(100 * pl / n, 1),
                    plc=round(100 * sum(1 for h in rows if fpos(h) <= 3) / n, 1))
    for r in R:
        bk = sum(1 / h["sp"] for h in r.get("runners") or [] if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1) or 1
        for h in r.get("runners") or []:
            if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1: h["_p"] = (1 / h["sp"]) / bk
    sel = lambda r: next((h for h in r.get("runners") or [] if h["horse"] == r.get("top")), None)
    fav = lambda r: min([h for h in r.get("runners") or [] if isinstance(h.get("sp"), (int, float))], key=lambda h: h["sp"], default=None)
    all_h = [h for r in R for h in r.get("runners") or []]
    verd = [(v, grp([h for h in all_h if h.get("verdict") == v])) for v in ("Leading claims", "Each-way claims", "Needs to improve", "Opposable")]
    top = dict(sel=grp([sel(r) for r in R]), fav=grp([fav(r) for r in R]))
    wr = [next((h for h in r.get("runners") or [] if fpos(h) == 1), None) for r in R]
    wr = [w for w in wr if w]
    rk = dict(t1=sum(1 for w in wr if (w.get("rank") or 99) == 1), t3=sum(1 for w in wr if (w.get("rank") or 99) <= 3),
              t5=sum(1 for w in wr if (w.get("rank") or 99) <= 5), n=len(wr))
    def mk3(r):
        sps = sorted(h["sp"] for h in r.get("runners") or [] if isinstance(h.get("sp"), (int, float)))
        w = next((h for h in r.get("runners") or [] if fpos(h) == 1), None)
        return bool(w and w.get("sp") in sps and sps.index(w["sp"]) < 3)
    rk["m3"] = sum(1 for r in R if mk3(r))
    by_code = [(c, grp([sel(r) for r in R if r.get("code") == c]), len([r for r in R if r.get("code") == c])) for c in ("flat", "hurdle", "chase")]
    by_fs = [(lab, grp([sel(r) for r in R if lo <= (r.get("ran") or 0) <= hi])) for lab, lo, hi in (("7 or fewer", 1, 7), ("8-11", 8, 11), ("12+", 12, 99))]
    by_px = [(lab, grp([s for s in (sel(r) for r in R) if s and isinstance(s.get("sp"), (int, float)) and lo <= s["sp"] < hi]))
             for lab, lo, hi in (("Under 2/1", 1, 3), ("2/1-4/1", 3, 5), ("4/1-8/1", 5, 9), ("8/1-16/1", 9, 17), ("16/1+", 17, 9999))]
    by_conf = [(c, grp([sel(r) for r in R if r.get("confidence") == c])) for c in ("strong", "open race")]
    pace = [r.get("review") or {} for r in R]
    pace_ok = sum(1 for v in pace if v.get("pace_forecast") not in (None, "unknown") and v.get("pace_actual") and v["pace_forecast"] == v["pace_actual"])
    pace_n = sum(1 for v in pace if v.get("pace_forecast") not in (None, "unknown") and v.get("pace_actual"))
    try:
        fw = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "forward_tests.json"), encoding="utf-8"))
    except Exception:
        fw = None
    # Betfair SP: the same bets at BSP (5% commission on winnings) + closing-line value (morning price vs BSP)
    _mp = {}
    for _d in sorted({r["race_id"][:10] for r in R}):
        _fp = os.path.join(_PRED_DIR, f"handicap_{_d}.json")
        try:
            for _c in _json.load(open(_fp, encoding="utf-8")):
                for _h in _c.get("runners") or []: _mp[(_c["race_id"], _h["horse"])] = _h.get("morning_price")
        except Exception: pass
    def bsp_grp(pairs):
        rows_ = []
        for rid_, h_ in pairs:
            if not h_: continue
            b_ = _bsp_for(rid_, h_["horse"]).get("bsp")
            if b_ and b_ > 1: rows_.append((h_, b_, _mp.get((rid_, h_["horse"]))))
        n_ = len(rows_)
        if not n_: return None
        w_ = sum(1 for h_, b_, _ in rows_ if fpos(h_) == 1); e_ = sum(1 / b_ for _, b_, _ in rows_)
        pl_ = sum(((b_ - 1) * (1 - BSP_COMMISSION)) if fpos(h_) == 1 else -1 for h_, b_, _ in rows_)
        cl_ = [(m_ / b_) for _, b_, m_ in rows_ if m_ and m_ > 1]
        return dict(n=n_, w=w_, win=round(100 * w_ / n_, 1), ae=round(w_ / e_, 2) if e_ else None, roi=round(100 * pl_ / n_, 1),
                    clv_n=len(cl_), beat_bsp=round(100 * sum(1 for x in cl_ if x > 1) / len(cl_)) if cl_ else None,
                    clv=round(100 * (sum(cl_) / len(cl_) - 1), 1) if cl_ else None)
    bsp = dict(sel=bsp_grp([(r["race_id"], sel(r)) for r in R]), fav=bsp_grp([(r["race_id"], fav(r)) for r in R]),
               lc=bsp_grp([(r["race_id"], h) for r in R for h in r.get("runners") or [] if h.get("verdict") == "Leading claims"]),
               commission=int(BSP_COMMISSION * 100))
    d = dict(races=len(R), first=min((r["race_id"][:10] for r in R), default=""), last=max((r["race_id"][:10] for r in R), default=""),
             verd=verd, top=top, rk=rk, bsp=bsp, by_code=by_code, by_fs=by_fs, by_px=by_px, by_conf=by_conf, pace_ok=pace_ok, pace_n=pace_n, fw=fw)
    return render_template("app.html", screen="perf", P=d, races=[], card_date="", dates=[], today=_uk_today(), tomorrow="",
                           card_lock=None, is_preview=False, race=None)


@app.route("/app/shortlist")
def app_shortlist():
    return render_template("app.html", screen="shortlist", races=[], card_date="", dates=[], today=_uk_today(), tomorrow="",
                           card_lock=None, is_preview=False, race=None)


@app.route("/app/api/runners")
def app_api_runners():
    """Today's + tomorrow's runners for the shortlist / horse search (name, race, time, price, verdict)."""
    from flask import jsonify
    out = []
    t = _uk_today(); tm = (_dt.date.fromisoformat(t) + _dt.timedelta(days=1)).isoformat()
    for d in (t, tm):
        for nm in (f"handicap_{d}.json", f"handicap_preview_{d}.json"):
            fp = os.path.join(_PRED_DIR, nm)
            if not os.path.exists(fp): continue
            for r in _json.load(open(fp, encoding="utf-8")):
                if _HA.is_foreign(r): continue
                for h in r.get("runners") or []:
                    if (h.get("card") or {}).get("nr"): continue
                    out.append(dict(horse=h["horse"], key=re.sub(r"[^a-z0-9]", "", h["horse"].lower()), date=d, time=r.get("time"),
                                    course=r.get("course"), race_id=r["race_id"], verdict=h.get("verdict"),
                                    price=_frac(h.get("morning_price")) if h.get("morning_price") else "",
                                    ours=(h.get("odds") or {}).get("fair"), label=(h.get("odds") or {}).get("label")))
            break
    r = jsonify(out); r.headers["Cache-Control"] = "no-cache"; return r


# ---------------------------------------------------------------- speed: build each race's analysis once (10 Dec 2026)

def _load_box_record():
    try: return _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "box_record.json"), encoding="utf-8"))
    except Exception: return None


BSP_COMMISSION = 0.05   # Betfair commission on net winnings (standard UK/IRE rate; lower with discounts)
_BSP_CACHE = {}


def _bsp_day(date):
    """predictions/bsp_<date>.json from bsp_fetch.py -> {hhmm: {horse_key: {bsp, place_bsp, morning_wap, ...}}}"""
    fp_ = os.path.join(_PRED_DIR, f"bsp_{date}.json")
    try: st_ = os.path.getmtime(fp_)
    except Exception: return {}
    hit = _BSP_CACHE.get(date)
    if hit and hit[0] == st_: return hit[1]
    try: d_ = _json.load(open(fp_, encoding="utf-8"))
    except Exception: d_ = {}
    _BSP_CACHE[date] = (st_, d_); return d_


def _bsp_for(rid, horse):
    d_, slug_, t_ = rid.split("|")
    day = _bsp_day(d_).get(str(int(t_)) if t_.isdigit() else t_) or {}
    return day.get(re.sub(r"[^a-z0-9]", "", re.sub(r"\((?:ire|gb|fr|ger|usa|us|uk|aus|nz|saf|ity|jpn)\)", "", str(horse).lower()))) or {}



def _relabel(races):
    """Display-only betting labels (27 Dec 2026). The label frozen on the card is kept as odds['label_locked'] and is what
    forward tests T19/T20 use. Shown instead: ratio < 0.80 -> 'Price too short - avoid'; 1.05-1.20 -> 'We rate higher'
    (the only band that beat the market, 9-22 Dec); everything else 'Fair'. 'Looks overpriced' is no longer shown."""
    for r in races or []:
        for h in r.get("runners") or []:
            o = h.get("odds")
            if not isinstance(o, dict) or o.get("label_locked") is not None: continue
            o["label_locked"] = o.get("label")
            ra = o.get("ratio")
            if not isinstance(ra, (int, float)): continue
            o["label"] = "Price too short - avoid" if ra < 0.80 else "We rate higher" if 1.05 <= ra < 1.20 else "Fair"
    return races

def _market_pos(race):
    """Morning-betting position of each runner next to our ranking (display only). 'buried' = market's top 3 but our bottom third."""
    act = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    priced = sorted([h for h in act if isinstance(h.get("morning_price"), (int, float)) and h["morning_price"] > 1], key=lambda h: h["morning_price"])
    ours = sorted([h for h in act if h.get("rank")], key=lambda h: h["rank"])
    n = len(act)
    for h in race.get("runners") or []:
        h["mkt_pos"] = None; h["our_pos"] = None; h["buried"] = False
    for k, h in enumerate(priced, 1):
        # joint prices share the better position
        h["mkt_pos"] = 1 + sum(1 for q in priced if q["morning_price"] < h["morning_price"])
    for k, h in enumerate(ours, 1): h["our_pos"] = k
    for h in act:
        if h["mkt_pos"] and h["our_pos"] and n >= 6 and h["mkt_pos"] <= 3 and h["our_pos"] > n * 2 / 3:
            h["buried"] = True
    race["n_active"] = n
    return race


def _ord(n):
    try: n = int(n)
    except Exception: return "-"
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


app.jinja_env.filters["ord"] = _ord


def _ratio_line(o):
    """'1.25x the market' with colours that follow the evidence so far (9-22 Dec): green only 1.05-1.20 (+2% at SP),
    amber above 1.20 (lost 40%), red below 0.80 (lost 56%), grey otherwise. Display only - tracked as tests T27-T30."""
    from markupsafe import Markup
    try: r = float((o or {}).get("ratio"))
    except Exception: return ""
    if 1.05 <= r < 1.20: col, note = "#3fb950", "mild lean"
    elif r >= 1.20: col, note = "#f0a020", "keener than the market - this range has lost so far"
    elif r < 0.80: col, note = "#f85149", "avoid"
    else: col, note = "#8aa0b4", "about the market"
    return Markup(f'<span class="ratio" style="color:{col};font-weight:600;white-space:nowrap" title="{note}">{r:.2f}&times; the market</span>'
                  f' <span style="color:{col};opacity:.8;font-size:.9em">({note})</span>')


app.jinja_env.filters["ratio_line"] = _ratio_line

_ENRICH_CACHE = {}


def _cached_enrich(race, date):
    """Run the full per-horse analysis once per race and keep it until that day's card file changes."""
    import copy
    key = race.get("race_id")
    srcs = [os.path.join(_PRED_DIR, f) for f in (f"handicap_{date}.json", f"handicap_preview_{date}.json")]
    stamp = max((os.path.getmtime(s) for s in srcs if os.path.exists(s)), default=0)
    hit = _ENRICH_CACHE.get(key)
    if hit and hit[0] == stamp:
        race.clear(); race.update(copy.deepcopy(hit[1])); return race
    _HA.enrich_race(race, _AMAP)
    try: _market_pos(race)
    except Exception as e: print("market pos failed", key, e)
    if len(_ENRICH_CACHE) > 400: _ENRICH_CACHE.clear()
    _ENRICH_CACHE[key] = (stamp, copy.deepcopy(race))   # Racecards changes the race after this, so the cache keeps its own copy
    return race


@app.route("/app/health")
def app_health():
    h = {}
    try: h = _json.load(open(os.path.join(_PRED_DIR, "health.json"), encoding="utf-8"))
    except Exception: pass
    sc = {}
    try: sc = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "shadow_compare.json"), encoding="utf-8"))
    except Exception: pass
    cal = {}
    try: cal = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "odds_calibration.json"), encoding="utf-8"))
    except Exception: pass
    return render_template("app.html", screen="health", H=h, SC=sc, CAL=cal, races=[], card_date="", dates=[], today=_uk_today(),
                           tomorrow="", card_lock=None, is_preview=False, race=None)



# ---- speed: gzip every HTML/JSON page (Racecards ~2.7 MB -> a few hundred KB over the wire) ----
import gzip as _gzip


@app.after_request
def _gzip_response(resp):
    try:
        if (resp.status_code != 200 or resp.direct_passthrough or "Content-Encoding" in resp.headers
                or "gzip" not in (request.headers.get("Accept-Encoding") or "").lower()):
            return resp
        if not (resp.mimetype or "").startswith(("text/", "application/json", "application/javascript", "application/manifest")):
            return resp
        data = resp.get_data()
        if len(data) < 1500: return resp
        resp.set_data(_gzip.compress(data, compresslevel=5))
        resp.headers["Content-Encoding"] = "gzip"; resp.headers["Content-Length"] = str(len(resp.get_data()))
        resp.headers.add("Vary", "Accept-Encoding")
    except Exception as e:
        print("gzip failed", e)
    return resp


@app.route("/warm")
def warm():
    """Called by the keep-awake ping: builds today's racecard and review caches so the first real visit is quick."""
    import time as _t
    t0 = _t.time(); c = app.test_client(); out = []
    for p in ("/racecards", "/reviews"):
        try: out.append(f"{p} {c.get(p).status_code}")
        except Exception as e: out.append(f"{p} error {e}")
    return " | ".join(out) + f" | {_t.time() - t0:.1f}s"

@app.route("/ping")
def ping():
    return "ok"


@app.route("/manifest.webmanifest")
def app_manifest():
    from flask import Response
    m = dict(name="Find The Gap", short_name="Find The Gap", start_url="/app?src=pwa", scope="/", display="standalone",
             background_color="#0f1720", theme_color="#0f1720", orientation="portrait",
             icons=[dict(src="/static/icon-192.png", sizes="192x192", type="image/png"),
                    dict(src="/static/icon-512.png", sizes="512x512", type="image/png", purpose="any maskable")])
    r = Response(_json.dumps(m), mimetype="application/manifest+json"); r.headers["Cache-Control"] = "no-cache"; return r

if __name__ == "__main__":
    app.run(debug=True, port=5000)
