"""Extra tests on the clean full-year hurdle dataset (27 Oct 2026).
  T1  'other' races (novice/maiden/juvenile etc.): 30 clean formulas + Race IQ best-figure picks
  T2  laying favourites with poor jumping records (at SP, 5% commission)
  T3  favourite-outsider bias: ROI by SP band and favourite ROI by field size
  T4  each-way: estimated place terms, EUR5 win + EUR5 place on top picks
  T5  pre-declared combined filters (fixed BEFORE running; Holm on the recent 40%)
All picks use only information from before the race (form sliced to date < race date,
Race IQ from earlier runs only). SP is used only for staking/settling (and as the price filter
in T2/T5, which is known at the off). Run: python run_extra_tests.py -> hurdle_data/_extra_tests.json
"""
import json, os, re, math, random, datetime as dt
from collections import Counter, defaultdict
import hurdle_formulas as HF
import hurdle_eval as E

R = os.path.dirname(os.path.abspath(__file__))
c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
RACES = {r["race_id"]: r for r in c["races"]}
BYR = defaultdict(list)
for x in c["runners"]:
    BYR[x["race_id"]].append(x)
OR_COMPS = {"rating_today", "rating_prior", "rating_trend", "mark_change"}
CLEAN = [f for f, w in HF.FORMULAS.items() if not (OR_COMPS & set(w))]
M = ["jumpidx", "lgj_lengths", "topspd_mph", "spdlost_mph", "entryspd_mph"]
COMM = 0.05

# ---------- helpers ----------
HIST = defaultdict(list)
for x in c["runners"]:
    iq = x.get("raceiq_jumps") or {}
    if any(iq.get(m) is not None for m in M):
        HIST[x["horse"].lower()].append((x["date"], iq))
for h in HIST:
    HIST[h].sort(key=lambda t: t[0])

def prior_iq(horse, d, m):
    v = [iq[m] for dd, iq in HIST.get(horse.lower(), []) if dd < d and iq.get(m) is not None][-3:]
    return sum(v) / len(v) if v else None

def items(bucket=None, country=None):
    out = []
    for rid, rs in BYR.items():
        race = RACES.get(rid)
        if not race: continue
        if bucket and race.get("bucket") != bucket: continue
        if country and race.get("country") != country: continue
        v = [r for r in rs if isinstance(r.get("sp_dec"), (int, float)) and r["sp_dec"] > 1]
        if len(v) < 3 or not any(r.get("finish_pos") == 1 for r in v): continue
        out.append((race, v))
    out.sort(key=lambda t: t[0]["race_id"])
    return out

def rdate(race): return dt.date.fromisoformat(race["race_id"].split("|")[0])

def summ(pnl, stake=10.0, B=2000):
    n = len(pnl)
    if not n: return dict(n=0)
    pl = sum(pnl); d = dict(n=n, wins=sum(1 for x in pnl if x > 0), pl=round(pl), roi=round(100 * pl / (stake * n), 1))
    if n >= 20:
        if n > 2000:
            mu = pl / n; sd = math.sqrt(sum((x - mu) ** 2 for x in pnl) / (n - 1)); se = sd / math.sqrt(n)
            d["ci"] = [round(100 * (mu - 1.96 * se) / stake, 1), round(100 * (mu + 1.96 * se) / stake, 1)]
            d["p"] = round(0.5 * math.erfc((mu / se) / math.sqrt(2)), 4) if se else 1.0
        else:
            rng = random.Random(7); bs = []
            for _ in range(B):
                bs.append(sum(pnl[rng.randrange(n)] for _ in range(n)) / (stake * n) * 100)
            bs.sort(); d["ci"] = [round(bs[int(.025 * B)], 1), round(bs[int(.975 * B)], 1)]
            d["p"] = round(sum(1 for b in bs if b <= 0) / B, 4)
    return d

def split_summ(tagged, n_items, stake=10.0):
    k = int(0.6 * n_items)
    return dict(full=summ([p for _, p in tagged], stake), train=summ([p for i, p in tagged if i < k], stake),
                test=summ([p for i, p in tagged if i >= k], stake))

def back(r): return 10 * (r["sp_dec"] - 1) if r.get("finish_pos") == 1 else -10.0

def fav(rs, rng):
    m = min(r["sp_dec"] for r in rs)
    return rng.choice([r for r in rs if r["sp_dec"] == m])

def fpick(race, rs, fid, rng):
    scored, top = E.score_race(rs, race, HF.FORMULAS[fid], rng)
    return top

def iq_pick(race, rs, m, rng, cover=0.6):
    d = race["date"]
    vals = {id(r): prior_iq(r["horse"], d, m) for r in rs}
    cand = [r for r in rs if vals[id(r)] is not None]
    if len(cand) < max(3, cover * len(rs)): return None
    b = max(vals[id(r)] for r in cand)
    return rng.choice([r for r in cand if vals[id(r)] == b])

def poor_jumper(prior):
    j = [r for r in prior if r.get("type") in ("H", "C")][:3]
    return any(r.get("pos_token") in ("F", "UR", "BD") for r in j)

def days_since(prior, d):
    if not prior: return None
    pd = E._pdate(prior[0].get("date"))
    return (d - pd).days if pd else None

def cls(v):
    m = re.search(r"\d", str(v or ""))
    return int(m.group()) if m else None

def grade(race):
    g = str(race.get("grade") or "").upper()
    return "G1" if "1" in g else "G2" if "2" in g else "G3" if "3" in g else "Listed"

OUT = {}

# ---------- T1: other races ----------
print("T1 other races...", flush=True)
kw = ["juvenile", "maiden", "novice", "beginners", "selling", "claiming", "mares", "conditional", "amateur"]
comp = Counter()
for race, rs in items("other"):
    h = (race.get("header") or "").lower()
    comp[next((k for k in kw if k in h), "other/open")] += 1
OUT["T1_composition"] = dict(comp)
t1 = []
for cty in ("ENG", "IRE", None):
    it = items("other", cty); k = int(0.6 * len(it)); te = it[k:]
    mk, mkt = E.market_benchmark(it), E.market_benchmark(te)
    rows = []
    for fid in CLEAN:
        m = E.evaluate_formula(it, fid); mt = E.evaluate_formula(te, fid) or {}
        if not m: continue
        kk = round(m["win_top1"] * m["races"])
        rows.append(dict(country=cty or "ALL", formula=fid, races=m["races"], win=m["win_top1"], base=m["field_adj_baseline"],
                         edge=m["edge_vs_baseline"], top3=m["win_top3"], roi=m["roi_sp"], test_races=mt.get("races"),
                         test_edge=mt.get("edge_vs_baseline"), test_roi=mt.get("roi_sp"),
                         p=E.approx_p_from_wilson(kk, m["races"], m["field_adj_baseline"]), market_roi=mk, market_roi_test=mkt))
    sig = E.holm_correction({r["formula"]: r["p"] for r in rows})
    for r in rows: r["holm_sig"] = sig.get(r["formula"])
    t1 += rows
    print("  other", cty or "ALL", len(it), "races", flush=True)
OUT["T1_formulas"] = t1
iqr = []
for cty in ("ENG", "IRE", None):
    it = items("other", cty)
    for m in M:
        rng = random.Random(7); tagged = []
        for i, (race, rs) in enumerate(it):
            p = iq_pick(race, rs, m, rng)
            if p: tagged.append((i, back(p)))
        iqr.append(dict(country=cty or "ALL", metric=m, **split_summ(tagged, len(it))))
OUT["T1_raceiq"] = iqr

# ---------- T2: laying poor-jumping favourites ----------
print("T2 lay...", flush=True)
def lay(r): return 10 * (1 - COMM) if r.get("finish_pos") != 1 else -10 * (r["sp_dec"] - 1)
t2 = []
for bk in ("handicap", "graded", "other", None):
    it = items(bk); rng = random.Random(11)
    tags = defaultdict(list)
    for i, (race, rs) in enumerate(it):
        f = fav(rs, rng); d = rdate(race)
        prior = E.prior_rows(f, d); pj = poor_jumper(prior)
        lg = prior_iq(f["horse"], race["date"], "lgj_lengths")
        pnl = lay(f)
        tags["all_favs"].append((i, pnl))
        if pj: tags["fell_UR_last3"].append((i, pnl))
        if lg is not None and lg < 0: tags["lost_ground_jumping"].append((i, pnl))
        if pj or (lg is not None and lg < -2): tags["fell_UR_or_lgj_below_-2"].append((i, pnl))
        if f["sp_dec"] >= 3 and (pj or (lg is not None and lg < 0)): tags["weak_fav_3plus_poor_jumper"].append((i, pnl))
    for rule, tg in tags.items():
        t2.append(dict(bucket=bk or "ALL", rule=rule, **split_summ(tg, len(it))))
OUT["T2_lay"] = t2

# ---------- T3: favourite-outsider bias ----------
print("T3 price bands...", flush=True)
BANDS = [(1, 2), (2, 3), (3, 4.5), (4.5, 7), (7, 11), (11, 21), (21, 51), (51, 10000)]
FB = [(2, 6), (7, 10), (11, 15), (16, 99)]
t3 = []
for bk in ("handicap", "graded", "other"):
    it = items(bk)
    tg = defaultdict(list); imp = defaultdict(list)
    for i, (race, rs) in enumerate(it):
        for r in rs:
            for lo, hi in BANDS:
                if lo <= r["sp_dec"] < hi:
                    tg[(lo, hi)].append((i, back(r))); imp[(lo, hi)].append(1 / r["sp_dec"])
    for b in BANDS:
        if tg[b]:
            t3.append(dict(bucket=bk, kind="sp_band", band="%s-%s" % b, implied_pct=round(100 * sum(imp[b]) / len(imp[b]), 1),
                           **split_summ(tg[b], len(it))))
    rng = random.Random(3); ft = defaultdict(list)
    for i, (race, rs) in enumerate(it):
        n = len(rs)
        for lo, hi in FB:
            if lo <= n <= hi: ft[(lo, hi)].append((i, back(fav(rs, rng))))
    for b in FB:
        if ft[b]:
            t3.append(dict(bucket=bk, kind="fav_by_field", band="%s-%s runners" % b, **split_summ(ft[b], len(it))))
OUT["T3_bias"] = t3

# ---------- T4: each-way ----------
print("T4 each-way...", flush=True)
def terms(field, hcap):
    if field < 5: return None
    if field <= 7: return (2, 0.25)
    if hcap and field >= 16: return (4, 0.25)
    if hcap and field >= 12: return (3, 0.25)
    return (3, 0.2)
EWF = {"handicap": ["F17", "F03", "F28", "F13", "F09", "F20"], "graded": ["F26", "F52", "F30", "F20", "F09", "F32"],
       "other": ["F17", "F03", "F13", "F09", "F20", "F26"]}
t4 = []
for bk, fl in EWF.items():
    it = items(bk)
    for fid in fl + ["FAV"]:
        rng = random.Random(42); ew = []; wo = []; po = []
        for i, (race, rs) in enumerate(it):
            t = terms(race.get("field_size") or len(rs), bool(race.get("is_handicap")))
            if not t: continue
            p = fav(rs, rng) if fid == "FAV" else fpick(race, rs, fid, rng)
            if not p: continue
            sp, pos = p["sp_dec"], p.get("finish_pos")
            w = 5 * (sp - 1) if pos == 1 else -5.0
            pl = 5 * (sp - 1) * t[1] if (pos and pos <= t[0]) else -5.0
            ew.append((i, w + pl)); wo.append((i, back(p))); po.append((i, pl))
        t4.append(dict(bucket=bk, pick=fid, each_way=split_summ(ew, len(it)), win_only=split_summ(wo, len(it)),
                       place_part=split_summ(po, len(it), stake=5.0)))
    print("  ew", bk, flush=True)
OUT["T4_each_way"] = t4

# ---------- T5: pre-declared combined filters ----------
print("T5 combined filters...", flush=True)
TRACK_RULES = {"Hereford": "entryspd_mph", "Haydock Park": "entryspd_mph", "Wetherby": "lgj_lengths"}
def C1(race, rs, rng):
    p = fpick(race, rs, "F17", rng); return [p] if p and 3.0 <= p["sp_dec"] <= 8.0 else []
def C2(race, rs, rng):
    p = iq_pick(race, rs, "lgj_lengths", rng)
    if not p: return []
    pr = E.prior_rows(p, rdate(race)); ds = days_since(pr, rdate(race))
    return [p] if (not poor_jumper(pr)) and ds is not None and 14 <= ds <= 60 else []
def C3(race, rs, rng):
    p = fpick(race, rs, "F17", rng)
    if not p: return []
    pr = E.prior_rows(p, rdate(race)); t, l = race.get("race_class"), (cls(pr[0].get("cl")) if pr else None)
    return [p] if t and l and t > l else []
def C4(race, rs, rng):
    if grade(race) not in ("G1", "G2"): return []
    p = iq_pick(race, rs, "lgj_lengths", rng); return [p] if p else []
def C5(race, rs, rng):
    m = TRACK_RULES.get(race.get("course"))
    if not m: return []
    p = iq_pick(race, rs, m, rng); return [p] if p else []
def C6(race, rs, rng):
    p = fpick(race, rs, "F26", rng); return [p] if p and p["sp_dec"] >= 3.0 else []
RULES = [("C1 hcap ENG: F17 pick, SP 2/1-7/1", C1, ("handicap", "ENG"), True),
         ("C2 hcap: best prior jumping gain + no F/UR last 3 + 14-60 days off", C2, ("handicap", None), True),
         ("C3 hcap: F17 pick dropping in class", C3, ("handicap", None), True),
         ("C4 graded G1/G2: best prior jumping gain", C4, ("graded", None), True),
         ("C5 track rules Hereford/Haydock EntrySpd, Wetherby LGJ (IN-SAMPLE, found on this data)", C5, ("handicap", None), False),
         ("C6 graded: F26 pick at SP 2/1 or bigger", C6, ("graded", None), True)]
t5 = []
for name, fn, (bk, cty), honest in RULES:
    it = items(bk, cty); rng = random.Random(42); tg = []
    for i, (race, rs) in enumerate(it):
        for p in fn(race, rs, rng): tg.append((i, back(p)))
    t5.append(dict(rule=name, pre_declared=honest, races_in_group=len(it), **split_summ(tg, len(it))))
pv = {r["rule"]: r["test"].get("p", 1.0) for r in t5 if r["pre_declared"]}
sig = E.holm_correction(pv)
for r in t5: r["holm_sig_test"] = sig.get(r["rule"])
OUT["T5_filters"] = t5

json.dump(OUT, open(os.path.join(R, "hurdle_data", "_extra_tests.json"), "w", encoding="utf-8"), indent=1)

# ---------- short printout ----------
print("\nT1 composition:", dict(comp))
for cty in ("ENG", "IRE", "ALL"):
    g = [r for r in t1 if r["country"] == cty and r["roi"] is not None]
    if g:
        b = max(g, key=lambda r: r["roi"])
        print("T1 %s: races %d, best ROI %s %.1f%% (test %s), ROI>0 %d/%d, fav %s" % (cty, g[0]["races"], b["formula"], 100 * b["roi"],
              b["test_roi"], sum(r["roi"] > 0 for r in g), len(g), g[0]["market_roi"]))
for r in t2:
    if r["bucket"] == "ALL": print("T2 lay", r["rule"], r["full"].get("n"), r["full"].get("roi"), "test", r["test"].get("roi"))
for r in t5: print("T5", r["rule"][:45], r["full"].get("n"), r["full"].get("roi"), "test", r["test"].get("n"), r["test"].get("roi"), r["test"].get("ci"), r["holm_sig_test"])
print("DONE")
