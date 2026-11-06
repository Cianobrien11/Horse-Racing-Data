"""hcap_model.py - 10-section HANDICAP HURDLE model (pre-race only), 2025-26 core sample.
Sections (user starting weights): form 18, handicap mark 17, course/distance/going 15, jumping 12,
pace 12, speed/sectionals 10, class 6, trainer/jockey 4 (NOT AVAILABLE - skipped), improvement 6.
Race-day OR comes from each horse's own Racing TV form row for that date (the mark it carried).
Every feature uses only runs dated before the race. Market is kept separate.
Fits on the EARLIER 60% of races, judged on the RECENT 40%.
Run: python hcap_model.py -> Hurdle_Handicap_Model.xlsx + hurdle_data/_hcap_model.json
"""
import json, glob, re, math, random, os, statistics as st, datetime as dt
from collections import defaultdict
R = os.path.dirname(os.path.abspath(__file__))
MO = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
LOG = []


def say(*a):
    s = " ".join(str(x) for x in a); LOG.append(s); print(s, flush=True)


def pdate(s):
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    return dt.date(int(m.group(3)), MO[m.group(2).title()], int(m.group(1))).isoformat() if m else None


def nk(s): return re.sub(r"[^a-z]", "", re.sub(r"\((?:ire|gb|fr|ger|usa|uk)\)", "", str(s).lower()))


def furl(d):
    f = 0.0
    for p, m in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        mm = re.search(p, str(d or ""))
        if mm: f += float(mm.group(1)) * m
    return f or None


def G(g):
    g = (g or "").lower()
    if "heavy" in g: return "Heavy"
    if "good to soft" in g or "good to yielding" in g: return "GtS"
    if "soft" in g or "yield" in g: return "Soft"
    if "good" in g or "firm" in g: return "Good"
    return None


def clnum(v):
    m = re.search(r"\d", str(v or "")); return int(m.group()) if m else None


def rscore(f):
    if not f.get("completed"):
        return 0.0 if f.get("pos_token") in ("F", "UR", "BD") else 1.0
    fp, fl = f.get("finish_pos"), f.get("field")
    if not fp or not fl or fl < 2: return 5.0
    return 1.5 + 8.5 * (fl - fp) / (fl - 1)


def mean(v):
    v = [x for x in v if x is not None]; return sum(v) / len(v) if v else None


SECTIONS = {
    "form": ["form", "top3_5", "beaten"],
    "hcap": ["neg_above_maxwin", "neg_above_lastwin", "neg_or_change", "neg_vs_best12", "won_off_today", "placed_off_today"],
    "cdg": ["going_pr", "dist_pr", "course_pr"],
    "jump": ["lgj", "jumpidx", "neg_fall"],
    "pace": ["prom"],
    "speed": ["topspd", "entryspd", "fsp"],
    "class": ["class_drop"],
    "improve": ["fresh", "trend", "young", "light"],
}
USER_W = {"form": 18, "hcap": 17, "cdg": 15, "jump": 12, "pace": 12, "speed": 10, "class": 6, "improve": 6}
SNAMES = list(SECTIONS)
FEATS = [f for s in SNAMES for f in SECTIONS[s]]


def main():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
    D = json.load(open(os.path.join(R, "hurdle_data", "_deep_feats.json"), encoding="utf-8"))
    DR = {r["rid"]: r for r in D["races"] if r["bucket"] == "handicap"}
    META = {r["race_id"]: r for r in c["races"]}
    byr = defaultdict(list)
    for x in c["runners"]: byr[x["race_id"]].append(x)
    # ---- Race IQ history (both seasons) and sectional style/FSP history (both seasons)
    IQ = defaultdict(list); SH = defaultdict(list)
    for x in c["runners"]:
        if x.get("raceiq_jumps"): IQ[nk(x["horse"])].append((x["date"], x["raceiq_jumps"]))

    def add_sec(rid, s):
        nf = s["furlongs"]; a = max(1, nf // 3); n = len(s["runners"])
        for h in s["runners"]:
            q = (h["pos_at"][a] - 1) / max(1, n - 1) if len(h["pos_at"]) > a else None
            SH[nk(h["name"])].append((rid.split("|")[0], q, h.get("fsp")))
    for f in glob.glob(os.path.join(R, "hurdle_data", "sectionals", "*.json")):
        for rid, s in json.load(open(f, encoding="utf-8")).items():
            if s: add_sec(rid, s)
    for f in glob.glob(os.path.join(R, "hurdle_data", "sectionals_2425", "*.json")):
        for rid, v in json.load(open(f, encoding="utf-8")).items():
            if rid.startswith("_") or not isinstance(v, dict): continue
            for nm, iq in (v.get("raceiq") or {}).items():
                if isinstance(iq, dict): IQ[nk(nm)].append((rid.split("|")[0], iq))
            if v.get("skip") != "chase" and v.get("sectionals"): add_sec(rid, v["sectionals"])
    for k in IQ: IQ[k].sort(key=lambda t: t[0])
    for k in SH: SH[k].sort(key=lambda t: t[0])

    def piq(h, d, m):
        v = [iq.get(m) for dd, iq in IQ.get(nk(h), []) if dd < d and iq.get(m) is not None][-3:]
        return mean(v)

    AMAP = json.load(open(os.path.join(R, "hurdle_data", "course_abbrev_map.json"), encoding="utf-8"))

    def feats(x, d, rm, rid_slug=None):
        tg = G(rm.get("going")); tf = furl(rm.get("distance")); tc = (rm.get("course") or "").lower()[:4]
        tcl = rm.get("race_class"); rows = []; same = None
        tslug = rid_slug
        for f in x.get("form_rows") or []:
            fd = pdate(f.get("date"))
            if not fd: continue
            if fd == d and f.get("type") == "H" and same is None:
                same = f; continue
            if fd < d: rows.append((fd, f))
        rows.sort(key=lambda t: t[0], reverse=True)
        P = [f for _, f in rows]; J = [f for f in P if f.get("type") in ("H", "C")]; Hh = [f for f in P if f.get("type") == "H"]
        o = {}
        o["or_day"] = same.get("or") if same and isinstance(same.get("or"), int) else None
        if J:
            w = [0.40, 0.25, 0.15, 0.12, 0.08]; j5 = J[:5]
            o["form"] = sum(w[i] * rscore(f) for i, f in enumerate(j5)) / sum(w[:len(j5)])
            o["top3_5"] = sum(1 for f in j5 if f.get("finish_pos") and f["finish_pos"] <= 3) / len(j5)
            o["beaten"] = mean([1 - (f["finish_pos"] - 1) / (f["field"] - 1) for f in j5 if f.get("finish_pos") and f.get("field") and f["field"] > 1])
            o["neg_fall"] = -sum(1 for f in j5 if f.get("pos_token") in ("F", "UR", "BD")) / len(j5)
            if len(J) >= 2:
                o["trend"] = rscore(J[0]) - mean([rscore(f) for f in J[1:4]])
            pr = lambda S: (sum(1 for f in S if f.get("finish_pos") and f["finish_pos"] <= 3) + 0.3) / (len(S) + 1) if S else None
            o["going_pr"] = pr([f for f in J if tg and G(f.get("going")) == tg])
            o["dist_pr"] = pr([f for f in J if tf and furl(f.get("dist")) and abs(furl(f["dist"]) - tf) <= 2])
            o["course_pr"] = pr([f for f in J if AMAP.get(f.get("course")) == tslug])
            lc = clnum(J[0].get("cl"))
            if lc and tcl: o["class_drop"] = tcl - lc
            o["fresh"] = -abs((dt.date.fromisoformat(d) - dt.date.fromisoformat(rows[0][0])).days - 35)
        o["light"] = -min(len(Hh), 10)
        if x.get("age"): o["young"] = -x["age"]
        ors = [(fd, f["or"]) for fd, f in rows if isinstance(f.get("or"), int)]
        wins = [f["or"] for f in P if f.get("finish_pos") == 1 and isinstance(f.get("or"), int)]
        plcs = [f["or"] for f in P if f.get("finish_pos") and f["finish_pos"] <= 3 and isinstance(f.get("or"), int)]
        od = o["or_day"]
        if od is not None:
            if wins:
                o["neg_above_maxwin"] = -(od - max(wins)); o["neg_above_lastwin"] = -(od - wins[0])
                o["won_off_today"] = 1.0 if max(wins) >= od else 0.0
            else:
                o["won_off_today"] = 0.0
            o["placed_off_today"] = 1.0 if plcs and max(plcs) >= od else 0.0
            if ors: o["neg_or_change"] = -(od - ors[0][1])
            yr = (dt.date.fromisoformat(d) - dt.timedelta(days=365)).isoformat()
            o12 = [v for fd, v in ors if fd >= yr]
            if o12: o["neg_vs_best12"] = -(od - max(o12))
        o["lgj"] = piq(x["horse"], d, "lgj_lengths"); o["jumpidx"] = piq(x["horse"], d, "jumpidx")
        o["topspd"] = piq(x["horse"], d, "topspd_mph"); o["entryspd"] = piq(x["horse"], d, "entryspd_mph")
        sh = [(q, fs) for dd, q, fs in SH.get(nk(x["horse"]), []) if dd < d]
        qs = [q for q, _ in sh if q is not None][-5:]; fsps = [fs for _, fs in sh if fs is not None][-3:]
        if qs: o["prom"] = -mean(qs)
        if fsps: o["fsp"] = mean(fsps)
        o["_lbs_above_lastwin"] = (od - wins[0]) if (od is not None and wins) else None
        o["_or_change"] = (od - ors[0][1]) if (od is not None and ors) else None
        o["_above_maxwin"] = (od - max(wins)) if (od is not None and wins) else None
        o["_never_won"] = not wins
        return o

    def rank(v):
        p = sorted([(a, i) for i, a in enumerate(v) if a is not None]); out = [0.5] * len(v)
        if len(p) < 2: return out
        k = len(p); i = 0
        while i < k:
            j = i
            while j + 1 < k and p[j + 1][0] == p[i][0]: j += 1
            for t in range(i, j + 1): out[p[t][1]] = ((i + j) / 2) / (k - 1)
            i = j + 1
        return out
    # ---- build races
    races = []; cov = defaultdict(int); nrun = 0; bad = 0
    for rid, r in DR.items():
        rm = META.get(rid)
        rs = [x for x in byr[rid] if isinstance(x.get("sp_dec"), (int, float)) and x["sp_dec"] > 1]
        if not rm or len(rs) != r["n"] or [x["sp_dec"] for x in rs] != r["sp"]:
            bad += 1; continue
        F = [feats(x, r["date"], rm, rid.split("|")[1]) for x in rs]
        for f in F:
            nrun += 1
            for k in FEATS + ["or_day"]:
                cov[k] += f.get(k) is not None
        RK = {k: rank([f.get(k) for f in F]) for k in FEATS}
        S = [[mean([RK[k][i] for k in SECTIONS[s] if F[i].get(k) is not None] or [None]) for s in SNAMES] for i in range(len(rs))]
        S = [[(v if v is not None else 0.5) - 0.5 for v in row] for row in S]
        inv = [1 / q for q in r["sp"]]; ti = sum(inv)
        races.append(dict(rid=rid, part=r["part"], date=r["date"], sp=r["sp"], fp=r["fp"], n=r["n"], score=r["score"],
                          S=S, F=F, lpm=[math.log(v / ti) for v in inv], country=r["country"]))
    tr = [x for x in races if x["part"] == "train"]; te = [x for x in races if x["part"] == "test"]
    say("handicap races:", len(races), "(earlier", len(tr), "/ recent", len(te), ") | misaligned skipped:", bad, "| runners:", nrun)
    covr = {k: round(100 * cov[k] / nrun, 1) for k in ["or_day"] + FEATS}
    say("coverage %:", covr)

    def probs(z):
        m = max(z); e = [math.exp(v - m) for v in z]; t = sum(e); return [v / t for v in e]

    def wi(x): return x["fp"].index(1)

    def ll(L, zf): return sum(math.log(max(1e-12, probs(zf(x))[wi(x)])) for x in L)

    def fit(L, cols, use_mkt=False, it=300, lr=1.5, l2=1e-3):
        p = len(cols) + (1 if use_mkt else 0); w = [0.0] * p
        if use_mkt: w[-1] = 1.0
        for _ in range(it):
            g = [0.0] * p
            for x in L:
                X = [[x["S"][i][c_] for c_ in cols] + ([x["lpm"][i]] if use_mkt else []) for i in range(x["n"])]
                pp = probs([sum(w[j] * row[j] for j in range(p)) for row in X]); y = wi(x)
                for i, row in enumerate(X):
                    d_ = (1.0 if i == y else 0.0) - pp[i]
                    for j in range(p): g[j] += d_ * row[j]
            w = [w[j] + lr * g[j] / len(L) - l2 * w[j] for j in range(p)]
        return w

    def zf_lin(w, cols, use_mkt=False):
        return lambda x: [sum(w[j] * x["S"][i][cols[j]] for j in range(len(cols))) + (w[-1] * x["lpm"][i] if use_mkt else 0) for i in range(x["n"])]

    def ev(L, zf, seed=42):
        rng = random.Random(seed); n = w = t3 = 0; P = []; P4 = []; V = []; cal = defaultdict(lambda: [0, 0.0, 0])
        for x in L:
            p = probs(zf(x)); m = max(p); t = rng.choice([i for i, v in enumerate(p) if v == m]); f = x["fp"][t]
            n += 1; w += f == 1; t3 += bool(f) and f <= 3; pl = (x["sp"][t] - 1) if f == 1 else -1; P.append(pl)
            if x["sp"][t] <= 5.0: P4.append(pl)
            for i, v in enumerate(p):
                if v * x["sp"][i] > 1.2: V.append((x["sp"][i] - 1) if x["fp"][i] == 1 else -1)
                b = 0 if v < .05 else 1 if v < .10 else 2 if v < .20 else 3 if v < .35 else 4
                cal[b][0] += 1; cal[b][1] += v; cal[b][2] += x["fp"][i] == 1
        return dict(races=n, win=round(100 * w / n, 1), top3=round(100 * t3 / n, 1), roi=round(100 * sum(P) / n, 1),
                    roi_4to1=round(100 * sum(P4) / len(P4), 1) if P4 else None, bets_4to1=len(P4),
                    value_bets=len(V), value_roi=round(100 * sum(V) / len(V), 1) if V else None,
                    calib={["<5", "5-10", "10-20", "20-35", "35+"][k]: (v[0], round(100 * v[1] / v[0], 1), round(100 * v[2] / v[0], 1)) for k, v in sorted(cal.items())})
    mkt = lambda x: x["lpm"]
    base = lambda x: [0.25 * s / 10 for s in x["score"]]
    allc = list(range(len(SNAMES)))
    uw = [USER_W[s] / sum(USER_W.values()) for s in SNAMES]
    ub = max([b / 2 for b in range(1, 21)], key=lambda b: ll(tr, zf_lin([b * u for u in uw], allc)))
    user = zf_lin([ub * u for u in uw], allc)
    wf = fit(tr, allc); fitted = zf_lin(wf, allc)
    wb = fit(tr, allc, use_mkt=True); blend = zf_lin(wb, allc, True)
    models = [("Market (SP, margin removed)", mkt), ("Current scorecard score", base), ("10-section model, YOUR weights", user),
              ("10-section model, FITTED weights", fitted), ("Market + fitted sections (blend)", blend)]
    mres = []; mk_te = ll(te, mkt); mk_tr = ll(tr, mkt)
    for nm, z in models:
        a, b = ev(tr, z), ev(te, z)
        mres.append([nm, a, b, round(ll(tr, z) - mk_tr, 1), round(ll(te, z) - mk_te, 1)])
        say("MODEL", nm, "| earlier", {k: a[k] for k in ("win", "top3", "roi", "roi_4to1")}, "| recent",
            {k: b[k] for k in ("win", "top3", "roi", "roi_4to1", "value_bets", "value_roi")}, "| fit vs market earlier/recent:", mres[-1][3], mres[-1][4])
    say("FITTED section weights:", {s: round(v, 2) for s, v in zip(SNAMES, wf)})
    say("BLEND section weights:", {s: round(v, 2) for s, v in zip(SNAMES, wb[:-1])}, "market weight", round(wb[-1], 2))
    # ---- each section alone
    sec_alone = []
    for j, s in enumerate(SNAMES):
        z = lambda x, j=j: [3 * x["S"][i][j] for i in range(x["n"])]
        a, b = ev(tr, z), ev(te, z)
        wj = fit(tr, [j], use_mkt=True, it=150)
        gain = round(ll(te, zf_lin(wj, [j], True)) - mk_te, 1)
        sec_alone.append([s, USER_W[s], a["win"], a["top3"], a["roi"], b["win"], b["top3"], b["roi"], round(wj[0], 2), gain])
        say("SECTION", s, "| earlier win/top3/roi", a["win"], a["top3"], a["roi"], "| recent", b["win"], b["top3"], b["roi"],
            "| weight when added to market", round(wj[0], 2), "| recent fit gain over market", gain)
    # ---- handicap-mark groups vs same-price baseline
    def band(sp): return 0 if sp < 3 else 1 if sp < 5 else 2 if sp < 9 else 3 if sp < 17 else 4
    bpl = defaultdict(lambda: defaultdict(list))
    for x in races:
        for i in range(x["n"]): bpl[x["part"]][band(x["sp"][i])].append((x["sp"][i] - 1) if x["fp"][i] == 1 else -1)
    basep = {pt: {b: sum(v) / len(v) for b, v in d.items()} for pt, d in bpl.items()}
    GR = [("Dropped 5+ lbs since last run", lambda f: f["_or_change"] is not None and f["_or_change"] <= -5),
          ("Dropped 1-4 lbs", lambda f: f["_or_change"] is not None and -5 < f["_or_change"] < 0),
          ("Same mark as last run", lambda f: f["_or_change"] == 0),
          ("Raised 1-4 lbs", lambda f: f["_or_change"] is not None and 0 < f["_or_change"] < 5),
          ("Raised 5+ lbs since last run", lambda f: f["_or_change"] is not None and f["_or_change"] >= 5),
          ("On or below last winning mark", lambda f: f["_lbs_above_lastwin"] is not None and f["_lbs_above_lastwin"] <= 0),
          ("1-6 lbs above last winning mark", lambda f: f["_lbs_above_lastwin"] is not None and 0 < f["_lbs_above_lastwin"] <= 6),
          ("7+ lbs above highest winning mark", lambda f: f["_above_maxwin"] is not None and f["_above_maxwin"] >= 7),
          ("Has won off today's mark or higher", lambda f: f.get("won_off_today") == 1.0),
          ("Never won (any mark)", lambda f: f["_never_won"] and f.get("or_day") is not None)]
    hg = []
    for nm, cond in GR:
        row = [nm]
        for pt in ("train", "test"):
            B = [(x["sp"][i], x["fp"][i]) for x in races if x["part"] == pt for i in range(x["n"]) if cond(x["F"][i])]
            if not B: row += [0, None, None, None]; continue
            roi = sum((s - 1) if f == 1 else -1 for s, f in B) / len(B); exp = sum(basep[pt][band(s)] for s, _ in B) / len(B)
            row += [len(B), round(100 * sum(f == 1 for _, f in B) / len(B), 1), round(100 * roi, 1), round(100 * (roi - exp), 1)]
        hg.append(row); say("HCAP", row)
    # ---- workbook
    wbk = Workbook(); first = [True]

    def sheet(name, hdr, rows):
        ws = wbk.active if first[0] else wbk.create_sheet(name); first[0] = False
        ws.title = name; ws.append(hdr)
        for r_ in rows: ws.append(r_)
        for cc in ws[1]: cc.font = Font(bold=True, color="FFFFFF"); cc.fill = PatternFill("solid", fgColor="1F4E78")
        ws.freeze_panes = "B2"; ws.column_dimensions["A"].width = 42
    sheet("1 Models", ["model", "earlier win%", "top3%", "ROI%", "ROI% top pick 4/1 or shorter", "recent win%", "top3%", "ROI%",
                       "ROI% top pick 4/1 or shorter", "recent value bets (p x SP > 1.2)", "value ROI%", "fit vs market earlier", "fit vs market recent"],
          [[nm, a["win"], a["top3"], a["roi"], a["roi_4to1"], b["win"], b["top3"], b["roi"], b["roi_4to1"], b["value_bets"], b["value_roi"], g1, g2]
           for nm, a, b, g1, g2 in mres])
    sheet("2 Sections alone", ["section", "your weight %", "earlier win%", "top3%", "ROI%", "recent win%", "top3%", "ROI%",
                               "weight when added to market", "recent fit gain over market"], sec_alone)
    sheet("3 Weights", ["section", "your weight %", "fitted (model only)", "fitted (with market)"],
          [[s, USER_W[s], round(wf[j], 2), round(wb[j], 2)] for j, s in enumerate(SNAMES)] + [["trainer/jockey", 4, "not available", ""],
                                                                                               ["market", "separate", "", round(wb[-1], 2)]])
    sheet("4 Handicap mark groups", ["group (pre-race)", "earlier runners", "win%", "ROI%", "vs same-price %", "recent runners", "win%", "ROI%", "vs same-price %"], hg)
    sheet("5 Calibration (recent)", ["model", "band", "runners", "predicted %", "actual %"],
          [[nm, k, *v] for nm, a, b, g1, g2 in mres for k, v in b["calib"].items()])
    sheet("6 Coverage", ["feature", "% of runners with a value"], [[k, v] for k, v in covr.items()])
    sheet("7 Not available", ["data point", "why"], [
        ["Trainer / jockey form (section 7)", "Racing TV form rows have no trainer or jockey per run; Racing Post blocked; needs The Racing API Pro"],
        ["RPR, Topspeed, RPR - OR", "Racing Post only (blocked) or paid API"],
        ["Jump-by-jump errors", "Not on Racing TV; At The Races / RP comments not available"],
        ["Headgear, wind operations", "Not in collected data"],
        ["Opening prices, BSP", "Not historical on free sites"]])
    wbk.save(os.path.join(R, "Hurdle_Handicap_Model.xlsx"))
    json.dump(dict(coverage=covr, models=mres, sections=sec_alone, weights=dict(zip(SNAMES, wf)), blend=dict(zip(SNAMES + ["market"], wb)),
                   hcap_groups=hg, log=LOG), open(os.path.join(R, "hurdle_data", "_hcap_model.json"), "w", encoding="utf-8"), indent=1, default=str)
    say("saved Hurdle_Handicap_Model.xlsx")


if __name__ == "__main__":
    main()
