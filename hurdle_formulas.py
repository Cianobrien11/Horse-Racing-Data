"""
hurdle_formulas.py — component-score library + 54-formula specs for the hurdle
formula-testing framework (see HURDLE_FORMULA_FRAMEWORK.md).

ARCHITECTURE
  * COMPONENT scores: functions component_*(runner, race, prior_rows) -> float in
    0..10 (higher = better), or None when a horse has insufficient prior evidence
    (a real state — NOT zero). All use ONLY prior runs (leakage-safe); within-race
    components are rank-normalized by the harness, not here.
  * The 54 FORMULAS are declarative specs: {id: {weights: {component: w}}}. The
    harness builds each runner's component vector once per race, min-max/rank
    normalizes within the race, then takes the weighted sum per formula.

This module computes the RAW per-horse component inputs; the harness
(hurdle_eval.py) does within-race normalization, weighting, ranking, random
tie-breaks, metrics, CIs and ablation. Keeping raw-vs-normalized separate lets us
test both (prior finding: raw absolute figures underperform ranks).

Leakage rules enforced here:
  * prior_rows passed in are already filtered to date < race date by the harness.
  * today's SP and today's raceiq_jumps are NEVER read here.
"""
from __future__ import annotations
import re, datetime as _dt

# ---- small parsing helpers -------------------------------------------------
def furlongs(dist):
    if not dist:
        return None
    f = 0.0
    for pat, mult in ((r"(\d+)m", 8.0), (r"(\d+)f", 1.0), (r"(\d+)y", 1 / 220.0)):
        mm = re.search(pat, str(dist))
        if mm:
            f += float(mm.group(1)) * mult
    return f or None

def going_group(g):
    if not g:
        return None
    g = g.lower()
    if "heavy" in g or "soft" in g or "yield" in g: return "soft"
    if "firm" in g: return "firm"
    if "good" in g: return "good"
    if "standard" in g or "slow" in g or "fast" in g: return "aw"
    return g

def _run_score(row):
    """0-10 score for one past run: finishing position relative to field +
    completion. Non-completion scored low but NOT zero-by-default; F/UR worst."""
    if not row.get("completed"):
        tok = row.get("pos_token")
        if tok in ("F", "UR", "BD"):
            return 0.0
        if tok in ("PU", "RO", "REF", "CO", "SU"):
            return 1.0
        return 1.0
    fp = row.get("finish_pos"); fld = row.get("field")
    if fp is None or not fld or fld < 2:
        return 5.0
    # 1st -> 10, last -> ~1.5; linear in (field - position)/(field - 1)
    return round(1.5 + 8.5 * (fld - fp) / (fld - 1), 2)

NC_SEV = {"F":1.0,"UR":0.9,"BD":0.5,"PU":0.7,"RO":0.6,"CO":0.3,"REF":0.8,"SU":0.5}


# ---- COMPONENT scores (raw, 0-10 where bounded; None if no evidence) --------
def component_form(runner, race, prior):
    """F — recent form over last 5 hurdle+chase runs, recency-weighted."""
    j = [r for r in prior if r["type"] in ("H", "C")][:5]
    if not j:
        return None
    w = [0.40, 0.25, 0.15, 0.12, 0.08]
    num = den = 0.0
    for i, r in enumerate(j):
        num += w[i] * _run_score(r); den += w[i]
    return round(num / den, 3) if den else None

def component_consistency(runner, race, prior):
    j = [r for r in prior if r["type"] in ("H", "C")][:5]
    if len(j) < 2:
        return None
    scores = [_run_score(r) for r in j]
    mean = sum(scores) / len(scores)
    var = sum((s - mean) ** 2 for s in scores) / len(scores)
    # lower variance -> higher consistency; map sd(0..~4) to 10..0
    return round(max(0.0, 10.0 - (var ** 0.5) * 2.0), 3)

def component_improvement(runner, race, prior):
    """Trend in run score across last up-to-5 (positive slope = improving)."""
    j = [r for r in prior if r["type"] in ("H", "C")][:5]
    if len(j) < 3:
        return None
    s = [_run_score(r) for r in j][::-1]  # oldest..newest
    n = len(s); xs = list(range(n)); mx = sum(xs)/n; my = sum(s)/n
    denom = sum((x-mx)**2 for x in xs) or 1
    slope = sum((xs[i]-mx)*(s[i]-my) for i in range(n))/denom
    return round(max(0.0, min(10.0, 5.0 + slope * 2.0)), 3)

def component_rating_today(runner, race, prior):
    """R-today — today's OR as ability context. For handicaps this is ability
    for handicap purposes (NOT 'well handicapped'); harness rank-normalizes it."""
    return runner.get("or_today")

def component_rating_prior(runner, race, prior):
    ors = [r["or"] for r in prior if isinstance(r.get("or"), int)][:3]
    return (sum(ors)/len(ors)) if ors else None

def component_rating_trend(runner, race, prior):
    ors = [r["or"] for r in prior if isinstance(r.get("or"), int)]
    if len(ors) < 2:
        return None
    return ors[0] - ors[min(2, len(ors)-1)]   # recent minus older

def component_mark_change(runner, race, prior):
    ot = runner.get("or_today"); ors = [r["or"] for r in prior if isinstance(r.get("or"), int)]
    return (ot - ors[0]) if (ot is not None and ors) else None

def component_jumping(runner, race, prior):
    """J — recency-weighted reliability from prior jumps runs (0-100 -> 0-10)."""
    j = [r for r in prior if r["type"] in ("H", "C")]
    if not j:
        return None
    score = 100.0
    for i, r in enumerate(j[:5]):
        sev = NC_SEV.get(r["pos_token"])
        if sev:
            score -= 22.0 * sev * ((5 - i) / 5.0)
    return round(max(0.0, score) / 10.0, 3)

def component_completion(runner, race, prior):
    h = [r for r in prior if r["type"] == "H"]
    if not h:
        return None
    return round(10.0 * sum(1 for r in h if r["completed"]) / len(h), 3)

def component_experience(runner, race, prior):
    h = [r for r in prior if r["type"] == "H"]
    # 0..10 saturating at ~10 hurdle starts
    return round(min(10.0, len(h)), 3)

def _cond_record(prior, race, dim):
    tf = furlongs(race.get("distance")); tg = going_group(race.get("going"))
    tc = (race.get("course") or "").strip().lower()[:3]
    def place_rate(sub):
        if not sub: return None
        return 10.0 * sum(1 for r in sub if r["finish_pos"] and r["finish_pos"] <= 3) / len(sub)
    if dim == "course":
        sub = [r for r in prior if (r.get("course") or "").strip().lower()[:3] == tc and tc]
    elif dim == "distance":
        sub = [r for r in prior if tf and furlongs(r.get("dist")) and abs(furlongs(r["dist"]) - tf) <= 1.0]
    elif dim == "going":
        sub = [r for r in prior if tg and going_group(r.get("going")) == tg]
    else:
        sub = []
    return place_rate(sub)

def component_course(runner, race, prior):   return _cond_record(prior, race, "course")
def component_distance(runner, race, prior): return _cond_record(prior, race, "distance")
def component_going(runner, race, prior):    return _cond_record(prior, race, "going")

def component_suitability(runner, race, prior):
    parts = [(_cond_record(prior, race, "going"), 0.35),
             (_cond_record(prior, race, "distance"), 0.30),
             (_cond_record(prior, race, "course"), 0.25)]
    vals = [(v, w) for v, w in parts if v is not None]
    if not vals:
        return None
    tot = sum(w for _, w in vals)
    return round(sum(v*w for v, w in vals)/tot, 3)

def component_weight_vs_top(runner, race, prior):
    # weight_vs_top is <=0 (lbs below top). Higher (closer to 0) = more weight.
    return runner.get("weight_vs_top")

def component_win_rate(runner, race, prior):
    h = [r for r in prior if r["type"] == "H"]
    if not h: return None
    return round(10.0 * sum(1 for r in h if r["finish_pos"] == 1) / len(h), 3)

def component_place_rate(runner, race, prior):
    h = [r for r in prior if r["type"] == "H"]
    if not h: return None
    return round(10.0 * sum(1 for r in h if r["finish_pos"] and r["finish_pos"] <= 3) / len(h), 3)

def component_days_since(runner, race, prior):
    if not prior: return None
    rd = _dt.date.fromisoformat(race["race_id"].split("|")[0])
    last = _parse_form_date(prior[0].get("date"))
    if not last: return None
    days = (rd - last).days
    # optimal freshness ~ 20-45 days; crude bell -> 0-10
    if days <= 0: return 5.0
    return round(max(0.0, 10.0 - abs(days - 30) / 12.0), 3)

def component_class_perf(runner, race, prior):
    """C — place rate in the horse's higher-class prior runs. IRE/ENG class
    labels differ; this is a FIRST-PASS using the numeric cl where present and is
    flagged as needing normalization before graded formulas are trusted."""
    cls = [r for r in prior if r.get("cl") not in (None, "")]
    if not cls: return None
    return round(10.0 * sum(1 for r in cls if r["finish_pos"] and r["finish_pos"] <= 3) / len(cls), 3)

def component_prior_sp_rank(runner, race, prior):
    """Market (historical): mean of the horse's prior-run SP implied prob
    (1/sp_dec). Higher = more fancied historically. Pre-race safe (prior SPs)."""
    sps = [1.0/r["sp_dec"] for r in prior if isinstance(r.get("sp_dec"), (int, float)) and r["sp_dec"] > 1]
    if not sps: return None
    return round(10.0 * sum(sps)/len(sps), 3)

_MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}
def _parse_form_date(s):
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s or "")
    return _dt.date(int(m.group(3)), _MONTHS[m.group(2).title()], int(m.group(1))) if m else None


# ---- component registry (name -> fn) ---------------------------------------
COMPONENTS = {
    "form": component_form, "consistency": component_consistency,
    "improvement": component_improvement, "rating_today": component_rating_today,
    "rating_prior": component_rating_prior, "rating_trend": component_rating_trend,
    "mark_change": component_mark_change, "jumping": component_jumping,
    "completion": component_completion, "experience": component_experience,
    "course": component_course, "distance": component_distance, "going": component_going,
    "suitability": component_suitability, "weight_vs_top": component_weight_vs_top,
    "win_rate": component_win_rate, "place_rate": component_place_rate,
    "days_since": component_days_since, "class_perf": component_class_perf,
    "prior_sp": component_prior_sp_rank,
}

# ---- 54 formula specs (component -> weight; weights sum ~1 per formula) ------
# Mapped from HURDLE_FORMULA_FRAMEWORK.md. Where a spec names a composite concept
# (e.g. 'form'), it maps to the matching component; multi-concept weights split.
FORMULAS = {
 "F01": {"form":0.60,"consistency":0.25,"improvement":0.15},
 "F02": {"rating_today":0.50,"rating_prior":0.30,"rating_trend":0.20},
 "F03": {"completion":0.50,"jumping":0.30,"experience":0.20},
 "F04": {"going":0.35,"distance":0.30,"course":0.25,"suitability":0.10},
 "F05": {"mark_change":0.40,"rating_today":0.25,"weight_vs_top":0.20,"form":0.15},
 "F06": {"days_since":0.25,"improvement":0.30,"experience":0.25,"rating_trend":0.20},
 "F07": {"class_perf":0.40,"rating_prior":0.30,"place_rate":0.20,"form":0.10},
 "F08": {"form":0.25,"rating_today":0.20,"jumping":0.15,"suitability":0.15,"class_perf":0.10,"days_since":0.10,"experience":0.05},
 "F09": {"form":0.55,"jumping":0.30,"experience":0.15},
 "F10": {"rating_today":0.40,"suitability":0.30,"form":0.20,"jumping":0.10},
 "F11": {"form":0.35,"rating_today":0.25,"weight_vs_top":0.20,"jumping":0.10,"suitability":0.10},
 "F12": {"form":0.30,"rating_today":0.30,"prior_sp":0.40},
 "F13": {"form":0.70,"jumping":0.20,"experience":0.10},
 "F14": {"form":0.50,"consistency":0.30,"improvement":0.20},
 "F15": {"form":0.35,"improvement":0.30,"consistency":0.20,"jumping":0.15},
 "F16": {"form":0.50,"completion":0.30,"consistency":0.20},
 "F17": {"win_rate":0.60,"form":0.25,"jumping":0.15},
 "F18": {"place_rate":0.50,"consistency":0.30,"completion":0.20},
 "F19": {"suitability":0.50,"form":0.30,"jumping":0.20},
 "F20": {"form":1.00},
 "F21": {"rating_prior":0.50,"rating_today":0.30,"rating_trend":0.20},
 "F22": {"rating_prior":0.40,"consistency":0.30,"rating_today":0.30},
 "F23": {"rating_trend":0.50,"form":0.30,"jumping":0.20},
 "F24": {"weight_vs_top":0.40,"rating_today":0.30,"form":0.20,"jumping":0.10},
 "F25": {"mark_change":0.50,"form":0.30,"suitability":0.20},
 "F26": {"place_rate":0.40,"form":0.35,"consistency":0.25},
 "F27": {"rating_today":0.40,"weight_vs_top":0.30,"form":0.20,"improvement":0.10},
 "F28": {"completion":0.60,"jumping":0.25,"experience":0.15},
 "F29": {"jumping":0.60,"completion":0.40},
 "F30": {"form":0.50,"jumping":0.30,"completion":0.20},
 "F31": {"completion":0.35,"experience":0.35,"form":0.30},
 "F32": {"form":0.50,"jumping":0.30,"consistency":0.20},
 "F33": {"course":0.60,"form":0.25,"jumping":0.15},
 "F34": {"distance":0.60,"form":0.25,"completion":0.15},
 "F35": {"going":0.60,"form":0.25,"jumping":0.15},
 "F36": {"going":0.40,"distance":0.30,"course":0.20,"form":0.10},
 "F37": {"suitability":0.40,"form":0.30,"jumping":0.20,"days_since":0.10},
 "F38": {"class_perf":0.50,"rating_prior":0.30,"form":0.20},
 "F39": {"class_perf":0.40,"form":0.35,"rating_today":0.25},
 "F40": {"form":0.40,"rating_trend":0.30,"completion":0.20,"experience":0.10},
 "F41": {"improvement":0.40,"form":0.30,"experience":0.20,"completion":0.10},
 "F42": {"experience":0.35,"consistency":0.30,"class_perf":0.20,"completion":0.15},
 "F43": {"improvement":0.50,"mark_change":0.30,"consistency":0.20},
 "F44": {"prior_sp":0.50,"form":0.30,"jumping":0.20},
 "F45": {"prior_sp":0.50,"form":0.30,"rating_today":0.20},
 "F46": {"form":0.40,"rating_today":0.30,"prior_sp":0.30},
 "F47": {"prior_sp":0.40,"jumping":0.35,"form":0.25},
 "F48": {"form":0.30,"rating_today":0.25,"jumping":0.20,"weight_vs_top":0.15,"experience":0.10},
 "F49": {"distance":0.30,"jumping":0.25,"going":0.20,"completion":0.15,"days_since":0.10},
 "F50": {"form":0.35,"jumping":0.25,"distance":0.20,"rating_today":0.10,"days_since":0.10},
 "F51": {"going":0.40,"jumping":0.25,"form":0.20,"completion":0.15},
 "F52": {"form":0.40,"class_perf":0.25,"jumping":0.20,"experience":0.15},
 "F53": {"form":0.30,"mark_change":0.25,"jumping":0.20,"suitability":0.15,"experience":0.10},
 "F54": {"form":0.30,"mark_change":0.25,"jumping":0.20,"suitability":0.15,"experience":0.10},
}

# Which formulas each race-group tests first (per the plan)
GROUP_PLAN = {
 "handicap": ["F01","F05","F08","F09","F11","F13","F14","F20","F21","F23","F24","F25","F27","F43","F44","F48","F53","F54"],
 "graded":   ["F02","F03","F06","F07","F08","F10","F38","F39","F40","F42","F52"],
 "listed":   ["F01","F02","F06","F07","F08","F38","F41"],
}
# experiment flags
RACEIQ_FORMULAS = []   # Experiment 13 adds prior-race Race IQ components after enrichment
