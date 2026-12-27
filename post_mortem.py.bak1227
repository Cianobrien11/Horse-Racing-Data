"""post_mortem.py - "What did we get wrong?" for a settled race (9 Dec 2026).

Compares the LOCKED pre-race card (never changed) with what happened, line by line:
  pace forecast vs actual pace, our selection vs result, the winner's pre-race verdict/rank and
  the evidence that pushed it down, horses we opposed that ran well, and price calls (overpriced / short).
Descriptive only - it explains the miss, it doesn't change any rule.
"""
import re


_FR = [(1.5, "1/2"), (1.67, "4/6"), (1.8, "4/5"), (2.0, "Evs"), (2.25, "5/4"), (2.5, "6/4"), (2.75, "7/4"), (3.0, "2/1"), (3.5, "5/2"),
       (4.0, "3/1"), (4.5, "7/2"), (5.0, "4/1"), (5.5, "9/2"), (6.0, "5/1"), (7.0, "6/1"), (8.0, "7/1"), (9.0, "8/1"), (10.0, "9/1"),
       (11.0, "10/1"), (13.0, "12/1"), (15.0, "14/1"), (17.0, "16/1"), (21.0, "20/1"), (26.0, "25/1"), (34.0, "33/1"), (51.0, "50/1"), (67.0, "66/1"), (101.0, "100/1")]


def _fr(d): return min(_FR, key=lambda z: abs(1 / z[0] - 1 / d))[1] if d else "-"


def _ord(n):
    try: n = int(n)
    except Exception: return str(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_NICE = {
    "comment_negative": "a negative comment last time", "never_won_hcap": "never having won a handicap", "untried_track": "being untried at the track",
    "untried_trip": "being untried at the trip", "untried_going": "being untried on the going", "suit: Questionable": "conditions looking questionable",
    "hcap: Unproven off a mark": "being unproven off its mark", "long_absence": "a long absence", "well_above_highest_win": "being well above its highest winning mark",
    "poor_track": "a poor track record", "poor_trip": "a poor trip record", "poor_going": "a poor going record", "form_not_franked": "last-run form not franked",
    "poor_recent_form": "poor recent form", "class_rise": "rising in class", "raised_5plus": "being raised 5+ lb", "reliability: Very low": "very little evidence",
    "reliability: Low": "little evidence", "hcap: Dropping - out of form": "its mark dropping because it was out of form",
}
_WHY_MISS = {
    "comment_negative": "A poor last run was read as a poor horse - it may have needed the run or had a reason.",
    "never_won_hcap": "Lack of handicap wins counted against an unexposed horse that could improve.",
    "untried_track": "Unknown conditions were counted as a negative rather than as unknown.",
    "untried_trip": "A new trip was counted against it; a step up or down can bring improvement.",
    "hcap: Unproven off a mark": "Being unproven off its mark counted against it - the mark may simply have been fair.",
    "long_absence": "The break counted against it; some horses go well fresh.",
    "suit: Questionable": "Conditions looked against it on its record, but it handled them.",
    "extra: x_first_headgear": "First-time headgear can change a horse - the review gives it little weight.",
}


def explain(race_log, card):
    """race_log = one settled row from handicap_forward_log; card = the locked race from predictions/handicap_<date>.json."""
    if not race_log or not card: return None
    fp = lambda h: h["fp"] if isinstance(h.get("fp"), int) else None
    res = {h["horse"]: h for h in race_log.get("runners") or []}
    ch = {h["horse"]: h for h in card.get("runners") or []}
    out = []
    winner = next((h for h in race_log.get("runners") or [] if fp(h) == 1), None)
    if not winner: return None
    wc = ch.get(winner["horse"], {})
    rank = winner.get("rank"); n = len(race_log.get("runners") or [])
    # headline
    sel = race_log.get("top")
    sel_r = res.get(sel) or {}
    if sel == winner["horse"]:
        head, cls = "We had the winner", "g"
    elif rank and rank <= 3:
        head, cls = f"Winner was our {_ord(rank)} pick", "a"
    else:
        head, cls = (f"We ranked the winner {_ord(rank)} of {n}" if rank else "We missed the winner"), "r"
    # 1. pace
    rv = race_log.get("review") or {}
    pf, pa = rv.get("pace_forecast"), rv.get("pace_actual")
    if pf and pa and pf != "unknown":
        ok = pf == pa
        out.append(dict(area="Pace", predicted=f"{pf.capitalize()} pace", actual=f"{pa.capitalize()} pace", ok=ok,
                        note=None if ok else ("Hold-up horses got less help than expected." if pf == "strong" else
                                              "The race was run more strongly than forecast." if pa == "strong" else "Pace was not as forecast.")))
    # 2. our selection
    if sel and sel != winner["horse"]:
        sp = sel_r.get("sp"); f_ = fp(sel_r)
        sc = ch.get(sel, {})
        why = None
        if f_ and f_ > 4:
            lr = (sc.get("last_run") or {}).get("comment") or ""
            why = "Unplaced" + (f" at {_fr(sp)}" if sp else "") + (" - the market didn't fancy it either." if sp and sp >= 9 else ".")
        out.append(dict(area="Our selection", predicted=f"{sel} - {sc.get('verdict') or race_log.get('selection_verdict') or ''}".strip(" -"),
                        actual=(f"finished {_ord(f_)}" if f_ else "did not finish") + (f" (SP {_fr(sp)})" if sp else ""), ok=bool(f_ and f_ <= 3), note=why))
    # 3. the winner
    wtags = set(winner.get("tags") or [])
    downs = [t for t in wtags if t in _NICE]
    w_note = None
    if sel != winner["horse"]:
        if downs:
            w_note = "Marked down for " + ", ".join(_NICE[t] for t in sorted(downs)[:3]) + "."
            lesson = next((_WHY_MISS[t] for t in sorted(downs) if t in _WHY_MISS), None)
            if lesson: w_note += " " + lesson
        elif "extra: x_first_headgear" in wtags:
            w_note = _WHY_MISS["extra: x_first_headgear"]
    wsp = winner.get("sp")
    out.append(dict(area="Winner", predicted=f"{winner['horse']}: {winner.get('verdict') or '-'}" + (f", ranked {_ord(rank)}" if rank else ""),
                    actual=f"won" + (f" at {_fr(wsp)}" if wsp else ""), ok=sel == winner["horse"], note=w_note))
    # 4. opposed horses that ran well
    opp = [h for h in race_log.get("runners") or [] if h.get("verdict") == "Opposable" and fp(h) and fp(h) <= 3]
    if opp:
        out.append(dict(area="Opposed but placed", predicted=", ".join(h["horse"] for h in opp[:3]) + " marked Opposable",
                        actual=", ".join(f"{h['horse']} {_ord(fp(h))}" for h in opp[:3]), ok=False, note=None))
    # 5. price calls
    calls = []
    for nm, c in ch.items():
        lab = (c.get("odds") or {}).get("label")
        if lab in ("Looks overpriced", "Shorter than it should be") and nm in res:
            f_ = fp(res[nm]); good = (f_ == 1) if lab == "Looks overpriced" else (not f_ or f_ > 3)
            calls.append(f"{nm} {('overpriced' if lab == 'Looks overpriced' else 'too short')}: {(_ord(f_) if f_ else 'DNF')} ({'right' if good else 'wrong'})")
    if calls:
        out.append(dict(area="Price calls", predicted="; ".join(c.split(':')[0] for c in calls[:4]), actual="; ".join(c.split(': ')[1] for c in calls[:4]), ok=None, note=None))
    return dict(head=head, cls=cls, rows=out, winner=winner["horse"], winner_rank=rank)
