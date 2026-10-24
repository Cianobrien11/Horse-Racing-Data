"""
hurdle_features_pit.py — POINT-IN-TIME (leakage-safe) feature computation.

The crawler stores each runner's FULL dated form table raw (form_rows). This
module derives every form-based feature using ONLY the horse's runs strictly
BEFORE the race being scored — eliminating the dataset-wide look-ahead leakage
that invalidated the first pass (profile pages crawled today listed future runs
relative to each backtest race).

The ONE rule: a feature for a race dated D uses only form_rows with date < D.

Features (all pre-race):
  * jumping: hurdle starts/completions, completion_rate, falls/UR/PU in last 5
    jumps runs, recency-weighted reliability score — from prior jumps runs only.
  * mark: OR trajectory (prior runs' OR), last-run mark change, 3-run mark change.
  * career: hurdle/chase starts & wins recomputed from prior rows (NOT the
    today-dated Records block).
  * suitability (for Test 3): prior runs at today's course / distance band /
    going, with win & place counts.
  * days_since_run: gap from the race date to the most recent PRIOR run.

Every function takes (runner_row, race_date) and returns None/empty when the
horse has no qualifying prior runs — callers must treat 'no prior form' as a
real state (debut/After-break), not zero.
"""
from __future__ import annotations
import datetime as _dt
import re

_MONTHS = {m: i for i, m in enumerate(
    ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], 1)}

NONCOMPLETION = {
    "F":  {"jump_error": True,  "severity": 1.0},
    "UR": {"jump_error": True,  "severity": 0.9},
    "BD": {"jump_error": False, "severity": 0.5},
    "PU": {"jump_error": False, "severity": 0.7},
    "RO": {"jump_error": True,  "severity": 0.6},
    "CO": {"jump_error": False, "severity": 0.3},
    "REF":{"jump_error": True,  "severity": 0.8},
    "SU": {"jump_error": False, "severity": 0.5},
}


def _parse_date(s):
    """'18 Oct 2026' -> date; tolerant of ISO 'YYYY-MM-DD' too."""
    if not s:
        return None
    s = s.strip()
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", s)
    if m:
        mon = _MONTHS.get(m.group(2).title())
        if mon:
            return _dt.date(int(m.group(3)), mon, int(m.group(1)))
    try:
        return _dt.date.fromisoformat(s[:10])
    except Exception:
        return None


def prior_rows(runner_row, race_date):
    """Form rows strictly BEFORE race_date, most-recent first.
    race_date may be a date or 'YYYY-MM-DD' string."""
    rd = race_date if isinstance(race_date, _dt.date) else _parse_date(race_date)
    if rd is None:
        return []
    out = []
    for r in (runner_row.get("form_rows") or []):
        d = _parse_date(r.get("date"))
        if d is not None and d < rd:
            out.append((d, r))
    out.sort(key=lambda t: t[0], reverse=True)   # most recent first
    return [r for _, r in out]


# ---------------------------------------------------------------- jumping
def jumping_pit(runner_row, race_date, discipline="hurdle"):
    rows = prior_rows(runner_row, race_date)
    want = "H" if discipline == "hurdle" else ("C" if discipline == "chase" else None)
    disc = [r for r in rows if (want is None or r["type"] == want)]
    jumps = [r for r in rows if r["type"] in ("H", "C")]
    n = len(disc)
    if n == 0 and not jumps:
        return None   # no prior jumps form — debut/novice; a real state
    comp = sum(1 for r in disc if r["completed"])
    last5 = jumps[:5]
    falls = ur = pu = je = 0
    score = 100.0
    for i, r in enumerate(last5):
        info = NONCOMPLETION.get(r["pos_token"])
        if info:
            if r["pos_token"] == "F": falls += 1
            elif r["pos_token"] == "UR": ur += 1
            elif r["pos_token"] == "PU": pu += 1
            if info["jump_error"]: je += 1
            score -= 22.0 * info["severity"] * ((5 - i) / 5.0)
    return {
        "hurdle_starts": n, "hurdle_completions": comp,
        "completion_rate": round(comp / n, 3) if n else None,
        "falls_last5": falls, "unseated_last5": ur, "pulled_up_last5": pu,
        "jump_errors_last5": je,
        "jumping_reliability_score": round(max(0.0, score), 1),
        "prior_jumps_runs": len(jumps),
    }


# ---------------------------------------------------------------- mark/OR
def mark_pit(runner_row, race_date):
    """OR trajectory from PRIOR runs + mark changes vs today's OR."""
    rows = prior_rows(runner_row, race_date)
    prior_ors = [r["or"] for r in rows if isinstance(r.get("or"), int)]
    or_today = runner_row.get("or_today")
    out = {"prior_ors": prior_ors[:6], "or_today": or_today}
    if or_today is not None and prior_ors:
        out["mark_change_last"] = or_today - prior_ors[0]
        ref = prior_ors[min(2, len(prior_ors) - 1)]
        out["mark_change_3run"] = or_today - ref
    return out


# ---------------------------------------------------------------- career
def career_pit(runner_row, race_date):
    rows = prior_rows(runner_row, race_date)
    def counts(t):
        rs = [r for r in rows if r["type"] == t]
        return {"starts": len(rs),
                "wins": sum(1 for r in rs if r["finish_pos"] == 1),
                "places": sum(1 for r in rs if r["finish_pos"] and r["finish_pos"] <= 3)}
    return {"hurdle": counts("H"), "chase": counts("C")}


# ---------------------------------------------------------------- days since
def days_since_pit(runner_row, race_date):
    rows = prior_rows(runner_row, race_date)
    if not rows:
        return None
    rd = race_date if isinstance(race_date, _dt.date) else _parse_date(race_date)
    last = _parse_date(rows[0]["date"])
    return (rd - last).days if (rd and last) else None


# ---------------------------------------------------------------- suitability (Test 3)
def _furlongs(dist):
    if not dist:
        return None
    f = 0.0
    for pat, mult in ((r"(\d+)m", 8.0), (r"(\d+)f", 1.0), (r"(\d+)y", 1 / 220.0)):
        mm = re.search(pat, dist)
        if mm:
            f += float(mm.group(1)) * mult
    return f or None

def _going_group(g):
    if not g:
        return None
    g = g.lower()
    if "heavy" in g or "soft" in g or "yield" in g: return "soft"
    if "firm" in g: return "firm"
    if "good" in g: return "good"
    if "standard" in g or "slow" in g or "fast" in g: return "aw"
    return g

def suitability_pit(runner_row, race_date, today_course, today_dist, today_going):
    """Prior-run record at today's course / distance band / going group."""
    rows = prior_rows(runner_row, race_date)
    tf = _furlongs(today_dist); tg = _going_group(today_going)
    tc = (today_course or "").strip().lower()[:3]   # course abbrev match
    def rec(sub):
        return {"runs": len(sub),
                "wins": sum(1 for r in sub if r["finish_pos"] == 1),
                "places": sum(1 for r in sub if r["finish_pos"] and r["finish_pos"] <= 3)}
    course_rows = [r for r in rows if (r.get("course") or "").strip().lower()[:3] == tc and tc]
    dist_rows = [r for r in rows if tf and _furlongs(r.get("dist")) and abs(_furlongs(r["dist"]) - tf) <= 1.0]
    going_rows = [r for r in rows if tg and _going_group(r.get("going")) == tg]
    return {"course": rec(course_rows), "distance": rec(dist_rows), "going": rec(going_rows)}
