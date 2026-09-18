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
import threading
import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template

from model import PredictionService, FEATURES, generate_data
from data_feed import fetch_todays_races as feed_fetch  # real feed (auto-detects key)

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


def _decorate(race_id, group):
    group = group.sort_values("model_prob", ascending=False)
    runners = []
    for _, row in group.iterrows():
        name = _val(row, "horse", "name")
        runners.append(dict(
            name=str(name) if name is not None else f"{_rng.choice(PREFIX)} {_rng.choice(SUFFIX)}",
            jockey=str(_val(row, "jockey", default=_rng.choice(JOCKEYS))),
            trainer=str(_val(row, "trainer", default=_rng.choice(TRAINERS))),
            odds=round(float(row["odds"]), 2) if pd.notna(row.get("odds")) else None,
            model_prob=round(float(row["model_prob"]) * 100, 1),
            market_prob=round(float(row["market_prob"]) * 100, 1) if pd.notna(row.get("market_prob")) else None,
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
    return dict(
        race_id=str(race_id),
        course=str(course) if course is not None else str(_rng.choice(COURSES)),
        time=str(time) if time is not None else f"{13 + i // 2}:{'00' if i % 2 == 0 else '30'}",
        distance=str(dist) if dist is not None else f"{_rng.choice([5,6,7,8,10,12,14,16])}f",
        going=str(going) if going is not None else str(_rng.choice(["Good","Good to Firm","Good to Soft","Soft","Heavy"])),
        field_size=len(runners),
        runners=runners,
    )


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
    try:
        races = feed_fetch()
        source = races.attrs.get("source", "unknown")
    except Exception as e:
        races = generate_data(n_races=6, seed=int(np.random.randint(0, 10_000)))
        source = f"synthetic (feed error: {type(e).__name__})"

    predicted = get_service().predict(races)   # trains on first call only
    out = [_decorate(rid, g) for rid, g in predicted.groupby("race_id")]
    return jsonify(
        generated_at=pd.Timestamp.now().isoformat(timespec="seconds"),
        data_source=source,
        n_races=len(out),
        races=out,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
