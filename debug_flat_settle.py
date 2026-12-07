"""debug_flat_settle.py - why are flat handicaps never settled?
Fetches 3 flat result pages from a locked card and saves the raw text + parse to debug_flat/.
Usage: python debug_flat_settle.py [YYYY-MM-DD]   (default 2026-12-02)"""
import json, os, sys
import raceiq_hurdle_fields as H
from crawl_hurdles_runner import make_playwright_fetcher
from playwright.sync_api import sync_playwright

date = sys.argv[1] if len(sys.argv) > 1 else "2026-12-02"
races = json.load(open(f"predictions/handicap_{date}.json", encoding="utf-8"))
flat = [r for r in races if r.get("code") == "flat" and "happy-valley" not in r["race_id"]][:3]
jump = [r for r in races if r.get("code") in ("hurdle", "chase")][:1]
os.makedirs("debug_flat", exist_ok=True)
summary = []
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True)
    fetch = make_playwright_fetcher(br.new_context(locale="en-GB").new_page())
    for r in flat + jump:
        d, c, t = r["race_id"].split("|")
        url = f"https://www.racingtv.com/results/{d}/{c}/{t}"
        try:
            txt = fetch(url) or ""
        except Exception as e:
            txt = ""; print("fetch error", url, e)
        res = H.extract_runners(txt) if txt else []
        name = r["race_id"].replace("|", "_")
        open(f"debug_flat/{name}.txt", "w", encoding="utf-8").write(txt)
        line = dict(race=r["race_id"], code=r["code"], url=url, chars=len(txt),
                    has_POS="POS." in txt, has_ran=" ran." in txt,
                    parsed=len(res), winner=[x.get("horse") for x in res if x.get("finish_pos") == 1],
                    first3=[(x.get("pos_token"), x.get("horse"), x.get("sp_dec")) for x in res[:3]])
        summary.append(line); print(line, flush=True)
    br.close()
json.dump(summary, open("debug_flat/summary.json", "w", encoding="utf-8"), indent=1)
print("saved to debug_flat/ - tell Quick it's done")
