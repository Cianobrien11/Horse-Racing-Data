# Deploy RacePredict to a Public URL (Render + your GitHub repo)

Your repo: **[https://github.com/Cianobrien11/Horse-Racing-Data.git](https://github.com/Cianobrien11/Horse-Racing-Data.git)**

Follow these steps and you'll have a public URL like `https://racepredict.onrender.com`. Everything is free.

---

## Step 1 — Get the code onto your computer

Open a terminal (Command Prompt / PowerShell / Terminal) and clone your repo:

```bash
git clone https://github.com/Cianobrien11/Horse-Racing-Data.git
cd Horse-Racing-Data

```

Now copy the entire contents of the `flask_app/` folder (app.py, model.py, requirements.txt, Procfile, render.yaml, .gitignore, templates/, static/, README.md, racing_api_guide.md) into this cloned folder.

Your repo folder should look like:

```
Horse-Racing-Data/
├── app.py
├── model.py
├── requirements.txt
├── Procfile
├── render.yaml
├── .gitignore
├── README.md
├── racing_api_guide.md
├── templates/
│   └── index.html
└── static/

```

> ⚠️ Put these files at the **repo root** (not inside a `flask_app/` subfolder), so Render finds `app.py` and `requirements.txt` automatically.

---

## Step 2 — Push to GitHub

```bash
git add .
git commit -m "Add RacePredict Flask app"
git push origin main

```

(If your default branch is `master`, use `git push origin master`.)

Refresh your repo page on GitHub — you should see all the files.

---

## Step 3 — Deploy on Render

1. Go to **[https://render.com](https://render.com)** and sign up (use "Sign in with GitHub" — easiest).
2. Click **New +** → **Web Service**.
3. Connect your GitHub account and select the **Horse-Racing-Data** repo.
4. Render auto-detects `render.yaml`. If it asks, confirm:- **Runtime:** Python
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `gunicorn app:app --bind 0.0.0.0:$PORT`
- **Plan:** Free
5. Click **Create Web Service**.

Render will build and deploy (takes ~2–3 minutes). When it's done you'll get a public URL at the top of the page:

```
https://racepredict.onrender.com   (or similar)

```

**That's your public website.** Share it with anyone.

---

## Step 4 (optional) — Custom domain

In the Render dashboard → your service → **Settings** → **Custom Domains**, add a domain you own (buy one for ~£10/yr from Namecheap, Cloudflare, etc.) and follow the DNS instructions.

---

## Notes

- **Free tier sleeps:** Render's free plan spins the app down after 15 min of inactivity; the first visit after that takes ~30s to wake. Fine for a demo.
- **Still synthetic data:** the live site predicts synthetic races until you wire in a real feed — see `racing_api_guide.md`.
- **Secrets later:** when you add the Racing API, put credentials in Render's **Environment** tab (never commit them). `.gitignore` already excludes `.env`.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Build fails on `gunicorn` | Make sure `gunicorn` is in `requirements.txt` (it is). |
| "Application failed to respond" | Check the start command matches the Procfile. |
| 404 on the page | Ensure `templates/index.html` was pushed to the repo. |
| Files inside a subfolder | Move `app.py` etc. to the repo **root**. |

