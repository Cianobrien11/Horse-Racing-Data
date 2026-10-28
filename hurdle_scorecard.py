"""hurdle_scorecard.py - 0-100 hurdle scorecard (ground-aware) + year backtest + Entry-Speed pace test.

Score parts (each ranked WITHIN the race, then weighted):
  jumping gain (prior 3 runs avg LGJ) 25% | recent form 25% | completion 15%
  top speed (prior 3 avg) 15% | ground record on today's going 15% | experience 5%
  Big switch to softer ground than last run (2+ steps, e.g. good -> soft): -10 points.
Win chance = softmax(b * score/10), b fitted on the EARLIER 60% of races only.
Fair odds = 1 / win chance. Only prior information is used (form < race date).
Run: python hurdle_scorecard.py  -> hurdle_data/_scorecard_backtest.json + Hurdle_Scorecard_Backtest.xlsx
"""
import json, re, math, random, os, datetime as dt
from collections import defaultdict

W = {"lgj": 0.25, "form": 0.25, "completion": 0.15, "topspd": 0.15, "ground": 0.15, "exp": 0.05}
SOFT_PEN = 10.0
MO = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
ORD = {"Good": 0, "GtS": 1, "Soft": 2, "Heavy": 3}

def pdate(s):
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    return dt.date(int(m.group(3)), MO[m.group(2).title()], int(m.group(1))) if m else None

def G(g):
    g = (g or "").lower()
    if "heavy" in g: return "Heavy"
    if "good to soft" in g or "good to yielding" in g: return "GtS"
    if "soft" in g or "yield" in g: return "Soft"
    if "firm" in g or "good" in g: return "Good"
    return None

def run_score(f):
    if not f.get("completed"):
        return 0.0 if f.get("pos_token") in ("F", "UR", "BD") else 1.0
    fp, fld = f.get("finish_pos"), f.get("field")
    if fp is None or not fld or fld < 2: return 5.0
    return 1.5 + 8.5 * (fld - fp) / (fld - 1)

def build_hist(runners):
    h = defaultdict(list)
    for x in runners:
        iq = x.get("raceiq_jumps") or {}
        if iq: h[x["horse"].lower()].append((x["date"], iq))
    for k in h: h[k].sort(key=lambda t: t[0])
    return h

def prior_iq(hist, horse, d, m):
    v = [iq[m] for dd, iq in hist.get(horse.lower(), []) if dd < d and iq.get(m) is not None][-3:]
    return sum(v) / len(v) if v else None

def features(x, race, hist):
    d = dt.date.fromisoformat(race["date"]); tg = G(race.get("going"))
    pr = []
    for f in x.get("form_rows") or []:
        fd = pdate(f.get("date"))
        if fd and fd < d and f.get("type") in ("H", "C"): pr.append((fd, f))
    pr.sort(key=lambda t: t[0], reverse=True); pr = [f for _, f in pr]
    h = [f for f in pr if f.get("type") == "H"]
    out = {}
    if pr:
        w = [0.40, 0.25, 0.15, 0.12, 0.08]; j = pr[:5]
        out["form"] = sum(w[i] * run_score(f) for i, f in enumerate(j)) / sum(w[:len(j)])
    if h:
        out["completion"] = sum(1 for f in h if f.get("completed")) / len(h)
    out["exp"] = min(10, len(h))
    for k, m in (("lgj", "lgj_lengths"), ("topspd", "topspd_mph")):
        v = prior_iq(hist, x["horse"], race["date"], m)
        if v is not None: out[k] = v
    soft = False
    if tg:
        same = [f for f in pr if G(f.get("going")) == tg]
        if same:
            out["ground"] = sum(1 for f in same if f.get("finish_pos") and f["finish_pos"] <= 3) / len(same)
        last = G(pr[0].get("going")) if pr else None
        soft = bool(last) and ORD[tg] - ORD[last] >= 2
    out["_soft_switch"] = soft
    out["_proven"] = tg is not None and len([f for f in pr if G(f.get("going")) == tg]) >= 2
    return out

def rank_norm(vals):
    pres = sorted([(v, i) for i, v in enumerate(vals) if v is not None])
    out = [None] * len(vals)
    if len(pres) < 2: return out
    k = len(pres); i = 0
    while i < k:
        j = i
        while j + 1 < k and pres[j + 1][0] == pres[i][0]: j += 1
        for t in range(i, j + 1): out[pres[t][1]] = ((i + j) / 2) / (k - 1)
        i = j + 1
    return out

def score_field(race, runners, hist, weights=W, soft_pen=SOFT_PEN):
    fs = [features(x, race, hist) for x in runners]
    norm = {c: rank_norm([f.get(c) for f in fs]) for c in weights}
    scores = []
    for i, f in enumerate(fs):
        num = den = 0.0
        for c, w in weights.items():
            if w and norm[c][i] is not None: num += w * norm[c][i]; den += w
        s = 100 * num / den if den else 50.0
        s = 50 + (s - 50) * min(1.0, den / 0.6)          # shrink when evidence is thin
        if f["_soft_switch"]: s -= soft_pen
        scores.append(round(s, 1))
    return scores, fs

def probs(scores, b):
    z = [b * s / 10 for s in scores]; m = max(z); e = [math.exp(v - m) for v in z]; t = sum(e)
    return [v / t for v in e]

def backtest(R):
    c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
    races = {r["race_id"]: r for r in c["races"]}; hist = build_hist(c["runners"])
    byr = defaultdict(list)
    for x in c["runners"]: byr[x["race_id"]].append(x)
    items = []
    for rid in sorted(byr):
        r = races.get(rid)
        if not r or r.get("bucket") not in ("handicap", "graded", "other"): continue
        rs = [x for x in byr[rid] if isinstance(x.get("sp_dec"), (int, float)) and x["sp_dec"] > 1]
        if len(rs) < 3 or not any(x.get("finish_pos") == 1 for x in rs): continue
        items.append((r, rs))
    variants = {"full": (W, SOFT_PEN), "no_ground": (dict(W, ground=0.0), 0.0)}
    scored = {v: [] for v in variants}
    for r, rs in items:
        for v, (w, pen) in variants.items():
            s, fs = score_field(r, rs, hist, w, pen)
            scored[v].append((r, rs, s, fs))
    k = int(0.6 * len(items)); out = {"races": len(items), "train": k, "test": len(items) - k}
    def ll(rows, b):
        t = 0.0
        for r, rs, s, fs in rows:
            p = probs(s, b); t += math.log(max(1e-12, p[[x.get("finish_pos") for x in rs].index(1)]))
        return t
    for v in variants:
        tr = scored[v][:k]; b = max([x / 4 for x in range(1, 25)], key=lambda b: ll(tr, b)); out[v + "_b"] = b
    b = out["full_b"]; rng = random.Random(42)
    res = defaultdict(lambda: defaultdict(float)); calib = defaultdict(lambda: [0, 0.0, 0]); cards = []
    for idx, ((r, rs, s, fs), (_, _, s2, _)) in enumerate(zip(scored["full"], scored["no_ground"])):
        part = "train" if idx < k else "test"; p = probs(s, b)
        inv = [1 / x["sp_dec"] for x in rs]; ti = sum(inv); pm = [v / ti for v in inv]
        win = [x.get("finish_pos") == 1 for x in rs]; wi = win.index(True)
        mx = max(s); top = rng.choice([i for i in range(len(rs)) if s[i] == mx])
        mx2 = max(s2); top2 = rng.choice([i for i in range(len(rs)) if s2[i] == mx2])
        fav = min(range(len(rs)), key=lambda i: (rs[i]["sp_dec"], rng.random()))
        order = sorted(range(len(rs)), key=lambda i: (-s[i], rng.random()))
        for g in (part, part + "|" + r["bucket"]):
            a = res[g]; a["n"] += 1; a["base"] += 1 / len(rs)
            a["top1"] += win[top]; a["top3"] += wi in order[:3]; a["roi"] += (rs[top]["sp_dec"] - 1) if win[top] else -1
            a["top1_noground"] += win[top2]; a["roi_noground"] += (rs[top2]["sp_dec"] - 1) if win[top2] else -1
            a["fav"] += win[fav]; a["fav_roi"] += (rs[fav]["sp_dec"] - 1) if win[fav] else -1
            a["ll_model"] += math.log(max(1e-12, p[wi])); a["ll_mkt"] += math.log(pm[wi])
            a["brier_model"] += sum((p[i] - win[i]) ** 2 for i in range(len(rs)))
            a["brier_mkt"] += sum((pm[i] - win[i]) ** 2 for i in range(len(rs)))
            for i in range(len(rs)):
                if p[i] * rs[i]["sp_dec"] > 1.2:
                    a["value_bets"] += 1; a["value_pl"] += (rs[i]["sp_dec"] - 1) if win[i] else -1
            for i in range(len(rs)):
                if fs[i]["_soft_switch"]:
                    a["soft_n"] += 1; a["soft_w"] += win[i]
                if fs[i]["_proven"] and fs[i].get("ground", 0) >= 0.5:
                    a["goodground_n"] += 1; a["goodground_w"] += win[i]
        if part == "test":
            for i in range(len(rs)):
                bn = 0 if p[i] < .05 else 1 if p[i] < .10 else 2 if p[i] < .20 else 3 if p[i] < .35 else 4
                cb = calib[bn]; cb[0] += 1; cb[1] += p[i]; cb[2] += win[i]
            for i in order:
                cards.append([r["date"], r["course"], r.get("off_time"), r["bucket"], r.get("going"), rs[i]["horse"], s[i],
                              round(100 * p[i], 1), round(1 / p[i], 1), rs[i]["sp_dec"], rs[i].get("finish_pos"),
                              "softer-ground warning" if fs[i]["_soft_switch"] else ""])
    summ = {}
    for g, a in res.items():
        n = a["n"]
        summ[g] = dict(races=int(n), base=round(100 * a["base"] / n, 1), top1=round(100 * a["top1"] / n, 1),
                       top3=round(100 * a["top3"] / n, 1), roi=round(100 * a["roi"] / n, 1),
                       top1_noground=round(100 * a["top1_noground"] / n, 1), roi_noground=round(100 * a["roi_noground"] / n, 1),
                       fav=round(100 * a["fav"] / n, 1), fav_roi=round(100 * a["fav_roi"] / n, 1),
                       ll_gain_vs_market=round(a["ll_model"] - a["ll_mkt"], 1),
                       brier_model=round(a["brier_model"] / n, 4), brier_mkt=round(a["brier_mkt"] / n, 4),
                       value_bets=int(a["value_bets"]), value_roi=round(100 * a["value_pl"] / a["value_bets"], 1) if a["value_bets"] else None,
                       soft_switch_win=round(100 * a["soft_w"] / a["soft_n"], 1) if a["soft_n"] else None,
                       proven_ground_win=round(100 * a["goodground_w"] / a["goodground_n"], 1) if a["goodground_n"] else None)
    labels = ["<5%", "5-10%", "10-20%", "20-35%", "35%+"]
    out["summary"] = summ
    out["calibration_test"] = [dict(band=labels[k2], runners=v[0], predicted=round(100 * v[1] / v[0], 1), actual=round(100 * v[2] / v[0], 1))
                               for k2, v in sorted(calib.items())]
    json.dump(out, open(os.path.join(R, "hurdle_data", "_scorecard_backtest.json"), "w", encoding="utf-8"), indent=1)
    try:
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Summary"
        cols = ["races", "base", "top1", "top3", "roi", "top1_noground", "roi_noground", "fav", "fav_roi", "ll_gain_vs_market",
                "brier_model", "brier_mkt", "value_bets", "value_roi", "soft_switch_win", "proven_ground_win"]
        ws.append(["group"] + cols)
        for g in sorted(summ): ws.append([g] + [summ[g][c] for c in cols])
        w2 = wb.create_sheet("Calibration (test)"); w2.append(["band", "runners", "predicted win %", "actual win %"])
        for x in out["calibration_test"]: w2.append([x["band"], x["runners"], x["predicted"], x["actual"]])
        w3 = wb.create_sheet("Scorecards (test races)")
        w3.append(["date", "course", "time", "bucket", "going", "horse", "score", "win %", "fair odds", "SP", "finish", "flag"])
        for row in cards: w3.append(row)
        wb.save(os.path.join(R, "Hurdle_Scorecard_Backtest.xlsx"))
    except Exception as e:
        print("excel skipped:", e)
    return out, items, hist

def pace_test(items, hist):
    """Pre-race pace guide from each runner's PRIOR average Entry Speed (fast into the hurdles = races prominently)."""
    res = defaultdict(lambda: [0, 0, 0.0, 0.0]); fm = []
    rng = random.Random(5)
    for r, rs in items:
        v = [prior_iq(hist, x["horse"], r["date"], "entryspd_mph") for x in rs]
        have = [(e, i) for i, e in enumerate(v) if e is not None]
        if len(have) < max(4, 0.6 * len(rs)): continue
        fm.append(sum(e for e, _ in have) / len(have))
    lo, hi = sorted(fm)[len(fm) // 3], sorted(fm)[2 * len(fm) // 3]
    for r, rs in items:
        v = [prior_iq(hist, x["horse"], r["date"], "entryspd_mph") for x in rs]
        have = sorted([(e, i) for i, e in enumerate(v) if e is not None], reverse=True)
        if len(have) < max(4, 0.6 * len(rs)): continue
        mean = sum(e for e, _ in have) / len(have)
        pace = "fast-pace field" if mean >= hi else "slow-pace field" if mean <= lo else "medium-pace field"
        gap = have[0][0] - have[1][0]
        lead = "lone speed (0.5+ mph clear)" if gap >= 0.5 else "contested lead"
        tags = [(("front-runner", lead), have[0][1]), (("front-runner", pace), have[0][1]), (("hold-up", pace), have[-1][1])]
        for i in range(len(rs)):
            tags.append((("all runners", pace), i))
        for key, i in tags:
            for g in (key, (r["bucket"],) + key):
                a = res[g]; w = rs[i].get("finish_pos") == 1
                a[0] += 1; a[1] += w; a[2] += (10 * (rs[i]["sp_dec"] - 1) if w else -10); a[3] += 1 / len(rs)
    return {" | ".join(k): dict(n=a[0], win=round(100 * a[1] / a[0], 1), base=round(100 * a[3] / a[0], 1), roi=round(100 * a[2] / (10 * a[0]), 1))
            for k, a in res.items() if a[0] >= 30}

if __name__ == "__main__":
    R = os.getcwd()
    out, items, hist = backtest(R)
    pt = pace_test(items, hist)
    json.dump(pt, open(os.path.join(R, "hurdle_data", "_pace_test.json"), "w", encoding="utf-8"), indent=1)
    print(json.dumps(out["summary"].get("test"), indent=1)); print("DONE")
