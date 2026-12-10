"""build_course_trends.py - course trends from two jumps seasons of Racing TV sectionals (10 Dec 2026).

For each jumps course (hurdles and chases separately where there are enough races):
  races, where winners raced early (led / prominent / mid / held up, from per-furlong positions at 25% of the trip),
  favourite win %, average winning SP, winners from the top 3 in the betting, field size,
  and whether each figure was the same in 2024-25 and 2025-26 (season agreement).
Written to course_trends.json (small, committed) for the app. DESCRIPTIVE ONLY: course running-style bias did not
repeat from one season to the next in our test (correlation 0.00), so these are shown as history, never as a rule.
Run locally: python build_course_trends.py   (needs hurdle_data/sectionals_2425 + hurdle_data/sectionals, local only)
"""
import ast
import glob
import json
import os
import statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
HD = os.path.join(HERE, "hurdle_data")


def _lit(v):
    if isinstance(v, str):
        try: return ast.literal_eval(v)
        except Exception: return None
    return v


def _style(pos_at, field):
    if not pos_at or not field: return None
    k = max(0, int(len(pos_at) * 0.25) - 1)
    p = pos_at[k]
    if p == 1: return "led"
    if p <= max(2, round(field * 0.3)): return "prominent"
    if p <= round(field * 0.65): return "mid-division"
    return "held up"


def _code(header, bucket=None):
    h = (header or "").lower()
    if "chase" in h: return "chase"
    if "hurdle" in h: return "hurdle"
    return None


def load_2425():
    rows = []
    for f in sorted(glob.glob(os.path.join(HD, "sectionals_2425", "*.json"))):
        try: d = json.load(open(f, encoding="utf-8"))
        except Exception: continue
        for rid, r in d.items():
            if rid.startswith("_") or not isinstance(r, dict) or r.get("skip"): continue
            code = _code(r.get("header"))
            sec = _lit(r.get("sectionals")) or {}
            runners = _lit(r.get("runners")) or []
            if not code or not sec or not runners: continue
            rows.append(dict(season="2024-25", rid=rid, course=rid.split("|")[1], code=code, hcap=bool(r.get("is_handicap")),
                             field=r.get("field_size") or len(runners), runners=runners, sec=sec))
    return rows


def load_2526():
    rows = []
    meta = {}
    for f in sorted(glob.glob(os.path.join(HD, "hurdles_2*.json"))):
        try: d = json.load(open(f, encoding="utf-8"))
        except Exception: continue
        if not isinstance(d, dict): continue
        rr = defaultdict(list)
        for x in d.get("runners") or []:
            if isinstance(x, dict) and x.get("race_id"): rr[x["race_id"]].append(x)
        for r in d.get("races") or []:
            if isinstance(r, dict) and r.get("race_id"):
                r = dict(r); r["runners"] = rr.get(r["race_id"], []); meta[r["race_id"]] = r
    for f in sorted(glob.glob(os.path.join(HD, "sectionals", "*.json"))):
        try: d = json.load(open(f, encoding="utf-8"))
        except Exception: continue
        for rid, sec in d.items():
            if rid.startswith("_") or not isinstance(sec, dict) or not sec.get("runners"): continue
            m = meta.get(rid) or {}
            runners = [dict(horse=x.get("horse"), finish_pos=x.get("finish_pos"), sp_dec=x.get("sp_dec")) for x in (m.get("runners") or [])]
            rows.append(dict(season="2025-26", rid=rid, course=rid.split("|")[1], code="hurdle", hcap=(m.get("bucket") == "handicap"),
                             field=len(sec["runners"]), runners=runners, sec=sec))
    return rows


def summarise(rows):
    out = {}
    g = defaultdict(list)
    for r in rows:
        g[(r["course"], r["code"])].append(r)
        g[(r["course"], "all")].append(r)
    for (course, code), rs in g.items():
        if len(rs) < 15: continue
        by_season = defaultdict(lambda: dict(n=0, styles=defaultdict(int), fav=0, fav_n=0, top3=0, top3_n=0, wsp=[], field=[]))
        for r in rs:
            S = by_season[r["season"]]; T = by_season["both"]
            win = next((x for x in r["sec"]["runners"] if x.get("finish_pos") == 1), None)
            sty = _style(win.get("pos_at"), r["field"]) if win else None
            sps = [(x.get("sp_dec"), x.get("finish_pos") or 99) for x in r["runners"] if isinstance(x.get("sp_dec"), (int, float))]
            for B in (S, T):
                B["n"] += 1; B["field"].append(r["field"])
                if sty: B["styles"][sty] += 1
                if sps:
                    sps_s = sorted(sps)
                    B["fav_n"] += 1; B["fav"] += sps_s[0][1] == 1
                    B["top3_n"] += 1; B["top3"] += any(fp == 1 for _, fp in sps_s[:3])
                    w = next((s for s, fp in sps if fp == 1), None)
                    if w: B["wsp"].append(w)
        def fmt(B):
            ns = sum(B["styles"].values()) or 1
            return dict(races=B["n"], field=round(st.mean(B["field"]), 1) if B["field"] else None,
                        led=round(100 * B["styles"]["led"] / ns), prominent=round(100 * B["styles"]["prominent"] / ns),
                        mid=round(100 * B["styles"]["mid-division"] / ns), held=round(100 * B["styles"]["held up"] / ns),
                        up_with_pace=round(100 * (B["styles"]["led"] + B["styles"]["prominent"]) / ns),
                        fav=round(100 * B["fav"] / B["fav_n"]) if B["fav_n"] else None,
                        mkt_top3=round(100 * B["top3"] / B["top3_n"]) if B["top3_n"] else None,
                        median_sp=round(st.median(B["wsp"]), 1) if B["wsp"] else None)
        seasons = {k: fmt(v) for k, v in by_season.items() if v["n"] >= 8}
        a, b = seasons.get("2024-25"), seasons.get("2025-26")
        agree = None
        if a and b:
            agree = dict(pace="same" if abs(a["up_with_pace"] - b["up_with_pace"]) <= 12 else "different",
                         fav="same" if a["fav"] is not None and b["fav"] is not None and abs(a["fav"] - b["fav"]) <= 10 else "different")
        out[f"{course}|{code}"] = dict(course=course, code=code, both=seasons.get("both"), s2425=a, s2526=b, agree=agree)
    return out


if __name__ == "__main__":
    rows = load_2425() + load_2526()
    out = summarise(rows)
    meta = dict(built=__import__("datetime").date.today().isoformat(), races=len(rows),
                note="Two jumps seasons of Racing TV sectionals. Running position taken a quarter of the way through the race. "
                     "Course running-style bias did not repeat between seasons in our test (correlation 0.00): shown as history only.")
    json.dump(dict(meta=meta, courses=out), open(os.path.join(HERE, "course_trends.json"), "w", encoding="utf-8"), indent=1)
    print(f"[trends] {len(rows)} races -> {len(out)} course/code rows")
