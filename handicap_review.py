"""handicap_review.py - written reviews, review-based predictions and race-by-race learning
for the Handicaps tab. No single black-and-white score: every horse gets
  * evidence TAGS (stable keys, tracked for learning),
  * a written REVIEW built from that evidence,
  * a VERDICT tier (Leading claims / Each-way claims / Needs to improve / Opposable),
and each race gets a PREDICTION (selection + dangers) from the verdicts.
After racing, settle records every runner's tags and result; learn() turns the whole
history into a 'what is working' table, so the prediction rules can be revised over time.
Every frozen file keeps its PREDICTION_VERSION, so changes never rewrite past predictions.
"""
import json, os

PREDICTION_VERSION = "review-v1-2026-11-23"

TAG_TEXT = {
    "good_recent_form": "good recent form", "poor_recent_form": "poor recent form", "no_code_form": "no form in this code",
    "consistent": "placed in at least half of last 6", "recent_winner": "won in last 6",
    "on_or_below_last_win_mark": "on or below last winning mark", "near_last_win_mark": "within 3 lb of last winning mark",
    "well_above_highest_win": "7+ lb above highest winning mark", "won_off_higher": "has won off this mark or higher",
    "placed_off_higher_12m": "placed off a higher mark in the last year", "never_won_hcap": "yet to win off any mark",
    "dropped_5plus": "dropped 5+ lb since last run", "dropped_1to4": "dropped 1-4 lb since last run",
    "raised_5plus": "raised 5+ lb since last run",
    "proven_going": "proven on today's going", "poor_going": "poor record on today's going", "untried_going": "untried on today's going",
    "proven_track": "proven at this track", "poor_track": "poor record at this track", "untried_track": "untried at this track",
    "proven_trip": "proven at this trip", "poor_trip": "poor record at this trip", "untried_trip": "untried at this trip",
    "comment_excuse": "excuse / eye-catching last run", "comment_negative": "negative last-run comment",
    "form_franked": "last-run form franked since", "form_not_franked": "last-run form not franked",
    "long_absence": "off 120+ days", "quick_return": "back within 7 days", "class_drop": "dropping in class",
    "class_rise": "up in class", "code_switch": "switching code",
}
MAJOR_NEG = {"poor_recent_form", "dropped_5plus", "long_absence", "well_above_highest_win", "no_code_form"}


def tags_for(a):
    c = a.get("components", {}); m = a.get("mark") or {}; t = []
    f = c.get("form")
    if f is None: t.append("no_code_form")
    elif f >= 0.62: t.append("good_recent_form")
    elif f <= 0.35: t.append("poor_recent_form")
    pos = " | ".join(a.get("positives", [])); neg = " | ".join(a.get("negatives", [])); nts = " | ".join(a.get("notes", []))
    if "consistent:" in pos: t.append("consistent")
    if " win" in pos and "in last" in pos: t.append("recent_winner")
    if m.get("today"):
        lw, hw = m.get("last_win"), m.get("highest_win")
        if lw is not None:
            if m["today"] <= lw: t.append("on_or_below_last_win_mark")
            elif m["today"] - lw <= 3: t.append("near_last_win_mark")
        if hw is not None and m["today"] - hw >= 7: t.append("well_above_highest_win")
        if hw is not None and hw >= m["today"]: t.append("won_off_higher")
        if lw is None and m.get("last_run") is not None: t.append("never_won_hcap")
        bp = m.get("best_placed_12m")
        if bp is not None and bp > m["today"]: t.append("placed_off_higher_12m")
        ch = m.get("change")
        if ch is not None:
            if ch <= -5: t.append("dropped_5plus")
            elif ch < 0: t.append("dropped_1to4")
            elif ch >= 5: t.append("raised_5plus")
    for key, rec, name in (("going", "going_record", "going"), ("course", "course_record", "track"), ("trip", "trip_record", "trip")):
        if not a.get(rec): t.append("untried_" + name); continue
        v = c.get(key, 0.5)
        if v >= 0.55: t.append("proven_" + name)
        elif v <= 0.2: t.append("poor_" + name)
    if "excuse/eye-catcher" in pos: t.append("comment_excuse")
    if "last-run negatives" in neg: t.append("comment_negative")
    fr = a.get("franked") or {}
    if fr.get("wins"): t.append("form_franked")
    elif fr.get("runs", 0) >= 4: t.append("form_not_franked")
    lr = a.get("last_run") or {}
    if lr.get("days") is not None:
        if lr["days"] > 120: t.append("long_absence")
        elif lr["days"] < 7: t.append("quick_return")
    if "dropping in class" in pos: t.append("class_drop")
    if "up in class" in nts: t.append("class_rise")
    if "switching back" in nts: t.append("code_switch")
    return t


def verdict(tags, a):
    pos = len(a.get("positives", [])); neg = len(a.get("negatives", []))
    pts = pos - neg + 0.5 * sum(1 for x in ("proven_going", "proven_trip", "proven_track") if x in tags)
    major = [x for x in tags if x in MAJOR_NEG]
    if pts >= 3 and not major: tier = "Leading claims"
    elif pts >= 1 and len(major) <= 1: tier = "Each-way claims"
    elif pts >= 0 and not major: tier = "Needs to improve"
    else: tier = "Opposable"
    return tier, round(pts, 1)


TIER_ORDER = {"Leading claims": 0, "Each-way claims": 1, "Needs to improve": 2, "Opposable": 3}


NC_WORDS = {"F": "fell", "UR": "unseated its rider", "PU": "was pulled up", "BD": "was brought down", "RO": "ran out",
            "REF": "refused", "SU": "slipped up", "CO": "was carried out"}
GOING_WORDS = {"hvy": "heavy", "hy": "heavy", "sft": "soft", "s": "soft", "gd/sft": "good to soft", "g/s": "good to soft",
               "gd": "good", "g": "good", "gd/fm": "good to firm", "g/f": "good to firm", "fm": "firm", "yld": "yielding",
               "y/s": "yielding to soft", "std": "standard", "slw": "slow", "std/slw": "standard to slow"}


def nice_going(g):
    g0 = str(g or "").strip().lower(); return GOING_WORDS.get(g0, g0)


def review_text(name, a, tags, tier, code, amap=None):
    lr = a.get("last_run") or {}; m = a.get("mark") or {}; s = []
    cn = lambda ab: (amap or {}).get(ab, ab or "").replace("-", " ").title() if ab else "?"
    s.append(f"{name} comes here with {code} form of {a.get('form_string', 'none')}.")
    if lr:
        res = f"{NC_WORDS[lr['pos']]}" if lr.get("pos") in NC_WORDS else f"finished {lr.get('pos')} of {lr.get('field') or '?'}"
        bit = f"Last time out ({lr.get('days')} days ago) it {res} at {cn(lr.get('course'))} over {lr.get('dist')} on {nice_going(lr.get('going'))}"
        if lr.get("beaten") and lr.get("pos") not in ("1",): bit += f", beaten {lr['beaten']} l"
        if lr.get("or"): bit += f", off a mark of {lr['or']}"
        s.append(bit + ".")
        if lr.get("comment"): s.append(f"In-running: \"{lr['comment']}\".")
    if m.get("today"):
        mk = f"It runs off {m['today']} today"
        if m.get("change"): mk += f" ({'+' if m['change'] > 0 else ''}{m['change']} lb since last run)"
        if m.get("last_win") is not None:
            d = m["today"] - m["last_win"]
            mk += f"; last won off {m['last_win']}" + (f", so is {-d} lb below that" if d < 0 else ", the same mark" if d == 0 else f", so is {d} lb higher")
            if m.get("highest_win") and m["highest_win"] != m["last_win"]: mk += f" (highest winning mark {m['highest_win']})"
        else:
            mk += "; it has yet to win off a handicap mark"
        if m.get("best_placed_12m") and m["best_placed_12m"] > m["today"]:
            mk += f". It placed off {m['best_placed_12m']} in the last year"
        s.append(mk + ".")
    cond = []
    for k, lab in (("going_record", "today's going"), ("course_record", "this track"), ("trip_record", "this trip")):
        cond.append(f"{lab}: {a[k]}" if a.get(k) else f"untried on {lab}")
    s.append("Conditions - " + "; ".join(cond) + ".")
    fr = a.get("franked")
    if fr and fr.get("horses"):
        s.append(f"Form check: the {fr['horses']} horses around it last time have since run {fr['runs']} times for {fr['wins']} wins and {fr['places']} places.")
    good = [TAG_TEXT[x] for x in tags if x in TAG_TEXT and x not in MAJOR_NEG and not x.startswith(("poor_", "untried_")) and x not in ("comment_negative", "form_not_franked", "never_won_hcap", "class_rise", "code_switch", "quick_return", "raised_5plus")]
    bad = [TAG_TEXT[x] for x in tags if x in MAJOR_NEG or x.startswith("poor_") or x in ("comment_negative", "form_not_franked")]
    v = f"Verdict: {tier}."
    if good: v += " For: " + ", ".join(good[:4]) + "."
    if bad: v += " Against: " + ", ".join(bad[:3]) + "."
    s.append(v)
    return " ".join(s)


def annotate(a, name, code, amap=None):
    t = tags_for(a); tier, pts = verdict(t, a)
    a.update(tags=t, verdict=tier, review_points=pts, review=review_text(name, a, t, tier, code, amap))
    return a


def predict(runners):
    """Order by verdict tier, then review points, then evidence; selection + 2 dangers."""
    # Leading claims is relative: at most the 2 best-reviewed horses in a race, and only if within
    # 1 point of the best; the rest of the field drop to Each-way claims.
    runners.sort(key=lambda h: (TIER_ORDER[h["verdict"]], -h["review_points"], -h.get("evidence", 0)))
    lead = [h for h in runners if h["verdict"] == "Leading claims"]
    if lead:
        best = lead[0]["review_points"]
        for k, h in enumerate(lead):
            if k >= 2 or h["review_points"] < best - 1:
                h["verdict"] = "Each-way claims"; h["review"] = h["review"].replace("Verdict: Leading claims.", "Verdict: Each-way claims.")
        runners.sort(key=lambda h: (TIER_ORDER[h["verdict"]], -h["review_points"], -h.get("evidence", 0)))
    for k, h in enumerate(runners, 1): h["rank"] = k
    sel = runners[0] if runners else None
    dangers = [h["horse"] for h in runners[1:3] if h["verdict"] in ("Leading claims", "Each-way claims")]
    conf = "no selection" if not sel or sel["verdict"] in ("Needs to improve", "Opposable") else \
        "strong" if sel["verdict"] == "Leading claims" and (len(runners) < 2 or runners[1]["verdict"] != "Leading claims") else "open race"
    return dict(selection=sel["horse"] if sel else None, selection_verdict=sel["verdict"] if sel else None,
                dangers=dangers, confidence=conf, version=PREDICTION_VERSION)


def post_race_text(race, rows):
    win = next((r for r in rows if r.get("fp") == 1), None)
    sel = next((r for r in rows if r["horse"] == (race.get("prediction") or {}).get("selection")), None)
    s = []
    if win:
        s.append(f"Won by {win['horse']} ({win.get('verdict')}, SP {win.get('sp')})" +
                 (f" - it had: {', '.join(TAG_TEXT.get(t, t) for t in win.get('tags', [])[:5])}." if win.get("tags") else "."))
    if sel: s.append(f"Our selection {sel['horse']} finished {sel.get('fp') or 'unplaced'}.")
    return " ".join(s)


def learn(log_path, out_path, min_n=1):
    """Tag-by-tag record across every settled race: runners, win %, place %, average SP-implied
    win %, and win% minus implied% (positive = the market under-rated this evidence)."""
    rows = []
    if os.path.exists(log_path):
        for l in open(log_path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                for h in r.get("runners", []):
                    if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1:
                        rows.append(dict(h, code=r.get("code"), ran=r.get("ran")))
    agg = {}
    def add(key, h):
        a = agg.setdefault(key, [0, 0, 0, 0.0])
        a[0] += 1; a[1] += h.get("fp") == 1; a[2] += bool(h.get("fp")) and h["fp"] <= (2 if h["ran"] <= 7 else 3 if h["ran"] <= 15 else 4); a[3] += 1 / h["sp"]
    for h in rows:
        for t in h.get("tags", []): add(("tag", t), h)
        add(("verdict", h.get("verdict")), h)
    table = []
    for (kind, k), (n, w, p, imp) in agg.items():
        if n < min_n: continue
        table.append(dict(kind=kind, key=k, label=TAG_TEXT.get(k, k), runners=n, win=round(100 * w / n, 1), place=round(100 * p / n, 1),
                          implied=round(100 * imp / n, 1), edge=round(100 * (w - imp) / n, 1)))
    table.sort(key=lambda d: (d["kind"] != "verdict", -d["runners"]))
    out = dict(version=PREDICTION_VERSION, settled_runners=len(rows), races=len({h.get("race_id") for h in rows}), table=table)
    json.dump(out, open(out_path, "w", encoding="utf-8"), indent=1)
    return out
