"""rp_results_crawl.py - Racing Post result pages for UK/IRE HURDLE and CHASE races (private research).
Adds per runner: race-day OR, Topspeed (TS), RPR, trainer, jockey (+claim), age, weight, SP,
beaten distances; per race: class, distance, going, hurdles, winning time vs standard, total SP.
Polite by design: one page at a time, DELAY seconds between pages, resumable per day.
Output: hurdle_data/rp_results/<date>.json   {"_done": true, rp_url: {...race...}}
Run:  python rp_results_crawl.py --limit 5                 (test: first 5 hurdle races)
      python rp_results_crawl.py                           (both seasons: 2024-10-20 .. 2026-10-19)
      python rp_results_crawl.py 2025-01-01 2025-01-07     (a date range)
"""
import os, re, sys, json, time, random, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "hurdle_data", "rp_results"); os.makedirs(OUT, exist_ok=True)
BASE = "https://www.racingpost.com"
DELAY = (3.0, 6.0)          # seconds between page loads (random in range)

ROWS_JS = """() => Array.from(document.querySelectorAll('table tr')).map(
  tr => Array.from(tr.cells).map(c => (c.innerText || '').replace(/\\s+/g, ' ').trim()))"""


def frac(tok):
    t = (tok or "").strip().lower().rstrip("fjc")
    if t.startswith("ev"): return 2.0
    m = re.match(r"(\d+)/(\d+)", t)
    return round(int(m.group(1)) / int(m.group(2)) + 1, 3) if m else None


def num(s):
    m = re.match(r"^\d+$", (s or "").strip()); return int(s) if m else None


def parse_horse_cell(cell):
    """'5.Rosie Mahler(IRE)15/2 T:Harry DerhamJ:Paul O'Brien' -> parts"""
    m = re.match(r"^(\d+)\.\s*(.+?)(?:\(([A-Z]{2,3})\))?\s*(\d+/\d+|Evs|Evens)\s*(J?C?F)?\s*T:\s*(.+?)\s*J:\s*(.+?)(\d{1,2})?$", cell)
    if not m: return None
    return dict(cloth=int(m.group(1)), horse=m.group(2).strip(), bred=m.group(3), sp_frac=m.group(4),
                sp_dec=frac(m.group(4)), fav=bool(m.group(5)), trainer=m.group(6).strip(),
                jockey=m.group(7).strip(), claim=int(m.group(8)) if m.group(8) else 0)


def parse_race(rows, text):
    hdr_i = next((i for i, r in enumerate(rows) if any("RPR" in c for c in r) and any(c.strip() == "OR" for c in r)), None)
    if hdr_i is None: return None
    hdr = [c.strip() for c in rows[hdr_i]]
    ix = {k: next((j for j, c in enumerate(hdr) if c == k), None) for k in ("AGE", "WGT", "OR", "TS", "RPR", "MR")}
    runners = []
    for r in rows[hdr_i + 1:]:
        if len(r) < 4: continue
        hc = next((c for c in r[1:3] if re.match(r"^\d+\.", c)), None)
        h = parse_horse_cell(hc) if hc else None
        if not h: continue
        pos = r[0].split(" ")[0]
        bt = re.findall(r"\[([\d\u00bc\u00bd\u00be\.]+)\]", r[0])
        g = lambda k: r[ix[k]] if ix.get(k) is not None and ix[k] < len(r) else None
        w = re.match(r"(\d+)-(\d+)", g("WGT") or "")
        runners.append(dict(**h, pos=pos, finish_pos=int(pos) if pos.isdigit() else None,
                            margin_raw=r[0], beaten_cum=bt[0] if bt else ("0" if pos == "1" else None),
                            age=num(g("AGE")), weight_lbs=int(w.group(1)) * 14 + int(w.group(2)) if w else None,
                            or_=num(g("OR")), ts=num(g("TS")), rpr=num(g("RPR"))))
    if not runners: return None
    race = dict(runners=runners)
    for k, pat in (("title", r"\n([^\n]*Hurdle[^\n]*)\n"), ("class", r"\(Class (\d)\)"), ("hurdles", r"(\d+) hurdles"),
                   ("going", r"(Heavy|Soft|Good To Soft|Good To Yielding|Yielding To Soft|Yielding|Good To Firm|Good|Firm)[^\n]{0,30}\d+ hurdles"),
                   ("off_time", r"Off time:\s*([\d:]+)"), ("win_time", r"Winning time:\s*([^\(\n]+)"),
                   ("vs_standard", r"\((slow|fast) by ([\d\.]+)s\)"), ("total_sp", r"Total SP:\s*(\d+)%"),
                   ("distance", r"\)\(([\dmfy ]+yds)\)")):
        m = re.search(pat, text)
        if m: race[k] = m.group(1) if k != "vs_standard" else (1 if m.group(1) == "fast" else -1) * float(m.group(2))
    return race


def dates(a):
    if len(a) >= 2:
        s, e = dt.date.fromisoformat(a[0]), dt.date.fromisoformat(a[1])
    else:
        s, e = dt.date(2024, 10, 20), dt.date(2026, 10, 19)
    d = s
    while d <= e:
        yield d.isoformat(); d += dt.timedelta(days=1)


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    from playwright.sync_api import sync_playwright
    got = 0; t0 = time.time(); debug_saved = False
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        pg = br.new_context(locale="en-GB", viewport={"width": 1400, "height": 1000},
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                       "(KHTML, like Gecko) Chrome/125.0 Safari/537.36").new_page()
        first = True
        for d in dates(a):
            p = os.path.join(OUT, f"{d}.json")
            data = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
            if data.get("_done"): continue
            try:
                pg.goto(f"{BASE}/results/{d}", wait_until="domcontentloaded", timeout=40000)
                try:
                    pg.wait_for_selector(f"a[href*='/{d}/']", timeout=20000)
                except Exception:
                    pass
                pg.wait_for_timeout(2500)
                if first:
                    for sel in ("button:has-text('Accept')", "text=Accept All", "#onetrust-accept-btn-handler"):
                        try: pg.locator(sel).first.click(timeout=2500); break
                        except Exception: pass
                    first = False
                links = pg.evaluate("() => Array.from(document.querySelectorAll('a[href]')).map(a => [a.getAttribute('href'), (a.innerText||'').trim()])") or []
            except Exception as e:
                print(f"  !! {d} index: {str(e)[:100]}", flush=True); continue
            urls = sorted({h.split("?")[0] for h, txt in links if re.search(r"/results/\d+/[a-z0-9-]+/" + d + r"/\d+$", h.split("?")[0])})
            if not urls:
                dbg = os.path.join(HERE, "rp_debug_index.txt")
                if not os.path.exists(dbg):
                    open(dbg, "w", encoding="utf-8").write("URL: " + pg.url + "\n\n" + (pg.evaluate("() => document.body.innerText") or "")[:6000]
                        + "\n\nLINKS\n" + "\n".join(f"{h} | {t}" for h, t in links if h)[:20000])
                    print(f"  (saved {dbg} - {len(links)} links on the page)", flush=True)
                print(f"[{d}] no result links (no racing, or page layout changed)", flush=True)
                if not links: continue        # page did not render - retry later, don't mark done
                data["_done"] = True; json.dump(data, open(p, "w", encoding="utf-8")); continue
            fails = 0
            for u in urls:
                if u in data: continue
                time.sleep(random.uniform(*DELAY))
                try:
                    pg.goto(BASE + u, wait_until="domcontentloaded", timeout=40000)
                    pg.wait_for_timeout(2500)
                    text = pg.evaluate("() => document.body.innerText") or ""
                    head = text[:1500]
                    disc = ("chase" if re.search(r"Chase", head) else "hurdle" if re.search(r"Hurdle", head) else None)
                    if disc is None or re.search(r"National Hunt Flat|Bumper|\(Flat\)", head):
                        data[u] = {"skip": "not jumps"}; continue
                    rows = pg.evaluate(ROWS_JS) or []
                    race = parse_race(rows, text)
                    if not race:
                        fails += 1
                        if not debug_saved:
                            open(os.path.join(HERE, "rp_debug_page.txt"), "w", encoding="utf-8").write(u + "\n\n" + text[:8000] + "\n\nROWS\n" + json.dumps(rows[:30], indent=1))
                            debug_saved = True; print("  !! could not parse", u, "- saved rp_debug_page.txt", flush=True)
                        continue
                    race.update(url=u, date=d, course_slug=u.split("/")[3], discipline=disc,
                                rows_raw=rows[:60],                 # every table cell, for later parsing
                                page_text=text[:25000])             # comments, headgear, owners, breeders etc.
                    cm = re.findall(r"(?m)^(?:[A-Z][a-z].{20,240}(?:led|held up|mistake|jumped|ridden|pushed|chased|prominent|weakened|stayed on|not fluent|blundered|tracked|headway).{0,200})$", text)
                    race["comments_found"] = len(cm)
                    data[u] = race; got += 1
                    print(f"  ok {d} {race['course_slug']} {race.get('off_time')} {len(race['runners'])} runners, "
                          f"{disc}, OR {sum(1 for r in race['runners'] if r['or_'])} RPR {sum(1 for r in race['runners'] if r['rpr'])}, comments {race['comments_found']}", flush=True)
                except Exception as e:
                    fails += 1; print(f"  !! {u}: {str(e)[:100]}", flush=True)
                json.dump(data, open(p, "w", encoding="utf-8"))
                if limit and got >= limit:
                    print(f"[limit] {got} hurdle races saved - stopping test"); br.close(); return
            if fails == 0: data["_done"] = True
            json.dump(data, open(p, "w", encoding="utf-8"))
            print(f"[{d}] {sum(1 for v in data.values() if isinstance(v, dict) and 'runners' in v)} hurdles saved, {fails} to retry | total {got} | {(time.time()-t0)/60:.0f} min", flush=True)
        br.close()
    print(f"[done] {got} hurdle races saved -> {OUT}")


if __name__ == "__main__":
    main()
