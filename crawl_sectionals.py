"""crawl_sectionals.py - collect Racing TV SECTIONALS for every race in the core sample.
Resumable: one file per day in hurdle_data/sectionals/<date>.json  {race_id: parsed | null}
(null = page loaded but the race has no sectionals - not retried).
Run:  python crawl_sectionals.py                  (all 2,858 core races, ~3-5 hours)
      python crawl_sectionals.py --limit 50       (quick test)
Use crawl_sectionals_loop.bat to run overnight with auto-restart.
"""
import os, re, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from rtv_sectionals import parse_sectionals
BASE = "https://www.racingtv.com"
OUT = os.path.join(HERE, "hurdle_data", "sectionals"); os.makedirs(OUT, exist_ok=True)


def load_day(d):
    p = os.path.join(OUT, f"{d}.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def save_day(d, data):
    p = os.path.join(OUT, f"{d}.json"); tmp = p + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8")); os.replace(tmp, p)


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    core = json.load(open(os.path.join(HERE, "hurdle_data", "_core_sample.json"), encoding="utf-8"))["race_ids"]
    todo = []
    cache = {}
    for rid in core:
        d = rid.split("|")[0]
        if d not in cache: cache[d] = load_day(d)
        if rid not in cache[d]: todo.append(rid)
    if limit: todo = todo[:limit]
    print(f"[start] {len(core)} core races, {len(core) - len(todo) if not limit else 'n/a'} done, {len(todo)} to fetch", flush=True)
    from playwright.sync_api import sync_playwright
    t0 = time.time(); got = none = fail = 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        pg = br.new_context(locale="en-GB", viewport={"width": 1400, "height": 1000},
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                       "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
        first = True
        for n, rid in enumerate(todo, 1):
            d, c, t = rid.split("|")
            try:
                pg.goto(f"{BASE}/results/{d}/{c}/{t}", wait_until="domcontentloaded", timeout=40000)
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
                clicked = False
                for sel in ("text=SECTIONALS", "text=Sectionals"):
                    try:
                        pg.locator(sel).first.click(timeout=5000); clicked = True; break
                    except Exception:
                        pass
                if not clicked:
                    fail += 1; print(f"  !! no SECTIONALS tab {rid} (will retry)", flush=True); continue
                txt = ""
                for _ in range(6):
                    pg.wait_for_timeout(1200)
                    txt = pg.evaluate("() => document.body.innerText") or ""
                    if "Total Time" in txt or "NO SECTIONALS" in txt.upper():
                        break
                sec = parse_sectionals(txt)
                if sec is None and "NO SECTIONALS" not in txt.upper():
                    fail += 1; print(f"  !! table not rendered {rid} (will retry)", flush=True); continue
                day = cache.setdefault(d, load_day(d)); day[rid] = sec; save_day(d, day)
                got += sec is not None; none += sec is None
            except Exception as e:
                fail += 1; print(f"  !! {rid}: {str(e)[:120]}", flush=True)
            if n % 25 == 0:
                el = time.time() - t0
                print(f"[{n}/{len(todo)}] with sectionals {got}, none {none}, retry {fail} | "
                      f"{el / n:.1f}s/race, ~{(len(todo) - n) * el / n / 3600:.1f}h left", flush=True)
        br.close()
    print(f"[done] fetched {got + none} (sectionals {got}, none {none}), {fail} to retry -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
