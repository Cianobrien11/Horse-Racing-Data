"""probe_rtv_sectionals.py - how many backtested hurdle races have Racing TV SECTIONALS?
Opens a spread of result pages (one race per course, plus today's Stratford 13:50), clicks the
SECTIONALS tab, and records whether furlong splits are shown.
Run:  python probe_rtv_sectionals.py      (~5-10 min)
Output: sectionals_probe.json (per race yes/no) + sectionals_sample_<race>.txt (first few with data)
"""
import os, re, json, random
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://www.racingtv.com"

core = json.load(open(os.path.join(HERE, "hurdle_data", "_core_sample.json"), encoding="utf-8"))["race_ids"]
by_course = {}
for rid in core:
    d, c, t = rid.split("|")
    by_course.setdefault(c, []).append(rid)
rng = random.Random(5)
sample = []
for c in sorted(by_course):
    sample.append(rng.choice(by_course[c]))
sample = sample[:70]

SPLIT_RE = re.compile(r"\b\d{2}\.\d{2}\s*\n\s*\d+(?:st|nd|rd|th)\s*\|\s*[+-]?\d+\.\d\d")
res, saved = [], 0
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True)
    pg = br.new_context(locale="en-GB", viewport={"width": 1400, "height": 1000},
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                   "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
    for i, rid in enumerate(sample):
        d, c, t = rid.split("|"); url = f"{BASE}/results/{d}/{c}/{t}"
        row = dict(race_id=rid, course=c, date=d)
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=40000)
            try:
                pg.get_by_text(re.compile(r"\d+\s*ran\.")).first.wait_for(timeout=15000)
            except Exception:
                pass
            if i == 0:
                for sel in ("text=Accept", "button:has-text('Accept')"):
                    try:
                        pg.locator(sel).first.click(timeout=2000); break
                    except Exception:
                        pass
            clicked = False
            for sel in ("text=SECTIONALS", "text=Sectionals"):
                try:
                    pg.locator(sel).first.click(timeout=4000); clicked = True; break
                except Exception:
                    pass
            pg.wait_for_timeout(3500)
            txt = pg.evaluate("() => document.body.innerText") or ""
            i0 = txt.upper().find("SECTIONALS TUTORIAL")
            seg = txt[i0:i0 + 20000] if i0 >= 0 else txt
            n = len(SPLIT_RE.findall(seg))
            row.update(clicked=clicked, no_sectionals="NO SECTIONALS AVAILABLE" in txt.upper(),
                       split_cells=n, has_sectionals=n >= 10,
                       furlong_cols=len(set(re.findall(r"(?m)^\s*(\d{1,2})f\s*$", seg))))
            if row["has_sectionals"] and saved < 3:
                open(os.path.join(HERE, f"sectionals_sample_{c}_{d}_{t}.txt"), "w", encoding="utf-8").write(url + "\n\n" + seg)
                saved += 1
        except Exception as e:
            row["error"] = str(e)[:200]
        res.append(row)
        print(f"{i+1:>2}/{len(sample)} {rid:<40} sectionals={row.get('has_sectionals')} cells={row.get('split_cells')} "
              f"furlongs={row.get('furlong_cols')} no_msg={row.get('no_sectionals')}", flush=True)
    br.close()
json.dump(res, open(os.path.join(HERE, "sectionals_probe.json"), "w", encoding="utf-8"), indent=1)
ok = [r for r in res if r.get("has_sectionals")]
print(f"\nDONE: {len(ok)}/{len(res)} races have sectionals")
print("courses WITH:", sorted({r['course'] for r in ok}))
print("courses WITHOUT:", sorted({r['course'] for r in res if not r.get('has_sectionals')}))
