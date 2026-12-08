"""race_strength.py - "Previous race strength" for one previous race of a horse.

Built from the franked / franked2 block saved on the locked card. Keeps three kinds of evidence
SEPARATE (no single combined score):
  1. Subsequent performance  - rivals' runs, wins, top-3s since; where winners/placed came from (ahead/behind)
  2. Handicap development    - OR movement (mean, median, max, % up / down, sanity-checked)
  3. Performance vs expectation - rivals beating their SP since (wins at bigger prices than fav), when SPs exist
Older cards (before 9 Dec 2026) only stored the first four home with counts, so some fields show as not recorded.
"""
import datetime as dt
import re
import statistics as st

BAD_NAME = re.compile(r"^(\d+(\s+\d+/\d+)?|\d+/\d+)\s*l?$|^(nose|head|neck|short head|dist|nk|hd)$", re.I)
MAX_OR_MOVE = 10       # bigger moves are usually a different code's mark (flat vs hurdle) - flagged, not averaged


def _len(b):
    try:
        b = str(b or "").strip().lower()
        if b in ("nose", "nse", "shd", "short head", "sh"): return 0.1
        if b in ("hd", "head"): return 0.2
        if b in ("nk", "neck"): return 0.3
        return float(b)
    except Exception:
        return None


def _days(a, b):
    try: return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except Exception: return None


_FR = [(1.5, "1/2"), (1.67, "4/6"), (1.8, "4/5"), (2.0, "Evs"), (2.25, "5/4"), (2.5, "6/4"), (2.75, "7/4"), (3.0, "2/1"), (3.5, "5/2"),
       (4.0, "3/1"), (4.5, "7/2"), (5.0, "4/1"), (5.5, "9/2"), (6.0, "5/1"), (7.0, "6/1"), (8.0, "7/1"), (9.0, "8/1"), (10.0, "9/1"),
       (11.0, "10/1"), (13.0, "12/1"), (15.0, "14/1"), (17.0, "16/1"), (21.0, "20/1"), (26.0, "25/1"), (34.0, "33/1"), (51.0, "50/1"), (101.0, "100/1")]


def _fr(d): return min(_FR, key=lambda z: abs(1 / z[0] - 1 / d))[1] if d else "-"


def assess(fr, code=None, on_date=None, form_rows=None):
    if not fr or not fr.get("details") and not fr.get("horses"): return None
    mine = fr.get("mine") or {}
    my_pos = mine.get("pos"); my_bl = _len(mine.get("beaten")) if my_pos and my_pos != 1 else 0.0
    race_date = fr.get("date")
    on_date = on_date or dt.date.today().isoformat()
    rivals = []
    for d in fr.get("details") or []:
        nm = (d.get("horse") or "").strip()
        sr = d.get("since_runs")                      # list (new cards) or None (old cards)
        first = sr[0] if sr else None
        first_win = next((r for r in (sr or []) if str(r.get("pos")) == "1"), None)
        first_plc = next((r for r in (sr or []) if str(r.get("pos")).isdigit() and int(r["pos"]) <= 3), None)
        chg = d.get("or_change")
        odd = chg is not None and abs(chg) >= MAX_OR_MOVE and (d.get("code_then") is None or any(
            (r.get("code") and r.get("code") != d.get("code_then")) for r in (sr or [])) or abs(chg) >= 15)
        nonfin = sum(1 for r in (sr or []) if str(r.get("pos")).upper() in ("F", "PU", "UR", "BD", "RO", "REF", "SU", "CO"))
        beat_sp = sum(1 for r in (sr or []) if str(r.get("pos")) == "1" and (r.get("sp") or 0) >= 5.0)
        rivals.append(dict(
            horse="(name not read)" if BAD_NAME.match(nm) else re.sub(r"\s*\([A-Z]{2,3}\)$", "", nm),
            pos=d.get("pos"), pos_token=d.get("pos_token") or d.get("pos"), extra=bool(d.get("extra")),
            ahead=bool(my_pos and d.get("pos") and d["pos"] < my_pos),
            beaten=d.get("beaten"), runs=d.get("runs", 0) or 0, wins=d.get("wins", 0) or 0, places=d.get("places", 0) or 0,
            or_then=d.get("or_then"), or_now=d.get("or_now"), or_max=d.get("or_max"), or_change=chg, or_odd=odd,
            detail=sr is not None, since=sr or [], first=first,
            days_to_win=_days(race_date, first_win["date"]) if first_win else None,
            days_to_place=_days(race_date, first_plc["date"]) if first_plc else None,
            nonfin=nonfin, big_price_wins=beat_sp,
            trend=("improved" if (chg or 0) >= 3 and not odd else "regressed" if (chg or 0) <= -3 and not odd else
                   "stable" if chg is not None and not odd else None)))
    rivals.sort(key=lambda r: r["pos"] or 99)
    ran = [r for r in rivals if r["runs"]]
    yet = [r for r in rivals if not r["runs"]]
    runs = sum(r["runs"] for r in rivals); wins = sum(r["wins"] for r in rivals); places = sum(r["places"] for r in rivals)
    win_h = [r for r in rivals if r["wins"]]; plc_h = [r for r in rivals if r["places"]]
    # 2. handicap development (sane moves only)
    moves = [r["or_change"] for r in rivals if r["or_change"] is not None and not r["or_odd"]]
    odd_moves = [r for r in rivals if r["or_odd"]]
    ors_day = [r["or_then"] for r in rivals if r["or_then"]]
    hcap = dict(n=len(moves), mean=round(st.mean(moves), 1) if moves else None, median=round(st.median(moves), 1) if moves else None,
                max=max(moves) if moves else None, min=min(moves) if moves else None,
                pct_up=round(100 * sum(1 for m in moves if m > 0) / len(moves)) if moves else None,
                pct_down=round(100 * sum(1 for m in moves if m < 0) / len(moves)) if moves else None,
                new_mark=sum(1 for m in moves if m != 0), odd=len(odd_moves), avg_or_day=round(st.mean(ors_day)) if ors_day else None,
                my_or=mine.get("or_"))
    # 1. subsequent performance
    perf = dict(runs=runs, wins=wins, places=places, rivals=len(rivals), ran=len(ran), yet=len(yet),
                win_rate=round(100 * wins / runs, 1) if runs else None, place_rate=round(100 * places / runs, 1) if runs else None,
                win_horses=len(win_h), place_horses=len(plc_h),
                win_ahead=sum(1 for r in win_h if r["ahead"]), win_behind=sum(1 for r in win_h if not r["ahead"]),
                plc_ahead=sum(1 for r in plc_h if r["ahead"]), plc_behind=sum(1 for r in plc_h if not r["ahead"]),
                thin=sum(1 for r in ran if r["runs"] == 1),
                first_runs=[r["first"] for r in rivals if r["first"]], nonfin=sum(r["nonfin"] for r in rivals))
    # 3. performance vs expectation
    detail = any(r["detail"] for r in rivals)
    exp = dict(available=detail, big_price_wins=sum(r["big_price_wins"] for r in rivals) if detail else None)
    #   a) our horse against its price that day (from its own form row for that date)
    row = next((r for r in (form_rows or []) if r.get("date") == race_date), None) or {}
    sp = row.get("sp_dec"); fav = row.get("fav")
    exp["my_sp"] = sp; exp["my_fav"] = bool(fav); exp["my_sp_txt"] = _fr(sp) if isinstance(sp, (int, float)) and sp > 1 else None
    if isinstance(sp, (int, float)) and sp > 1 and my_pos:
        exp["my_implied"] = round(100 / sp)
        if my_pos == 1 and sp >= 5: m_call, m_cls = "Won at a price the market didn't expect", "g"
        elif my_pos == 1: m_call, m_cls = "Won as the market expected", "a"
        elif my_pos <= 3 and sp >= 8: m_call, m_cls = "Ran well above its price", "g"
        elif my_pos <= 3: m_call, m_cls = "Ran to its price", "a"
        elif sp <= 4: m_call, m_cls = "Ran below market expectation", "r"
        else: m_call, m_cls = "Unplaced at a price", "n"
        exp["market_call"], exp["market_cls"] = m_call, m_cls
    elif isinstance(sp, (int, float)) and sp > 1:
        exp["my_implied"] = round(100 / sp); exp["market_call"], exp["market_cls"] = "Did not finish", "r"
    #   b) our horse against the ratings of the rivals tracked
    my_or = mine.get("or_")
    rated = [r for r in rivals if r["or_then"] and r["pos"]]
    if my_or and my_pos and rated:
        beat_higher = [r for r in rated if r["or_then"] > my_or and r["pos"] > my_pos]
        lost_lower = [r for r in rated if r["or_then"] < my_or and r["pos"] < my_pos]
        avg_ahead = [r["or_then"] for r in rated if r["pos"] < my_pos]
        exp.update(rated=len(rated), beat_higher=len(beat_higher), beat_higher_by=max([r["or_then"] - my_or for r in beat_higher] or [0]),
                   lost_lower=len(lost_lower), lost_lower_by=max([my_or - r["or_then"] for r in lost_lower] or [0]),
                   avg_or_ahead=round(st.mean(avg_ahead)) if avg_ahead else None)
        if beat_higher and not lost_lower: exp["rating_call"], exp["rating_cls"] = "Beat higher-rated rivals", "g"
        elif lost_lower and not beat_higher: exp["rating_call"], exp["rating_cls"] = "Beaten by lower-rated rivals", "r"
        elif beat_higher and lost_lower: exp["rating_call"], exp["rating_cls"] = "Mixed against the ratings", "a"
        else: exp["rating_call"], exp["rating_cls"] = "Finished about where its rating said", "n"
    # headline call (descriptive, not a score)
    if not runs:
        call, cls = "Too early to judge", "n"
    elif perf["win_behind"] or (perf["plc_behind"] >= 2 and my_pos and my_pos > 1):
        call, cls = ("Stronger than the result suggests" if my_pos and my_pos > 1 else "Form well confirmed"), "g"
    elif wins or places >= 2 or (hcap["mean"] or 0) >= 3:
        call, cls = "Form confirmed", "g"
    elif runs >= 4 and not wins and places <= 1:
        call, cls = "Form not confirmed", "r"
    else:
        call, cls = "Some support", "a"
    if my_bl is not None and my_bl > 6 and cls == "g":
        call += " - but it was well beaten"; cls = "a"
    me = ("won" if my_pos == 1 else f"finished {my_pos}" + (f", beaten {mine.get('beaten')} l" if mine.get("beaten") else "")) if my_pos else "ran"
    s = [f"It {me}" + (f" off {mine.get('or_')}" if mine.get("or_") else "") + "."]
    if runs:
        s.append(f"{len(ran)} of the {len(rivals)} rivals tracked have run since ({runs} runs between them): "
                 f"{wins} win{'s' if wins != 1 else ''} and {places} top-three finish{'es' if places != 1 else ''} (wins included).")
        if win_h:
            s.append(f"{perf['win_behind']} later winner{'s' if perf['win_behind'] != 1 else ''} finished behind it and {perf['win_ahead']} ahead of it" +
                     (" - beating a horse that has since won is the clearest sign the run was good." if perf["win_behind"] else "."))
        if yet: s.append(f"{len(yet)} rival{'s have' if len(yet) != 1 else ' has'} not run since, so they are not counted as failures.")
    else:
        s.append("None of the rivals tracked have run since, so the race can't be judged yet.")
    if hcap["n"]:
        s.append(f"The handicapper has re-assessed {hcap['new_mark']} of {hcap['n']} rivals with a comparable mark "
                 f"(average {hcap['mean']:+.1f} lb, median {hcap['median']:+.1f}, {hcap['pct_up']}% up, {hcap['pct_down']}% down). "
                 "A higher mark means the handicapper thinks they ran well, not that they improved by exactly that much.")
    if exp.get("market_call") and exp.get("my_sp"):
        s.append(f"It started at {_fr(exp['my_sp'])}{' (favourite)' if exp.get('my_fav') else ''}: {exp['market_call'].lower()}.")
    if exp.get("beat_higher"):
        s.append(f"It beat {exp['beat_higher']} rival{'s' if exp['beat_higher'] != 1 else ''} rated higher (by up to {exp['beat_higher_by']} lb).")
    if exp.get("lost_lower"):
        s.append(f"{exp['lost_lower']} rival{'s' if exp['lost_lower'] != 1 else ''} rated lower (by up to {exp['lost_lower_by']} lb) finished ahead of it.")
    if hcap["odd"]: s.append(f"{hcap['odd']} mark change{'s' if hcap['odd'] != 1 else ''} of {MAX_OR_MOVE}+ lb left out (usually a different code's mark).")
    if perf["thin"] and perf["thin"] == len(ran): s.append("Every rival that has run has only run once, so confidence is low.")
    conf = "Low" if runs < 3 or len(ran) < 2 else "Moderate" if runs < 8 or len(ran) < 3 else "Good"
    return dict(call=call, cls=cls, confidence=conf, summary=" ".join(s), perf=perf, hcap=hcap, exp=exp, rivals=rivals,
                my_pos=my_pos, my_beaten=mine.get("beaten"), my_or=mine.get("or_"), field=mine.get("field"), dist=mine.get("dist"),
                date=race_date, days=_days(race_date, on_date), detail=detail)
