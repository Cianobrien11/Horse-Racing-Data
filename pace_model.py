"""pace_model.py - Track x Ground x Distance x Pace research model for UK/IRE hurdles.
Implements the 5 priority analyses on Racing TV sectionals:
  1 Track pace database (T01-T11 by course, course x going, course x distance, course x going x distance)
  2 Course-bias repeatability (earlier 60% vs recent 40%)
  3 Pace pressure x running style (P04-P07, P13, P15) incl. frozen pace-collapse definition
  4 Pre-race leader prediction + predicted pace pressure (P10)
  5 Model vs market: AMR baseline vs +course suitability / +pace suitability / both (P11, P12)
Rules: expectations, thresholds, course biases and blend weights are fitted on the EARLIER 60% only.
Pre-race horse profiles use only runs dated before the race. In-race position results are hindsight.
Run:  python pace_model.py   -> Hurdle_Pace_Model.xlsx + hurdle_data/_pace_model.json
"""
import json, glob, re, math, random, statistics as st, os
from collections import defaultdict
R = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else r"C:\Users\cianob\Horse-Racing-Data"
LOG = []


def say(*a):
    s = " ".join(str(x) for x in a); LOG.append(s); print(s, flush=True)


def mean(v):
    v = [x for x in v if x is not None]
    return st.mean(v) if v else None


def corr(x, y):
    if len(x) < 3: return None
    mx, my = st.mean(x), st.mean(y)
    d = math.sqrt(sum((p - mx) ** 2 for p in x) * sum((q - my) ** 2 for q in y))
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / d if d else 0


def nk(s): return re.sub(r"[^a-z]", "", re.sub(r"\((?:ire|gb|fr|ger|usa|uk)\)", "", str(s).lower()))


GN = {"Good": "Good", "GtS": "Good to Soft", "Soft": "Soft", "Heavy": "Heavy"}


def dband(f):
    f = f or 16
    return ("D01 <2m" if f < 16 else "D02 2m-2m2f" if f < 19 else "D03 2m3f-2m5f" if f < 22
            else "D04 2m6f-2m7f" if f < 24 else "D05 3m-3m2f" if f < 27 else "D06 3m3f+")


def fband(n): return "5-7" if n <= 7 else "8-10" if n <= 10 else "11-13" if n <= 13 else "14+"


def pl(q): return (q["sp"] - 1) if q["fp"] == 1 else -1


def style(q): return None if q["q"] is None else "Prominent" if q["q"] <= 0.25 else "Midfield" if q["q"] < 0.6 else "Held up"


def load():
    SEC = {}
    for f in glob.glob(os.path.join(R, "hurdle_data", "sectionals", "*.json")):
        SEC.update(json.load(open(f, encoding="utf-8")))
    D = json.load(open(os.path.join(R, "hurdle_data", "_deep_feats.json"), encoding="utf-8"))
    DR = {r["rid"]: r for r in D["races"]}
    c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
    byr = defaultdict(list)
    for x in c["runners"]: byr[x["race_id"]].append(x)
    races = []
    for rid, s in SEC.items():
        r = DR.get(rid)
        if not s or not r: continue
        rs = [x for x in byr[rid] if isinstance(x.get("sp_dec"), (int, float)) and x["sp_dec"] > 1]
        if len(rs) != r["n"]: continue
        nf = s["furlongs"]; a = max(1, nf // 3); n = len(s["runners"])
        full = [h for h in s["runners"] if len(h["splits"]) == nf and h["total_s"]]
        if nf < 9 or len(full) < 4: continue
        lead = [min(h["splits"][f] for h in full) for f in range(nf)]
        e = sum(lead[1:a + 1]) / a; m = sum(lead[a + 1:nf - a]) / max(1, nf - 2 * a - 1); l = sum(lead[nf - a:]) / a
        k = max(2, nf // 4); lateT = {nk(h["name"]): sum(h["splits"][-k:]) for h in full}
        fastest_late = min(lateT, key=lateT.get)
        sm = {nk(h["name"]): h for h in s["runners"]}
        run = []
        for i, x in enumerate(rs):
            h = sm.get(nk(x["horse"]))
            pe = h["pos_at"][a] if h and len(h["pos_at"]) > a else None
            plate = h["pos_at"][(2 * nf) // 3] if h and len(h["pos_at"]) > (2 * nf) // 3 else None
            run.append(dict(i=i, name=nk(x["horse"]), pe=pe, plate=plate,
                            q=(pe - 1) / max(1, n - 1) if pe else None,
                            gap=h["gap_at"][a] if h and len(h["gap_at"]) > a else None,
                            fp=x.get("finish_pos"), sp=x["sp_dec"], fastest_late=nk(x["horse"]) == fastest_late))
        if not any(q["fp"] == 1 for q in run): continue
        races.append(dict(rid=rid, r=r, run=run, date=r["date"], part=r["part"], course=r["course"],
                          going=GN.get(r["going"], "Unknown"), dist=dband(r["fur"]), field=fband(len(run)),
                          bucket=r["bucket"], e=e, m=m, l=l, n=len(run),
                          contest=sum(1 for q in run if q["gap"] is not None and q["gap"] <= 0.3)))
    return races


def add_pressure(races):
    def gkey(x, lvl):
        return (x["course"], x["dist"], x["going"]) if lvl == 0 else (x["dist"], x["going"]) if lvl == 1 else (x["dist"],)
    EXP = {}
    for lvl in (0, 1, 2):
        g = defaultdict(list)
        for x in races:
            if x["part"] == "train": g[gkey(x, lvl)].append((x["e"], x["l"] - x["m"]))
        for kk, v in g.items():
            if len(v) >= (10 if lvl < 2 else 3):
                ee = [p for p, _ in v]; dd = [q for _, q in v]
                EXP[(lvl, kk)] = (st.median(ee), st.pstdev(ee) or 0.5, st.median(dd), st.pstdev(dd) or 0.3)
    for x in races:
        p = None
        for lvl in (0, 1, 2):
            p = EXP.get((lvl, gkey(x, lvl)))
            if p: break
        p = p or (x["e"], 0.5, x["l"] - x["m"], 0.3)
        x["pressure"] = (p[0] - x["e"]) / p[1]
        x["late_drop"] = ((x["l"] - x["m"]) - p[2]) / p[3]
    trp = sorted(x["pressure"] for x in races if x["part"] == "train")
    trd = sorted(x["late_drop"] for x in races if x["part"] == "train")
    TH = dict(lo=trp[int(.33 * len(trp))], hi=trp[int(.67 * len(trp))], cp=trp[int(.75 * len(trp))], cd=trd[int(.75 * len(trd))])
    for x in races:
        x["ptier"] = "Fast start" if x["pressure"] >= TH["hi"] else "Slow start" if x["pressure"] <= TH["lo"] else "Expected"
        x["collapse"] = x["pressure"] >= TH["cp"] and x["late_drop"] >= TH["cd"]
    return TH


def profile(L):
    n = len(L)
    if not n: return None
    W = [next(q for q in x["run"] if q["fp"] == 1) for x in L]
    ldr = [q for q in (next((q for q in x["run"] if q["pe"] == 1), None) for x in L) if q]
    pro = [q for x in L for q in x["run"] if style(q) == "Prominent"]
    mid = [q for x in L for q in x["run"] if style(q) == "Midfield"]
    hu = [q for x in L for q in x["run"] if style(q) == "Held up"]
    pc = lambda a, b: round(100 * a / b, 1) if b else None
    roi = lambda G: round(100 * sum(pl(q) for q in G) / len(G), 1) if len(G) >= 40 else None
    rnd = lambda v, d=2: round(v, d) if v is not None else None
    return dict(races=n, runners=sum(x["n"] for x in L),
                T01_leader_win=pc(sum(q["fp"] == 1 for q in ldr), len(ldr)),
                T02_leader_top3=pc(sum(bool(q["fp"]) and q["fp"] <= 3 for q in ldr), len(ldr)),
                T03_win_prominent=pc(sum(style(w) == "Prominent" for w in W), n),
                T04_win_mid=pc(sum(style(w) == "Midfield" for w in W), n),
                T05_win_heldup=pc(sum(style(w) == "Held up" for w in W), n),
                T06_heldup_top3=pc(sum(bool(q["fp"]) and q["fp"] <= 3 for q in hu), len(hu)),
                T08_leader_out_of_top3=pc(sum(not q["fp"] or q["fp"] > 3 for q in ldr), len(ldr)),
                leader_avg_finish=rnd(mean([q["fp"] for q in ldr])),
                T09_heldup_avg_gain=rnd(mean([q["pe"] - q["fp"] for q in hu if q["pe"] and q["fp"]])),
                T10_prominent_avg_loss=rnd(mean([q["fp"] - q["pe"] for q in pro if q["pe"] and q["fp"]])),
                T11_winner_avg_early_pos=rnd(mean([w["pe"] for w in W])),
                winner_fastest_late=pc(sum(w["fastest_late"] for w in W), n),
                winners_gained3_late=pc(sum(1 for w in W if w["plate"] and w["plate"] - 1 >= 3), n),
                leaders_lost3_late=pc(sum(1 for q in ldr if q["plate"] and q["fp"] and q["fp"] - q["plate"] >= 3), len(ldr)),
                avg_pressure=rnd(mean([x["pressure"] for x in L])),
                pct_collapse=pc(sum(x["collapse"] for x in L), n),
                roi_prominent=roi(pro), roi_mid=roi(mid), roi_heldup=roi(hu))


def style_tbl(L):
    out = {}
    for s in ("Prominent", "Midfield", "Held up"):
        G = [q for x in L for q in x["run"] if style(q) == s]
        if G:
            out[s] = (len(G), round(100 * sum(q["fp"] == 1 for q in G) / len(G), 1),
                      round(100 * sum(bool(q["fp"]) and q["fp"] <= 3 for q in G) / len(G), 1),
                      round(100 * sum(pl(q) for q in G) / len(G), 1))
    return out


def main():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    races = load(); say("races with sectionals + SP:", len(races))
    TH = add_pressure(races); say("pace thresholds (earlier races):", {k: round(v, 2) for k, v in TH.items()},
                                  "| collapse races:", sum(x["collapse"] for x in races))
    OV = profile(races); K = 40
    shrink = lambda o, n, b: None if o is None or b is None else round((n * o + K * b) / (n + K), 1)
    rows = []

    def addrow(level, key, L):
        p = profile(L)
        if not p or p["races"] < 10: return
        for t in ("T01_leader_win", "T03_win_prominent", "T05_win_heldup"):
            p[t + "_shrunk"] = shrink(p[t], p["races"], OV[t])
        p["evidence"] = "L1 broad" if level == "ALL" else ("L3 adequate" if p["races"] >= 60 else "L2 indicative" if p["races"] >= 25 else "thin")
        rows.append(dict(level=level, key=key, **p))

    addrow("ALL", "All hurdle races", races)
    for d in ("going", "dist", "field", "ptier"):
        for v in sorted({x[d] for x in races}): addrow(d, v, [x for x in races if x[d] == v])
    for cse in sorted({x["course"] for x in races}):
        L = [x for x in races if x["course"] == cse]; addrow("course", cse, L)
        for g in ("Good", "Good to Soft", "Soft", "Heavy"): addrow("course x going", f"{cse} | {g}", [x for x in L if x["going"] == g])
        for d in sorted({x["dist"] for x in L}): addrow("course x distance", f"{cse} | {d}", [x for x in L if x["dist"] == d])
        for g, gs in (("Good/GtS", ("Good", "Good to Soft")), ("Soft/Heavy", ("Soft", "Heavy"))):
            for d in sorted({x["dist"] for x in L}):
                addrow("course x going x distance", f"{cse} | {g} | {d}", [x for x in L if x["going"] in gs and x["dist"] == d])
    # ---- 2 repeatability
    rep = []
    for cse in sorted({x["course"] for x in races}):
        A = [x for x in races if x["course"] == cse and x["part"] == "train"]; B = [x for x in races if x["course"] == cse and x["part"] == "test"]
        if len(A) >= 15 and len(B) >= 15:
            pa, pb = profile(A), profile(B)
            rep.append([cse, len(A), len(B), pa["T03_win_prominent"], pb["T03_win_prominent"], pa["T05_win_heldup"], pb["T05_win_heldup"],
                        pa["T01_leader_win"], pb["T01_leader_win"]])
    rc = [corr([z[3] for z in rep], [z[4] for z in rep]), corr([z[5] for z in rep], [z[6] for z in rep]), corr([z[7] for z in rep], [z[8] for z in rep])]
    say("COURSE REPEATABILITY:", len(rep), "courses with 15+ races in both halves | corr prominent-winner share",
        round(rc[0], 2), "| held-up share", round(rc[1], 2), "| leader win", round(rc[2], 2))
    # same for going-within-course effect: soft-minus-good prominent share per course, halves
    gd = []
    for cse in sorted({x["course"] for x in races}):
        vals = []
        for pt in ("train", "test"):
            S = [x for x in races if x["course"] == cse and x["part"] == pt and x["going"] in ("Soft", "Heavy")]
            G = [x for x in races if x["course"] == cse and x["part"] == pt and x["going"] in ("Good", "Good to Soft")]
            vals.append((profile(S)["T03_win_prominent"] - profile(G)["T03_win_prominent"]) if len(S) >= 8 and len(G) >= 8 else None)
        if None not in vals: gd.append([cse] + vals)
    gc = corr([z[1] for z in gd], [z[2] for z in gd])
    say("WITHIN-COURSE GROUND EFFECT repeatable?", len(gd), "courses | corr (soft-minus-good prominent share) earlier vs recent:", None if gc is None else round(gc, 2))
    # ---- 2c season-vs-season course bias (sectionals only: winner's early style)
    prev = defaultdict(lambda: [0, 0, 0])
    for f in glob.glob(os.path.join(R, "hurdle_data", "sectionals_2425", "*.json")):
        for rid, v in json.load(open(f, encoding="utf-8")).items():
            sec = v.get("sectionals") if isinstance(v, dict) and v.get("skip") != "chase" else None
            if not sec: continue
            nf = sec["furlongs"]; a = max(1, nf // 3); n = len(sec["runners"])
            w = next((h for h in sec["runners"] if h.get("finish_pos") == 1 and len(h["pos_at"]) > a), None)
            if not w: continue
            qq = (w["pos_at"][a] - 1) / max(1, n - 1); c_ = prev[nk(v.get("course") or rid.split("|")[1])]
            c_[0] += 1; c_[1] += qq <= 0.25; c_[2] += qq >= 0.6
    ss = []
    for cse in sorted({x["course"] for x in races}):
        c_ = prev.get(nk(cse)); L = [x for x in races if x["course"] == cse]
        if c_ and c_[0] >= 20 and len(L) >= 20:
            pf = profile(L); ss.append([cse, c_[0], len(L), round(100 * c_[1] / c_[0], 1), pf["T03_win_prominent"], round(100 * c_[2] / c_[0], 1), pf["T05_win_heldup"]])
    if ss:
        say("SEASON REPEATABILITY (2024-25 vs 2025-26):", len(ss), "courses | prominent-winner share corr",
            round(corr([z[3] for z in ss], [z[4] for z in ss]), 2), "| held-up share corr", round(corr([z[5] for z in ss], [z[6] for z in ss]), 2))
    else:
        say("SEASON REPEATABILITY: no 2024-25 sectionals yet (run crawl_sectionals_season.py)")
    # ---- 3 pressure x style
    ps = []
    for pt in ("Fast start", "Expected", "Slow start"):
        L = [x for x in races if x["ptier"] == pt]; ps.append(["pressure", pt, "", len(L), style_tbl(L)])
        for g, gs in (("Good/GtS", ("Good", "Good to Soft")), ("Soft/Heavy", ("Soft", "Heavy"))):
            LL = [x for x in L if x["going"] in gs]; ps.append(["pressure x going", pt, g, len(LL), style_tbl(LL)])
        for dg, dl in (("2m2f or less", ("D01 <2m", "D02 2m-2m2f")), ("2m3f-2m7f", ("D03 2m3f-2m5f", "D04 2m6f-2m7f")), ("3m+", ("D05 3m-3m2f", "D06 3m3f+"))):
            LL = [x for x in L if x["dist"] in dl]; ps.append(["pressure x distance", pt, dg, len(LL), style_tbl(LL)])
        for fb in ("5-7", "8-10", "11-13", "14+"):
            LL = [x for x in L if x["field"] == fb]; ps.append(["pressure x field", pt, fb, len(LL), style_tbl(LL)])
    for cl in (True, False):
        L = [x for x in races if x["collapse"] == cl]; ps.append(["pace collapse", "yes" if cl else "no", "", len(L), style_tbl(L)])
        for dg, dl in (("2m2f or less", ("D01 <2m", "D02 2m-2m2f")), ("3m+", ("D05 3m-3m2f", "D06 3m3f+"))):
            LL = [x for x in L if x["dist"] in dl]; ps.append(["pace collapse x distance", "yes" if cl else "no", dg, len(LL), style_tbl(LL)])
    p15 = {}
    for pt in ("Fast start", "Expected", "Slow start"):
        L = [x for x in races if x["ptier"] == pt]
        p15[pt] = round(100 * sum(next(q for q in x["run"] if q["fp"] == 1)["fastest_late"] for x in L) / len(L), 1)
    say("P15 winner had the fastest late sectional:", p15)
    # ---- 4 pre-race profile + leader prediction
    HH = defaultdict(list)
    for x in races:
        for q in x["run"]:
            if q["pe"]: HH[q["name"]].append((x["date"], q["pe"] == 1, q["q"], x["going"]))
    # extra horse history from the 2024-25 season (sectionals only, no SP needed)
    for f in glob.glob(os.path.join(R, "hurdle_data", "sectionals_2425", "*.json")):
        for rid, v in json.load(open(f, encoding="utf-8")).items():
            sec = v.get("sectionals") if isinstance(v, dict) and v.get("skip") != "chase" else None
            if not sec: continue
            nf = sec["furlongs"]; a = max(1, nf // 3); n = len(sec["runners"])
            g = GN.get({"good": "Good", "good to soft": "GtS", "soft": "Soft", "heavy": "Heavy"}.get(str(v.get("going") or "").lower().split(" (")[0], ""), "Unknown")
            for h in sec["runners"]:
                if len(h["pos_at"]) > a and n > 1:
                    q_ = (h["pos_at"][a] - 1) / (n - 1)
                    HH[nk(h["name"])].append((rid.split("|")[0], h["pos_at"][a] == 1, q_, g))
    for kk in HH: HH[kk].sort()
    for x in races:
        for q in x["run"]:
            pr = [h for h in HH.get(q["name"], []) if h[0] < x["date"]]
            p5 = pr[-5:]; n5 = len(p5); q["n_prior"] = n5
            q["lead5"] = (sum(h[1] for h in p5) + 2 * 0.11) / (n5 + 2)
            q["prom5"] = (sum(h[2] <= 0.25 for h in p5) + 2 * 0.27) / (n5 + 2)
            q["hold5"] = (sum(h[2] >= 0.6 for h in p5) + 2 * 0.40) / (n5 + 2)
            gq = [h for h in pr if h[3] == x["going"]][-5:]
            q["lead_going"] = (sum(h[1] for h in gq) + 2 * q["lead5"]) / (len(gq) + 2)
            q["avgq"] = mean([h[2] for h in p5]) if p5 else 0.5
        tot = sum(q["lead5"] for q in x["run"]); sg = sum(q["lead_going"] for q in x["run"])
        for q in x["run"]:
            q["lead_prob"] = q["lead_going"] / sg
        x["n_known"] = sum(1 for q in x["run"] if q["n_prior"] > 0)
        x["sum_lead"] = tot; x["n_likely"] = sum(1 for q in x["run"] if q["lead5"] >= 0.35)
    lp = []
    for pt in ("train", "test"):
        L = [x for x in races if x["part"] == pt and x["n_known"] >= 0.6 * x["n"]]
        hit = top2 = disp = clear = 0; base = 0.0
        for x in L:
            o = sorted(x["run"], key=lambda q: (-q["lead_prob"], q["avgq"]))
            act = next((q for q in x["run"] if q["pe"] == 1), None)
            hit += act is o[0]; top2 += act in o[:2]; base += 1 / x["n"]
            disp += (o[0]["gap"] is not None and o[0]["gap"] <= 0.3 and o[1]["gap"] is not None and o[1]["gap"] <= 0.3)
            clear += (act is o[0] and x["contest"] == 1)
        lp.append([pt, len(L), round(100 * hit / len(L), 1), round(100 * top2 / len(L), 1), round(100 * base / len(L), 1),
                   round(100 * disp / len(L), 1), round(100 * clear / len(L), 1)])
    say("P10 leader prediction [part, races, top-ranked led %, leader in top2 %, random %, top2 both disputed %, predicted led clear %]:", lp)
    TR = [x for x in races if x["part"] == "train" and x["n_known"] >= 0.6 * x["n"]]
    TE = [x for x in races if x["part"] == "test" and x["n_known"] >= 0.6 * x["n"]]
    FE = [lambda x: x["sum_lead"], lambda x: x["n_likely"], lambda x: x["n"]]
    X = [[1] + [f(x) for f in FE] for x in TR]; y = [x["pressure"] for x in TR]; p = 4
    M = [[sum(X[i][a] * X[i][b] for i in range(len(X))) + (1e-6 if a == b else 0) for b in range(p)] + [sum(X[i][a] * y[i] for i in range(len(X)))] for a in range(p)]
    for col in range(p):
        piv = max(range(col, p), key=lambda rr: abs(M[rr][col])); M[col], M[piv] = M[piv], M[col]
        for rr in range(p):
            if rr != col:
                fct = M[rr][col] / M[col][col]; M[rr] = [M[rr][j] - fct * M[col][j] for j in range(p + 1)]
    beta = [M[i][p] / M[i][i] for i in range(p)]
    for x in races: x["pred_pressure"] = beta[0] + sum(b * f(x) for b, f in zip(beta[1:], FE))
    ppc = [round(corr([x["pred_pressure"] for x in TR], [x["pressure"] for x in TR]), 3), round(corr([x["pred_pressure"] for x in TE], [x["pressure"] for x in TE]), 3)]
    say("predicted pace pressure vs actual, corr [earlier, recent]:", ppc)
    # ---- 5 model vs market
    cbias = defaultdict(lambda: [0, 0])
    for x in races:
        if x["part"] != "train": continue
        w = next(q for q in x["run"] if q["fp"] == 1)
        if style(w):
            kk = (x["course"], x["going"] in ("Soft", "Heavy")); cbias[kk][0] += 1; cbias[kk][1] += style(w) == "Prominent"
    bp = OV["T03_win_prominent"] / 100
    cb = lambda x: (lambda v: (v[1] + 20 * bp) / (v[0] + 20) - bp)(cbias.get((x["course"], x["going"] in ("Soft", "Heavy")), [0, 0]))

    def rnk(v):
        o = sorted([(a, i) for i, a in enumerate(v)]); out = [0.5] * len(v)
        for j, (a, i) in enumerate(o): out[i] = j / (len(o) - 1) if len(o) > 1 else 0.5
        return out
    for x in races:
        b = cb(x); pr = x["pred_pressure"]
        x["cs"] = rnk([(q["prom5"] - q["hold5"]) * b for q in x["run"]])
        x["psuit"] = rnk([(q["hold5"] - q["prom5"]) * pr for q in x["run"]])
    EV = [x for x in races if x["n_known"] >= 0.6 * x["n"]]
    TRE = [x for x in EV if x["part"] == "train"]; TEE = [x for x in EV if x["part"] == "test"]

    def probs(x, wc, wp):
        sc = x["r"]["score"]
        z = [0.25 * (sc[q["i"]] + wc * (x["cs"][j] - .5) + wp * (x["psuit"][j] - .5)) / 10 for j, q in enumerate(x["run"])]
        m = max(z); e = [math.exp(v - m) for v in z]; t = sum(e); return [v / t for v in e]

    widx = lambda x: [q["fp"] for q in x["run"]].index(1)
    ll = lambda L, wc, wp: sum(math.log(max(1e-12, probs(x, wc, wp)[widx(x)])) for x in L)

    def mll(L):
        t = 0
        for x in L:
            inv = [1 / q["sp"] for q in x["run"]]; t += math.log(inv[widx(x)] / sum(inv))
        return t

    def ev(L, wc, wp):
        rng = random.Random(42); n = w = t3 = 0; P = []
        for x in L:
            pp = probs(x, wc, wp); m = max(pp); j = rng.choice([k for k, v in enumerate(pp) if v == m]); q = x["run"][j]
            n += 1; w += q["fp"] == 1; t3 += bool(q["fp"]) and q["fp"] <= 3; P.append(pl(q))
        return dict(n=n, win=round(100 * w / n, 1), top3=round(100 * t3 / n, 1), roi=round(100 * sum(P) / n, 1))
    grid = [0, 5, 10, 20, 30]
    models = [("Baseline: current score", 0, 0),
              ("Model A: + course suitability", max(grid, key=lambda w: ll(TRE, w, 0)), 0),
              ("Model B: + predicted pace suitability", 0, max(grid, key=lambda w: ll(TRE, 0, w)))]
    wc, wp = max(((a, b) for a in grid for b in grid), key=lambda pr: ll(TRE, *pr)); models.append(("Model C: + both", wc, wp))
    mk = mll(TEE); base_ll = ll(TEE, 0, 0); mv = []
    for nm, a, b in models:
        e1, e2 = ev(TRE, a, b), ev(TEE, a, b)
        mv.append([nm, a, b, e1["n"], e1["win"], e1["top3"], e1["roi"], e2["n"], e2["win"], e2["top3"], e2["roi"],
                   round(ll(TEE, a, b) - base_ll, 1), round(ll(TEE, a, b) - mk, 1)])
        say("MODEL", nm, "weights", (a, b), "| earlier", e1, "| recent", e2, "| recent fit vs baseline", mv[-1][11], "| vs market", mv[-1][12])
    p12 = []
    for lab, cond in (("Prominent-biased course (earlier-period bias > +5 pts)", lambda x: cb(x) > 0.05),
                      ("Fair / hold-up course (bias < -5 pts)", lambda x: cb(x) < -0.05)):
        for sty, sel in (("pre-race prominent type", lambda q: q["prom5"] >= 0.5 and q["n_prior"] >= 2),
                         ("pre-race hold-up type", lambda q: q["hold5"] >= 0.5 and q["n_prior"] >= 2)):
            row = [lab, sty]
            for pt in ("train", "test"):
                G = [q for x in races if x["part"] == pt and cond(x) for q in x["run"] if sel(q)]
                row += [len(G), round(100 * sum(q["fp"] == 1 for q in G) / len(G), 1) if G else None,
                        round(100 * sum(pl(q) for q in G) / len(G), 1) if G else None]
            p12.append(row); say("P12", row)
    # ---- workbook
    wb = Workbook(); first = [True]

    def sheet(name, hdr, data):
        ws = wb.active if first[0] else wb.create_sheet(name); first[0] = False
        ws.title = name; ws.append(hdr)
        for d in data: ws.append(d)
        for cc in ws[1]: cc.font = Font(bold=True, color="FFFFFF"); cc.fill = PatternFill("solid", fgColor="1F4E78")
        ws.freeze_panes = "C2"; ws.auto_filter.ref = ws.dimensions; ws.column_dimensions["B"].width = 42
    TK = ["races", "runners", "T01_leader_win", "T01_leader_win_shrunk", "T02_leader_top3", "T03_win_prominent", "T03_win_prominent_shrunk",
          "T04_win_mid", "T05_win_heldup", "T05_win_heldup_shrunk", "T06_heldup_top3", "T08_leader_out_of_top3", "leader_avg_finish",
          "T09_heldup_avg_gain", "T10_prominent_avg_loss", "T11_winner_avg_early_pos", "winner_fastest_late", "winners_gained3_late",
          "leaders_lost3_late", "avg_pressure", "pct_collapse", "roi_prominent", "roi_mid", "roi_heldup", "evidence"]
    sheet("1 Track pace database", ["level", "group"] + TK, [[d["level"], d["key"]] + [d.get(k) for k in TK] for d in rows])
    sheet("2 Repeatability", ["course", "earlier races", "recent races", "prominent winners % earlier", "recent", "held-up winners % earlier", "recent",
                              "leader win % earlier", "recent"], rep + [["CORRELATION", "", "", *(round(v, 2) if v is not None else None for v in rc[:1]), "",
                                                                         round(rc[1], 2), "", round(rc[2], 2), ""]])
    sheet("2c Season vs season", ["course", "2024-25 races", "2025-26 races", "prominent winners % 24-25", "25-26", "held-up winners % 24-25", "25-26"], ss)
    sheet("2b Ground within course", ["course", "soft-minus-good prominent share earlier", "recent"], gd + [["CORRELATION", None if gc is None else round(gc, 2), ""]])
    sheet("3 Pace pressure x style", ["test", "pace", "subgroup", "races"] + [f"{s} {m}" for s in ("Prominent", "Midfield", "Held up") for m in ("runners", "win%", "top3%", "ROI%")],
          [[a, b, c, n] + [v for s in ("Prominent", "Midfield", "Held up") for v in (t.get(s) or (None,) * 4)] for a, b, c, n, t in ps]
          + [["P15 winner fastest late %", k, "", "", v] for k, v in p15.items()])
    sheet("4 Leader prediction", ["sample", "races", "top-ranked horse led %", "actual leader in predicted top 2 %", "random %",
                                  "predicted top 2 both disputed %", "predicted leader led clear %"], lp + [["pace-pressure forecast corr [earlier, recent]", *ppc]])
    sheet("5 Model vs market", ["model", "course weight", "pace weight", "earlier races", "win%", "top3%", "ROI%", "recent races", "win%", "top3%", "ROI%",
                                "recent fit gain vs baseline (log-lik)", "recent fit vs market (log-lik)"], mv)
    sheet("6 Course style x odds", ["course type", "pre-race style", "earlier bets", "win%", "ROI%", "recent bets", "win%", "ROI%"], p12)
    sheet("7 Definitions", ["item", "definition"], [
        ["Early position", "Position at the sectional point one third into the race (Racing TV SECTIONALS)"],
        ["Prominent / Midfield / Held up", "Front 25% / middle / rear 40% of the field at that point"],
        ["Pace pressure", "Expected minus actual leader sec/furlong over the early third, standardised by course x distance x going (fallbacks), expectations from the EARLIER 60% only. +ve = faster start"],
        ["Late drop", "(late - middle) leader speed vs expected for the group; +ve = slowed more than usual"],
        ["Pace collapse", "Pressure and late drop both in the top 25% of EARLIER races (frozen thresholds)"],
        ["Shrunk %", "(n x observed + 40 x all-race average)/(n + 40)"],
        ["Evidence", "L3 adequate = 60+ races, L2 indicative = 25-59, thin = 10-24"],
        ["Pre-race style", "From the horse's last 5 runs with sectionals BEFORE the race, shrunk with 2 pseudo-runs"],
        ["Hindsight columns", "Sheet 1 and 3 use the in-race position: descriptive, not a betting rule"],
        ["Tests run", f"about {len(rows) + len(ps) * 3 + len(p12) * 2 + len(mv)} groups - expect some false positives"]])
    wb.save(os.path.join(R, "Hurdle_Pace_Model.xlsx"))
    json.dump(dict(thresholds=TH, rows=rows, rep=rep, rep_corr=rc, ground_within_course=gd, ground_corr=gc,
                   ps=ps, p15=p15, leader=lp, pressure_corr=ppc, models=mv, p12=p12, log=LOG),
              open(os.path.join(R, "hurdle_data", "_pace_model.json"), "w", encoding="utf-8"), indent=1, default=str)
    for d in rows:
        if d["level"] in ("ALL", "going", "dist", "field", "ptier"):
            say("BASE", d["level"], d["key"], d["races"], "| leader won", d["T01_leader_win"], "| winners prominent", d["T03_win_prominent"],
                "| held up", d["T05_win_heldup"], "| held-up top3", d["T06_heldup_top3"], "| collapse%", d["pct_collapse"])
    for a, b, c, n, t in ps:
        if a in ("pressure", "pace collapse", "pace collapse x distance", "pressure x distance"): say("PS", a, b, c, n, t)
    say("rows", len(rows), "| course x going cells with 25+ races:", sum(1 for d in rows if d["level"] == "course x going" and d["races"] >= 25))


if __name__ == "__main__":
    main()
