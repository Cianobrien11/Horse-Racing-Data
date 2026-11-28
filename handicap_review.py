import os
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
    if (a.get("franked2") or {}).get("wins"): t.append("form_franked2")
    if fr.get("wins") or (a.get("franked2") or {}).get("wins"): t.append("form_franked_any")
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


# =====================================================================================
# Full written review + plain-English explanation of every stat (rendered at page time
# from the frozen fields, so it never changes the locked prediction)
# =====================================================================================
import re as _re

_COURSES = ["dundalk", "kempton-park", "lingfield-park", "wolverhampton", "southwell", "chelmsford-city", "newcastle",
            "ascot", "york", "goodwood", "newmarket", "doncaster", "haydock-park", "sandown-park", "epsom", "curragh",
            "leopardstown", "navan", "galway", "bath", "brighton", "carlisle", "catterick-bridge", "chester", "hamilton-park",
            "leicester", "musselburgh", "nottingham", "pontefract", "redcar", "ripon", "salisbury", "thirsk", "windsor",
            "wetherby", "yarmouth", "beverley", "chepstow", "ffos-las", "ayr", "newbury", "cork", "gowran-park", "limerick",
            "listowel", "naas", "roscommon", "sligo", "tipperary", "tramore", "wexford", "killarney", "bellewstown",
            "ballinrobe", "downpatrick", "kilbeggan", "laytown", "fairyhouse", "punchestown", "down-royal", "clonmel",
            "thurles", "cheltenham", "aintree", "kelso", "perth", "hexham", "sedgefield", "market-rasen", "uttoxeter",
            "worcester", "stratford-on-avon", "warwick", "huntingdon", "fakenham", "plumpton", "fontwell-park", "exeter",
            "taunton", "wincanton", "newton-abbot", "ludlow", "hereford", "bangor-on-dee", "cartmel", "southwell",
            "great-yarmouth", "ffos-las"]


def course_name(abbr, amap=None):
    if not abbr: return "?"
    amap = amap or {}
    slug = amap.get(abbr)
    if not slug:
        a = abbr.lower()
        hits = []
        for s in dict.fromkeys(_COURSES):
            t = s.replace("-", "")
            if not t.startswith(a[0]): continue
            i = 0
            for ch in t:
                if i < len(a) and ch == a[i]: i += 1
            if i == len(a): hits.append(s)
        slug = hits[0] if len(hits) == 1 else None
    return slug.replace("-", " ").title().replace("On Avon", "on-Avon").replace("On Dee", "on-Dee") if slug else abbr


_FRAC = {0.25: "\u00bc", 0.5: "\u00bd", 0.75: "\u00be"}


def lengths(b):
    try:
        v = float(b)
    except Exception:
        return {"nse": "a nose", "shd": "a short head", "sh": "a short head", "hd": "a head", "nk": "a neck", "dht": "a dead-heat"}.get(str(b).lower(), str(b))
    if v < 0.1: return "a nose"
    if v < 0.15: return "a short head"
    if v < 0.25: return "a head"
    if v < 0.4: return "a neck"
    q4 = round(v * 4) / 4; w = int(q4); f = round(q4 - w, 2)
    s = (str(w) if w else "") + _FRAC.get(f, "")
    return f"{s} length{'s' if q4 > 1 else ''}"


def frac_price(dec):
    if not dec: return None
    if abs(dec - 2.0) < 0.01: return "evens"
    best = None
    for den in (1, 2, 3, 4, 5, 6, 8, 10, 11, 13, 20):
        num = round((dec - 1) * den)
        if num > 0:
            e = abs(num / den + 1 - dec)
            if best is None or e < best[0] - 1e-9: best = (e, num, den)
    return f"{best[1]}/{best[2]}"


def _rec(s):
    m = _re.match(r"(\d+) runs?, (\d+) wins?, (\d+) placed", s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _ordinal(n):
    n = int(n); return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_GOOD_CUES = ["short of room", "not clear run", "no clear run", "hampered", "denied", "checked", "squeezed", "slowly away",
              "missed break", "awkward start", "too much to do", "stayed on", "kept on", "ran on", "finished well", "nearest finish", "headway"]
_BAD_CUES = ["weakened", "no extra", "faded", "dropped away", "lost place", "never dangerous", "never involved", "always behind",
             "tailed off", "no impression", "mistake", "blundered", "pulled up", "unseated", "fell", "reluctant"]
_NC = {"F": "fell", "UR": "unseated its rider", "PU": "was pulled up", "BD": "was brought down", "RO": "ran out", "REF": "refused", "SU": "slipped up"}


def write_review(h, race, amap=None):
    """Analyst-style review in paragraphs, built only from pre-race evidence."""
    name = h["horse"]; code = race.get("code", ""); m = h.get("mark") or {}; lr = h.get("last_run") or {}
    P = []
    toks = [t for t in (h.get("form_string") or "").split("-") if t and t != "no form"]
    nums = [int(t) for t in toks if t.isdigit()]
    if toks:
        w = sum(1 for n in nums if n == 1); pl = sum(1 for n in nums if n <= 3); nc = sum(1 for t in toks if not t.isdigit())
        trend = ""
        if len(nums) >= 4:
            a, b = sum(nums[:3]) / 3, sum(nums[3:]) / len(nums[3:])
            trend = " and the recent runs are better than the earlier ones" if a < b - 1 else " although the recent runs are not as good as the earlier ones" if a > b + 1 else ""
        age = (f", {'an' if str(h['age']) in ('8', '11', '18') else 'a'} {h['age']}-year-old,") if h.get("age") else ""
        desc = ("a winner and placed regularly" if w and pl >= 3 else f"{w} win{'s' if w > 1 else ''} from its last {len(toks)}" if w
                else f"placed {pl} times without winning" if pl else "yet to finish in the first three")
        P.append(f"{name}{age} has {code} form figures of {h['form_string']} (most recent first): {desc} in its last {len(toks)} runs{trend}."
                 + (f" It has failed to complete {nc} time{'s' if nc > 1 else ''} in that spell." if nc else ""))
    else:
        P.append(f"{name} has no previous {code} form, so this review leans on its other runs.")
    if lr:
        where = f"at {course_name(lr.get('course'), amap)} over {lr.get('dist')} on {nice_going(lr.get('going'))}"
        if lr.get("pos") in _NC: res = f"{_NC[lr['pos']]}"
        else:
            res = f"finished {_ordinal(lr['pos'])} of {lr.get('field') or '?'}" if str(lr.get("pos")).isdigit() else f"finished {lr.get('pos')}"
            if str(lr.get("pos")) != "1" and lr.get("beaten"): res += f", beaten {lengths(lr['beaten'])}"
            elif str(lr.get("pos")) == "1" and (lr.get("won_by") or lr.get("beaten")): res = f"won by {lengths(lr.get('won_by') or lr.get('beaten'))}"
        s = f"Last time out, {lr.get('days')} days ago {where}, it {res}" + (f" off a mark of {lr['or']}" if lr.get("or") else "") + "."
        c = (lr.get("comment") or "").strip()
        if c:
            s += f" The race comment reads: \u201c{c}\u201d."
            cl = c.lower(); g = [x for x in _GOOD_CUES if x in cl]; bd = [x for x in _BAD_CUES if x in cl]
            if any(x in cl for x in ("short of room", "not clear run", "no clear run", "hampered", "denied", "checked", "squeezed")):
                s += " It met trouble in running, so the bare result probably understates it."
            elif any(x in cl for x in ("slowly away", "missed break", "awkward start", "too much to do")):
                s += " It lost ground early or was given too much to do, which can be marked up."
            elif g and not bd: s += " It was finishing its race, a positive sign going forward."
            elif bd and not g: s += " That reads as a performance it needs to improve on."
        if lr.get("days") is not None:
            d = lr["days"]
            s += (" It is turning out quickly, which suggests it is in good heart." if d < 8 else
                  " It returns after a long break, so fitness is a question." if d > 120 else
                  " The gap since that run is a normal one." if d <= 60 else " It has had a short break since.")
        P.append(s)
    if m.get("today"):
        od = m["today"]; s = f"It races off an official rating of {od}"
        ch = m.get("change")
        if ch: s += f", {abs(ch)} lb {'lower' if ch < 0 else 'higher'} than last time"
        s += "."
        lw, hw, bp = m.get("last_win"), m.get("highest_win"), m.get("best_placed_12m")
        if lw is not None:
            d = od - lw
            s += (f" Its last win came off {lw}, so it is {-d} lb below that winning mark" if d < 0 else
                  f" That is exactly the mark it last won off" if d == 0 else f" Its last win came off {lw}, so it is {d} lb higher now")
            if hw and hw > lw and hw >= od: s += f", and it has won off as high as {hw}"
            elif hw and hw > lw: s += f" (its highest winning mark is {hw})"
            s += "."
        else:
            s += " It has not yet won off a handicap mark, so it still has to prove it is well treated."
        if bp and bp > od: s += f" It was placed off {bp} within the last year, so on that evidence it is fairly handicapped today."
        if ch is not None and ch <= -5: s += " A drop of 5 lb or more usually means it has been running poorly; in our backtest this group did worse than its price."
        elif ch is not None and ch >= 5: s += " The rise reflects recent improvement; it now needs to show it can handle the higher mark."
        P.append(s)
    cond = []
    for key, lab in (("going_record", f"on {nice_going(race.get('going')) or 'this going'}"), ("course_record", "at this track"), ("trip_record", "at this trip")):
        rc = _rec(h.get(key))
        if not rc: cond.append(f"untried {lab}"); continue
        runs, w, p = rc
        sr = f"{round(100 * p / runs)}% placed" if runs else ""
        cond.append(f"{lab} it has {w} win{'s' if w != 1 else ''} and {p} top-three finishes from {runs} runs ({sr})")
    s = "Conditions: " + "; ".join(cond) + "."
    good = sum(1 for k in ("proven_going", "proven_track", "proven_trip") if k in h.get("tags", []))
    bad = sum(1 for k in ("poor_going", "poor_track", "poor_trip") if k in h.get("tags", []))
    s += (" Everything looks in its favour today." if good == 3 else " Conditions look mostly suitable." if good >= 2 and not bad else
          " At least one of today's conditions has not suited it before." if bad else " Conditions are a mix of known and unknown.")
    P.append(s)
    fr = h.get("franked")
    if fr and fr.get("horses"):
        s = f"Form check: the {fr['horses']} horses that finished closest to it last time have run {fr['runs']} times since, winning {fr['wins']} and finishing in the first three {fr['places']} times."
        s += (" That race is working out well, which boosts its own run." if fr["wins"] else
              " Nothing from that race has won since, so the form is unproven." if fr["runs"] >= 3 else " Too few of them have run since to judge the form.")
        P.append(s)
    si = h.get("style_info") or running_style(h)
    if si:
        P.append(f"Running style: {si['label'].lower()} - based on {si['n']} recent run{'s' if si['n'] > 1 else ''}"
                 + ("" if si["consistent"] else ", though it has raced in different positions") + ".")
    f2 = h.get("franked2")
    if f2 and f2.get("horses"):
        P.append(f"Second-last run: the {f2['horses']} horses closest to it that day have run {f2['runs']} times since, winning {f2['wins']}"
                 + (f" ({', '.join(f2.get('winners') or [])})" if f2.get("winners") else "") + "."
                 + (" That form has been franked too." if f2["wins"] else ""))
    pr = frac_price(h.get("morning_price"))
    tail = f"Overall: {h.get('verdict')}."
    pos = [p for p in h.get("positives", [])][:3]; neg = [n for n in h.get("negatives", [])][:2]
    if pos: tail += " The case for it: " + "; ".join(pos) + "."
    if neg: tail += " The worries: " + "; ".join(neg) + "."
    if pr: tail += f" It was {pr} in the morning market (about {round(100 / h['morning_price'])}% chance on the price)."
    P.append(tail)
    return P


VERDICT_MEANING = {"Leading claims": "one of the two best-reviewed horses in the race, with no major negative",
                   "Each-way claims": "a solid case with at most one big worry; could place",
                   "Needs to improve": "no major negatives, but not enough positives yet",
                   "Opposable": "has one or more major negatives (e.g. poor form, big drop in the weights, long absence)"}


def explain_stats(h, race, amap=None):
    """[(stat, value, what it means)] for every number shown about the horse."""
    m = h.get("mark") or {}; lr = h.get("last_run") or {}; code = race.get("code", ""); rows = []
    rows.append(("Form figures", h.get("form_string") or "none",
                 f"Finishing positions in its last 6 {code} runs, most recent first. 1 = won. F fell, UR unseated, PU pulled up, BD brought down."))
    if lr:
        rows.append(("Last run", f"{lr.get('pos')}/{lr.get('field') or '?'}, {course_name(lr.get('course'), amap)}, {lr.get('days')} days ago",
                     "Where it finished out of how many runners, the course, and how long ago. Beaten distance is how far behind the winner it was."))
        if str(lr.get("pos")) == "1" and (lr.get("won_by") or lr.get("beaten")):
            rows.append(("Won by", lengths(lr.get("won_by") or lr.get("beaten")), "Winning margin last time."))
        elif lr.get("beaten"): rows.append(("Beaten", lengths(lr["beaten"]), "Distance behind the winner last time. Under 3 lengths is a close finish."))
    if m.get("today"):
        rows.append(("Official rating (OR) today", m["today"], "The handicapper's rating of the horse. Higher rating = more weight carried. "
                     "1 point = 1 lb, so a horse 5 points lower than when it last won carries 5 lb less relative to its rivals."))
        if m.get("change") is not None:
            rows.append(("Change since last run", f"{m['change']:+d} lb", "How the handicapper has moved its rating after its last run. "
                         "Down = it ran below its mark; up = it ran well or won. Big drops (5+ lb) have been a warning sign in our backtest."))
        rows.append(("Last winning mark", m.get("last_win") or "never won off a mark", "The rating it was on when it last won a handicap. Being on or below it suggests it can win again."))
        rows.append(("Highest winning mark", m.get("highest_win") or "-", "The highest rating it has ever won off. If today's rating is at or below this, it has proved it can win from here."))
        rows.append(("Best mark placed off (12 months)", m.get("best_placed_12m") or "-", "The highest rating it finished in the first three off in the past year - recent proof of its level."))
        rows.append(("Highest mark ever run off", m.get("highest_run_off") or "-", "The top of its handicap range."))
    for key, lab in (("going_record", "Going record"), ("course_record", "Track record"), ("trip_record", "Trip record")):
        rc = _rec(h.get(key))
        rows.append((lab, f"{rc[0]} runs, {rc[1]} wins, {rc[2]} top-3" if rc else "untried",
                     {"going_record": "Runs, wins and top-three finishes on this type of ground (all-weather counts as one group).",
                      "course_record": "Runs, wins and top-three finishes at today's course.",
                      "trip_record": "Runs, wins and top-three finishes within 1 furlong (flat) or 2 furlongs (jumps) of today's distance."}[key]
                     + " Top-3 includes wins."))
    fr = h.get("franked")
    if fr and fr.get("horses"):
        rows.append(("Form franked", f"{fr['wins']} win{'s' if fr['wins'] != 1 else ''}, {fr['places']} top-3 from {fr['runs']} runs by {fr['horses']} horses",
                     "How the horses that finished around it last time have run since. Winners coming out of the race 'frank' (boost) the form."))
    f2 = h.get("franked2")
    if f2 and f2.get("horses"):
        rows.append(("Second-last run franked", f"{f2['wins']} win{'s' if f2['wins'] != 1 else ''}, {f2['places']} top-3 from {f2['runs']} runs by {f2['horses']} horses",
                     "Same check as Form franked, for the race before last: how the horses that finished around it have run since."))
    if h.get("morning_price"):
        rows.append(("Morning price", f"{frac_price(h['morning_price'])} (~{round(100 / h['morning_price'])}%)",
                     "Odds when the review was locked, and the chance they imply (100 / decimal odds). The bookmaker margin is still included."))
    si = h.get("style_info") or running_style(h)
    if si:
        rows.append(("Running style", si["label"], "Where it usually races early, from Racing TV sectionals (its position a third of the way into the race) "
                     "and the in-running comments of its last few runs: " + ", ".join(f"{r[1]} ({r[0]}, {r[2]})" for r in si["runs"]) + "."))
    else:
        rows.append(("Running style", "not known", "No sectionals or in-running comments with a clear position for its recent runs."))
    rows.append(("Conditions", f"{h.get('conditions_right', 0)}/3", "How many of going, track and trip it has a decent record on."))
    rows.append(("Data completeness", f"{h.get('evidence', 0)}%", "How many of the review's data areas are filled in for this horse. Complete data is not the same as strong evidence - see Reliability."))
    rows.append(("Verdict", h.get("verdict"), VERDICT_MEANING.get(h.get("verdict"), "")))
    return rows


# =====================================================================================
# Running style (where the horse usually races) + race overview
# =====================================================================================
import re
STYLE_WORDS = [  # checked in order; the first phrase in the comment usually describes the early position
    ("led", ["made all", "made virtually all", "led", "set pace", "set strong pace", "disputed lead", "with leader", "joint lead"]),
    ("prominent", ["prominent", "tracked leader", "tracked leaders", "chased leader", "chased leaders", "pressed leader", "close up", "handy", "with pace"]),
    ("mid-division", ["mid-division", "mid division", "midfield", "in touch", "chased along in mid"]),
    ("held up", ["held up", "towards rear", "in rear", "rear", "behind early", "dropped in", "slowly away", "last early", "always behind", "outpaced early"]),
]
STYLE_ORDER = {"led": 0, "prominent": 1, "mid-division": 2, "held up": 3}
STYLE_TEXT = {"led": "Front-runner", "prominent": "Races prominently", "mid-division": "Races in mid-division", "held up": "Held up"}
_STYLE_HIST = None


def _style_hist():
    global _STYLE_HIST
    if _STYLE_HIST is None:
        _STYLE_HIST = {}
        for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "hurdle_data", "style_history.json"),
                  os.path.join(os.path.dirname(os.path.abspath(__file__)), "style_history.json")):
            if os.path.exists(p):
                try: _STYLE_HIST = json.load(open(p, encoding="utf-8")).get("horses", {}); break
                except Exception: pass
    return _STYLE_HIST


_STYLE_LIVE = None


def _style_live():
    global _STYLE_LIVE
    if _STYLE_LIVE is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "style_history_live.json")
        try: _STYLE_LIVE = json.load(open(p, encoding="utf-8")).get("horses", {}) if os.path.exists(p) else {}
        except Exception: _STYLE_LIVE = {}
    return _STYLE_LIVE


def pace_record():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "style_history_live.json")
    try: rows = json.load(open(p, encoding="utf-8")).get("pace", []) if os.path.exists(p) else []
    except Exception: rows = []
    if not rows: return None
    norm = lambda x: {"lone leader": "slow", "fair": "even"}.get(x, x)
    n = len(rows); right = sum(1 for r in rows if norm(r["forecast"]) == norm(r["actual"]))
    by = {}
    for r in rows:
        k = norm(r["forecast"]); b = by.setdefault(k, [0, 0]); b[0] += 1; b[1] += norm(r["forecast"]) == norm(r["actual"])
    return dict(n=n, right=right, pct=round(100 * right / n), by={k: dict(n=v[0], pct=round(100 * v[1] / v[0])) for k, v in by.items()})


def style_from_comment(c):
    c = (c or "").lower()
    if not c: return None
    first = re.split(r"[,;]", c)[0]
    for part in (first, c):
        best = None
        for style, words in STYLE_WORDS:
            for w in words:
                m = re.search(r"\b" + re.escape(w) + r"\b", part)
                if m and (best is None or m.start() < best[0]): best = (m.start(), style)
        if best: return best[1]
    return None


def _style_from_rel(x):
    return "led" if x <= 0.12 else "prominent" if x <= 0.38 else "mid-division" if x <= 0.65 else "held up"


def running_style(h):
    """{'style', 'label', 'runs': [(date, style, source)], 'n', 'consistent'} from (a) Racing TV sectional
    early positions (a third into the race) and (b) in-running comments of recent runs."""
    runs = []
    key = re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", h["horse"]).lower())
    for d, rel in (_style_hist().get(key) or [])[-4:]:
        runs.append((d, _style_from_rel(rel), "sectionals"))
    for d, st, _code in (_style_live().get(key) or [])[-6:]:
        if d not in {r[0] for r in runs}: runs.append((d, st, "result comment"))
    seen = {r[0] for r in runs}
    for rc in (h.get("style_comments") or []) or ([{"date": (h.get("last_run") or {}).get("date"), "comment": (h.get("last_run") or {}).get("comment")}]):
        s = style_from_comment(rc.get("comment"))
        if s and rc.get("date") not in seen: runs.append((rc.get("date"), s, "comment"))
    runs = sorted(runs, key=lambda r: r[0] or "", reverse=True)[:4]
    if not runs: return None
    v = [STYLE_ORDER[r[1]] for r in runs]
    avg = sum(v) / len(v)
    style = ["led", "prominent", "mid-division", "held up"][min(3, int(round(avg)))]
    consistent = max(v) - min(v) <= 1
    label = STYLE_TEXT[style] + ("" if consistent or len(runs) == 1 else " (varies)")
    return dict(style=style, label=label, runs=runs, n=len(runs), consistent=consistent, avg=round(avg, 2))


def race_overview(race, amap=None):
    """Short race preview: likely pace, the main contenders and why the selection was chosen."""
    rs = race.get("runners") or []
    pred = race.get("prediction") or {}
    for h in rs:
        if "style_info" not in h: h["style_info"] = running_style(h)
    known = [h for h in rs if h.get("style_info")]
    leaders = [h for h in known if h["style_info"]["avg"] <= 0.6]
    P = []
    nm = lambda hs: ", ".join(h["horse"] for h in hs[:-1]) + (" and " if len(hs) > 1 else "") + hs[-1]["horse"]
    gtxt = f" on {nice_going(race.get('going'))}" if race.get("going") else ""
    s = f"{race.get('n', len(rs))}-runner {race.get('code')} handicap over {race.get('distance')}{gtxt}. "
    if len(known) < max(3, len(rs) // 2):
        s += f"Pace: not enough running-style evidence to call it (style known for {len(known)} of {len(rs)})."
        pace = "unknown"
    elif not leaders:
        pace = "slow"; s += "Pace: no habitual front-runner in the line-up, so this could be steadily run and favour those ridden close to the pace."
    elif len(leaders) == 1:
        pace = "lone leader"; s += f"Pace: {leaders[0]['horse']} looks the only natural front-runner and could get an easy lead."
    elif len(leaders) == 2:
        pace = "fair"; s += f"Pace: {nm(leaders)} usually go forward, so expect an even gallop."
    else:
        pace = "strong"; s += f"Pace: {len(leaders)} likely pace-setters ({nm(leaders)}), so it could be strongly run, which helps those held up."
    P.append(s + " (In our backtest, a horse's usual running position only loosely predicts where it races next time, so treat this as a guide.)")
    lead = [h for h in rs if h.get("verdict") == "Leading claims"]
    ew = [h for h in rs if h.get("verdict") == "Each-way claims"][:3]
    if lead or ew:
        s = ""
        if lead: s += f"Main contenders on the review: {nm(lead)}."
        if ew: s += f" Each-way claims: {nm(ew)}."
        opp = [h for h in rs if h.get("verdict") == "Opposable" and h.get("morning_price") and h["morning_price"] <= 6]
        if opp: s += f" Short-priced but opposable: {nm(opp)}."
        P.append(s.strip())
    sel = next((h for h in rs if h["horse"] == pred.get("selection")), None)
    if sel:
        why = "; ".join(sel.get("positives", [])[:4])
        s = f"Selection: {sel['horse']}" + (f" ({frac_price(sel['morning_price'])})" if sel.get("morning_price") else "") + "."
        if why: s += f" Chosen because: {why}."
        if sel.get("negatives"): s += f" The worry: {sel['negatives'][0]}."
        si = sel.get("style_info")
        if si and pace in ("strong",) and si["style"] in ("led", "prominent"): s += " It races up with the pace, which may be a disadvantage if the gallop is strong."
        if si and pace in ("slow", "lone leader") and si["style"] == "held up": s += " It is usually held up, which may leave it with ground to make up if the pace is steady."
        if si and pace == "lone leader" and leaders and leaders[0] is sel: s += " It could get its own way in front."
        conf = pred.get("confidence")
        s += {"strong": " Confidence: strong - it is the only horse with Leading claims.",
              "open race": " Confidence: open race - another horse has an equally good review.",
              "no selection": " Confidence: low - no horse has a positive enough review."}.get(conf, "")
        P.append(s)
        if pred.get("dangers"): P.append("Dangers: " + ", ".join(pred["dangers"]) + ".")
    return dict(paras=P, pace=pace, leaders=[h["horse"] for h in leaders])
