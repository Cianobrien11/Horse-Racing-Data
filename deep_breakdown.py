"""deep_breakdown.py - every stat and figure, by race type and course (12 Dec 2026).

Uses only the LOCKED morning cards + settled results (no hindsight). Writes deep_breakdown.json + Deep_Breakdown.xlsx.
  1. Runner breakdown: every factor tag, verdict, price band, field size, class, distance band, going, age, draw,
     days off, OR band, weight, style, previous race strength call - by flat / hurdle / chase, with A/E vs fair SP,
     ROI, both halves.
  2. Promising-race review: races where our pick or a box horse was 'promising' (Leading claims at 4/1 or shorter,
     or Best handicap position): what the winner had, which evidence dominated (most common tags among winners vs
     the field) by race type and by course.
  3. Course profiles: for each course - races, fav win %, market top-3 %, our selection A/E, winner styles,
     what winners had (tags over-represented vs runners), and the same pooled across SIMILAR courses
     (course_similarity.json, from Cian's track similarity sheet) so small courses borrow strength from similar ones.
Usage: python deep_breakdown.py
"""
import glob
import json
import os
import statistics as stt
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "predictions")
FOREIGN = ("happy-valley", "sha-tin", "meydan", "kranji")
fp_ = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99

log = {}
for l in open(os.path.join(HERE, "handicap_forward_log.jsonl"), encoding="utf-8"):
    if l.strip():
        r = json.loads(l); log[r["race_id"]] = r
cards = {}
for f in glob.glob(os.path.join(PRED, "handicap_2*.json")):
    try:
        for r in json.load(open(f, encoding="utf-8")): cards[r["race_id"]] = r
    except Exception: pass
SIM = json.load(open(os.path.join(HERE, "course_similarity.json"), encoding="utf-8")) if os.path.exists(os.path.join(HERE, "course_similarity.json")) else {}
try:
    import race_strength as RS
except Exception:
    RS = None


def furl(d):
    import re
    f = 0.0
    for p, k in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        m = re.search(p, str(d or ""))
        if m: f += float(m.group(1)) * k
    return f or None


def going_grp(g):
    g = (g or "").lower()
    if not g: return "unknown"
    if "heavy" in g: return "heavy"
    if "soft" in g and "good" not in g: return "soft"
    if "good to soft" in g or "good-to-soft" in g or "yielding" in g: return "good to soft"
    if "firm" in g: return "good to firm / firm"
    if "standard" in g or "slow" in g: return "all-weather"
    if "good" in g: return "good"
    return "other"


# ------------------------------------------------------------------ build one row per settled runner
rows = []
for rid, L in log.items():
    slug = rid.split("|")[1]
    if slug in FOREIGN: continue
    c = cards.get(rid)
    if not c: continue
    res = {h["horse"]: h for h in L.get("runners") or [] if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1}
    if len(res) < 4: continue
    bk = sum(1 / h["sp"] for h in res.values())
    order = sorted(res.values(), key=lambda h: h["sp"]); mrank = {h["horse"]: i + 1 for i, h in enumerate(order)}
    ran = L.get("ran") or len(res)
    code = c.get("code"); f = furl(c.get("distance"))
    dband = (("5-6f" if f <= 6.5 else "7f-1m" if f <= 8.5 else "9-11f" if f <= 11.5 else "12f+") if code == "flat" else
             ("2m-2m3f" if f <= 19.5 else "2m4f-2m7f" if f <= 23.5 else "3m+")) if f else "unknown"
    for h in c.get("runners") or []:
        x = res.get(h["horse"])
        if not x: continue
        cd = h.get("card") or {}; mk = h.get("mark") or {}; lr = h.get("last_run") or {}
        tags = set(x.get("tags") or []) | set(h.get("tags") or [])
        mp = h.get("morning_price"); sp = x["sp"]
        R = RS.assess(h.get("franked"), code, rid[:10], h.get("form_rows")) if RS else None
        d = cd.get("draw"); nrun = len(c.get("runners") or [])
        feats = {
            "verdict": h.get("verdict") or "-",
            "review rank": "1" if x.get("rank") == 1 else "2-3" if (x.get("rank") or 99) <= 3 else "4-6" if (x.get("rank") or 99) <= 6 else "7+",
            "SP band": "odds-on-2/1" if sp <= 3 else "9/4-4/1" if sp <= 5 else "9/2-8/1" if sp <= 9 else "17/2-14/1" if sp <= 15 else "16/1+",
            "market rank": "fav" if mrank[h["horse"]] == 1 else "2nd fav" if mrank[h["horse"]] == 2 else "3rd fav" if mrank[h["horse"]] == 3 else "4th-6th" if mrank[h["horse"]] <= 6 else "7th+",
            "field size": "4-7" if ran <= 7 else "8-11" if ran <= 11 else "12-15" if ran <= 15 else "16+",
            "class": f"C{c.get('cls')}" if c.get("cls") else "unknown",
            "distance": dband,
            "going": going_grp(c.get("going")),
            "age": (str(h.get("age")) if isinstance(h.get("age"), int) and h["age"] <= 3 else "4-5" if isinstance(h.get("age"), int) and h["age"] <= 5 else
                    "6-8" if isinstance(h.get("age"), int) and h["age"] <= 8 else "9+" if isinstance(h.get("age"), int) else "unknown"),
            "draw": ("low third" if d / nrun <= 1 / 3 else "high third" if d / nrun > 2 / 3 else "middle") if code == "flat" and isinstance(d, int) and nrun >= 6 else "n/a",
            "days off": ("<=14" if lr.get("days") <= 14 else "15-35" if lr.get("days") <= 35 else "36-90" if lr.get("days") <= 90 else "91-365" if lr.get("days") <= 365 else "365+") if isinstance(lr.get("days"), int) else "unknown",
            "OR change": ("down 5+" if mk.get("change") <= -5 else "down 1-4" if mk.get("change") < 0 else "same" if mk.get("change") == 0 else "up 1-4" if mk.get("change") <= 4 else "up 5+") if isinstance(mk.get("change"), int) and abs(mk.get("change")) < 10 else "unknown / 10+",
            "vs last winning mark": ("below" if mk["today"] < mk["last_win"] else "same" if mk["today"] == mk["last_win"] else "1-3 above" if mk["today"] - mk["last_win"] <= 3 else "4-6 above" if mk["today"] - mk["last_win"] <= 6 else "7+ above") if mk.get("today") and mk.get("last_win") else "never won",
            "weight": ("top weight" if cd.get("vs_top") == 0 else "within 7 lb of top" if isinstance(cd.get("vs_top"), (int, float)) and cd["vs_top"] >= -7 else "8+ lb below top") if cd.get("vs_top") is not None else "unknown",
            "running style": ((h.get("style_info") or {}).get("style") or "unknown"),
            "last finish": ("won" if str(lr.get("pos")) == "1" else "2nd-3rd" if str(lr.get("pos")) in ("2", "3") else "4th-6th" if str(lr.get("pos")).isdigit() and int(lr["pos"]) <= 6 else "7th+" if str(lr.get("pos")).isdigit() else "did not finish" if lr.get("pos") else "no run"),
            "previous race strength": (R or {}).get("call") or "no data",
            "headgear": ("first-time" if cd.get("first_time") else "yes" if cd.get("headgear") else "none"),
            "jockey claim": "claimer" if (cd.get("claim") or 0) > 0 else "no claim",
            "price move (morning->SP)": ("shortened" if mp and (1 / sp - 1 / mp) >= 0.03 else "drifted" if mp and (1 / sp - 1 / mp) <= -0.03 else "steady" if mp else "unknown"),
        }
        rows.append(dict(rid=rid, date=rid[:10], course=slug, code=code, horse=h["horse"], sp=sp, mp=mp, fp=fp_(x),
                         p=(1 / sp) / bk, tags=tags, feats=feats, sel=h["horse"] == L.get("top"), mrank=mrank[h["horse"]],
                         rank=x.get("rank"), verdict=h.get("verdict"), style=(h.get("style_info") or {}).get("style")))

dates = sorted({r["date"] for r in rows}); MID = dates[len(dates) // 2] if dates else ""


def st(rs):
    n = len(rs)
    if not n: return None
    w = sum(1 for r in rs if r["fp"] == 1); e = sum(r["p"] for r in rs)
    pl = sum((r["sp"] - 1) if r["fp"] == 1 else -1 for r in rs)
    a = [r for r in rs if r["date"] < MID]; b = [r for r in rs if r["date"] >= MID]
    ae = lambda q: round(sum(1 for r in q if r["fp"] == 1) / sum(r["p"] for r in q), 2) if q and sum(r["p"] for r in q) else None
    return dict(n=n, won=w, win=round(100 * w / n, 1), placed=round(100 * sum(1 for r in rs if r["fp"] <= 3) / n, 1),
                exp=round(100 * e / n, 1), ae=round(w / e, 2) if e else None, roi=round(100 * pl / n, 1), ae1=ae(a), ae2=ae(b),
                status=("Too few" if n < 30 or w < 5 else "Holds up" if (ae(a) or 0) >= 1.05 and (ae(b) or 0) >= 1.05 and w / e >= 1.1 else
                        "Weak both halves" if (ae(a) or 9) <= 0.9 and (ae(b) or 9) <= 0.9 else "Mixed"))


# ------------------------------------------------------------------ 1. runner breakdown
breakdown = {}
for code in ("all", "flat", "hurdle", "chase"):
    sub = [r for r in rows if code == "all" or r["code"] == code]
    out = {}
    for feat in sub[0]["feats"] if sub else []:
        vals = defaultdict(list)
        for r in sub: vals[r["feats"][feat]].append(r)
        out[feat] = {v: st(rs) for v, rs in sorted(vals.items())}
    breakdown[code] = dict(races=len({r["rid"] for r in sub}), runners=len(sub), base=st(sub), features=out)

# ------------------------------------------------------------------ 2. what winners had (dominant evidence) - by type and course
def dominance(sub, min_win=5):
    """Tags over-represented among winners vs all runners in the same races (lift = winner share / runner share)."""
    wins = [r for r in sub if r["fp"] == 1]
    if len(wins) < min_win: return []
    tc = Counter(t for r in sub for t in r["tags"]); wc = Counter(t for r in wins for t in r["tags"])
    out = []
    for t, n in tc.items():
        if n < 15 or wc[t] < 3: continue
        ws = wc[t] / len(wins); rs_ = n / len(sub)
        ae_ = st([r for r in sub if t in r["tags"]])
        out.append(dict(tag=t, winners_with=wc[t], winner_share=round(100 * ws), runner_share=round(100 * rs_), lift=round(ws / rs_, 2), ae=ae_["ae"], status=ae_["status"]))
    out.sort(key=lambda d: -d["lift"])
    return out


promising = defaultdict(list)
for rid in {r["rid"] for r in rows}:
    rr = [r for r in rows if r["rid"] == rid]
    pr = [r for r in rr if (r["verdict"] == "Leading claims" and (r["mp"] or 99) <= 5) or r["rank"] == 1]
    if pr: promising[rid] = rr

dom = {}
for code in ("flat", "hurdle", "chase"):
    sub = [r for r in rows if r["code"] == code]
    psub = [r for rid, rr in promising.items() for r in rr if r["code"] == code]
    dom[code] = dict(all_races=dominance(sub)[:25], promising_races=dominance(psub)[:25],
                     promising_n=len({r["rid"] for r in psub}),
                     promising_hit=sum(1 for rid, rr in promising.items() if rr[0]["code"] == code and any(r["fp"] == 1 and ((r["verdict"] == "Leading claims" and (r["mp"] or 99) <= 5) or r["rank"] == 1) for r in rr)))

# ------------------------------------------------------------------ 3. course profiles (+ similar-course pools)
def profile(sub):
    if not sub: return None
    races = {r["rid"] for r in sub}
    favs = [r for r in sub if r["mrank"] == 1]; sels = [r for r in sub if r["sel"]]
    wins = [r for r in sub if r["fp"] == 1]
    sty = Counter(r["style"] or "unknown" for r in wins)
    return dict(races=len(races), runners=len(sub), fav_win=round(100 * sum(1 for r in favs if r["fp"] == 1) / len(favs)) if favs else None,
                mkt_top3=round(100 * sum(1 for r in wins if r["mrank"] <= 3) / len(wins)) if wins else None,
                our_top3=round(100 * sum(1 for r in wins if (r["rank"] or 99) <= 3) / len(wins)) if wins else None,
                sel=st(sels), lc=st([r for r in sub if r["verdict"] == "Leading claims"]),
                median_win_sp=round(stt.median([r["sp"] for r in wins]), 1) if wins else None,
                winner_styles={k: round(100 * v / len(wins)) for k, v in sty.items()} if wins else {},
                dominant=dominance(sub, min_win=4)[:8])


courses = {}
for slug in sorted({r["course"] for r in rows}):
    for code in ("all", "flat", "hurdle", "chase"):
        sub = [r for r in rows if r["course"] == slug and (code == "all" or r["code"] == code)]
        if len({r["rid"] for r in sub}) < 3: continue
        simset = [slug] + [s for s in (SIM.get(slug) or {}).get("similar", []) if s != slug]
        pool = [r for r in rows if r["course"] in simset and (code == "all" or r["code"] == code)]
        courses[f"{slug}|{code}"] = dict(course=slug, code=code, name=(SIM.get(slug) or {}).get("name") or slug.replace("-", " ").title(),
                                         similar=(SIM.get(slug) or {}).get("similar_names", []), suit=(SIM.get(slug) or {}).get("suit"),
                                         own=profile(sub), with_similar=profile(pool), pool_courses=sorted({r["course"] for r in pool}))

# similar-course check: does a horse that has WON at a similar course do better? (form rows course codes are abbreviations -> skip; use tags)
out = dict(built=__import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"), races=len({r["rid"] for r in rows}), runners=len(rows),
           first=dates[0] if dates else None, last=dates[-1] if dates else None, mid=MID,
           breakdown=breakdown, dominance=dom, courses=courses)
json.dump(out, open(os.path.join(HERE, "deep_breakdown.json"), "w", encoding="utf-8"), indent=1, default=str)

# ------------------------------------------------------------------ Excel
try:
    import xlsxwriter
    wb = xlsxwriter.Workbook(os.path.join(HERE, "Deep_Breakdown.xlsx"))
    hd = wb.add_format(dict(bold=True, bg_color="#1F3A5F", font_color="white", border=1))
    g = wb.add_format(dict(bg_color="#C6EFCE")); rd = wb.add_format(dict(bg_color="#FFC7CE"))
    for code in ("all", "flat", "hurdle", "chase"):
        ws = wb.add_worksheet(f"Runners {code}")
        cols = ["Factor", "Value", "Runners", "Won", "Win %", "Placed %", "Market %", "A/E", "ROI %", "A/E 1st half", "A/E 2nd half", "Status"]
        for i, c_ in enumerate(cols): ws.write(0, i, c_, hd)
        rr = 1
        for feat, vals in breakdown[code]["features"].items():
            for v, s in vals.items():
                if not s: continue
                fmt = g if s["status"] == "Holds up" else rd if s["status"] == "Weak both halves" else None
                for i, val in enumerate([feat, v, s["n"], s["won"], s["win"], s["placed"], s["exp"], s["ae"], s["roi"], s["ae1"], s["ae2"], s["status"]]):
                    ws.write(rr, i, val, fmt) if fmt else ws.write(rr, i, val)
                rr += 1
        ws.autofilter(0, 0, rr - 1, len(cols) - 1); ws.freeze_panes(1, 0); ws.set_column(0, 1, 26); ws.set_column(2, 11, 11)
    ws = wb.add_worksheet("Winners had (dominance)")
    cols = ["Race type", "Scope", "Evidence tag", "Winners with it", "Winner share %", "Runner share %", "Lift", "A/E", "Status"]
    for i, c_ in enumerate(cols): ws.write(0, i, c_, hd)
    rr = 1
    for code, d in dom.items():
        for scope, lst in (("all races", d["all_races"]), ("promising races", d["promising_races"])):
            for t in lst:
                for i, val in enumerate([code, scope, t["tag"], t["winners_with"], t["winner_share"], t["runner_share"], t["lift"], t["ae"], t["status"]]): ws.write(rr, i, val)
                rr += 1
    ws.autofilter(0, 0, rr - 1, len(cols) - 1); ws.freeze_panes(1, 0); ws.set_column(2, 2, 40)
    ws = wb.add_worksheet("Courses")
    cols = ["Course", "Type", "Races", "Fav win %", "Winner in market top 3 %", "Winner in our top 3 %", "Selection A/E", "Selection ROI",
            "Leading claims A/E", "Median winning SP", "Winners led %", "Prominent %", "Mid %", "Held up %",
            "Similar courses", "Pool races", "Pool fav win %", "Pool selection A/E", "Pool LC A/E", "Top evidence among winners (pool)", "Suits (sheet)"]
    for i, c_ in enumerate(cols): ws.write(0, i, c_, hd)
    rr = 1
    for k, v in courses.items():
        o_ = v["own"] or {}; p_ = v["with_similar"] or {}; ws_ = o_.get("winner_styles") or {}
        vals = [v["name"], v["code"], o_.get("races"), o_.get("fav_win"), o_.get("mkt_top3"), o_.get("our_top3"),
                (o_.get("sel") or {}).get("ae"), (o_.get("sel") or {}).get("roi"), (o_.get("lc") or {}).get("ae"), o_.get("median_win_sp"),
                ws_.get("led"), ws_.get("prominent"), ws_.get("mid-division"), ws_.get("held up"),
                ", ".join(v["similar"]), p_.get("races"), p_.get("fav_win"), (p_.get("sel") or {}).get("ae"), (p_.get("lc") or {}).get("ae"),
                "; ".join(f"{t['tag']} (x{t['lift']})" for t in (p_.get("dominant") or [])[:4]), v.get("suit")]
        for i, val in enumerate(vals): ws.write(rr, i, val)
        rr += 1
    ws.autofilter(0, 0, rr - 1, len(cols) - 1); ws.freeze_panes(1, 1); ws.set_column(0, 0, 18); ws.set_column(14, 14, 34); ws.set_column(19, 20, 60)
    wb.close()
except Exception as e:
    print("Excel failed:", e)

print(f"{out['races']} races, {out['runners']} runners ({out['first']} to {out['last']})")
for code in ("flat", "hurdle", "chase"):
    b = breakdown[code]; hold = [(f, v, s) for f, vals in b["features"].items() for v, s in vals.items() if s and s["status"] == "Holds up"]
    weak = [(f, v, s) for f, vals in b["features"].items() for v, s in vals.items() if s and s["status"] == "Weak both halves"]
    print(f"\n{code}: {b['races']} races - holds up: " + "; ".join(f"{f}={v} (A/E {s['ae']}, n {s['n']})" for f, v, s in hold[:12]))
    print(f"   weak both halves: " + "; ".join(f"{f}={v} (A/E {s['ae']}, n {s['n']})" for f, v, s in weak[:12]))
    print(f"   promising races: {dom[code]['promising_n']}, promising horse won {dom[code]['promising_hit']}")
print("\nDone - tell Quick")
