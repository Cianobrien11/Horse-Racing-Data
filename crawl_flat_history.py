"""crawl_flat_history.py - Racing TV history of UK & IRE FLAT HANDICAPS, all-weather and turf (17 Dec 2026).

For each day: finds the result links, opens each race, keeps FLAT HANDICAPS only (from the page header;
bumpers, hurdles, chases and non-handicaps skipped), clicks SECTIONALS and saves:
  race: header, course, time, class, distance, going, field size, prize, SURFACE ('aw' or 'turf')
  runners: finish order, beaten distance, SP, weight, draw (when shown), profile link
  sectionals: per-furlong splits, positions, finishing speed
Resumable per day: hurdle_data/flat_history/<date>.json   ({"_done": true, race_id: {...}})
Run:  python crawl_flat_history.py                          (2024-10-20 .. 2026-11-23, newest first)
      python crawl_flat_history.py 2026-11-01 2026-11-07    (a date range, for a test)
Overnight: crawl_flat_history_loop.bat (auto-restart).  ~4-6 flat handicaps a day x ~760 days.
NOTE: Racing TV pages are for personal use - this history stays on your laptop (hurdle_data/ is git-ignored).
"""
import datetime as dt
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import raceiq_hurdle_fields as H
from rtv_sectionals import parse_sectionals

BASE = "https://www.racingtv.com"
OUT = os.path.join(HERE, "hurdle_data", "flat_history"); os.makedirs(OUT, exist_ok=True)
AW = {"chelmsford-city", "kempton-park-aw", "lingfield-park-aw", "newcastle-aw", "southwell-aw", "wolverhampton", "dundalk",
      "kempton-park", "lingfield-park", "newcastle", "southwell"}      # dual-surface courses decided from the going text below
AW_ONLY = {"chelmsford-city", "wolverhampton", "dundalk"}
FOREIGN = ("happy-valley", "sha-tin", "meydan", "jebel-ali", "abu-dhabi", "saratoga", "la-teste", "chantilly", "deauville", "longchamp",
           "saint-cloud", "cagnes", "pau", "auteuil", "kranji", "flemington", "woodbine", "gulfstream", "santa-anita", "turffontein",
           "kenilworth", "riyadh", "churchill-downs", "keeneland", "del-mar", "belmont", "aqueduct", "doha", "al-ain", "toulouse",
           "lyon", "marseille", "vichy", "compiegne", "fontainebleau", "dortmund", "cologne", "baden-baden", "hoppegarten", "milan",
           "rome", "san-siro", "sha-tin", "tokyo", "nakayama", "kyoto", "hanshin", "randwick", "rosehill", "caulfield", "moonee-valley")
MAX_TRIES = 3
# UK & IRE courses only (allow-list from course_similarity.json = Cian's track sheet, 85 courses) -
# a block-list let in South Africa, Bahrain etc. (found in the 17 Dec test run)
UKIRE = set(json.load(open(os.path.join(HERE, "course_similarity.json"), encoding="utf-8")))
UKIRE |= {"kempton-park-aw", "lingfield-park-aw", "newcastle-aw", "southwell-aw", "chelmsford", "the-curragh", "cork-mallow", "galway-ballybrit"}


def day_path(d): return os.path.join(OUT, f"{d}.json")


def load(d):
    p = day_path(d)
    try: return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    except Exception: return {}


def save(d, data):
    p = day_path(d); tmp = p + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8")); os.replace(tmp, p)


def surface(slug, going, header):
    g = (going or "").lower(); h = (header or "").lower()
    if slug in AW_ONLY: return "aw"
    if any(k in g for k in ("standard", "slow", "fast")) and not any(k in g for k in ("good", "soft", "firm", "heavy", "yielding")): return "aw"
    if "all-weather" in h or "all weather" in h or "polytrack" in h or "tapeta" in h or "fibresand" in h: return "aw"
    if "(turf)" in h: return "turf"
    return "turf"


def is_flat_handicap(header, cls):
    h = (header or "").lower()
    if cls.get("discipline") in ("hurdle", "chase"): return False
    if "hurdle" in h or "chase" in h or "national hunt flat" in h or "bumper" in h or "nh flat" in h: return False
    return "handicap" in h or "nursery" in h


def date_range(a, b):
    d0, d1 = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    out = []
    while d0 <= d1:
        out.append(d0.isoformat()); d0 += dt.timedelta(days=1)
    return out


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    start, end = (a[0], a[1]) if len(a) >= 2 else ("2024-10-20", "2026-11-23")
    days = date_range(start, end)[::-1]           # newest first - most useful data arrives soonest
    todo = [d for d in days if not load(d).get("_done")]
    print(f"[start] {len(days)} days {start}..{end}, {len(todo)} to do", flush=True)
    from playwright.sync_api import sync_playwright
    t0 = time.time(); saved = 0; with_sec = 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        pg = br.new_context(locale="en-GB", viewport={"width": 1400, "height": 1000},
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                       "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
        first = True
        for n, d in enumerate(todo, 1):
            data = load(d)
            try:
                pg.goto(f"{BASE}/results/{d}", wait_until="domcontentloaded", timeout=40000)
                try: pg.wait_for_selector(f"a[href*='/results/{d}/']", timeout=20000)
                except Exception: pass
                pg.wait_for_timeout(1200)
                hrefs = pg.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
            except Exception as e:
                print(f"  !! {d} index: {str(e)[:100]} (will retry)", flush=True); continue
            links = sorted(set(re.findall(r"/results/" + re.escape(d) + r"/[a-z0-9-]+/\d{3,4}", hrefs)))
            links = [l for l in links if l.split("/")[3] in UKIRE]
            tries = data.setdefault("_tries", {}); fails = 0
            for cp in links:
                rid = f"{d}|{cp.split('/')[-2]}|{cp.split('/')[-1]}"
                if rid in data and isinstance(data[rid], dict) and ("runners" in data[rid] or "skip" in data[rid]): continue
                if tries.get(rid, 0) >= MAX_TRIES:
                    data[rid] = {"skip": f"failed to load {MAX_TRIES} times"}; continue
                tries[rid] = tries.get(rid, 0) + 1
                try:
                    pg.goto(BASE + cp, wait_until="domcontentloaded", timeout=40000)
                    try: pg.get_by_text(re.compile(r"\d+\s*ran\.")).first.wait_for(timeout=15000)
                    except Exception: pass
                    if first:
                        for sel in ("text=Accept", "button:has-text('Accept')"):
                            try: pg.locator(sel).first.click(timeout=2000); break
                            except Exception: pass
                        first = False
                    txt = pg.evaluate("() => document.body.innerText") or ""
                    if "ran." not in txt: fails += 1; continue
                    hdr = H.result_header(txt); cls = H.classify_race_type(hdr or txt)
                    if not is_flat_handicap(hdr or "", cls):
                        data[rid] = {"skip": cls.get("discipline") or "not a flat handicap"}; continue
                    meta = H.parse_race_meta(txt, path=cp)
                    hrefs2 = pg.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
                    rr = H.extract_runners(txt + "\n" + hrefs2)
                    runners = [{k: r.get(k) for k in ("horse", "finish_pos", "pos_token", "completed", "weight_lbs", "weight_vs_top", "sp_dec", "profile_path")} for r in rr]
                    # beaten distance + draw from the row text (same layout the card parser reads)
                    clicked = False
                    for sel in ("text=SECTIONALS", "text=Sectionals"):
                        try: pg.locator(sel).first.click(timeout=5000); clicked = True; break
                        except Exception: pass
                    stx = ""
                    if clicked:
                        for _ in range(6):
                            pg.wait_for_timeout(1200); stx = pg.evaluate("() => document.body.innerText") or ""
                            if "Total Time" in stx or "NO SECTIONALS" in stx.upper(): break
                    sec = parse_sectionals(stx) if clicked and "Total Time" in stx else None
                    keep = ("course", "off_time", "race_class", "field_size", "distance", "going", "prize_currency", "prize_winner")
                    data[rid] = dict(header=hdr, code="flat", surface=surface(cp.split("/")[3], meta.get("going"), hdr),
                                     **{k: meta.get(k) for k in keep}, runners=runners, sectionals=sec)
                    saved += 1; with_sec += sec is not None
                except Exception as e:
                    fails += 1; print(f"  !! {rid}: {str(e)[:100]}", flush=True)
            if fails == 0: data["_done"] = True
            save(d, data)
            fh = [v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict) and "runners" in v]
            el = time.time() - t0
            print(f"[{n}/{len(todo)}] {d}: {len(links)} races, {len(fh)} flat handicaps "
                  f"({sum(1 for v in fh if v.get('surface') == 'aw')} AW / {sum(1 for v in fh if v.get('surface') == 'turf')} turf), "
                  f"{fails} to retry | total {saved} (sectionals {with_sec}) | ~{(len(todo) - n) * el / n / 3600:.1f}h left", flush=True)
        br.close()
    print(f"[done] {saved} flat handicaps saved this pass ({with_sec} with sectionals) -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
