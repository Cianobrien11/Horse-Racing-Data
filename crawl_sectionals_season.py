"""crawl_sectionals_season.py - Racing TV SECTIONALS for an earlier season of UK/IRE HURDLES.
We have no race list for 2024-25, so for each day this finds the result links, opens each race,
keeps only hurdles (from the page header), then clicks SECTIONALS and saves the splits.
Resumable per day: hurdle_data/sectionals_2425/<date>.json  ({"_done": true, race_id: {...}})
Run:  python crawl_sectionals_season.py                         (2024-10-20 .. 2025-10-23)
      python crawl_sectionals_season.py 2024-12-01 2024-12-07   (a date range, for a test)
Overnight: crawl_sectionals_season_loop.bat (auto-restart).
"""
import os, re, sys, json, time, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import raceiq_hurdle_fields as H
import crawl_hurdles as CH
from rtv_sectionals import parse_sectionals
BASE = "https://www.racingtv.com"
OUT = os.path.join(HERE, "hurdle_data", "sectionals_2425"); os.makedirs(OUT, exist_ok=True)
# Only UK/IRE courses that staged hurdles in 2025-26 (from the core sample) - skips foreign
# and all-weather-only tracks (Riyadh, Churchill Downs, Dundalk, Wolverhampton, ...).
JUMPS_COURSES = set(['aintree', 'ascot', 'ayr', 'ballinrobe', 'bangor-on-dee', 'bellewstown', 'carlisle', 'cartmel', 'catterick-bridge', 'cheltenham', 'chepstow', 'clonmel', 'cork', 'doncaster', 'down-royal', 'downpatrick', 'exeter', 'fairyhouse', 'fakenham', 'ffos-las', 'fontwell-park', 'galway', 'gowran-park', 'haydock-park', 'hereford', 'hexham', 'huntingdon', 'kelso', 'kempton-park', 'kilbeggan', 'killarney', 'leicester', 'leopardstown', 'limerick', 'lingfield-park', 'listowel', 'ludlow', 'market-rasen', 'musselburgh', 'naas', 'navan', 'newbury', 'newcastle', 'newton-abbot', 'perth', 'plumpton', 'punchestown', 'roscommon', 'sandown-park', 'sedgefield', 'sligo', 'southwell', 'stratford-on-avon', 'taunton', 'thurles', 'tramore', 'uttoxeter', 'warwick', 'wetherby', 'wexford', 'wincanton', 'windsor', 'worcester'])
MAX_TRIES = 3


def day_path(d): return os.path.join(OUT, f"{d}.json")


def load(d):
    p = day_path(d)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def save(d, data):
    p = day_path(d); tmp = p + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8")); os.replace(tmp, p)


def complete(v):
    """v2 entry = hurdle with sectionals AND result/Race IQ, chase with result/Race IQ, or a plain skip."""
    if not isinstance(v, dict): return False
    if v.get("skip") == "chase": return "runners" in v and "sectionals" in v
    if "sectionals" in v: return "runners" in v
    return "skip" in v


def result_block(txt, meta, hdr, cls):
    """Everything already on the result page: finishing order, SP, weights, profile links,
    in-race Race IQ (Jump Index, jumping gain, Top Speed, Speed Lost, Entry Speed), race meta."""
    try:
        rr = H.extract_runners(txt)
    except Exception:
        rr = []
    runners = [{k: r.get(k) for k in ("horse", "finish_pos", "pos_token", "completed", "weight_lbs",
                                       "weight_vs_top", "sp_dec", "profile_path")} for r in rr]
    try:
        iq = H.parse_raceiq_jumps_block(txt, [r["horse"] for r in rr if r.get("horse")])
    except Exception:
        iq = {}
    keep = ("course", "off_time", "race_class", "field_size", "distance", "going", "prize_currency", "prize_winner")
    return dict(header=hdr, bucket=cls.get("bucket"), grade=cls.get("grade"), is_handicap=cls.get("is_handicap"),
                **{k: meta.get(k) for k in keep}, runners=runners, raceiq=iq)


def page_text(pg):
    return pg.evaluate("() => document.body.innerText") or ""


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    start, end = (a[0], a[1]) if len(a) >= 2 else ("2024-10-20", "2025-10-23")
    days = list(CH.date_range(start, end))
    todo = [d for d in days if not (load(d).get("_done") and load(d).get("_v") == 3)]
    print(f"[start] {len(days)} days {start}..{end}, {len(todo)} to do", flush=True)
    from playwright.sync_api import sync_playwright
    t0 = time.time(); races_saved = 0; with_sec = 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        pg = br.new_context(locale="en-GB", viewport={"width": 1400, "height": 1000},
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                       "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
        first = True
        for n, d in enumerate(todo, 1):
            data = load(d)
            # --- result links for the day
            try:
                pg.goto(f"{BASE}/results/{d}", wait_until="domcontentloaded", timeout=40000)
                try:
                    pg.wait_for_selector(f"a[href*='/results/{d}/']", timeout=20000)
                except Exception:
                    pass
                pg.wait_for_timeout(1200)
                hrefs = pg.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href')).join('\\n')") or ""
            except Exception as e:
                print(f"  !! {d} index: {str(e)[:100]} (will retry)", flush=True); continue
            links = sorted(set(re.findall(r"/results/" + re.escape(d) + r"/[a-z0-9-]+/\d{3,4}", hrefs)))
            links = [l for l in links if l.split("/")[3] in JUMPS_COURSES]
            tries = data.setdefault("_tries", {})
            fails = 0
            for cp in links:
                rid = f"{d}|{cp.split('/')[-2]}|{cp.split('/')[-1]}"
                if rid in data and complete(data[rid]):
                    continue
                if tries.get(rid, 0) >= MAX_TRIES:
                    data[rid] = {"skip": "failed to load %d times" % MAX_TRIES}; continue
                tries[rid] = tries.get(rid, 0) + 1
                try:
                    pg.goto(BASE + cp, wait_until="domcontentloaded", timeout=40000)
                    try:
                        pg.get_by_text(re.compile(r"\d+\s*ran\.")).first.wait_for(timeout=15000)
                    except Exception:
                        pass
                    if first:
                        for sel in ("text=Accept", "button:has-text('Accept')"):
                            try:
                                pg.locator(sel).first.click(timeout=2000); break
                            except Exception:
                                pass
                        first = False
                    txt = page_text(pg)
                    if "ran." not in txt:
                        fails += 1; continue
                    hdr = H.result_header(txt)
                    cls = H.classify_race_type(hdr or txt)
                    meta = H.parse_race_meta(txt, path=cp)
                    is_chase = cls.get("discipline") == "chase"
                    if cls.get("discipline") not in ("hurdle", "chase"):
                        data[rid] = {"skip": cls.get("discipline") or "not hurdle"}; continue
                    clicked = False
                    for sel in ("text=SECTIONALS", "text=Sectionals"):
                        try:
                            pg.locator(sel).first.click(timeout=5000); clicked = True; break
                        except Exception:
                            pass
                    stx = ""
                    if clicked:
                        for _ in range(6):
                            pg.wait_for_timeout(1200)
                            stx = page_text(pg)
                            if "Total Time" in stx or "NO SECTIONALS" in stx.upper():
                                break
                    sec = parse_sectionals(stx) if clicked else None
                    if clicked and sec is None and "NO SECTIONALS" not in stx.upper():
                        fails += 1; continue          # table did not render - retry next pass
                    data[rid] = {**({"skip": "chase"} if is_chase else {}), **result_block(txt, meta, hdr, cls), "sectionals": sec}
                    if not is_chase: races_saved += 1; with_sec += sec is not None
                except Exception as e:
                    fails += 1; print(f"  !! {rid}: {str(e)[:100]}", flush=True)
            if fails == 0:
                data["_done"] = True; data["_v"] = 3
            save(d, data)
            hur = sum(1 for k, v in data.items() if not k.startswith("_") and isinstance(v, dict) and "sectionals" in v and v.get("skip") != "chase")
            chs = sum(1 for k, v in data.items() if not k.startswith("_") and isinstance(v, dict) and v.get("skip") == "chase" and "sectionals" in v)
            el = time.time() - t0
            print(f"[{n}/{len(todo)}] {d}: {len(links)} races, {hur} hurdles + {chs} chases saved, {fails} to retry | "
                  f"total hurdles {races_saved} (sectionals {with_sec}) | ~{(len(todo) - n) * el / n / 3600:.1f}h left", flush=True)
        br.close()
    print(f"[done] {races_saved} hurdle races saved this pass ({with_sec} with sectionals) -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
