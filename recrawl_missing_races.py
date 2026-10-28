"""recrawl_missing_races.py - re-fetch the 203 hurdle races whose result page never rendered
(0 runners, no country) and patch them into hurdle_data/_consolidated_full_clean.json.
Run:  python recrawl_missing_races.py          (about 1-2 hours, resumable)
Dates come from hurdle_data/_recrawl_noRunners_dates.json. Each day's old shard is kept as
.bak; only races that come back WITH runners replace the empty ones. Re-run until it reports 0 left.
"""
import os, json, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import crawl_hurdles as CH
from crawl_hurdles_runner import make_playwright_fetcher
D = os.path.join(HERE, "hurdle_data"); CONS = os.path.join(D, "_consolidated_full_clean.json")

def empty_ids(c):
    have = {x["race_id"] for x in c["runners"]}
    return {r["race_id"] for r in c["races"] if r["race_id"] not in have}

def main():
    c = json.load(open(CONS, encoding="utf-8"))
    todo = empty_ids(c)
    dates = sorted({rid.split("|")[0] for rid in todo})
    print(f"[start] {len(todo)} empty races on {len(dates)} dates", flush=True)
    from playwright.sync_api import sync_playwright
    fixed = 0
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        fetch = make_playwright_fetcher(br.new_context(locale="en-GB").new_page())
        cache = {}
        for d in dates:
            shard = os.path.join(D, f"hurdles_{d}.json")
            if os.path.exists(shard): shutil.move(shard, shard + ".bak")
            try:
                day = CH.crawl_day(fetch, d, out_dir=D, store_other=True, profile_cache=cache, progress=lambda m: None)
            except Exception as e:
                print(f"  !! {d}: {e}"); day = {"races": [], "runners": []}
            if not os.path.exists(shard) and os.path.exists(shard + ".bak"):
                shutil.move(shard + ".bak", shard)          # new crawl failed - restore old shard
            new_r = {r["race_id"]: r for r in day.get("races", [])}
            new_x = {}
            for x in day.get("runners", []): new_x.setdefault(x["race_id"], []).append(x)
            got = [rid for rid in todo if rid.startswith(d + "|") and new_x.get(rid)]
            if got:
                c["races"] = [new_r[r["race_id"]] if r["race_id"] in got else r for r in c["races"]]
                for rid in got: c["runners"].extend(new_x[rid])
                fixed += len(got)
                json.dump(c, open(CONS, "w", encoding="utf-8"))
            print(f"  {d}: recovered {len(got)} / {sum(1 for rid in todo if rid.startswith(d + '|'))}", flush=True)
            if len(cache) > 4000: cache.clear()
        br.close()
    left = len(empty_ids(c))
    print(f"[done] recovered {fixed} races, {left} still empty -> {CONS}")

if __name__ == "__main__":
    main()
