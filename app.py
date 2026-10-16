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
@app.route("/")
def index():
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


@app.route("/results")
def results_page():
    return render_template("results.html")


if __name__ == "__main__":
    app.run(debug=True, port=5000)
