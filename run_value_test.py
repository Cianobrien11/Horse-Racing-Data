"""Value-betting test. For each formula: turn within-race scores into win probabilities,
calibrated on the EARLIER 60% of races only, then on the LATER 40% back every runner whose
SP is bigger than the model price (p * SP > threshold). EUR10 level stakes at SP.
Two models: (A) formula-only softmax p ~ exp(b*score); (B) market+formula blend
p ~ exp(a*log(p_mkt) + b*score) (Benter-style). Also reports test log-likelihood vs market
(does the formula add information the SP lacks?).
Run: python run_value_test.py  -> hurdle_data/_value_test.json"""
import json, os, math, random

GROUPS = [("handicap", "ENG"), ("handicap", None), ("graded", None)]
FORMS = {"handicap": ["F17", "F03", "F28", "F13", "F09", "F20"],
         "graded": ["F26", "F52", "F30", "F20", "F09", "F32"]}
THRESH = [1.0, 1.1, 1.25, 1.5]

def race_rows(E, HF, items, fid):
    w = HF.FORMULAS[fid]; rng = random.Random(42); out = []
    for race, runners in items:
        rs = [r for r in runners if isinstance(r.get("sp_dec"), (int, float)) and r["sp_dec"] > 1]
        if len(rs) < 3 or not any(r.get("finish_pos") == 1 for r in rs):
            continue
        scored, top = E.score_race(rs, race, w, rng)
        sc = {id(r): s for s, r in (scored or [])}
        inv = [1.0 / r["sp_dec"] for r in rs]; tot = sum(inv)
        out.append([(sc.get(id(r), 0.5), inv[i] / tot, r["sp_dec"], r.get("finish_pos") == 1) for i, r in enumerate(rs)])
    return out

def probs(race, a, b):
    z = [a * math.log(pm) + b * s for s, pm, sp, w in race]
    m = max(z); e = [math.exp(v - m) for v in z]; t = sum(e)
    return [v / t for v in e]

def ll(races, a, b):
    tot = 0.0
    for race in races:
        p = probs(race, a, b)
        tot += math.log(max(1e-12, next(p[i] for i, x in enumerate(race) if x[3])))
    return tot

def fit(races, blend):
    best = None
    for b in [x / 2 for x in range(-4, 21)]:
        for a in ([x / 10 for x in range(5, 16)] if blend else [0.0]):
            v = ll(races, a, b)
            if best is None or v > best[0]:
                best = (v, a, b)
    return best

def bets(races, a, b, th):
    pnl = []
    for race in races:
        p = probs(race, a, b)
        for i, (s, pm, sp, w) in enumerate(race):
            if p[i] * sp > th:
                pnl.append(10 * (sp - 1) if w else -10.0)
    return pnl

def boot(pnl, B=2000):
    if len(pnl) < 20: return None
    rng = random.Random(7); n = len(pnl); r = []
    for _ in range(B):
        r.append(sum(pnl[rng.randrange(n)] for _ in range(n)) / (10 * n) * 100)
    r.sort(); return [round(r[50], 1), round(r[1950], 1)]

def main(HF, E, R):
    c = json.load(open(os.path.join(R, "hurdle_data", "_consolidated_full_clean.json"), encoding="utf-8"))
    import sys
    if "--all" in sys.argv:
        OR_COMPS = {"rating_today", "rating_prior", "rating_trend", "mark_change"}
        clean = [f for f, w in HF.FORMULAS.items() if not (OR_COMPS & set(w))]
        for k in FORMS:
            FORMS[k] = clean
        print("testing all", len(clean), "clean formulas (OR formulas excluded - leak)", flush=True)
    res = []
    for bk, cty in GROUPS:
        items = E.build_races_runners(c["races"], c["runners"], bucket=bk, country=cty)
        k = int(len(items) * 0.6)
        for fid in FORMS[bk]:
            rows = race_rows(E, HF, items, fid)
            k2 = int(len(rows) * 0.6); tr, te = rows[:k2], rows[k2:]
            mkt_ll = ll(te, 1.0, 0.0)
            for model, blend in (("formula_only", False), ("market_blend", True)):
                _, a, b = fit(tr, blend)
                te_ll = ll(te, a, b)
                for th in THRESH:
                    p = bets(te, a, b, th)
                    res.append(dict(bucket=bk, country=cty or "ALL", formula=fid, model=model, a=a, b=b,
                                    threshold=th, test_races=len(te), bets=len(p), wins=sum(1 for x in p if x > 0),
                                    pl=round(sum(p)), roi=round(100 * sum(p) / (10 * len(p)), 1) if p else None,
                                    ci=boot(p), ll_gain_vs_market=round(te_ll - mkt_ll, 2)))
            print(bk, cty or "ALL", fid, "done", flush=True)
    json.dump(res, open(os.path.join(R, "hurdle_data", "_value_test.json"), "w", encoding="utf-8"), indent=1)
    print("DONE", len(res))
    return res

if __name__ == "__main__":
    import hurdle_formulas as HF, hurdle_eval as E
    main(HF, E, os.path.dirname(os.path.abspath(__file__)))
