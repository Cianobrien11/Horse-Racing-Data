"""
hurdle_eval.py — evaluation harness for the 54-formula hurdle framework.

Scores every runner PRE-RACE from component inputs (hurdle_formulas), ranks the
field within each race (RANDOM tie-break, seeded), and computes the full metric
suite per formula × race-group × jurisdiction:

  winner_top1 / top3 / top5   (does the eventual winner rank in top k)
  place_rate_top1             (does our top pick FINISH top-3)
  mrr                         (mean reciprocal rank of the eventual winner)
  roi_sp / roi_ci             (level-stakes ROI backing top pick at today's SP,
                               losing stakes accounted; bootstrap CI)
  brier / logloss             (via Experiment-14 calibrated probs; optional)
  win_wilson / place_wilson   (Wilson 95% CIs)
  edge_vs_baseline            (win_top1 minus field-adjusted random baseline)
  vs_market                   (same races: ROI of backing the SP favourite)
  holm_sig                    (Holm-corrected significance flag across the family)

Discipline (enforced):
  * LEAKAGE-SAFE: components use only prior runs; today's SP is EVALUATION ONLY.
  * Field-adjusted baseline = mean(1/field), NOT flat 10%.
  * Within-race normalization of components (rank or min-max) BEFORE weighting.
  * Chronological train/test split; Holm/Bonferroni across the formula family;
    a FROZEN held-out slice decides — Stages 1-3 are hypothesis generation.

This is the engine; a thin runner (run when the 365-day crawl + enrichment are
done) calls evaluate_all() per group/jurisdiction and writes the comparison
table + Excel.
"""
from __future__ import annotations
import os, json, math, random, datetime as _dt
import hurdle_formulas as HF

_MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}

def _pdate(s):
    import re
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    return _dt.date(int(m.group(3)), _MONTHS[m.group(2).title()], int(m.group(1))) if m else None

def prior_rows(runner, race_date):
    out = []
    for r in (runner.get("form_rows") or []):
        d = _pdate(r.get("date"))
        if d and d < race_date:
            out.append((d, r))
    out.sort(key=lambda t: t[0], reverse=True)
    return [r for _, r in out]

def wilson(k, n, z=1.96):
    if n == 0: return (0.0, 0.0, 0.0)
    p = k/n; den = 1 + z*z/n; c = (p + z*z/(2*n))/den
    h = (z*math.sqrt(p*(1-p)/n + z*z/(4*n*n)))/den
    return (round(p,4), round(max(0,c-h),4), round(min(1,c+h),4))

def _rank_norm(vals):
    """Within-race: map present values to 0..1 by rank (ties share mid-rank).
    None stays None. Higher input -> higher normalized score."""
    present = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(present) < 2:
        return [None]*len(vals)
    order = sorted(present, key=lambda t: t[1])
    out = [None]*len(vals); k = len(order)
    # assign average rank to ties
    i = 0
    while i < k:
        j = i
        while j+1 < k and order[j+1][1] == order[i][1]:
            j += 1
        avg = sum(range(i, j+1))/(j-i+1)
        for t in range(i, j+1):
            out[order[t][0]] = avg/(k-1)
        i = j+1
    return out

def score_race(runners, race, formula_weights, rng):
    """Return (ranked_runners, top_pick). Each runner scored by the weighted sum
    of its within-race rank-normalized components; missing components dropped and
    weights renormalized per runner. Requires >=1 non-null component. Random tie-
    break on the final score."""
    rd = _dt.date.fromisoformat(race["race_id"].split("|")[0])
    # compute raw components used by this formula
    comp_names = list(formula_weights.keys())
    raw = {c: [] for c in comp_names}
    priors = [prior_rows(r, rd) for r in runners]
    for idx, r in enumerate(runners):
        for c in comp_names:
            fn = HF.COMPONENTS.get(c)
            raw[c].append(fn(r, race, priors[idx]) if fn else None)
    norm = {c: _rank_norm(raw[c]) for c in comp_names}
    scored = []
    for idx, r in enumerate(runners):
        num = den = 0.0
        for c in comp_names:
            v = norm[c][idx]
            if v is not None:
                num += formula_weights[c]*v; den += formula_weights[c]
        if den <= 0:
            continue
        scored.append((num/den, r))
    if len(scored) < 2:
        return None, None
    mx = max(s for s, _ in scored)
    tied = [r for s, r in scored if s == mx]
    top = rng.choice(tied)
    # shuffle before the stable sort so ties are NOT left in finishing order (leak)
    rng.shuffle(scored)
    scored.sort(key=lambda t: t[0], reverse=True)
    scored = [(s, r) for s, r in scored if r is top] + [(s, r) for s, r in scored if r is not top]
    return scored, top

def evaluate_formula(races_runners, formula_id, seed=42):
    """races_runners: list of (race_dict, [runner,...]). Returns metric dict."""
    w = HF.FORMULAS[formula_id]
    rng = random.Random(seed)
    n = top1 = top3 = top5 = place1 = 0
    mrr = 0.0; base = 0.0
    roi_pnl = []   # per-bet profit at SP, level 1pt stake on top pick
    for race, runners in races_runners:
        scored, top = score_race(runners, race, w, rng)
        if not scored:
            continue
        n += 1
        field = race.get("field_size") or len(runners)
        base += 1.0/field if field else 0
        # winner's rank among scored
        order = [r for _, r in scored]
        winner_idx = next((i for i, r in enumerate(order) if r.get("finish_pos") == 1), None)
        if winner_idx is not None:
            if winner_idx == 0: top1 += 1
            if winner_idx < 3: top3 += 1
            if winner_idx < 5: top5 += 1
            mrr += 1.0/(winner_idx+1)
        if top.get("finish_pos") and top["finish_pos"] <= 3:
            place1 += 1
        # ROI: back top pick at its SP (today's SP = evaluation only)
        sp = top.get("sp_dec")
        if isinstance(sp, (int, float)) and sp > 1:
            roi_pnl.append((sp-1.0) if top.get("finish_pos") == 1 else -1.0)
    if n == 0:
        return None
    p1, lo1, hi1 = wilson(top1, n)
    pp, plo, phi = wilson(place1, n)
    roi = (sum(roi_pnl)/len(roi_pnl)) if roi_pnl else None
    return {
        "formula": formula_id, "races": n,
        "win_top1": p1, "win_ci": [lo1, hi1],
        "win_top3": round(top3/n,4), "win_top5": round(top5/n,4),
        "place_top1": pp, "place_ci": [plo, phi],
        "mrr": round(mrr/n,4),
        "field_adj_baseline": round(base/n,4),
        "edge_vs_baseline": round(p1-base/n,4),
        "roi_sp": round(roi,4) if roi is not None else None,
        "roi_n_bets": len(roi_pnl),
    }

def bootstrap_roi_ci(races_runners, formula_id, B=2000, seed=7):
    w = HF.FORMULAS[formula_id]; rng = random.Random(seed); pr = random.Random(42)
    pnl = []
    for race, runners in races_runners:
        scored, top = score_race(runners, race, w, pr)
        if not scored: continue
        sp = top.get("sp_dec")
        if isinstance(sp,(int,float)) and sp>1:
            pnl.append((sp-1.0) if top.get("finish_pos")==1 else -1.0)
    if len(pnl) < 20:
        return None
    rois=[]
    for _ in range(B):
        samp=[pnl[rng.randrange(len(pnl))] for _ in range(len(pnl))]
        rois.append(sum(samp)/len(samp))
    rois.sort(); return [round(rois[int(0.025*B)],4), round(rois[int(0.975*B)],4)]

def market_benchmark(races_runners):
    """ROI of backing the SP favourite (lowest sp_dec) on the SAME races."""
    pnl=[]
    for race, runners in races_runners:
        fav=min((r for r in runners if isinstance(r.get("sp_dec"),(int,float)) and r["sp_dec"]>1),
                key=lambda r:r["sp_dec"], default=None)
        if fav is None: continue
        pnl.append((fav["sp_dec"]-1.0) if fav.get("finish_pos")==1 else -1.0)
    return round(sum(pnl)/len(pnl),4) if pnl else None

def holm_correction(pvals: dict, alpha=0.05):
    """Holm-Bonferroni across the formula family. pvals: {formula: p}. Returns
    {formula: significant_bool}."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items); out = {}
    for rank, (fid, p) in enumerate(items):
        thresh = alpha/(m-rank)
        out[fid] = p <= thresh
    return out

def approx_p_from_wilson(k, n, base):
    """Rough one-sided p that win-rate > baseline, normal approx."""
    if n == 0: return 1.0
    p = k/n; se = math.sqrt(max(p*(1-p),1e-9)/n)
    z = (p-base)/se if se>0 else 0.0
    # one-sided upper tail
    return 0.5*math.erfc(z/math.sqrt(2))

def split_group(runners, bucket=None, country=None):
    out = {}
    for r in runners:
        if bucket and r.get("bucket") != bucket: continue
        if country and r.get("country") != country: continue
        out.setdefault(r["race_id"], []).append(r)
    return out

def build_races_runners(all_races, all_runners, bucket=None, country=None):
    byr = split_group(all_runners, bucket, country)
    rid_map = {r["race_id"]: r for r in all_races}
    items = [(rid_map[rid], rs) for rid, rs in byr.items() if rid in rid_map]
    items.sort(key=lambda t: t[0]["race_id"].split("|")[0])  # chronological
    return items

def time_split(items, frac=0.6):
    k = int(len(items)*frac)
    return items[:k], items[k:]
