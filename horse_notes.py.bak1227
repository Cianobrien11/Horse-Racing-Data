"""horse_notes.py - two per-horse additions (9 Dec 2026).

1. debut_mark(h, race): a horse running in a handicap for the first time.
   For each of its last two races (franked / franked2 on the locked card) take the rivals that now
   have a mark, and work out the level our horse ran to from where it finished against them:
       level = rival's mark - (lengths it finished behind that rival x lb per length) + weight difference
   (only rivals within 12 lengths of it, so the comparison is close enough to mean something).
   The median across rivals is that race's figure; the best race is compared with the mark it was given.
   Uses the rival's LATEST mark (what it is running off now), or its mark that day if no later one.

2. summary(h, race, amap): a short "quick take" for the Racecards page - form, last run, how that
   form is working out, the handicap picture, the price - built only from evidence already on the card.
Neither feeds the verdict: they describe the evidence, they don't score it.
"""
import re
import statistics as st

_WORDS = {"nose": 0.05, "nse": 0.05, "short head": 0.1, "shd": 0.1, "sh": 0.1, "head": 0.2, "hd": 0.2,
          "neck": 0.3, "nk": 0.3, "dht": 0.0, "dist": 30.0}


def _bl(b):
    """Beaten distance in lengths (accepts '3.25', '3 1/4', 'nk', 'hd' ...)."""
    if b is None: return None
    s = str(b).strip().lower().replace("l", "").strip()
    if s in _WORDS: return _WORDS[s]
    m = re.fullmatch(r"(\d+)?\s*(?:(\d+)/(\d+))?", s)
    try:
        if m and (m.group(1) or m.group(2)):
            return float(m.group(1) or 0) + (float(m.group(2)) / float(m.group(3)) if m.group(2) else 0.0)
        return float(s)
    except Exception:
        return None


def _furl(d):
    f = 0.0
    for p, k in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        m = re.search(p, str(d or ""))
        if m: f += float(m.group(1)) * k
    return f or None


def _lpl(f, code):
    """Pounds per length by trip (same scale as handicap_assess)."""
    if not f: return 2.0
    if code == "flat":
        return 3.0 if f <= 5.5 else 2.5 if f <= 6.5 else 2.25 if f <= 7.5 else 2.0 if f <= 8.5 else 1.75 if f <= 10.5 else 1.5 if f <= 12.5 else 1.25 if f <= 14.5 else 1.0
    return 2.0 if f <= 17 else 1.75 if f <= 21 else 1.5 if f <= 25 else 1.25


def _fam(code): return "flat" if code == "flat" else "jumps"


def _ord(n):
    try: n = int(n)
    except Exception: return str(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def is_debut(h, race):
    code = race.get("code"); d = race.get("date", "9999")
    rows = [r for r in (h.get("form_rows") or []) if (r.get("date") or "") < d]
    return not any(r.get("or_") for r in rows if _fam(r.get("code")) == _fam(code))


def debut_mark(h, race):
    if not is_debut(h, race): return None
    today = (h.get("mark") or {}).get("today")
    if not today: return None
    code = race.get("code")
    races = []
    for key, lab in (("franked", "last race"), ("franked2", "second-last race")):
        fr = h.get(key)
        if not fr: continue
        mine = fr.get("mine") or {}
        pos = mine.get("pos")
        if not pos: continue
        L_me = 0.0 if pos == 1 else _bl(mine.get("beaten"))
        if L_me is None: continue
        lpl = _lpl(_furl(mine.get("dist")), code)
        ests = []
        for d in fr.get("details") or []:
            if not d.get("pos"): continue
            # use a mark in the SAME code family only (a flat mark says nothing about a hurdle mark)
            M = None
            sr = d.get("since_runs") or []
            same_fam = [q.get("or_") for q in reversed(sr) if q.get("or_") and _fam(q.get("code")) == _fam(code)]
            if same_fam: M = same_fam[0]
            elif not sr:
                # older cards have no per-run detail: accept or_now only when the mark is plausible for this race
                cand = d.get("or_now") or d.get("or_then")
                if cand and abs(cand - today) <= 25: M = cand
            if not M: continue
            L_r = 0.0 if d["pos"] == 1 else _bl(d.get("beaten"))
            if L_r is None: continue
            diff = L_me - L_r                    # + = that rival finished ahead of our horse
            if abs(diff) > 12: continue
            w = 0
            if mine.get("weight") and d.get("weight"):
                w = max(-10, min(10, mine["weight"] - d["weight"]))   # carried more = ran better than the margin
            nm = d.get("horse") or ""
            ests.append(dict(horse="(name not read)" if re.match(r"^\(?[\d/ .]+\)?\s*l?$", nm.strip()) else re.sub(r"\s*\([A-Z]{2,3}\)$", "", nm),
                             pos=d["pos"], mark=M, latest=bool(d.get("or_now")), lengths=round(diff, 2), weight=w,
                             level=round(M - diff * lpl + w)))
        if not ests: continue
        lv = [e["level"] for e in ests]
        races.append(dict(which=lab, date=fr.get("date"), dist=mine.get("dist"), pos=pos, beaten=mine.get("beaten"),
                          field=mine.get("field"), n=len(ests), level=round(st.median(lv)), lo=min(lv), hi=max(lv),
                          rough=(L_me or 0) > 15, rivals=sorted(ests, key=lambda e: e["pos"])))
    if not races:
        return dict(today=today, races=[], call="No comparison yet", cls="n", tag=None, confidence="None",
                    text=f"Handicap debut off {today}. None of the horses it finished near have a mark yet, so there is nothing to compare its mark with.")
    good = [r for r in races if not r["rough"]] or races
    best = max(good, key=lambda r: r["level"])
    gap = best["level"] - today
    if abs(gap) > 20:
        return dict(today=today, races=races, best=best, gap=gap, call="Comparison unreliable", cls="n", tag=None, confidence="Very low",
                    text=f"Handicap debut off {today}. The horses it ran against point to about {best['level']}, {gap:+d} lb away from its mark - "
                         "too far apart to trust (usually a different type of race or a mark from another code).")
    n = sum(r["n"] for r in races)
    if gap >= 4: call, cls, tag = "Mark may be lenient", "g", "n: debut mark lenient"
    elif gap <= -4: call, cls, tag = "Mark looks harsh", "r", "n: debut mark harsh"
    else: call, cls, tag = "Mark looks about right", "a", "n: debut mark fair"
    conf = "Very low" if n <= 1 else "Low" if n <= 3 or best["rough"] else "Moderate"
    pos_txt = "won" if best["pos"] == 1 else f"{_ord(best['pos'])}, beaten {best['beaten']} l"
    text = (f"Handicap debut off {today}. On its best recent run ({best['which']}, {pos_txt}) the horses it finished near "
            f"are now rated so that it ran to about {best['level']} ({best['n']} rival{'s' if best['n'] != 1 else ''}, range {best['lo']}-{best['hi']}). "
            f"That is {gap:+d} lb against the mark it was given: {call.lower()}.")
    if best["rough"]: text += " It was well beaten that day, so treat the figure as rough."
    return dict(today=today, races=races, best=best, gap=gap, call=call, cls=cls, tag=tag, confidence=conf, text=text)


# ----------------------------------------------------------------------------------------------------------
_BADNAMES = re.compile(r"^[A-Z][\w'.\- ]{0,30}\s(?:&|and)\s[A-Z][\w'.\- ]{0,30}$")
_FR = [(1.5, "1/2"), (1.67, "4/6"), (1.8, "4/5"), (2.0, "Evs"), (2.25, "5/4"), (2.5, "6/4"), (2.75, "7/4"), (3.0, "2/1"), (3.5, "5/2"),
       (4.0, "3/1"), (4.5, "7/2"), (5.0, "4/1"), (5.5, "9/2"), (6.0, "5/1"), (7.0, "6/1"), (8.0, "7/1"), (9.0, "8/1"), (10.0, "9/1"),
       (11.0, "10/1"), (13.0, "12/1"), (15.0, "14/1"), (17.0, "16/1"), (21.0, "20/1"), (26.0, "25/1"), (34.0, "33/1"), (51.0, "50/1"), (101.0, "100/1")]


def _fr(d): return min(_FR, key=lambda z: abs(1 / z[0] - 1 / d))[1] if d else None


def _course(code_, amap):
    if not code_: return None
    slug = (amap or {}).get(code_)
    return slug.replace("-", " ").title() if slug else code_


def _short_comment(c):
    c = (c or "").strip()
    if len(c) < 15 or _BADNAMES.match(c) or c.lower().startswith(("winning time", "miss ", "mr ")): return None
    c = c[0].lower() + c[1:]
    return c if len(c) <= 90 else c[:87].rsplit(",", 1)[0] + "..."


_WORK = {
    "Stronger than the result suggests": "working out well - a horse it beat has won since",
    "Form well confirmed": "franked - rivals have won since",
    "Form confirmed": "working out",
    "Some support": "getting some support",
    "Form not confirmed": "not working out",
}


def summary(h, race, amap=None):
    """List of (label, text) lines for the Racecards quick take."""
    A = h.get("assess") or {}
    out = []
    lr = h.get("last_run") or {}
    fs = h.get("form_string")
    days = lr.get("days")
    # 1. form + last run
    if lr.get("pos"):
        bits = []
        p_ = lr["pos"]
        res = ("won" if str(p_) == "1" else f"finished {_ord(p_)}" + (f" of {lr['field']}" if lr.get("field") else "") +
               (f", beaten {lr['beaten']} l" if lr.get("beaten") and str(p_) != "1" else "")) if str(p_).isdigit() else f"failed to finish ({p_})"
        where = _course(lr.get("course"), amap)
        bits.append(f"Last time ({days} days ago) it {res}" if days is not None else f"Last time it {res}")
        if where: bits[-1] += f" at {where}"
        if lr.get("going"): bits[-1] += f" on {str(lr['going']).lower()}"
        if lr.get("or"): bits[-1] += f", off {lr['or']}"
        cm = _short_comment(lr.get("comment"))
        if cm: bits[-1] += f" ({cm})"
        out.append(("Form", (f"{fs}. " if fs else "") + bits[0] + "."))
    elif fs:
        out.append(("Form", f"{fs}."))
    # 2. how that form is working out
    R = A.get("rs1")
    if R:
        P = R.get("perf") or {}
        call = R.get("call") or ""
        base = call.replace(" - but it was well beaten", "")
        if P.get("runs"):
            txt = f"That race is {_WORK.get(base, base.lower())}: rivals have {P.get('wins', 0)} win{'s' if P.get('wins') != 1 else ''} and {P.get('places', 0)} top-three finish{'es' if P.get('places') != 1 else ''} from {P['runs']} runs since"
            if P.get("win_behind"): txt += f", {P['win_behind']} of the winners from behind it"
            txt += "."
            if "well beaten" in call: txt = txt.replace("working out well - a horse it beat has won since", "working out").replace("franked - rivals have won since", "working out") + " It was well beaten, though, so that counts for less."
        else:
            txt = "Too early to say - none of the horses from that race have run since."
        R2 = A.get("rs2")
        if R2 and (R2.get("perf") or {}).get("runs") and R2.get("call"):
            txt += f" The race before is {_WORK.get(R2['call'].replace(' - but it was well beaten', ''), R2['call'].lower())}."
        out.append(("Working out", txt))
    # 3. handicap picture (debut gets its own line)
    D = A.get("debut")
    if D:
        out.append(("Handicap debut", D["text"]))
    else:
        mk = h.get("mark") or {}; HC = A.get("hcap") or {}
        if mk.get("today"):
            t = f"Runs off {mk['today']}"
            ch = mk.get("change")
            if ch and not mk.get("check"): t += f" ({'down' if ch < 0 else 'up'} {abs(ch)} lb since last run)"
            if mk.get("last_win"):
                d_ = mk["today"] - mk["last_win"]
                t += f", {abs(d_)} lb {'below' if d_ < 0 else 'above'} its last winning mark" if d_ else ", the same as its last winning mark"
            t += "."
            if HC.get("cat"): t += f" Handicap view: {HC['cat'].lower()}."
            out.append(("Handicap", t))
    # 4. strongest for / against
    pos = [p for p in (A.get("pos") or []) if p][:3]
    neg = [n for n in (A.get("neg") or []) if n][:2]
    cap = lambda z: z[0].upper() + z[1:]
    if pos: out.append(("For", cap("; ".join(plain(p).rstrip(".") for p in pos)) + "."))
    if neg: out.append(("Against", cap("; ".join(plain(n).rstrip(".") for n in neg)) + "."))
    # 5. price
    O = h.get("odds") or {}
    mp = h.get("morning_price")
    if mp and O.get("fair"):
        lab = O.get("label")
        out.append(("Price", f"Morning {_fr(mp)}, we make it {O['fair']}" + (f" - {lab.lower()}." if lab and lab != "Fair" else " - a fair price.")))
    elif mp:
        out.append(("Price", f"Morning {_fr(mp)}."))
    return out



# ----------------------------------------------------------------------------------------------------------
# Fit readings for the app's horse cards (9 Dec 2026). Each is a word (Strong / Good / Mixed / Weak / Unknown)
# with the reason beside it - deliberately NOT a number and NOT combined into one score.
def _lvl_cls(l): return {"Strong": "g", "Good": "g", "Mixed": "a", "Weak": "r"}.get(l, "n")


def last_runs(h, race, n=4):
    code = race.get("code"); d = race.get("date", "9999")
    rows = [r for r in (h.get("form_rows") or []) if (r.get("date") or "") < d]
    same = [r for r in rows if _fam(r.get("code")) == _fam(code)] or rows
    return [dict(date=r.get("date"), course=r.get("course"), dist=r.get("dist"), going=r.get("going"), cl=r.get("cl"),
                 pos=r.get("pos_token"), field=r.get("field"), beaten=r.get("beaten"), or_=r.get("or_"),
                 sp=_fr(r.get("sp_dec")) if r.get("sp_dec") else None) for r in same[:n]]


def fits(h, race):
    A = h.get("assess") or {}
    out = []
    # 1. form
    lr = last_runs(h, race, 4)
    pos = [int(r["pos"]) if str(r["pos"]).isdigit() else 99 for r in lr]
    if not lr:
        out.append(("Form", "Unknown", "No runs in this type of race yet."))
    else:
        top3 = sum(1 for p_ in pos if p_ <= 3); last = pos[0]
        bl0 = _bl(lr[0].get("beaten")) if last != 1 else 0
        if top3 >= 2 and (last <= 3 or (bl0 is not None and bl0 <= 4)): lv = "Strong"
        elif top3 >= 1 or (bl0 is not None and bl0 <= 5): lv = "Good" if top3 >= 2 or last <= 3 else "Mixed"
        else: lv = "Weak"
        out.append(("Form", lv, f"Last {len(lr)}: " + "-".join(str(r["pos"]) for r in lr) + f" ({top3} top-three)" +
                    (f"; beaten {lr[0]['beaten']} l last time" if last != 1 and lr[0].get("beaten") else "; won last time" if last == 1 else "")))
    # 2. conditions (going / track / trip)
    su = (A.get("suit") or {}).get("label") or ""
    lv = {"Well suited": "Strong", "Suited": "Good", "Questionable": "Weak"}.get(su, "Unknown" if "unknown" in su.lower() or not su else "Mixed")
    bits = []
    for lab, key in (("going", "going_record"), ("track", "course_record"), ("trip", "trip_record")):
        m = re.match(r"(\d+) runs?, (\d+) wins?, (\d+) placed", h.get(key) or "")
        if m: bits.append(f"{lab} {m.group(2)}-{m.group(1)}" + (f" ({m.group(3)} placed)" if m.group(3) != "0" else ""))
        else: bits.append(f"{lab} untried")
    out.append(("Conditions", lv, (su + ": " if su else "") + ", ".join(bits) + " (wins-runs)"))
    # 3. pace fit
    S = race.get("shape") or {}; pace = S.get("pace"); st_ = (h.get("style_info") or {})
    sty = st_.get("style"); nrun = st_.get("n") or 0
    if not sty or pace in (None, "unknown"):
        out.append(("Pace", "Unknown", "No pace forecast for this race." if sty else "Running style not known yet."))
    else:
        if pace == "strong": lv, why = ({"held up": ("Good", "a strong pace should help a hold-up horse"),
                                        "mid-division": ("Good", "sits off a pace that may be too quick"),
                                        "prominent": ("Mixed", "close to a contested lead"),
                                        "led": ("Weak", "likely to be taken on for the lead")}[sty])
        elif pace == "slow": lv, why = ({"led": ("Strong", "may get an easy lead in a steadily run race"),
                                        "prominent": ("Good", "handy position suits a slow pace"),
                                        "mid-division": ("Mixed", "may need to be closer than usual"),
                                        "held up": ("Weak", "could be left with too much to do")}[sty])
        else: lv, why = ("Mixed", "even gallop expected - no pace bias either way")
        if nrun <= 1 and lv in ("Strong", "Good"): lv = "Mixed"; why += " (style from one run only)"
        out.append(("Pace", lv, f"Usually {sty}; {pace} pace expected - {why}."))
    # 4. mark
    HC = A.get("hcap") or {}
    if HC.get("cat"):
        lv = {"g": "Good", "a": "Mixed", "r": "Weak"}.get(HC.get("cat_cls"), "Unknown")
        out.append(("Mark", lv, HC["cat"] + (f" - {HC['why']}" if HC.get("why") else "")))
    elif (A.get("debut") or {}).get("call"):
        D = A["debut"]; out.append(("Mark", {"g": "Good", "a": "Mixed", "r": "Weak"}.get(D.get("cls"), "Unknown"), "Handicap debut: " + D["call"].lower()))
    return [dict(name=a, level=b, cls=_lvl_cls(b), why=c) for a, b, c in out]



# ----------------------------------------------------------------------------------------------------------
# Plain-English rewording of the review's positives / negatives (10 Dec 2026) - display only.
_REWORD = [
    (r"^second-last run form franked: (\d+) winner\(s\) since from (\d+) horses? around it", lambda m: f"the race before last has produced {m[1]} winner{'s' if m[1] != '1' else ''} since"),
    (r"^last-run form franked: (\d+) winner\(s\) since from (\d+) horses? around it", lambda m: f"its last race has produced {m[1]} winner{'s' if m[1] != '1' else ''} since"),
    (r"^last-run form not franked: (\d+) wins? from (\d+) runs since", lambda m: f"nothing from its last race has won since ({m[2]} runs)"),
    (r"^dropped (\d+) lb since last run \(backtest warning group\)", lambda m: f"dropped {m[1]} lb - big drops usually follow poor runs"),
    (r"^dropped (\d+) lb since last run", lambda m: f"{m[1]} lb lower than last time"),
    (r"^placed off (\d+) in the last year - runs (\d+) lb lower today", lambda m: f"placed off {m[1]} this year and runs {m[2]} lb lower"),
    (r"^consistent: placed (\d+) of last (\d+)", lambda m: f"placed in {m[1]} of its last {m[2]}"),
    (r"^has won off (\d+) or higher", lambda m: f"has won off {m[1]}"),
    (r"^(\d+) wins? in last (\d+)", lambda m: f"{m[1]} win{'s' if m[1] != '1' else ''} in its last {m[2]}"),
    (r"^proven at this trip \((\d+)-(\d+) from (\d+)\)", lambda m: f"won {m[1]} of {m[3]} at the trip"),
    (r"^proven at this track \((\d+)-(\d+) from (\d+)\)", lambda m: f"won {m[1]} of {m[3]} at the course"),
    (r"^proven on ([a-z\- ]+) \((\d+)-(\d+) from (\d+)\)", lambda m: f"won {m[2]} of {m[4]} on {m[1]}"),
    (r"^on a winning mark: (\d+) vs last win off (\d+)", lambda m: (lambda d: "back on its last winning mark" if d == 0 else f"{abs(d)} lb {'below' if d < 0 else 'above'} its last winning mark")(int(m[1]) - int(m[2]))),
    (r"^only (\d+) lb above last winning mark \((\d+)\)", lambda m: f"just {m[1]} lb above its last winning mark"),
    (r"^(\d+) lb above highest winning mark \((\d+)\)", lambda m: f"{m[1]} lb higher than it has ever won off"),
    (r"^dropping in class \(C(\d) to C(\d)\)", lambda m: f"down in class (Class {m[1]} to {m[2]})"),
    (r"^last-run excuse/eye-catcher: (.+)", lambda m: f"caught the eye last time ({m[1]})"),
    (r"^last-run negatives: (.+)", lambda m: f"{m[1]} last time"),
    (r"^bottom half on each of last (\d+) runs", lambda m: f"in the bottom half on each of its last {m[1]} runs"),
    (r"^off (\d+) days", lambda m: f"{m[1]} days off"),
    (r"^(\d+) places from (\d+) at this trip", lambda m: f"placed {m[1]} times in {m[2]} runs at the trip"),
    (r"^(\d+) places from (\d+) at this track", lambda m: f"placed {m[1]} times in {m[2]} runs at the course"),
    (r"^(\d+) places from (\d+) on ([a-z\- ]+)", lambda m: f"placed {m[1]} times in {m[2]} runs on {m[3]}"),
]


def plain(txt):
    t = (txt or "").strip()
    for pat, f in _REWORD:
        m = re.match(pat, t, re.I)
        if m:
            try:
                g = [m.group(0)] + list(m.groups())
                return f(g)
            except Exception:
                break
    return t


def bet_decision(h, race):
    """Separate the ABILITY verdict from the BETTING decision (descriptive, never a tip)."""
    v = h.get("verdict"); O = h.get("odds") or {}; lab = O.get("label"); mp = h.get("morning_price")
    ability = {"Leading claims": "Leading contender", "Each-way claims": "Place contender", "Needs to improve": "Needs to improve", "Opposable": "Opposable"}.get(v, "-")
    if not mp: bet = ("No price yet", "n")
    elif lab == "Shorter than it should be": bet = ("Too short for its chance", "r")
    elif lab == "Looks overpriced" and v in ("Leading claims", "Each-way claims"): bet = ("Price looks generous", "g")
    elif lab == "Looks overpriced": bet = ("Bigger than we'd expect - weak case", "a")
    elif v == "Leading claims" and mp <= 3.0: bet = ("Short enough - fair at best", "a")
    elif v == "Each-way claims" and 6.0 <= mp <= 17.0 and (race.get("n") or 0) >= 8: bet = ("Each-way price", "a")
    elif v == "Opposable" and mp <= 6.0: bet = ("Opposable at a short price", "r")
    else: bet = ("Fair price", "n")
    return dict(ability=ability, bet=bet[0], bet_cls=bet[1])
