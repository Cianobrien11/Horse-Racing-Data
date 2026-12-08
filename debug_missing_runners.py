"""debug_missing_runners.py - save result pages for races where settled runners < card runners."""
import json, os
import raceiq_hurdle_fields as H
from crawl_hurdles_runner import make_playwright_fetcher
from playwright.sync_api import sync_playwright
IDS = ["2026-11-24|southwell|1226", "2026-11-24|southwell|1526", "2026-11-25|hereford|1407", "2026-12-05|aintree|1515"]
os.makedirs("debug_flat", exist_ok=True)
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True); f = make_playwright_fetcher(br.new_context(locale="en-GB").new_page())
    for rid in IDS:
        d, c, t = rid.split("|"); txt = f(f"https://www.racingtv.com/results/{d}/{c}/{t}") or ""
        open("debug_flat/miss_" + rid.replace("|", "_") + ".txt", "w", encoding="utf-8").write(txt)
        print(rid, len(txt), [(x["pos_token"], x["horse"]) for x in H.extract_runners(txt)])
    br.close()
print("done - tell Quick")
