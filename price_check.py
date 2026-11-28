"""price_check.py - re-read today's handicap racecards and save the current prices.
Writes predictions/prices_handicap_<date>_<HHMM>.json  {race_id: {horse_key: decimal}} plus "_meta".
Races already off are skipped. Run: python price_check.py [YYYY-MM-DD]
The locked reviews are never changed; the Racecards page compares morning price -> latest check."""
import os, sys, json, re, time, datetime as dt, zoneinfo
HERE = os.path.dirname(os.path.abspath(__file__)); PRED = os.path.join(HERE, "predictions"); BASE = "https://www.racingtv.com"


def main(date=None):
    now = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London")); date = date or now.date().isoformat()
    src = os.path.join(PRED, f"handicap_{date}.json")
    if not os.path.exists(src): print("[prices] no locked handicap file for", date); return
    races = json.load(open(src, encoding="utf-8"))
    import scorecard_today as SCT
    from playwright.sync_api import sync_playwright
    out = {"_meta": {"date": date, "checked": now.strftime("%Y-%m-%d %H:%M"), "source": "Racing TV racecard (best odds shown)"}}
    n = 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True); page = br.new_context(locale="en-GB").new_page()
        for r in races:
            d, slug, hhmm = r["race_id"].split("|")
            if date == now.date().isoformat() and len(hhmm) in (3, 4):
                off = now.replace(hour=int(hhmm[:-2]), minute=int(hhmm[-2:]), second=0, microsecond=0)
                if off <= now + dt.timedelta(minutes=3): continue
            try:
                page.goto(f"{BASE}/racecards/{d}/{slug}/{hhmm}", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector("a[href*='/profiles/horse/']", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1200)
            txt = page.evaluate("() => document.body.innerText") or ""
            names = [h["horse"] for h in r.get("runners", [])]
            pr = SCT.extract_prices(txt, names)
            if len(names) >= 5: pr = {k: v for k, v in pr.items() if not (v and v <= 1.25)}
            nr = set(re.findall(r"Non-Runners[^\n]*", txt))
            if pr: out[r["race_id"]] = pr; n += 1
            if nr: out.setdefault("_nr", {})[r["race_id"]] = list(nr)
        br.close()
    p = os.path.join(PRED, f"prices_handicap_{date}_{now:%H%M}.json")
    json.dump(out, open(p, "w", encoding="utf-8"), indent=1)
    print(f"[prices] {date}: {n} races re-priced -> {p}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
