"""
crawl_raceiq_ci.py — Headless Playwright crawler for the daily Race IQ cache.

Runs in GitHub Actions (or any machine with Playwright) with NO Amazon Quick and
NO approval gate — it drives its own headless Chromium. It discovers today's
Racing TV UK/IRE meetings, crawls the Race IQ "By Horse" block + sectionals for
each runner's last-N results, computes a distance-aware RaceIQ_Speed per race,
and writes raceiq_cache.json (the file data_feed.attach_raceiq reads).

Reuses the SAME parsers as the on-demand tool so logic never drifts:
  raceiq_pipeline.py  — link extraction + By-Horse/sectional parsing
  raceiq_amr.py       — features + distance-aware RaceIQ_Speed blend

Usage:
    python crawl_raceiq_ci.py [--date YYYY-MM-DD] [--only southwell,york]
                              [--exclude turffontein] [--last-n 3]
                              [--out raceiq_cache.json] [--headful]

Exit code is always 0 unless a hard failure (so CI 'commit if changed' still
runs). A run that reaches zero races writes an empty-but-valid cache and logs why.

Scraping note: Race IQ figures are published by Total Performance Data (tpd.zone).
This crawler reads the same pages a browser renders. If Racing TV blocks the CI
runner's datacenter IP, the crawl returns few/zero races — that's the signal to
add a residential proxy (set HTTP proxy via PLAYWRIGHT_PROXY env) or move to a
licensed feed.
"""
from __future__ import annotations
import argparse, json, os, re, sys, time, datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.racingtv.com"


def _load(name):
    g = {}
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        exec(compile(fh.read(), os.path.join(HERE, name), "exec"), g)
    return g


def make_playwright_fetcher(page, wait_text="RACEiQ COMPARISON", wait_ms=9000, settle_ms=600):
    """Return fetch(url)->rendered_text using a Playwright page.
    Mirrors raceiq_pipeline.make_browser_fetcher's contract (returns page text)."""
    def fetch(url):
        for attempt in range(2):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            # best-effort wait for the async Race IQ block / card content
            try:
                page.wait_for_timeout(settle_ms)
                if "/results/" in url:
                    page.get_by_text("RACEiQ COMPARISON", exact=False).first.wait_for(timeout=wait_ms)
                elif "/racecards" in url:
                    # The racecards SPA renders in two stages: the day-tab
                    # /racecards/<date>/... nav links paint early, but the actual
                    # RUNNER list (/profiles/horse/... links on an individual
                    # racecard, and the per-race links on the index) paint later.
                    # Waiting only for a racecard link fired too early, before the
                    # field rendered -> extract_profile_links got nothing -> "no
                    # records". Wait for the content that actually matters:
                    #  - an individual racecard page: a runner profile link;
                    #  - the index page: a per-race racecard link.
                    if re.search(r"/racecards/\d{4}-\d{2}-\d{2}/", url):
                        sel = "a[href*='/profiles/horse/']"      # runner list rendered
                    else:
                        sel = "a[href*='/racecards/20']"          # index: race links
                    try:
                        page.wait_for_selector(sel, timeout=wait_ms)
                    except Exception:
                        # fall back to the looser selector so we still return hrefs
                        page.wait_for_selector("a[href*='/racecards/20']", timeout=2000)
            except Exception:
                pass
            txt = page.evaluate("() => document.body.innerText")
            # ALWAYS append the anchor hrefs. The runner/profile and racecard
            # links live in <a href> attributes, NOT in innerText — so a bare
            # innerText return (which happened whenever "/racecards/" appeared
            # in the nav text) gave the link-regex nothing and every race came
            # back with "no records" in CI. Appending hrefs makes
            # extract_profile_links / extract_result_links work regardless of
            # whether the SPA painted its visible runner list.
            hrefs = page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href]'))"
                ".map(a => a.getAttribute('href')).filter(Boolean).join('\\n')")
            # Race IQ result content present (result pages) OR any links found.
            if txt or hrefs:
                return txt + "\n" + hrefs
        return ""
    return fetch


def discover_cards(fetch, date, exclude, only):
    idx = fetch(f"{BASE}/racecards" if date == _dt.date.today().isoformat() else f"{BASE}/racecards/{date}")
    links = re.findall(r"/racecards/" + re.escape(date) + r"/[a-z-]+/\d{3,4}", idx)
    by_course = {}
    for l in sorted(set(links)):
        c = l.split("/")[3]
        if c in exclude:
            continue
        if only and c not in only:
            continue
        by_course.setdefault(c, []).append(l)
    return by_course


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=_dt.date.today().isoformat())
    ap.add_argument("--only", default="")
    ap.add_argument("--exclude", default="turffontein")
    ap.add_argument("--last-n", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(HERE, "raceiq_cache.json"))
    ap.add_argument("--headful", action="store_true")
    args = ap.parse_args()

    only = {c.strip() for c in args.only.split(",") if c.strip()}
    exclude = {c.strip() for c in args.exclude.split(",") if c.strip()}

    P = _load("raceiq_pipeline.py")
    A = _load("raceiq_amr.py")
    norm = A["normalize_horse_name"]

    from playwright.sync_api import sync_playwright

    cache_horses, profiles, race_confidence, n_races = {}, {}, {}, 0
    launch_args = {"headless": not args.headful}
    proxy = os.environ.get("PLAYWRIGHT_PROXY")
    if proxy:
        proxy = proxy.strip().strip('"').strip("'").strip()
    if proxy:
        _masked = re.sub(r"://([^:@/]+):[^@/]+@", r"://\1:***@", proxy)
        print(f"[proxy] raw received: len={len(proxy)} value={_masked}", flush=True)
    else:
        print("[proxy] PLAYWRIGHT_PROXY is empty or unset", flush=True)
    if proxy:
        # Playwright wants the server WITHOUT inline credentials, and
        # username/password as separate keys. Accept either
        #   scheme://user:pass@host:port   or   scheme://host:port
        # (+ optional PLAYWRIGHT_PROXY_USER / _PASS env overrides).
        from urllib.parse import urlparse
        pu = urlparse(proxy if "://" in proxy else "http://" + proxy)
        host = pu.hostname
        if not host:
            print(f"[proxy] WARNING: no hostname parsed "
                  f"(scheme={pu.scheme!r}, netloc={pu.netloc!r}) - check secret format, "
                  f"expected scheme://host:port", flush=True)
        server = f"{pu.scheme or 'http'}://{host}" + (f":{pu.port}" if pu.port else "")
        pcfg = {"server": server}
        user = os.environ.get("PLAYWRIGHT_PROXY_USER") or pu.username
        pwd = os.environ.get("PLAYWRIGHT_PROXY_PASS") or pu.password
        if user:
            pcfg["username"] = user
        if pwd:
            pcfg["password"] = pwd
        launch_args["proxy"] = pcfg
        print(f"[proxy] routing via {server} (auth: {'yes' if user else 'no'})", flush=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch_args)
        ctx = browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
            viewport={"width": 1366, "height": 900}, locale="en-GB")
        page = ctx.new_page()
        fetch = make_playwright_fetcher(page)

        by_course = discover_cards(fetch, args.date, exclude, only)
        print(f"[discover] {sum(len(v) for v in by_course.values())} races, "
              f"{len(by_course)} meetings: {', '.join(by_course) or '(none)'}", flush=True)

        for course, paths in by_course.items():
            for cp in paths:
                try:
                    card_txt = fetch(BASE + cp)
                    meta = P["parse_race_meta"](card_txt)
                    runners = P["extract_runner_names"](card_txt) or {
                        p: p.split("/")[-1].replace("-", " ").title()
                        for p in P["extract_profile_links"](card_txt)}
                    last = {name: P["extract_result_links"](fetch(BASE + path), limit=args.last_n)
                            for path, name in runners.items()}
                    uniq = {}
                    for name, links in last.items():
                        for l in links:
                            uniq.setdefault(l, []).append(name)
                    pages = {p: fetch(BASE + p) for p in uniq}
                    records = []
                    for name, links in last.items():
                        for ridx, p in enumerate(links, 1):
                            iq = P["parse_raceiq_by_horse_block"](pages.get(p, ""), [name])
                            m = next(iter(iq.values()), {})
                            rec = {"horse": name, "race_idx": ridx}
                            rec.update(m)
                            # race-level pace context for the pace-adjusted FSP
                            # feature (vs_par_s negative = truly-run race)
                            rec.update(P["parse_vspar"](pages.get(p, "")))
                            records.append(rec)
                    if not records:
                        print(f"  -- {course} {cp.split('/')[-1]}: no records", flush=True)
                        continue
                    dist = meta.get("conditions", "")
                    # REAL-SIGNAL-ONLY: skip races with no Race IQ metrics (jumps/turf
                    # courses with no sensors) rather than padding the cache with
                    # neutral-50 filler. This also avoids the empty-blend crash.
                    _f = A["raceiq_features_from_records"](records)
                    _has = any(_f[c].notna().any() for c in
                               ("iq_fsp_avg", "iq_topspd_rank_avg", "iq_stride_avg", "iq_accel_avg")
                               if c in _f.columns)
                    if not _has:
                        print(f"  -- {course} {cp.split('/')[-1]}: no Race IQ data — skipped", flush=True)
                        continue
                    feat = A["blend_raceiq_speed"](_f, distance=dist)
                    tm = cp.split("/")[-1]; tm = f"{tm[:2]}:{tm[2:]}"
                    race_key = f"{course} {tm}"
                    # ---- Field-coverage / confidence ------------------------
                    # Fraction of the field with >=1 real Race IQ run. Races
                    # where most runners are unexposed give an unreliable
                    # within-race normalisation, so flag them low-confidence
                    # instead of showing a bold 100 built on 2-3 horses.
                    _runs = feat["iq_runs"].fillna(0).astype(float) if "iq_runs" in feat else None
                    field_n = int(len(feat))
                    covered = int((_runs >= 1).sum()) if _runs is not None else field_n
                    coverage = round(covered / field_n, 3) if field_n else 0.0
                    LOW, HIGH = 0.60, 0.85   # <60% = low, >=85% = high, else medium
                    conf = "low" if coverage < LOW else ("high" if coverage >= HIGH else "medium")
                    for _, r in feat.iterrows():
                        def nn(x):
                            return None if (x != x) else float(x)
                        cache_horses[norm(r["horse"])] = {
                            "name": str(r["horse"]),
                            "RaceIQ_Speed": float(r["RaceIQ_Speed"]),
                            "iq_fsp_avg": nn(r.get("iq_fsp_avg")),
                            "iq_topspd_rank_avg": nn(r.get("iq_topspd_rank_avg")),
                            "iq_fsp_pace_adj": nn(r.get("iq_fsp_pace_adj")),
                            "iq_runs": int(r.get("iq_runs", 0)),
                            "iq_trust": nn(r.get("iq_trust")),
                            "race": race_key}
                    profiles[race_key] = A["pick_profile"](dist)
                    race_confidence[race_key] = {
                        "coverage": coverage, "covered": covered,
                        "field": field_n, "confidence": conf}
                    n_races += 1
                    print(f"  ok {course} {tm}: {len(records)} recs", flush=True)
                    time.sleep(0.4)  # be polite
                except Exception as e:  # noqa: BLE001
                    print(f"  !! {course} {cp}: {type(e).__name__}: {e}", flush=True)
                    continue
        browser.close()

    cache = {"generated": _dt.datetime.now().isoformat(timespec="seconds"),
             "date": args.date, "distance_profiles": profiles,
             "race_confidence": race_confidence, "horses": cache_horses}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, indent=1)
    print(f"[done] {n_races} races, {len(cache_horses)} horses -> {args.out}", flush=True)
    if n_races == 0:
        print("[warn] zero races cached — Racing TV may have blocked the runner IP "
              "(add PLAYWRIGHT_PROXY) or there is no card today.", flush=True)


if __name__ == "__main__":
    main()
