"""box_live.py - how have the 'Best betting opportunities' boxes done since they went live (12 Dec 2026)?
Rebuilds each day's boxes from that day's LOCKED card and scores them against the result.
Usage: python box_live.py [from-date]   (default 2026-12-12)"""
import glob, json, os, sys
from collections import defaultdict
import handicap_assess as HA

FROM = sys.argv[1] if len(sys.argv) > 1 else "2026-12-12"
amap = json.load(open("course_abbrev_map.json", encoding="utf-8")) if os.path.exists("course_abbrev_map.json") else {}
log = {}
for l in open("handicap_forward_log.jsonl", encoding="utf-8"):
    if l.strip():
        r = json.loads(l); log[r["race_id"]] = r
fp = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99
picks = defaultdict(list); days = []
for f in sorted(glob.glob("predictions/handicap_2*.json")):
    d = os.path.basename(f)[9:19]
    if d < FROM: continue
    races = [r for r in json.load(open(f, encoding="utf-8")) if r["race_id"] in log]
    if not races: continue
    for r in races:
        try: HA.enrich_race(r, amap)
        except Exception as e: print("enrich failed", r["race_id"], e)
    days.append(d)
    for box, items in HA.opportunities(races).items():
        for it in items or []:
            rid = it["rid"].replace("-", "|", 2) if it["rid"].count("|") == 0 else it["rid"]
            L = next((log[k] for k in log if k.replace("|", "-") == it["rid"]), None)
            if not L: continue
            res = {h["horse"]: h for h in L["runners"]}
            x = res.get(it["horse"])
            if not x or not isinstance(x.get("sp"), (int, float)) or x["sp"] <= 1: continue
            bk = sum(1 / h["sp"] for h in res.values() if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1)
            picks[box].append(dict(date=d, horse=it["horse"], sp=x["sp"], fp=fp(x), p=(1 / x["sp"]) / bk, code=L.get("code")))
print(f"days: {days}")
for box, rows in picks.items():
    n = len(rows); w = sum(1 for r in rows if r["fp"] == 1); e = sum(r["p"] for r in rows)
    pl = sum((r["sp"] - 1) if r["fp"] == 1 else -1 for r in rows); plc = sum(1 for r in rows if r["fp"] <= 3)
    lay = sum(1 if r["fp"] != 1 else -(r["sp"] - 1) for r in rows)
    print(f"\n{box}: {n} picks, won {w} ({100*w/n:.0f}%), placed {100*plc/n:.0f}%, expected {100*e/n:.0f}%, A/E {w/e:.2f}, win ROI {100*pl/n:+.0f}%"
          + (f", lay ROI {100*lay/n:+.0f}%" if "oppose" in box.lower() else ""))
    print("   winners:", ", ".join(f"{r['horse']} {r['sp']:g}" for r in rows if r["fp"] == 1) or "none")
json.dump({k: v for k, v in picks.items()}, open("box_live_result.json", "w", encoding="utf-8"), indent=1)


# ---------------------------------------------------------------- small summary for the Reviews page (box_record.json)
def _sum(rows, oppose=False):
    n = len(rows)
    if not n: return None
    w = sum(1 for r in rows if r["fp"] == 1); e = sum(r["p"] for r in rows)
    pl = sum((r["sp"] - 1) if r["fp"] == 1 else -1 for r in rows)
    out = dict(n=n, won=w, win=round(100 * w / n, 1), placed=round(100 * sum(1 for r in rows if r["fp"] <= 3) / n, 1),
               ae=round(w / e, 2) if e else None, roi=round(100 * pl / n, 1), pl=round(10 * pl))
    if oppose:
        lay = sum(1 if r["fp"] != 1 else -(r["sp"] - 1) for r in rows)
        out.update(lost=n - w, lay_roi=round(100 * lay / n, 1), lay_pl=round(10 * lay))
    return out


import datetime as _dt
rec = dict(built=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"), first=days[0] if days else None, last=days[-1] if days else None,
           live_from="2026-12-12", boxes={})
for box, rows in picks.items():
    opp = "oppose" in box.lower()
    rec["boxes"][box] = dict(all=_sum(rows, opp), live=_sum([r for r in rows if r["date"] >= "2026-12-12"], opp),
                             by_code={c: _sum([r for r in rows if r["code"] == c], opp) for c in ("flat", "hurdle", "chase")},
                             oppose=opp)
json.dump(rec, open("box_record.json", "w", encoding="utf-8"), indent=1)
print("\nDone - tell Quick")
