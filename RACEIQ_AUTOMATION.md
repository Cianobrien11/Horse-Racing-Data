# Race IQ daily automation — operator guide

Fully hands-off daily Race IQ cache build via **GitHub Actions** (runs on
GitHub's servers; your PC can be off). No Amazon Quick, no browser-approval gate.

## How it works
- `.github/workflows/raceiq-daily.yml` runs each morning (dual-cron 07:30 + 08:30
  UTC with a UK-hour guard, so it stays at **08:30 UK** across the BST→GMT change
  on **25 Oct 2026** with no manual edit).
- It runs `crawl_raceiq_ci.py` — a self-contained **Playwright** headless crawler
  (its own Chromium) that reuses `raceiq_pipeline.py` + `raceiq_amr.py`.
- It writes `raceiq_cache.json` (real-signal-only — races with no Race IQ data
  are skipped, no neutral-50 filler) and commits it back to the repo → Render
  auto-deploys.
- You can also run it on demand: **Actions tab → "Daily Race IQ cache" →
  Run workflow**.

## First-run test (do this once after pushing)
GitHub → repo → **Actions** → **Daily Race IQ cache** → **Run workflow**.
Open the run → the "Crawl Race IQ and write cache" step log:
- **"ok <course> HH:MM …" and horses cached > 0** → ✅ works. Done — daily, PC-off.
- **"no Race IQ data — skipped" for everything / 0 cached** → ❌ Racing TV blocked
  GitHub's datacenter IP. Apply the proxy fallback below.

## Proxy fallback (only if the first run comes back blocked)
The crawler already reads an optional `PLAYWRIGHT_PROXY` env var — **no code
change needed**. The workflow already passes it through from a repo secret:
`env: PLAYWRIGHT_PROXY: ${{ secrets.PLAYWRIGHT_PROXY }}`.

Steps:
1. Get a **residential/ISP proxy** endpoint (providers: e.g. a rotating
   residential plan — UK exit node preferred so it looks like normal UK traffic).
   Format: `http://USER:PASS@HOST:PORT`.
2. GitHub → repo → **Settings → Secrets and variables → Actions → New repository
   secret**:
   - Name: `PLAYWRIGHT_PROXY`
   - Value: `http://USER:PASS@HOST:PORT`
3. Re-run the workflow. The crawler now routes Chromium through the proxy, so
   Racing TV sees a residential UK IP instead of GitHub's datacenter IP.

Notes:
- Keep the proxy a **UK** exit if possible (Racing TV is UK/IRE content).
- Cost is a small monthly fee; only needed if the free GitHub IP is blocked.
- This is the same class of block already documented for Betfair/Oddschecker
  from datacenter IPs — residential proxy is the known workaround.

## If you'd rather not scrape at all
The underlying figures are from **Total Performance Data (tpd.zone)** — a
licensed B2B feed gives the same metrics as clean JSON with no browser and no
IP games. Paid, but eliminates scraping fragility entirely.

## Deploy (manual push after agent edits)
```
cd %USERPROFILE%\Horse-Racing-Data
git add .
git commit -m "..."
git push origin main
```
Render auto-deploys in ~2–3 min.
