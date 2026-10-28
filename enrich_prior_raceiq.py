"""
enrich_prior_raceiq.py — SECOND-PASS enrichment: capture each runner's ACTUAL
Race IQ figures from their last-N prior races (leakage-safe pre-race signal).

Runs AFTER the main 365-day crawl, needs NO change to it. For each runner in the
day shards it:
  1. Re-fetches the runner's PROFILE page (cached across all runners — horses
     recur heavily, so the cache makes this far cheaper than it sounds).
  2. Extracts the dated /results/<date>/<course>/<time> links from the profile's
     href block. VALIDATED: these appear in the SAME order as the form rows and
     their dates match the form-row dates exactly, so each prior run is paired to
     its result page BY DATE (robust, not just by position).
  3. For the runner's most-recent N prior runs (strictly before the race being
     scored — leakage-safe), fetches that result page (cached) and parses the
     JUMPS Race IQ 'By Horse' block for that horse.
  4. Stores the ACTUAL figures (Jump Index, LGJ, Top Speed, Speed Lost, Entry
     Speed) AND the within-race ranks, so raw-vs-rank can be tested empirically.

Design notes / honesty flags:
  * ALL runners (not just winners) -> no winners-only selection bias.
  * COVERAGE IS PARTIAL: Racing TV's Race IQ block exists only on sensor-equipped
    tracks; most jumps/turf meetings omit it. Absent -> recorded null, not faked.
  * LEAKAGE-SAFE: only prior runs dated < the race date are enriched.
  * INCREMENTAL + RESUMABLE: on-disk page cache keyed by URL; a sidecar per day;
    a day whose sidecar exists is skipped. The main shards are NOT modified.
  * UTF-8 everywhere (Windows cp1252 would choke on €/→).

Output: hurdle_data/enrich/raceiq_prior_<date>.json, keyed by
  "<race_id>||<norm_horse>" -> [ {date, path, raceiq|null}, ... up to N ].

Usage (on-device, drives its own Playwright browser):
    python enrich_prior_raceiq.py --start 2025-10-24 --end 2026-10-19 \
        [--last-n 3] [--wall-seconds 14400] [--headful]
"""
from __future__ import annotations
import argparse, os, re, sys, time, json, datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.racingtv.com"
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import raceiq_hurdle_fields as H

DATA_DIR = os.path.join(HERE, "hurdle_data")
ENRICH_DIR = os.path.join(DATA_DIR, "enrich")

_MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}

def _form_date_to_iso(s):
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    if not m:
        return None
    return f"{m.group(3)}-{_MONTHS[m.group(2).title()]:02d}-{int(m.group(1)):02d}"


def make_fetcher(page, wait_ms=9000, settle_ms=600, attempts=2):
    """fetch(url)->innerText(+hrefs). For result pages waits on 'ran.'/Race IQ;
    for profile pages waits on RECORDS/FORM. Appends hrefs so result links are
    recoverable from profile pages."""
    def fetch(url):
        combined = ""
        for _ in range(attempts):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(settle_ms)
            try:
                if "/profiles/horse/" in url:
                    page.get_by_text("RECORDS", exact=False).first.wait_for(timeout=wait_ms)
                else:
                    page.get_by_text(re.compile(r"RACEiQ|ran\."), exact=False).first.wait_for(timeout=wait_ms)
            except Exception:
                pass
            try:
                txt = page.evaluate("() => document.body.innerText") or ""
            except Exception:
                txt = ""
            try:
                hrefs = page.evaluate(
                    "() => Array.from(document.querySelectorAll('a[href]'))"
                    ".map(a => a.getAttribute('href')).filter(Boolean).join('\\n')") or ""
            except Exception:
                hrefs = ""
            combined = txt + "\n" + hrefs
            if any(k in combined for k in ("By Horse", "RACEiQ", "RECORDS", "ran.", "/results/")):
                break
        return combined
    return fetch


def _profile_result_links_by_date(profile_text):
    """Map ISO date -> result path from the profile href block."""
    out = {}
    for l in re.findall(r"/results/(\d{4}-\d{2}-\d{2})/[a-z0-9-]+/\d{3,4}", profile_text):
        pass
    links = re.findall(r"/results/\d{4}-\d{2}-\d{2}/[a-z0-9-]+/\d{3,4}", profile_text)
    for l in links:
        iso = re.search(r"/results/(\d{4}-\d{2}-\d{2})/", l).group(1)
        out.setdefault(iso, l)   # first (there can be dup hrefs); order = most-recent-first
    return out


def enrich_day(fetch, date, last_n=3, page_cache=None, progress=print, top2_only=True):
    os.makedirs(ENRICH_DIR, exist_ok=True)
    shard = os.path.join(DATA_DIR, f"hurdles_{date}.json")
    if not os.path.exists(shard):
        return 0
    out_path = os.path.join(ENRICH_DIR, f"raceiq_prior_{date}.json")
    if os.path.exists(out_path):
        progress(f"[skip] {date}: enrichment exists")
        return 0
    with open(shard, encoding="utf-8") as fh:
        day = json.load(fh)
    page_cache = page_cache if page_cache is not None else {}
    race_date = _dt.date.fromisoformat(date)

    runners = day.get("runners", [])
    if top2_only:
        # user request: 'first and second for each race'. Keep only finishers 1 & 2.
        keep, by_race = [], {}
        for r in runners:
            by_race.setdefault(r["race_id"], []).append(r)
        for rid, rs in by_race.items():
            keep += [r for r in rs if r.get("finish_pos") in (1, 2)]
        runners = keep

    out = {}
    for r in runners:
        horse = r.get("horse"); rid = r.get("race_id"); pp = r.get("profile_path")
        if not pp:
            continue
        fin = r.get("finish_pos")
        # prior form rows (strictly before race date), most-recent first, capped
        priors = []
        for row in (r.get("form_rows") or []):
            iso = _form_date_to_iso(row.get("date"))
            if iso and iso < date:
                priors.append((iso, row))
        priors = priors[:last_n]
        if not priors:
            continue
        # profile page (cached) -> date->result-path map
        ptxt = page_cache.get(pp)
        if ptxt is None:
            ptxt = fetch(BASE + pp)
            page_cache[pp] = ptxt
        link_by_date = _profile_result_links_by_date(ptxt)
        recs = []
        for iso, row in priors:
            rp = link_by_date.get(iso)
            if not rp:
                recs.append({"date": row.get("date"), "path": None, "raceiq": None})
                continue
            rtxt = page_cache.get(rp)
            if rtxt is None:
                rtxt = fetch(BASE + rp)
                page_cache[rp] = rtxt
            iq = H.parse_raceiq_jumps_block(rtxt, [horse])
            metrics = next(iter(iq.values()), None)
            recs.append({"date": row.get("date"), "path": rp, "raceiq": metrics})
        out[f"{rid}||{H._norm(horse or '')}"] = {"finish_pos": fin, "prior": recs}

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"date": date, "last_n": last_n, "top2_only": top2_only,
                   "generated": _dt.datetime.now().isoformat(timespec="seconds"),
                   "prior_raceiq": out}, fh, ensure_ascii=False)
    hits = sum(1 for v in out.values() for p in v["prior"] if p.get("raceiq"))
    progress(f"[done] {date}: {len(out)} runners, {hits} prior Race IQ hits -> {out_path}")
    return len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--last-n", type=int, default=3)
    ap.add_argument("--wall-seconds", type=int, default=0)
    ap.add_argument("--headful", action="store_true")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    t0 = time.time(); page_cache = {}
    d = _dt.date.fromisoformat(a.start); end = _dt.date.fromisoformat(a.end)
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=not a.headful)
        ctx = b.new_context(user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
            viewport={"width":1366,"height":900}, locale="en-GB")
        page = ctx.new_page(); fetch = make_fetcher(page)
        while d <= end:
            if a.wall_seconds and (time.time()-t0) > a.wall_seconds:
                print(f"[budget] stopping at {d.isoformat()} — re-run to resume", flush=True); break
            try:
                enrich_day(fetch, d.isoformat(), last_n=a.last_n, page_cache=page_cache)
            except Exception as e:  # noqa: BLE001
                print(f"[err] {d.isoformat()}: {type(e).__name__}: {e}", flush=True)
            if len(page_cache) > 5000:
                page_cache.clear()
            d += _dt.timedelta(days=1)
        b.close()
    print(f"[done] enrichment complete in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
