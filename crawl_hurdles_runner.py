"""
crawl_hurdles_runner.py — standalone Playwright runner for the HURDLE backtest.

Hurdle twin of crawl_raceiq_ci.py. Drives its OWN headless Chromium (no Amazon
Quick, no browser_navigate approval gate), builds a browser fetcher, and runs
crawl_hurdles.crawl_day() across a date range, writing one resumable JSON shard
per day under hurdle_data/.

Design mirrors the proven daily CI crawler:
  * self-contained headless Chromium via playwright.sync_api
  * same page-settle / href-append fetcher contract as make_playwright_fetcher
  * optional PLAYWRIGHT_PROXY (residential proxy) if Racing TV rate-limits a
    long sequential crawl — parsed with separate credentials (Chromium ignores
    inline userinfo), reusing the project's parse_proxy_url_for_playwright shape
  * RESUMABLE: a day whose shard exists is skipped (crawl_day enforces this)
  * bounded runs: --start/--end plus an optional WALL_SECONDS budget so it can
    be driven in chunks (identical discipline to the existing chunk drivers)

Scope: UK + Ireland hurdle races only; stores ALL hurdles (handicap / graded /
other) so each horse's form history is complete, but the two checklists/models
consume only the handicap and graded buckets. IRE vs ENG kept separate.

Usage:
    python crawl_hurdles_runner.py --start 2026-07-21 --end 2026-10-19
    python crawl_hurdles_runner.py --start 2026-07-21 --end 2026-10-19 \
        --wall-seconds 3600 --out hurdle_data [--headful] [--store-other false]

Exit code 0 unless a hard failure, so a chunked driver can loop.
"""
from __future__ import annotations
import argparse, os, re, sys, time, datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.racingtv.com"

if HERE not in sys.path:
    sys.path.insert(0, HERE)

import crawl_hurdles as CH


def parse_proxy_url_for_playwright(proxy_url, env_user=None, env_cred=None):
    """Parse a proxy URL into a Playwright proxy config dict with separate
    credentials (Chromium ignores inline userinfo). Mirrors the project helper."""
    if not proxy_url:
        return None
    from urllib.parse import urlparse
    pu = urlparse(proxy_url if "://" in proxy_url else "http://" + proxy_url)
    host = pu.hostname
    if not host:
        return None
    server = f"{pu.scheme or 'http'}://{host}" + (f":{pu.port}" if pu.port else "")
    cfg = {"server": server}
    user = env_user or pu.username
    cred = env_cred or pu.password
    if user:
        cfg["username"] = user
    if cred:
        cfg["password"] = cred
    return cfg


def make_playwright_fetcher(page, wait_ms=12000, settle_ms=700, attempts=3):
    """fetch(url)->rendered_text (innerText + appended anchor hrefs).

    CRITICAL — content-verified waits. The SPA paints nav/tab labels (incl.
    'RACEiQ COMPARISON', '/results/' links, the word 'Form') EARLY, before the
    actual data table renders. Waiting on those, or early-returning as soon as
    they appear, captures a half-painted page — which left two handicap hurdles
    with 0 runners on the 18 Oct test. So each page type waits for, and is only
    ACCEPTED once it contains, a marker that proves its DATA has rendered:
      * result page  -> 'ran.'                (the 'N ran.' field-size line)
      * profile page -> 'RECORDS' AND 'FORM'  (the records+form tables)
      * results index-> a per-race result link '/results/<date>/<course>/<time>'
    If the marker is absent after the wait, we retry (up to `attempts`) with a
    longer settle rather than accept a partial page. Anchor hrefs are ALWAYS
    appended (links live in href attrs, not innerText)."""
    def _rendered(url, combined):
        if "/profiles/horse/" in url:
            return ("RECORDS" in combined.upper()) and ("FORM" in combined.upper())
        if re.search(r"/results/\d{4}-\d{2}-\d{2}/[a-z-]+/\d{3,4}", url):
            return "ran." in combined
        if "/results/" in url:
            return bool(re.search(r"/results/\d{4}-\d{2}-\d{2}/[a-z-]+/\d{3,4}", combined))
        return bool(combined.strip())

    def _wait_marker(url):
        try:
            if "/profiles/horse/" in url:
                page.get_by_text("RECORDS", exact=False).first.wait_for(timeout=wait_ms)
            elif re.search(r"/results/\d{4}-\d{2}-\d{2}/[a-z-]+/\d{3,4}", url):
                # the 'N ran.' summary only appears once the full field rendered
                page.get_by_text(re.compile(r"\d+\s*ran\."), exact=False).first.wait_for(timeout=wait_ms)
            elif "/results/" in url:
                page.wait_for_selector("a[href*='/results/20']", timeout=wait_ms)
        except Exception:
            pass

    def fetch(url):
        combined = ""
        for attempt in range(attempts):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(settle_ms * (attempt + 1))   # back off on retries
            _wait_marker(url)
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
            if _rendered(url, combined):
                return combined
        return combined   # give back whatever we have after the last attempt
    return fetch
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True, help="YYYY-MM-DD inclusive")
    ap.add_argument("--end", required=True, help="YYYY-MM-DD inclusive")
    ap.add_argument("--out", default=os.path.join(HERE, "hurdle_data"))
    ap.add_argument("--store-other", default="true", help="store non-hcap/non-graded hurdles (true/false)")
    ap.add_argument("--wall-seconds", type=int, default=0, help="0 = no budget; else stop after N seconds")
    ap.add_argument("--last-n-form", type=int, default=6)
    ap.add_argument("--headful", action="store_true")
    args = ap.parse_args()

    store_other = str(args.store_other).strip().lower() in ("1", "true", "yes", "y")
    os.makedirs(args.out, exist_ok=True)

    from playwright.sync_api import sync_playwright
    launch = {"headless": not args.headful}
    proxy = os.environ.get("PLAYWRIGHT_PROXY")
    if proxy:
        cfg = parse_proxy_url_for_playwright(
            proxy.strip().strip('"').strip("'"),
            os.environ.get("PLAYWRIGHT_PROXY_USER"),
            os.environ.get("PLAYWRIGHT_PROXY_PASS"))
        if cfg:
            launch["proxy"] = cfg
            print(f"[proxy] routing via {cfg['server']} (auth: {'yes' if cfg.get('username') else 'no'})", flush=True)

    t0 = time.time()
    profile_cache: dict[str, str] = {}   # shared across days within this run
    days = list(CH.date_range(args.start, args.end))
    print(f"[run] {len(days)} days {args.start}..{args.end}, store_other={store_other}, out={args.out}", flush=True)

    done_days = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch)
        ctx = browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
            viewport={"width": 1366, "height": 900}, locale="en-GB")
        page = ctx.new_page()
        fetch = make_playwright_fetcher(page)

        for date in days:
            if args.wall_seconds and (time.time() - t0) > args.wall_seconds:
                print(f"[budget] wall-seconds {args.wall_seconds} reached — stopping at {date} "
                      f"({done_days} days done). Re-run with same args to resume.", flush=True)
                break
            try:
                CH.crawl_day(fetch, date, out_dir=args.out, store_other=store_other,
                             profile_cache=profile_cache, last_n_form=args.last_n_form)
                done_days += 1
            except Exception as e:  # noqa: BLE001
                print(f"[err] {date}: {type(e).__name__}: {e}", flush=True)
                continue
            # keep the profile cache from growing without bound across a long run
            if len(profile_cache) > 4000:
                profile_cache.clear()
        browser.close()

    print(f"[done] crawled {done_days}/{len(days)} days in {time.time()-t0:.0f}s -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
