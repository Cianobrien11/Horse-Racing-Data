"""box_live.py - how have the 'Best betting opportunities' boxes done since they went live (12 Dec 2026)?
Rebuilds each day's boxes from that day's LOCKED card and scores them against the result.
Usage: python box_live.py [from-date]   (default 2026-12-12)"""
import glob, json, os, re, sys
from collections import defaultdict
import handicap_assess as HA

FROM = sys.argv[1] if len(sys.argv) > 1 else "2026-12-12"
amap = json.load(open("course_abbrev_map.json", encoding="utf-8")) if os.path.exists("course_abbrev_map.json") else {}
log = {}
for l in open("handicap_forward_log.jsonl", encoding="utf-8"):
    if l.strip():
        r = json.loads(l); log[r["race_id"]] = r
fp = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99
COMMISSION = 0.05
_BSP = {}


def bsp_for(rid, horse):
    """Betfair SP for a runner from predictions/bsp_<date>.json (bsp_fetch.py); matched by off time + name."""
    d_, _, t_ = rid.split("|")
    if d_ not in _BSP:
        try: _BSP[d_] = json.load(open(f"predictions/bsp_{d_}.json", encoding="utf-8"))
        except Exception: _BSP[d_] = {}
    k = re.sub(r"[^a-z0-9]", "", re.sub(r"\((?:ire|gb|fr|ger|usa|us|uk|aus|nz|saf|ity|jpn)\)", "", str(horse).lower()))
    return ((_BSP[d_].get(str(int(t_)) if t_.isdigit() else t_) or {}).get(k) or {})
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
            b_ = bsp_for(L["race_id"], it["horse"])
            picks[box].append(dict(date=d, horse=it["horse"], sp=x["sp"], fp=fp(x), p=(1 / x["sp"]) / bk, code=L.get("code"),
                                   race=it.get("race"), rid=L["race_id"], bsp=b_.get("bsp"), place_bsp=b_.get("place_bsp"),
                                   morning=next((h.get("morning_price") for r_ in races if r_["race_id"] == L["race_id"]
                                                 for h in r_.get("runners") or [] if h["horse"] == it["horse"]), None)))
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
    b = [r for r in rows if r.get("bsp")]
    if b:
        if oppose:   # laying at BSP: win the stake (less commission) when it loses, pay (BSP-1) when it wins
            lb = sum((1 - COMMISSION) if r["fp"] != 1 else -(r["bsp"] - 1) for r in b)
            out.update(bsp_n=len(b), lay_roi_bsp=round(100 * lb / len(b), 1), lay_pl_bsp=round(10 * lb))
        else:
            pb = sum(((r["bsp"] - 1) * (1 - COMMISSION)) if r["fp"] == 1 else -1 for r in b)
            ps = sum((r["sp"] - 1) if r["fp"] == 1 else -1 for r in b)
            out.update(bsp_n=len(b), roi_bsp=round(100 * pb / len(b), 1), pl_bsp=round(10 * pb), pl_sp_same=round(10 * ps))
    return out


import datetime as _dt
rec = dict(built=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"), first=days[0] if days else None, last=days[-1] if days else None,
           live_from="2026-12-12", boxes={})
for box, rows in picks.items():
    opp = "oppose" in box.lower()
    rec["boxes"][box] = dict(all=_sum(rows, opp), live=_sum([r for r in rows if r["date"] >= "2026-12-12"], opp),
                             v1=_sum([r for r in rows if r["date"] < "2026-12-24"], opp), v7=_sum([r for r in rows if r["date"] >= "2026-12-24"], opp),
                             by_code={c: _sum([r for r in rows if r["code"] == c], opp) for c in ("flat", "hurdle", "chase")},
                             oppose=opp)
_frac_tbl = [(1.5, "1/2"), (1.67, "4/6"), (1.8, "4/5"), (1.91, "10/11"), (2.0, "Evs"), (2.1, "11/10"), (2.25, "5/4"), (2.38, "11/8"),
             (2.5, "6/4"), (2.62, "13/8"), (2.75, "7/4"), (3.0, "2/1"), (3.25, "9/4"), (3.5, "5/2"), (3.75, "11/4"), (4.0, "3/1"),
             (4.33, "10/3"), (4.5, "7/2"), (5.0, "4/1"), (5.5, "9/2"), (6.0, "5/1"), (6.5, "11/2"), (7.0, "6/1"), (7.5, "13/2"),
             (8.0, "7/1"), (9.0, "8/1"), (10.0, "9/1"), (11.0, "10/1"), (12.0, "11/1"), (13.0, "12/1"), (15.0, "14/1"), (17.0, "16/1"),
             (19.0, "18/1"), (21.0, "20/1"), (26.0, "25/1"), (34.0, "33/1"), (41.0, "40/1"), (51.0, "50/1"), (67.0, "66/1"), (101.0, "100/1")]
_fr = lambda d: min(_frac_tbl, key=lambda z: abs(1 / z[0] - 1 / d))[1] if d else "-"
# every winner the boxes found (newest first), with industry SP and Betfair SP - and opposed horses that won
wins = []
for box, rows in picks.items():
    opp = "oppose" in box.lower()
    for r in rows:
        if r["fp"] != 1: continue
        wins.append(dict(date=r["date"], box=box, oppose=opp, horse=r["horse"], race=r.get("race"), rid=r.get("rid"),
                         sp=r["sp"], sp_txt=_fr(r["sp"]), bsp=r.get("bsp"), morning=r.get("morning"),
                         morning_txt=_fr(r["morning"]) if r.get("morning") else None,
                         pl_sp=round(10 * (r["sp"] - 1)), pl_bsp=round(10 * (r["bsp"] - 1) * (1 - COMMISSION)) if r.get("bsp") else None,
                         bsp_vs_sp=round(100 * (r["bsp"] / r["sp"] - 1)) if r.get("bsp") else None))
wins.sort(key=lambda w: (w["date"], w["race"] or ""), reverse=True)
rec["winners"] = wins
rec["commission"] = int(COMMISSION * 100)
json.dump(rec, open("box_record.json", "w", encoding="utf-8"), indent=1)
print(f"\n{sum(1 for w in wins if not w['oppose'])} box winners ({sum(1 for w in wins if w.get('bsp'))} with Betfair SP)")
print("\nDone - tell Quick")
