"""probe_sectionals.py - one-off check: what sectional data do At The Races and Timeform show
for a hurdle race? Saves the rendered text of each page to sectional_probe_*.txt.
Run:  python probe_sectionals.py
"""
import os, re, json
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = {
    "atr_warwick_hcap_hurdle": "https://www.attheraces.com/racecard/Warwick/08-March-2026/1340/sectional-times",
    "atr_cheltenham_champion_hurdle": "https://www.attheraces.com/racecard/Cheltenham/10-March-2026/1600/sectional-times",
    "atr_fairyhouse_hurdle": "https://www.attheraces.com/racecard/Fairyhouse/04-April-2026/1405/sectional-times",
    "timeform_sectional_shop": "https://www.timeform.com/horse-racing/shop/sectional-times",
}
out = {}
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True)
    pg = br.new_context(locale="en-GB", user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
    for name, url in PAGES.items():
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=40000)
            pg.wait_for_timeout(6000)
            for sel in ("text=Accept", "text=Accept All", "button#onetrust-accept-btn-handler"):
                try:
                    pg.locator(sel).first.click(timeout=1500); pg.wait_for_timeout(1500); break
                except Exception:
                    pass
            pg.wait_for_timeout(3000)
            txt = pg.evaluate("() => document.body.innerText") or ""
            links = pg.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.href + ' | ' + (a.innerText||'').trim()).join('\\n')") or ""
            p = os.path.join(HERE, f"sectional_probe_{name}.txt")
            open(p, "w", encoding="utf-8").write("URL: " + pg.url + "\n\n" + txt + "\n\n===== LINKS =====\n" + links)
            hits = {k: len(re.findall(k, txt, flags=re.I)) for k in ("sectional", "furlong", "split", "mph", "finishing speed", r"\d+\.\d\ds", "sample", "xlsx", "jump")}
            out[name] = dict(url=pg.url, chars=len(txt), hits=hits)
            print(f"[ok] {name}: {len(txt)} chars, {hits}", flush=True)
        except Exception as e:
            out[name] = dict(error=str(e)); print(f"[err] {name}: {e}", flush=True)
    br.close()
json.dump(out, open(os.path.join(HERE, "sectional_probe_summary.json"), "w", encoding="utf-8"), indent=1)
print("DONE - files: sectional_probe_*.txt")
