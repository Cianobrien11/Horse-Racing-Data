"""
app.py — Flask backend for the horse racing predictions website.

Endpoints:
    GET  /                    -> serves the web page (templates/index.html)
    GET  /api/predictions/today -> JSON: today's races with model predictions
    GET  /api/health          -> health check

Run locally:
    pip install flask numpy pandas
    python app.py
    # open http://127.0.0.1:5000

To go live with REAL data, implement fetch_todays_races() using a data
provider (see racing_api_guide.md). Everything else stays the same.
"""

import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template

from model import PredictionService, FEATURES, generate_data

app = Flask(__name__)

# Train the model ONCE at startup, keep it in memory.
SERVICE = PredictionService().train()

# Display metadata for prettier output
_rng = np.random.default_rng(7)
PREFIX = ["Thunder","Silent","Royal","Midnight","Golden","Lucky","Storm","Native","Flying","Diamond",
          "Northern","Celtic","Rapid","Bold","Shadow","Emerald","Crimson","Silver","Iron","Swift"]
SUFFIX = ["Runner","Star","Dancer","Bullet","Spirit","Legend","Arrow","Blaze","Whisper","Empire",
          "Crown","Comet","Baron","Fury","Knight","Breeze","Quest","Rebel","Saint","Wind"]
JOCKEYS = ["R. Moore","W. Buick","O. Murphy","T. Marquand","H. Doyle","C. Soumillon","J. Crowley","K. Shoemark"]
TRAINERS = ["A. O'Brien","J. Gosden","W. Mullins","C. Appleby","A. Balding","R. Varian","K. Burke","M. Johnston"]
COURSES = ["Leopardstown","Ascot","The Curragh","Newmarket","Cheltenham","Goodwood","York","Sandown"]


# ==============================================================================
# DATA FEED — swap this for a real provider to go live
# ==============================================================================
def fetch_todays_races(n_races=6):
    """DEMO: generate today's racecards synthetically.

    ---------------------------------------------------------------------
    TO GO LIVE: replace the body of this function with a real API call.
    See racing_api_guide.md. The function must return a DataFrame with
    columns: race_id + all FEATURES. Everything downstream is unchanged.
    ---------------------------------------------------------------------
    """
    df = generate_data(n_races=n_races, seed=int(np.random.randint(0, 10_000)))
    return df


def _decorate(race_id, group):
    """Turn a predicted race group into a display-friendly dict."""
    group = group.sort_values("model_prob", ascending=False)
    runners = []
    for _, row in group.iterrows():
        runners.append(dict(
            name=f"{_rng.choice(PREFIX)} {_rng.choice(SUFFIX)}",
            jockey=str(_rng.choice(JOCKEYS)),
            trainer=str(_rng.choice(TRAINERS)),
            odds=round(float(row["odds"]), 1),
            model_prob=round(float(row["model_prob"]) * 100, 1),
            market_prob=round(float(row["market_prob"]) * 100, 1),
        ))
    i = int(race_id)
    return dict(
        race_id=i,
        course=str(_rng.choice(COURSES)),
        time=f"{13 + i // 2}:{'00' if i % 2 == 0 else '30'}",
        distance=f"{_rng.choice([5,6,7,8,10,12,14,16])}f",
        going=str(_rng.choice(["Good","Good to Firm","Good to Soft","Soft","Heavy"])),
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
    return jsonify(status="ok", model_trained=SERVICE.model is not None)


@app.route("/api/predictions/today")
def predictions_today():
    races = fetch_todays_races()
    predicted = SERVICE.predict(races)
    out = [_decorate(rid, g) for rid, g in predicted.groupby("race_id")]
    return jsonify(
        generated_at=pd.Timestamp.now().isoformat(timespec="seconds"),
        n_races=len(out),
        races=out,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
