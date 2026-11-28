"""backtest_new_measures.py - tests True ability, form strength and the handicap labels on the 2025-26 hurdle
season against SP, leakage-safe: every figure is built only from runs dated BEFORE the race.

Data
  hurdle_data/hurdles_*.json         races + runners (finish_pos, SP, race-day form_rows with OR)
  hurdle_data/sectionals/*.json      per-runner final gap in SECONDS -> beaten lengths (1 length ~ 0.2 s)
Measures (same definitions as handicap_assess.py)
  true ability  - wavg(50/30/20) of last-3 same-code figures (mark +/- lengths x lb/length) minus today's OR,
                  then relative to the field median (field-relative advantage)
  form strength - winners/placed since among the first 4 home of the horse's LAST race, x closeness credit
  labels        - Potentially well handicapped / Slightly well treated / Fairly / Needs to improve
Metric for each group: runners, winners, actual vs expected winners (A/E; expected = SP chance with the
book margin removed), ROI at SP (EUR10 level), and the same split earlier/later half (date order).
"""
import json, glob, os, re, math, datetime as dt
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in dir() else r"C:\Users\cianob\Horse-Racing-Data"
HD = os.path.join(HERE, "hurdle_data")
SEC_PER_LENGTH = 0.2


def iso(d):
    try: return dt.datetime.strptime(d, "%d %b %Y").date().isoformat()
    except Exception: return d


def furl(d):
    m = re.findall(r"(\d+)\s*([mfy])", str(d or "").lower())
    return sum(int(v) * {"m": 8, "f": 1, "y": 1 / 220}[u] for v, u in m) if m else None


def lpl(f):
    return 2.0 if not f or f <= 17 else 1.75 if f <= 21 else 1.5 if f <= 25 else 1.25


def nk(s): return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def load():
    races, runners = {}, defaultdict(list)
    for f in sorted(glob.glob(os.path.join(HD, "hurdles_*.json"))):
        try: d = json.load(open(f, encoding="utf-8"))
        except Exception: continue
        for r in d.get("races", []):
            if r.get("country") in ("ENG", "IRE") or r.get("country") is None and r.get("course"):
                races[r["race_id"]] = r
        for h in d.get("runners", []): runners[h["race_id"]].append(h)
    gaps = {}
    for f in sorted(glob.glob(os.path.join(HD, "sectionals", "*.json"))):
        try: d = json.load(open(f, encoding="utf-8"))
        except Exception: continue
        for rid, v in d.items():
            if not isinstance(v, dict) or not v.get("runners"): continue
            for x in v["runners"]:
                g = [a for a in (x.get("gap_at") or []) if a is not None]
                if g: gaps[(rid, nk(x.get("name")))] = g[-1] / SEC_PER_LENGTH
    return races, runners, gaps


def build():
    races, runners, gaps = load()
    # every run we know: horse -> list of (date, race_id, OR carried, finish, lengths beaten, dist)
    hist = defaultdict(list)
    for rid, rs in runners.items():
        r = races.get(rid)
        if not r or r.get("is_handicap") is False and r.get("bucket") != "handicap": pass
        for h in rs:
            rows = h.get("form_rows") or []
            orv = next((fr.get("or") for fr in rows if iso(fr.get("date")) == h["date"] and fr.get("or")), None)
            hist[nk(h["horse"])].append(dict(date=h["date"], rid=rid, or_=orv, fp=h.get("finish_pos"),
                                             bl=gaps.get((rid, nk(h["horse"]))), dist=(r or {}).get("distance"), sp=h.get("sp_dec")))
    for k in hist: hist[k].sort(key=lambda x: x["date"], reverse=True)
    by_race_fin = {rid: sorted([h for h in rs if h.get("finish_pos")], key=lambda h: h["finish_pos"]) for rid, rs in runners.items()}
    rows = []
    for rid, rs in runners.items():
        r = races.get(rid)
        if not r or r.get("bucket") != "handicap" or (r.get("country") not in ("ENG", "IRE")): continue
        priced = [h for h in rs if isinstance(h.get("sp_dec"), (int, float)) and h["sp_dec"] > 1]
        if len(priced) < 4 or not any(h.get("finish_pos") == 1 for h in rs): continue
        book = sum(1 / h["sp_dec"] for h in priced)
        date = r["date"]
        recs = []
        for h in priced:
            rows_ = h.get("form_rows") or []
            od = next((fr.get("or") for fr in rows_ if iso(fr.get("date")) == date and fr.get("or")), None)
            prev = [x for x in hist[nk(h["horse"])] if x["date"] < date]
            figs = []
            for x in prev[:6]:
                if not x["or_"] or not x["fp"]: continue
                if x["fp"] == 1: figs.append(x["or_"] + 0.0)
                elif x["bl"] is not None: figs.append(x["or_"] - min(x["bl"], 20) * lpl(furl(x["dist"])))
            adv = None
            if od and len(figs) >= 2:
                l3 = figs[:3]; w = [0.5, 0.3, 0.2][:len(l3)]
                adv = sum(a * b for a, b in zip(w, l3)) / sum(w) - od
            # form strength of the LAST race (leakage-safe: only results before `date`)
            fs = None
            if prev:
                lr = prev[0]; fin = by_race_fin.get(lr["rid"], [])
                me = lr["fp"]; bl = lr["bl"] if me and me != 1 else 0.0
                close = 1.0 if me == 1 else (1.0 if (bl or 99) <= 1 else 0.8 if (bl or 99) <= 3 else 0.5 if (bl or 99) <= 6 else 0.2) if me else 0.3
                oth = [o for o in fin if nk(o["horse"]) != nk(h["horse"])][:4]
                w_ = p_ = n_ = 0
                for o in oth:
                    since = [x for x in hist[nk(o["horse"])] if lr["date"] < x["date"] < date]
                    n_ += len(since); w_ += sum(1 for x in since if x["fp"] == 1); p_ += sum(1 for x in since if x["fp"] and x["fp"] <= 3)
                fs = dict(score=(w_ + 0.35 * max(0, p_ - w_)) * close, wins=w_, runs=n_, close=close)
            recs.append(dict(h=h, od=od, adv=adv, fs=fs, p=(1 / h["sp_dec"]) / book, won=h.get("finish_pos") == 1))
        advs = sorted(x["adv"] for x in recs if x["adv"] is not None)
        med = advs[len(advs) // 2] if advs else None
        for x in recs:
            fa = (x["adv"] - med) if (x["adv"] is not None and med is not None) else None
            lab = None if fa is None else ("Potentially well handicapped" if fa >= 4 else "Slightly well treated" if fa >= 1.5 else
                                            "Fairly handicapped" if fa > -3 else "Needs to improve on recent form")
            f = x["fs"]
            fl = None if not f else ("Strong" if f["score"] >= 1.5 else "Useful" if f["score"] >= 0.7 else "Weak" if f["runs"] >= 3 else "Unproven")
            rows.append(dict(date=date, rid=rid, sp=x["h"]["sp_dec"], p=x["p"], won=x["won"], fa=fa, lab=lab, fs=fl,
                             fs2=(f["wins"] > 0) if f else None, close_franked=(f and f["wins"] > 0 and f["close"] >= 0.8)))
    return rows


def wilson(k, n, z=1.96):
    if not n: return (None, None)
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n); h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round(100 * (c - h) / d, 1), round(100 * (c + h) / d, 1)


def summ(xs):
    n = len(xs)
    if not n: return None
    w = sum(x["won"] for x in xs); e = sum(x["p"] for x in xs); pl = sum(10 * (x["sp"] - 1) if x["won"] else -10 for x in xs)
    return dict(n=n, wins=w, win=round(100 * w / n, 1), exp=round(100 * e / n, 1), ae=round(w / e, 2) if e else None,
                roi=round(100 * pl / (10 * n), 1), ci=wilson(w, n))


def report(rows):
    rows.sort(key=lambda x: x["date"]); half = rows[len(rows) // 2]["date"] if rows else None
    out = dict(n_runners=len(rows), n_races=len({x["rid"] for x in rows}), split=half, groups=[])
    tests = [("All handicap runners", lambda x: True)]
    for lab in ("Potentially well handicapped", "Slightly well treated", "Fairly handicapped", "Needs to improve on recent form"):
        tests.append((f"True ability: {lab}", lambda x, l=lab: x["lab"] == l))
    tests += [("True ability: not enough rated runs", lambda x: x["lab"] is None),
              ("Field-relative advantage +6 lb or more", lambda x: x["fa"] is not None and x["fa"] >= 6),
              ("Field-relative advantage +4 and SP 8/1 or shorter", lambda x: x["fa"] is not None and x["fa"] >= 4 and x["sp"] <= 9)]
    for lab in ("Strong", "Useful", "Weak", "Unproven"):
        tests.append((f"Form strength (last race): {lab}", lambda x, l=lab: x["fs"] == l))
    tests += [("Last race franked (any winner since)", lambda x: x["fs2"] is True),
              ("Last race franked AND finished within 3 l", lambda x: bool(x["close_franked"])),
              ("Potentially well handicapped AND form Strong/Useful", lambda x: x["lab"] == "Potentially well handicapped" and x["fs"] in ("Strong", "Useful"))]
    for name, f in tests:
        xs = [x for x in rows if f(x)]
        a, b = [x for x in xs if x["date"] < half], [x for x in xs if x["date"] >= half]
        s, s1, s2 = summ(xs), summ(a), summ(b)
        if s: out["groups"].append(dict(test=name, all=s, early=s1, late=s2,
                                        holds=bool(s1 and s2 and (s1["ae"] or 0) > 1.05 and (s2["ae"] or 0) > 1.05 and s1["n"] >= 100 and s2["n"] >= 100)))
    return out



# ---------------------------------------------------------------- race-anchored figures (28 Nov 2026)
def anchored_figures(races, runners, gaps):
    """Per (race_id, horse): a race-anchored performance figure.
    1. assume the typical finisher ran to its mark: anchor = median over finishers (beaten <= 10 l) of
       (OR + beaten lengths x lb/length)  -> the winner's figure
    2. each runner = anchor - its beaten lengths x lb/length
    3. weight adjustment: lb carried vs what its OR implied (top weight - (top OR - OR)); carrying less than
       its mark implied (claim / long handicap) means it ran to LESS than the raw margin suggests, and vice versa."""
    out = {}
    for rid, rs in runners.items():
        r = races.get(rid) or {}
        f = furl(r.get("distance")); L = lpl(f); rows = []
        for h in rs:
            fr_ = h.get("form_rows") or []
            orv = next((x.get("or") for x in fr_ if iso(x.get("date")) == h["date"] and x.get("or")), None)
            bl = 0.0 if h.get("finish_pos") == 1 else gaps.get((rid, nk(h["horse"])))
            rows.append(dict(k=nk(h["horse"]), or_=orv, bl=bl, fp=h.get("finish_pos"), w=h.get("weight_lbs")))
        known = [x for x in rows if x["or_"] and x["fp"] and x["bl"] is not None and x["bl"] <= 10]
        if len(known) < 3: continue
        rated = [x for x in rows if x["or_"] and x["w"]]
        top = max(rated, key=lambda x: x["or_"]) if rated else None
        def wadj(x):
            if not top or not x["w"] or not x["or_"]: return 0.0
            implied = top["w"] - (top["or_"] - x["or_"])
            return x["w"] - implied          # carried more than implied -> ran better than margin says
        vals = sorted(x["or_"] + x["bl"] * L - wadj(x) for x in known)
        anchor = vals[len(vals) // 2]
        for x in rows:
            if x["fp"] and x["bl"] is not None:
                out[(rid, x["k"])] = round(anchor - min(x["bl"], 20) * L + wadj(x), 1)
    return out


def build_anchored():
    """Same tests as build(), but performance figures come from anchored_figures()."""
    races, runners, gaps = load()
    anc = anchored_figures(races, runners, gaps)
    hist = defaultdict(list)
    for rid, rs in runners.items():
        for h in rs:
            hist[nk(h["horse"])].append(dict(date=h["date"], rid=rid, fig=anc.get((rid, nk(h["horse"]))), fp=h.get("finish_pos")))
    for k in hist: hist[k].sort(key=lambda x: x["date"], reverse=True)
    rows = []
    for rid, rs in runners.items():
        r = races.get(rid)
        if not r or r.get("bucket") != "handicap" or r.get("country") not in ("ENG", "IRE"): continue
        priced = [h for h in rs if isinstance(h.get("sp_dec"), (int, float)) and h["sp_dec"] > 1]
        if len(priced) < 4 or not any(h.get("finish_pos") == 1 for h in rs): continue
        book = sum(1 / h["sp_dec"] for h in priced); date = r["date"]; recs = []
        for h in priced:
            od = next((fr.get("or") for fr in (h.get("form_rows") or []) if iso(fr.get("date")) == date and fr.get("or")), None)
            figs = [x["fig"] for x in hist[nk(h["horse"])] if x["date"] < date and x["fig"] is not None][:3]
            adv = None
            if od and len(figs) >= 2:
                w = [0.5, 0.3, 0.2][:len(figs)]; adv = sum(a * b for a, b in zip(w, figs)) / sum(w) - od
            recs.append(dict(h=h, adv=adv, p=(1 / h["sp_dec"]) / book, won=h.get("finish_pos") == 1))
        advs = sorted(x["adv"] for x in recs if x["adv"] is not None); med = advs[len(advs) // 2] if advs else None
        for x in recs:
            raw = x["adv"]; fa = (raw - med) if (raw is not None and med is not None) else None
            lab = None if raw is None else ("Potentially well handicapped" if raw >= 4 else "Slightly well treated" if raw >= 1.5 else
                                             "Fairly handicapped" if raw > -3 else "Needs to improve on recent form")
            rows.append(dict(date=date, rid=rid, sp=x["h"]["sp_dec"], p=x["p"], won=x["won"], raw=raw, fa=fa, lab=lab))
    return rows, len(anc)


def report_anchored(rows):
    rows.sort(key=lambda x: x["date"]); half = rows[len(rows) // 2]["date"] if rows else None
    out = []
    tests = [("Anchored: all with figures", lambda x: x["raw"] is not None)]
    for lab in ("Potentially well handicapped", "Slightly well treated", "Fairly handicapped", "Needs to improve on recent form"):
        tests.append((f"Anchored (vs own mark): {lab}", lambda x, l=lab: x["lab"] == l))
    tests += [("Anchored: +4 lb or more vs own mark", lambda x: x["raw"] is not None and x["raw"] >= 4),
              ("Anchored: +8 lb or more vs own mark", lambda x: x["raw"] is not None and x["raw"] >= 8),
              ("Anchored: -6 lb or worse vs own mark", lambda x: x["raw"] is not None and x["raw"] <= -6),
              ("Anchored: best in field (field-relative +4)", lambda x: x["fa"] is not None and x["fa"] >= 4)]
    for name, f in tests:
        xs = [x for x in rows if f(x)]
        a, b = [x for x in xs if x["date"] < half], [x for x in xs if x["date"] >= half]
        s, s1, s2 = summ(xs), summ(a), summ(b)
        if s: out.append(dict(test=name, all=s, early=s1, late=s2,
                              holds=bool(s1 and s2 and (s1["ae"] or 0) > 1.05 and (s2["ae"] or 0) > 1.05 and s1["n"] >= 100 and s2["n"] >= 100)))
    return out


if __name__ == "__main__":
    rows = build(); rep = report(rows)
    arows, n_anc = build_anchored(); rep["anchored"] = report_anchored(arows); rep["n_anchored_figs"] = n_anc
    json.dump(rep, open(os.path.join(HERE, "hurdle_data", "_new_measures_backtest.json"), "w"), indent=1)
    json.dump(rep, open(os.path.join(HERE, "backtest_new_measures.json"), "w"), indent=1)
    print(f"{rep['n_races']} handicap hurdles, {rep['n_runners']} runners, split at {rep['split']}")
    for g in rep["groups"]:
        a, e, l = g["all"], g["early"] or {}, g["late"] or {}
        print(f"{g['test'][:55]:55s} n={a['n']:5d} win={a['win']:5.1f}% exp={a['exp']:5.1f}% A/E={a['ae']} ROI={a['roi']:+6.1f}% | "
              f"early A/E={e.get('ae')} ROI={e.get('roi')} | late A/E={l.get('ae')} ROI={l.get('roi')} {'HOLDS' if g['holds'] else ''}")
