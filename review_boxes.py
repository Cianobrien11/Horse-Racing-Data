"""review_boxes.py - how did each 'Best betting opportunities' box do? (12 Dec 2026)

For every day that has a LOCKED card and settled results, rebuild the six boxes exactly as the
Reviews page does (handicap_assess.opportunities on the enriched locked card), then score every
horse listed against the result:
  win %, placed % (top 3), market-expected win % (SP, margin removed), A/E, win ROI at SP,
  each-way ROI at standard terms (each-way box), and the same split by flat / hurdle / chase.
"Oppose" box is scored the other way round (how often they LOST, lay ROI at SP).
Writes review_boxes_result.json and prints a summary.  Usage: python review_boxes.py
"""
import glob
import json
import os
from collections import defaultdict

import handicap_assess as HA

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "predictions")
FOREIGN = ("happy-valley", "sha-tin", "meydan", "kranji")
try:
    AMAP = json.load(open(os.path.join(HERE, "course_abbrev_map.json"), encoding="utf-8"))
except Exception:
    AMAP = {}

log = {}
for l in open(os.path.join(HERE, "handicap_forward_log.jsonl"), encoding="utf-8"):
    if l.strip():
        r = json.loads(l); log[r["race_id"]] = r
fp = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99


def ew_terms(ran, hcap=True):
    if ran <= 4: return 0, 0
    if ran <= 7: return 2, 0.25
    if ran <= 11: return 3, 0.2
    if ran <= 15: return 3, 0.25 if hcap else 0.2
    return 4, 0.25


picks = defaultdict(list)   # box -> list of scored picks
days = 0
for f in sorted(glob.glob(os.path.join(PRED, "handicap_2*.json"))):
    try: races = json.load(open(f, encoding="utf-8"))
    except Exception: continue
    races = [r for r in races if r["race_id"].split("|")[1] not in FOREIGN and r["race_id"] in log]
    if not races: continue
    ok = []
    for r in races:
        try: HA.enrich_race(r, AMAP); ok.append(r)
        except Exception as e: print("  enrich failed", r["race_id"], e)
    try: opps = HA.opportunities(ok)
    except Exception as e:
        print("opportunities failed", f, e); continue
    days += 1
    byid = {r["race_id"].replace("|", "-"): r for r in ok}
    for box, items in opps.items():
        for it in items or []:
            r = byid.get(it.get("rid"))
            if not r: continue
            L = log[r["race_id"]]
            res = {h["horse"]: h for h in L.get("runners") or []}
            x = res.get(it["horse"])
            if not x or not isinstance(x.get("sp"), (int, float)) or x["sp"] <= 1: continue
            bk = sum(1 / h["sp"] for h in res.values() if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1) or 1
            ran = L.get("ran") or len(res)
            pl_n, frac = ew_terms(ran)
            picks[box].append(dict(date=r["race_id"][:10], rid=r["race_id"], horse=it["horse"], code=r.get("code"),
                                   sp=x["sp"], fp=fp(x), p=(1 / x["sp"]) / bk, ran=ran, places=pl_n, frac=frac,
                                   why=(it.get("why") or "")[:80]))


def score(rows, oppose=False, ew=False):
    n = len(rows)
    if not n: return None
    w = sum(1 for x in rows if x["fp"] == 1); e = sum(x["p"] for x in rows)
    plc = sum(1 for x in rows if x["fp"] <= 3)
    win_pl = sum((x["sp"] - 1) if x["fp"] == 1 else -1 for x in rows)
    out = dict(n=n, won=w, win=round(100 * w / n, 1), placed=round(100 * plc / n, 1), exp=round(100 * e / n, 1),
               ae=round(w / e, 2) if e else None, win_roi=round(100 * win_pl / n, 1))
    if ew:
        tot = 0.0
        for x in rows:   # 1 pt win + 1 pt place
            tot += (x["sp"] - 1) if x["fp"] == 1 else -1
            if x["places"] and x["fp"] <= x["places"]: tot += (x["sp"] - 1) * x["frac"]
            else: tot -= 1
        out["ew_roi"] = round(100 * tot / (2 * n), 1)
        out["placed_in_terms"] = round(100 * sum(1 for x in rows if x["places"] and x["fp"] <= x["places"]) / n, 1)
    if oppose:
        lay = sum(1 if x["fp"] != 1 else -(x["sp"] - 1) for x in rows)
        out["lost"] = n - w; out["lost_pct"] = round(100 * (n - w) / n, 1); out["lay_roi"] = round(100 * lay / n, 1)
    return out


summary = {}
for box, rows in picks.items():
    opp = "oppose" in box.lower(); ew = "each-way" in box.lower()
    dates = sorted({x["date"] for x in rows}); mid = dates[len(dates) // 2] if dates else ""
    summary[box] = dict(all=score(rows, opp, ew),
                        first_half=score([x for x in rows if x["date"] < mid], opp, ew),
                        second_half=score([x for x in rows if x["date"] >= mid], opp, ew),
                        by_code={c: score([x for x in rows if x["code"] == c], opp, ew) for c in ("flat", "hurdle", "chase")},
                        days=len(dates))
json.dump(dict(days=days, boxes=summary, picks={k: v for k, v in picks.items()}),
          open(os.path.join(HERE, "review_boxes_result.json"), "w", encoding="utf-8"), indent=1)
print(f"\n{days} settled days rebuilt")
for box, s in summary.items():
    a = s["all"]
    if not a: continue
    print(f"\n{box}: {a['n']} picks over {s['days']} days")
    print(f"   won {a['won']} ({a['win']}%), placed {a['placed']}%, expected {a['exp']}%, A/E {a['ae']}, win ROI {a['win_roi']}%"
          + (f", each-way ROI {a['ew_roi']}%" if "ew_roi" in a else "") + (f", lay ROI {a['lay_roi']}%" if "lay_roi" in a else ""))
    print(f"   halves A/E {(s['first_half'] or {}).get('ae')} / {(s['second_half'] or {}).get('ae')}")
    for c, v in s["by_code"].items():
        if v: print(f"   {c}: {v['n']} picks, won {v['won']}, A/E {v['ae']}, win ROI {v['win_roi']}%" + (f", lay {v['lay_roi']}%" if "lay_roi" in v else ""))
print("\nDone - tell Quick")
