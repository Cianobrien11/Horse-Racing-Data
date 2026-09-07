# Integrating The Racing API — Going Live

This guide shows how to replace the synthetic demo data with **real racecards and results** from [The Racing API](https://www.theracingapi.com), so the app predicts actual upcoming races.

> ⚠️ Still not betting advice. Real markets are efficient — a live-looking site does not mean the predictions have an edge. Keep the disclaimer.

---

## 1. Sign up & get credentials

1. Create an account at **theracingapi.com** and choose a plan.
2. You'll get a **username** and **password** (HTTP Basic Auth) or an API key.
3. Base URL: `https://api.theracingapi.com/v1`

Store credentials as environment variables — never hard-code them:

```bash
export RACING_API_USER="your_username"
export RACING_API_PASS="your_password"

```

---

## 2. Key endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /racecards/free` | Today's racecards (free tier) |
| `GET /racecards/standard` | Fuller racecards (runners, odds, form) |
| `GET /results` | Historical results — **use this to build training data** |
| `GET /horses/{id}/results` | A horse's past runs (for form features) |

---

## 3. Build historical training data (one-time)

You need past races **with results** to train. Pull several seasons and save to CSV. This runs offline, not in the web request path.

```python
import os, requests, pandas as pd

AUTH = (os.environ["RACING_API_USER"], os.environ["RACING_API_PASS"])
BASE = "https://api.theracingapi.com/v1"

def fetch_results(start_date, end_date):
    rows = []
    resp = requests.get(f"{BASE}/results",
                        params={"start_date": start_date, "end_date": end_date},
                        auth=AUTH, timeout=30)
    resp.raise_for_status()
    for race in resp.json().get("results", []):
        for r in race.get("runners", []):
            rows.append({
                "race_id": race["race_id"],
                "field_size": len(race["runners"]),
                "weight": _lbs(r.get("weight_lbs")),
                "age": r.get("age"),
                "draw": r.get("draw"),
                "odds": _dec_odds(r.get("sp_dec")),   # starting price (decimal)
                "finish_pos": r.get("position"),
                "horse_id": r.get("horse_id"),
                "jockey": r.get("jockey"),
                "trainer": r.get("trainer"),
                "date": race["date"],
            })
    return pd.DataFrame(rows)

# won = finished 1st
# df["won"] = (df["finish_pos"] == 1).astype(int)

```

---

## 4. Feature engineering (THE make-or-break step)

Real racecards don't hand you `recent_form`, `jockey_sr`, `trainer_sr` — you compute them from history. **The golden rule: use only races BEFORE the one you're predicting.** Any leak of future info makes the model look great in testing and fail live.

```python
def add_features(df):
    df = df.sort_values("date").copy()

    # recent_form: mean finishing position over a horse's previous 3 runs
    df["recent_form"] = (
        df.groupby("horse_id")["finish_pos"]
          .transform(lambda s: s.shift(1).rolling(3, min_periods=1).mean())
    )

    # days_since_run: gap since the horse's previous race
    df["prev_date"] = df.groupby("horse_id")["date"].shift(1)
    df["days_since_run"] = (pd.to_datetime(df["date"]) -
                            pd.to_datetime(df["prev_date"])).dt.days

    # jockey / trainer strike rate over trailing 30 days (past only)
    df["jockey_sr"]  = _trailing_strike_rate(df, "jockey", days=30)
    df["trainer_sr"] = _trailing_strike_rate(df, "trainer", days=30)

    return df.dropna(subset=["recent_form", "days_since_run"])

```

`_trailing_strike_rate` = (wins in prior window) / (runs in prior window), computed with `shift(1)` so the current race is excluded.

Then train exactly as the demo does:

```python
from model import GradBoost, FEATURES
train = df[df.date < "2025-01-01"]     # split by DATE, not randomly
model = GradBoost().fit(train[FEATURES].values, train["won"].values)
# For production: from xgboost import XGBClassifier; model = XGBClassifier(...)

```

---

## 5. Wire live racecards into the app

In `app.py`, replace the body of `fetch_todays_races()`:

```python
def fetch_todays_races():
    resp = requests.get(f"{BASE}/racecards/standard", auth=AUTH, timeout=30)
    resp.raise_for_status()
    rows = []
    for race in resp.json().get("racecards", []):
        for r in race["runners"]:
            rows.append({
                "race_id": race["race_id"],
                "field_size": len(race["runners"]),
                "recent_form": r["_computed_recent_form"],   # from your feature builder
                "days_since_run": r["_computed_days_since"],
                "weight": _lbs(r["weight_lbs"]),
                "age": r["age"], "draw": r.get("draw", 0),
                "jockey_sr": r["_computed_jockey_sr"],
                "trainer_sr": r["_computed_trainer_sr"],
                "odds": _dec_odds(r.get("odds")),
            })
    return pd.DataFrame(rows)

```

Everything else — `SERVICE.predict()`, the `/api/predictions/today` route, and the frontend — stays exactly the same. The frontend never knows whether the data is synthetic or live.

---

## 6. Keep it fresh (automation)

Racecards for the day are published in the morning. Refresh predictions with a scheduled job:

```bash
# crontab — every day at 08:00
0 8 * * * curl -s http://localhost:5000/api/predictions/today > /dev/null

```

Or cache the morning pull and serve the cached JSON to visitors.

---

## 7. Checklist to go live

- [ ] Racing API account + credentials in env vars
- [ ] Pull 2–3 seasons of `/results` → training CSV
- [ ] Feature engineering with **strictly past-only** rolling stats
- [ ] Train + validate **by date**; benchmark vs "back the favourite"
- [ ] Swap `GradBoost` → `XGBoost`
- [ ] Implement `fetch_todays_races()` against `/racecards/standard`
- [ ] Deploy backend (gunicorn) + host frontend + HTTPS
- [ ] Daily cron refresh
- [ ] Keep the disclaimer visible

---

## Alternatives to The Racing API

- **Betfair Exchange API** — sharpest odds (exchange prices), good for the `odds` feature and for measuring your edge vs the market.
- **Timeform / Racing Post** — richer proprietary ratings (paid, UK/IE).
- **Equibase** — US racing data.

