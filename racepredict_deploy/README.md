# RacePredict — Flask Web App

A horse racing win-probability prediction web app. A Flask backend trains a gradient boosting model and serves predictions to a web page via a JSON API.

> ⚠️ **Educational demo.** Runs on synthetic data. Not betting advice. Real betting markets are highly efficient and very hard to beat.

## Project structure

```
flask_app/
├── app.py                 # Flask server + API endpoints
├── model.py               # Gradient boosting model + PredictionService
├── requirements.txt
├── README.md
├── racing_api_guide.md    # How to plug in real data (The Racing API)
├── templates/
│   └── index.html         # Frontend — fetches from /api/predictions/today
└── static/                # (empty — CSS is inlined in index.html)

```

## Run it locally

```bash
cd flask_app
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py

```

Then open **[http://127.0.0.1:5000](http://127.0.0.1:5000)** in your browser. Click **Refresh Predictions** to generate a new set of races.

## API

| Endpoint | Method | Returns |
| --- | --- | --- |
| `/` | GET | The web page |
| `/api/predictions/today` | GET | JSON: today's races with model + market probabilities |
| `/api/health` | GET | `{"status":"ok"}` |

Example response from `/api/predictions/today`:

```json
{
  "generated_at": "2026-09-07T14:03:11",
  "n_races": 6,
  "races": [
    {
      "race_id": 0, "course": "Ascot", "time": "13:00",
      "distance": "6f", "going": "Good", "field_size": 8,
      "runners": [
        {"name": "Iron Baron", "jockey": "R. Moore", "trainer": "A. O'Brien",
         "odds": 1.9, "model_prob": 64.4, "market_prob": 51.7}
      ]
    }
  ]
}

```

## How it works

1. **Startup** — `PredictionService.train()` trains the model once and keeps it in memory.
2. **Request** — `/api/predictions/today` calls `fetch_todays_races()`, runs the model, normalises probabilities per race, and returns JSON.
3. **Frontend** — `index.html` calls the API with `fetch()` and renders collapsible race cards showing each runner ranked by predicted win %, with the market's implied probability and the model's edge.

## Going live with real data

The **only** thing to change is `fetch_todays_races()` in `app.py` — point it at a real racecard feed. See **racing_api_guide.md** for a full walkthrough using The Racing API. Swap `GradBoost` for `XGBoost` for a production model.

## Deploying

- **Backend:** Render, Railway, Fly.io, or any VPS. Use `gunicorn app:app`.
- **Refresh:** a cron job hitting the data feed each morning before racing.
- **HTTPS + domain** via your host.

