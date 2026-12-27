"""factor_tracker.py - "what's working" by race type (flat / hurdle / chase).

1. new_tags(h, race): extra pre-race tags computed from the LOCKED card only
   (market move uses morning price -> SP and is labelled as a post-race market tag).
2. factor_table(log, cards): every tag x race type -> runners, winners, win %, SP-implied %,
   A/E, ROI, A/E in each half, status (Too few / Exploratory / Established / Warning).
3. Pre-declared forward tests (locked 2026-12-08): counted ONLY on races dated after the lock.

Run: python factor_tracker.py   -> writes factor_table.json + forward_tests.json
"""
import glob, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
PRED = os.path.join(HERE, "predictions")
LOG = os.path.join(HERE, "handicap_forward_log.jsonl")
LOCK_DATE = "2026-12-08"           # tests count only races on/after this date
NOT_UKIRE = ("happy-valley", "sha-tin", "meydan", "kranji")


def _fp(h):
    return h["fp"] if isinstance(h.get("fp"), int) else 99


# ---------------------------------------------------------------- new tags
def new_tags(h, race):
    """Pre-race tags from the locked card. Return list of 'n: ...' tags."""
    out = []
    card = h.get("card") or {}
    runners = [x for x in race.get("runners", []) if not (x.get("card") or {}).get("nr")]
    code = race.get("code")
    # age
    age = h.get("age")
    if isinstance(age, int):
        if code == "flat":
            out.append("n: age 3" if age <= 3 else "n: age 4-5" if age <= 5 else "n: age 6+")
        else:
            out.append("n: age 4-5" if age <= 5 else "n: age 6-8" if age <= 8 else "n: age 9+")
    # handicap debut / few handicap runs (runs with an OR in the same code)
    rows = [r for r in (h.get("form_rows") or []) if r.get("date", "") < race.get("date", "9")]
    hc = [r for r in rows if r.get("or_") and (r.get("code") == code or (code != "flat" and r.get("code") in ("hurdle", "chase")))]
    if not hc:
        out.append("n: handicap debut")
    elif len(hc) <= 2:
        out.append("n: 2nd or 3rd handicap run")
    # weight
    ws = [(x.get("card") or {}).get("weight_carried") or (x.get("card") or {}).get("weight_lbs") for x in runners]
    ws = [w for w in ws if isinstance(w, (int, float))]
    w = card.get("weight_carried") or card.get("weight_lbs")
    if ws and isinstance(w, (int, float)) and len(ws) >= 4:
        if w <= min(ws) + 1: out.append("n: bottom weight")
        elif w >= max(ws) - 1: out.append("n: top weight")
    lw = h.get("last_weight")
    if isinstance(lw, dict): lw = lw.get("weight_carried") or lw.get("weight_lbs")
    if isinstance(lw, (int, float)) and isinstance(w, (int, float)):
        if w <= lw - 5: out.append("n: 5+ lb less weight than last run")
        elif w >= lw + 5: out.append("n: 5+ lb more weight than last run")
    # draw (flat only): low / middle / high third of the field
    d = card.get("draw")
    n = len(runners)
    if code == "flat" and isinstance(d, int) and n >= 6:
        third = d / n
        out.append("n: low draw" if third <= 1 / 3 else "n: high draw" if third > 2 / 3 else "n: middle draw")
    # flat surface: all-weather vs turf (from today's going / course)
    if code == "flat":
        g_ = (race.get("going") or "").lower(); slug_ = (race.get("race_id") or "").split("|")[1] if race.get("race_id") else ""
        aw_ = slug_ in ("chelmsford-city", "wolverhampton", "dundalk") or (any(k in g_ for k in ("standard", "slow")) and not any(k in g_ for k in ("good", "soft", "firm", "heavy", "yielding")))
        out.append("n: flat all-weather" if aw_ else "n: flat turf")
    # last-furlong speed last time vs that field (from the locked card's sectionals; same race as last_run only)
    sec = (h.get("sectionals") or [None])[0] or {}
    if sec and sec.get("date") == (h.get("last_run") or {}).get("date") and sec.get("last1_rank") and (sec.get("n") or 0) >= 5:
        if sec["last1_rank"] <= max(1, round(sec["n"] * 0.25)): out.append("n: top-quarter last furlong last time")
        elif sec["last1_rank"] > sec["n"] / 2: out.append("n: bottom-half last furlong last time")
    try:
        import horse_notes as _HN
        D = _HN.debut_mark(h, race)
        if D and D.get("tag"): out.append(D["tag"])
    except Exception:
        pass
    return out


def market_tags(h):
    """Morning price -> SP move (known only after the off; a market signal, not a pre-race factor)."""
    mp, sp = h.get("morning_price"), h.get("sp")
    if not (isinstance(mp, (int, float)) and isinstance(sp, (int, float)) and mp > 1 and sp > 1):
        return []
    move = 1 / sp - 1 / mp                      # change in implied chance
    if move >= 0.03: return ["m: shortened in the market"]
    if move <= -0.03: return ["m: drifted in the market"]
    return ["m: price steady"]


# ---------------------------------------------------------------- loading
def load():
    log = {}
    if os.path.exists(LOG):
        for l in open(LOG, encoding="utf-8"):
            if l.strip():
                r = json.loads(l); log[r["race_id"]] = r
    cards = {}
    for f in glob.glob(os.path.join(PRED, "handicap_2*.json")):
        try:
            for r in json.load(open(f, encoding="utf-8")): cards[r["race_id"]] = r
        except Exception:
            pass
    races = [r for r in log.values() if r["race_id"].split("|")[1] not in NOT_UKIRE]
    races.sort(key=lambda r: r["race_id"])
    return races, cards


_BOX_CACHE = {}


def box_tags(card_races):
    """Which 'Best betting opportunities' box each horse appeared in, rebuilt from the LOCKED card of that day."""
    key = tuple(sorted(r["race_id"] for r in card_races))
    if key in _BOX_CACHE: return _BOX_CACHE[key]
    out = {}
    try:
        import copy
        import handicap_assess as HA
        rs = []
        for r in copy.deepcopy(card_races):
            try: HA.enrich_race(r); rs.append(r)
            except Exception: pass
        for box, items in (HA.opportunities(rs) or {}).items():
            for it in items or []:
                out.setdefault((it.get("rid", "").replace("-", "|", 2), it.get("horse")), []).append(box)
    except Exception:
        pass
    _BOX_CACHE[key] = out
    return out


def runner_rows(races, cards):
    """One row per settled runner: code, date, sp, fp, full tag set (logged + new + market)."""
    rows = []
    for r in races:
        c = cards.get(r["race_id"], {})
        ch = {x["horse"]: x for x in c.get("runners", [])}
        book = sum(1 / h["sp"] for h in r.get("runners", []) if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1) or 1.0
        for h in r.get("runners", []):
            if not (isinstance(h.get("sp"), (int, float)) and h["sp"] > 1): continue
            x = ch.get(h["horse"], {})
            tags = set(h.get("tags", []))
            if x:
                tags |= set(new_tags(x, c))
                tags |= set(market_tags(dict(morning_price=x.get("morning_price"), sp=h["sp"])))
            if h.get("v1_verdict"):      # card locked under v7 (from 24 Dec): locked verdict tests keep using v1
                tags.add("verdict: " + h["v1_verdict"])
                if h.get("verdict"): tags.add("verdict v7: " + h["verdict"])
            elif h.get("verdict"): tags.add("verdict: " + h["verdict"])
            _od = (x.get("odds") or {}) if x else {}
            if _od.get("label"): tags.add("o: " + _od["label"])
            _ra = _od.get("ratio")
            if isinstance(_ra, (int, float)):
                tags.add("r: " + ("below 0.80" if _ra < 0.80 else "0.80-1.05" if _ra < 1.05 else "1.05-1.20" if _ra < 1.20 else "1.20+"))
            if r["race_id"][:10] >= "2026-12-12":
                day = [c_ for k_, c_ in cards.items() if k_[:10] == r["race_id"][:10]]
                for b_ in box_tags(day).get((r["race_id"], h["horse"]), []): tags.add("box: " + b_)
            _ord = sorted([q["sp"] for q in r.get("runners", []) if isinstance(q.get("sp"), (int, float)) and q["sp"] > 1])
            if len(_ord) >= 3 and h["sp"] == _ord[1] and _ord[0] != _ord[1] and _ord[1] != _ord[2]: tags.add("m: 2nd favourite")
            rows.append(dict(ours=(_od.get("chance") / 100) if _od.get("chance") else None, mkt=(_od.get("market") / 100) if _od.get("market") else None, code=r.get("code"), date=r["race_id"][:10], sp=h["sp"], fp=_fp(h), p=(1 / h["sp"]) / book,
                             rank=h.get("rank"), verdict=h.get("verdict"), tags=tags, race_id=r["race_id"],
                             conf=r.get("confidence"), sel=h["horse"] == r.get("top")))
    return rows


# ---------------------------------------------------------------- table
def _stat(rs):
    n = len(rs); w = sum(1 for x in rs if x["fp"] == 1)
    e = sum(x["p"] for x in rs)            # market chance with the bookmaker margin removed
    pl = sum((x["sp"] - 1) if x["fp"] == 1 else -1 for x in rs)
    return n, w, e, pl


def status(n, w, ae, ae1, ae2):
    if n < 30 or w < 5: return "Too few"
    if n >= 200 and w >= 20 and ae1 is not None and ae2 is not None:
        if ae >= 1.1 and ae1 >= 1.0 and ae2 >= 1.0: return "Established"
        if ae <= 0.85 and ae1 <= 1.0 and ae2 <= 1.0: return "Established negative"
    return "Exploratory"


def factor_table(rows):
    dates = sorted({x["date"] for x in rows})
    mid = dates[len(dates) // 2] if dates else ""
    out = {}
    for code in ("all", "flat", "hurdle", "chase"):
        sub = [x for x in rows if code == "all" or x["code"] == code]
        if not sub: continue
        bn, bw, be, _ = _stat(sub)
        tags = sorted({t for x in sub for t in x["tags"]})
        tab = []
        for t in tags:
            rs = [x for x in sub if t in x["tags"]]
            n, w, e, pl = _stat(rs)
            if n < 15: continue
            a = [x for x in rs if x["date"] < mid]; b = [x for x in rs if x["date"] >= mid]
            ae1 = (_stat(a)[1] / _stat(a)[2]) if a and _stat(a)[2] else None
            ae2 = (_stat(b)[1] / _stat(b)[2]) if b and _stat(b)[2] else None
            ae = w / e if e else 0
            tab.append(dict(tag=t, label=label(t), group=group(t), runners=n, winners=w,
                            win=round(100 * w / n, 1), implied=round(100 * e / n, 1), ae=round(ae, 2),
                            roi=round(100 * pl / n, 1),
                            ae1=round(ae1, 2) if ae1 is not None else None, ae2=round(ae2, 2) if ae2 is not None else None,
                            status=status(n, w, ae, ae1, ae2)))
        tab.sort(key=lambda d: -d["ae"])
        out[code] = dict(races=len({x["race_id"] for x in sub}), runners=bn, winners=bw,
                         base_ae=round(bw / be, 2) if be else None, rows=tab, n_tests=len(tab), mid=mid)
    return out


LABELS = {
    "extra: x_first_headgear": "First-time headgear", "untried_trip": "Untried at the trip",
    "extra: x_c_winner": "Course winner", "extra: x_d_winner": "Distance winner", "extra: x_cd_winner": "Course & distance winner",
    "extra: m_surface_switch_winner": "Switching back to a surface it has won on", "suit: Suited": "Suited to conditions",
    "suit: Well suited": "Well suited to conditions", "suit: Questionable": "Conditions questionable",
    "hcap: On the up": "Handicap: on the up", "hcap: Unproven off a mark": "Handicap: unproven off its mark",
    "extra: x_beaten_fav": "Beaten favourite last time", "proven_going": "Proven on the going", "proven_track": "Proven at the track",
    "proven_trip": "Proven at the trip", "extra: sect_fast_finisher": "Fast finisher (sectionals)",
    "extra: m_long_losing_run": "Long losing run", "extra: m_big_softer_switch": "Big switch to softer ground",
    "extra: x_up_in_trip": "Stepping up in trip", "extra: x_down_in_trip": "Dropping in trip",
    "well_above_highest_win": "Well above highest winning mark", "extra: m_nonfin_2plus": "2+ recent non-finishes",
    "extra: x_good_jumper": "Good jumper (Race IQ)", "extra: x_poor_jumper": "Poor jumper (Race IQ)",
    "extra: m_lowest_mark": "Lowest mark for some time", "class_drop": "Dropping in class", "class_rise": "Rising in class",
    "extra: x_back_on_winning_going": "Back on winning going", "extra: x_won_at_class": "Has won at this class",
    "form_franked": "Last-run form franked", "extra: m_wins_fresh": "Wins when fresh", "extra: m_career_high": "Career-high mark",
    "near_last_win_mark": "Near last winning mark", "on_or_below_last_win_mark": "On or below last winning mark",
    "poor_track": "Poor record at the track", "poor_trip": "Poor record at the trip", "poor_going": "Poor record on the going",
    "hcap: Dropping - out of form": "Mark dropping - out of form", "never_won_hcap": "Never won a handicap",
    "reliability: Very low": "Evidence very low", "reliability: Low": "Evidence low", "headgear": "Wears headgear",
    "comment_negative": "Negative last-run comment", "comment_excuse": "Excuse in last-run comment",
    "recent_winner": "Won in last 6 runs", "long_absence": "Long absence", "jockey claim": "Jockey claim",
    "extra: x_claimer_replaces": "Claimer replaces usual jockey", "extra: m_placed_3of4": "Placed in 3 of last 4",
}


def label(t):
    if t in LABELS: return LABELS[t]
    if t.startswith(("n: ", "m: ")): return t[3:].capitalize()
    if t.startswith("verdict: "): return "Verdict: " + t[9:]
    if t.startswith("hcap: "): return "Handicap: " + t[6:].lower()
    if t.startswith("suit: "): return "Suitability: " + t[6:].lower()
    if t.startswith("reliability: "): return "Evidence " + t[13:].lower()
    return t.replace("extra: ", "").replace("x_", "").replace("m_", "").replace("sect_", "sectionals: ").replace("_", " ").capitalize()


def group(t):
    if t.startswith("n: "): return "New"
    if t.startswith("m: "): return "Market (after the off)"
    if t.startswith("verdict: "): return "Verdict"
    if t.startswith(("hcap", "near_last", "on_or_below", "well_above", "dropped", "raised", "won_off", "placed_off", "never_won")) or "mark" in t: return "Handicap"
    if "sect_" in t or "jumper" in t: return "Sectionals / jumping"
    if t.startswith(("proven", "poor_", "untried", "suit")) or "going" in t or "trip" in t or "_c_" in t or "_d_" in t or "_cd_" in t: return "Conditions"
    if "class" in t: return "Class"
    if "franked" in t or "form" in t or "comment" in t or "winner" in t or "losing" in t or "nonfin" in t or "placed" in t: return "Form"
    return "Other"


# ---------------------------------------------------------------- predicted-odds calibration (10 Dec 2026)
BANDS = [(0, .05, "under 5%"), (.05, .10, "5-10%"), (.10, .15, "10-15%"), (.15, .20, "15-20%"), (.20, .30, "20-30%"), (.30, 1.01, "30%+")]


def calibration(rows):
    """Do horses we give X% win about X% of the time? Only runners whose LOCKED card had our odds."""
    rs = [x for x in rows if x.get("ours")]
    out = []
    for lo, hi, lab in BANDS:
        b = [x for x in rs if lo <= x["ours"] < hi]
        if not b: continue
        n = len(b); w = sum(1 for x in b if x["fp"] == 1)
        exp = sum(x["ours"] for x in b); mexp = sum(x["mkt"] or x["p"] for x in b)
        out.append(dict(band=lab, runners=n, winners=w, said=round(100 * exp / n, 1), actual=round(100 * w / n, 1),
                        market=round(100 * mexp / n, 1), ratio=round(w / exp, 2) if exp else None))
    import math
    ll_us = sum(math.log(max(x["ours"] if x["fp"] == 1 else 1 - x["ours"], 1e-6)) for x in rs)
    ll_mk = sum(math.log(max((x["mkt"] or x["p"]) if x["fp"] == 1 else 1 - (x["mkt"] or x["p"]), 1e-6)) for x in rs)
    return dict(runners=len(rs), races=len({x["race_id"] for x in rs}), bands=out,
                better_than_market=(ll_us > ll_mk) if rs else None, ll_us=round(ll_us, 1), ll_mk=round(ll_mk, 1))


# ---------------------------------------------------------------- pre-declared forward tests
# LOCKED 2026-12-08 from the 233-race review. Do not edit a test once locked: add a new one with a new id.
TESTS = [
    dict(id="T01", code="flat", tag="verdict: Leading claims", desc="Flat: Leading claims runners", was="A/E 1.17, +12% (162 runners)"),
    dict(id="T02", code="flat", tag="extra: x_first_headgear", desc="Flat: first-time headgear", was="A/E 1.52 (49 runners)"),
    dict(id="T03", code="flat", tag="untried_trip", desc="Flat: untried at the trip", was="A/E 1.51 (68)"),
    dict(id="T04", code="flat", tag="suit: Suited", desc="Flat: suited to conditions", was="A/E 1.15 both halves (180)"),
    dict(id="T05", code="flat", tag="on_or_below_last_win_mark", desc="Flat: on/below last winning mark (expected NEGATIVE)", was="A/E 0.61 (367)", expect="neg"),
    dict(id="T06", code="hurdle", tag="extra: x_good_jumper", desc="Hurdles: good jumper (Race IQ)", was="A/E 1.29, +56% (90)"),
    dict(id="T07", code="hurdle", tag="extra: x_up_in_trip", desc="Hurdles: stepping up in trip", was="A/E 1.34 both halves (75)"),
    dict(id="T08", code="hurdle", tag="extra: m_lowest_mark", desc="Hurdles: lowest mark for some time", was="A/E 1.28 both halves (87)"),
    dict(id="T09", code="hurdle", tag="extra: m_long_losing_run", desc="Hurdles: long losing run", was="A/E 1.60 (49)"),
    dict(id="T10", code="hurdle", tag="sel", desc="Hurdles: our selection (expected NEGATIVE)", was="A/E 0.68, -47% (65)", expect="neg"),
    dict(id="T11", code="chase", tag="extra: x_d_winner", desc="Chases: distance winner", was="A/E 1.34 both halves (44)"),
    dict(id="T12", code="chase", tag="extra: m_career_high", desc="Chases: career-high mark", was="A/E 1.25 (51)"),
    dict(id="T13", code="all", tag="verdict: Opposable", desc="All: Opposable (expected NEGATIVE)", was="A/E 0.68 both halves (413)", expect="neg"),
    dict(id="T14", code="all", tag="selband_8_16", desc="All: selection priced 8/1-16/1 (expected NEGATIVE)", was="1 win from 45, A/E 0.24", expect="neg"),
    # combinations, locked 2026-12-08 (chosen because they make racing sense AND match single factors that held up)
    dict(id="T15", code="jumps", tag=("class_drop", "dropped_1to4"), desc="Hurdles & chases: dropping in class + dropped 1-4 lb", was="A/E 2.21 hurdles (44), 1.57 chases (46)"),
    dict(id="T16", code="chase", tag=("recent_winner", "extra: m_career_high"), desc="Chases: won in last 6 + career-high mark", was="A/E 1.69 (45)"),
    dict(id="T17", code="flat", tag=("suit: Suited", "extra: x_c_winner"), desc="Flat: suited to conditions + course winner", was="new combination - not searched"),
    dict(id="T18", code="flat", tag=("suit: Questionable", "poor_going"), desc="Flat: conditions questionable + poor going record (expected NEGATIVE)", was="A/E 0.45 (237)", expect="neg"),
    # predicted odds (predicted_odds.py, odds-v1), locked 2026-12-08: judged on the label frozen at lock time
    dict(id="T19", code="all", tag="o: Looks overpriced", desc="Predicted odds: 'Looks overpriced' (our chance 1.15-1.4x market, 4/1-10/1, not hurdles)", was="walk-forward 4/1-10/1 overpriced: A/E 1.45, +18% at morning price (44)", price="morning"),
    dict(id="T20", code="all", tag="o: Shorter than it should be", desc="Predicted odds: 'Shorter than it should be' (expected NEGATIVE)", was="walk-forward: 7 wins from 215, A/E 0.46", expect="neg"),
    # boxes (layout v2, locked 2026-12-12): judged on the box each horse appeared in on its LOCKED card
    dict(id="T21", code="all", tag="box: Best handicap position", desc="Box: Best handicap position", was="16-day review: 80 picks, A/E 1.51, +65%", price="sp"),
    dict(id="T22", code="flat", tag="box: Short-priced horses to oppose (flat)", desc="Box: flat short-priced horses to oppose (expected NEGATIVE)", was="30 picks, 3 won, A/E 0.32", expect="neg"),
    dict(id="T23", code="all", tag="box: Short-priced horses we fancy", desc="Box: short-priced horses we fancy", was="66 picks, 27 won, A/E 1.47, +30%"),
    dict(id="T24", code="all", tag="box: Form franked: beat horses that have won since", desc="Box: form franked - beat horses that have won since (rivals' marks not down 1+ lb, rivals under 10 runs since)", was="last-race call Stronger/Well confirmed: 158 runners, A/E about 1.45; winner-from-behind 176 runners A/E 1.33"),
    dict(id="T25", code="flat", tag="m: 2nd favourite", desc="Flat: the SP 2nd favourite (market angle - known at the off)", was="deep breakdown 141 flat races: A/E 1.41 both halves; flat favourite A/E 0.83"),
    dict(id="T26", code="hurdle", tag="n: top-quarter last furlong last time", desc="Hurdles: top-quarter last-furlong speed last time (vs that field)", was="1-15 Dec: 143 hurdlers, A/E 1.39 both weeks; bottom half 0.62"),
    dict(id="T27", code="all", tag="r: 1.05-1.20", desc="We rate it 1.05-1.20x the market (green 'mild lean')", was="9-22 Dec: 522 runners, A/E vs market 1.19, +2% at SP"),
    dict(id="T28", code="all", tag="r: 1.20+", desc="We rate it 1.20x+ the market (amber)", was="9-22 Dec: 73 runners, 10 won, -40% at SP", expect="neg"),
    dict(id="T29", code="all", tag="r: below 0.80", desc="We rate it below 0.80x the market (red 'avoid')", was="9-22 Dec: 225 runners, 8 won, -56% at SP", expect="neg"),
    dict(id="T30", code="all", tag="r: 0.80-1.05", desc="About the market (control group)", was="9-22 Dec: about A/E 1.0-1.1"),
]
TARGET = 300   # runners per test before it is judged


def forward_tests(rows):
    new = [x for x in rows if x["date"] >= LOCK_DATE]
    new12 = [x for x in rows if x["date"] >= "2026-12-12"]
    new13 = [x for x in rows if x["date"] >= "2026-12-13"]
    new18 = [x for x in rows if x["date"] >= "2026-12-18"]
    out = []
    for t in TESTS:
        src_ = [x for x in rows if x["date"] >= "2026-12-28"] if t["id"] in ("T27", "T28", "T29", "T30") else new18 if t["id"] == "T26" else new13 if t["id"] == "T25" else new12 if t["id"] in ("T21", "T22", "T23", "T24") else new
        sub = [x for x in src_ if t["code"] == "all" or x["code"] == t["code"]
               or (t["code"] == "jumps" and x["code"] in ("hurdle", "chase"))]
        if t["tag"] == "sel": rs = [x for x in sub if x["sel"]]
        elif t["tag"] == "selband_8_16": rs = [x for x in sub if x["sel"] and 9 <= x["sp"] < 17]
        elif isinstance(t["tag"], (tuple, list)): rs = [x for x in sub if all(g in x["tags"] for g in t["tag"])]
        else: rs = [x for x in sub if t["tag"] in x["tags"]]
        n, w, e, pl = _stat(rs) if rs else (0, 0, 0, 0)
        ae = round(w / e, 2) if e else None
        neg = t.get("expect") == "neg"
        need = 100 if isinstance(t["tag"], (tuple, list)) else 30
        tgt = 100 if t["id"] in ("T21", "T22", "T23", "T24", "T25", "T26", "T28") else TARGET
        if n < need and t["id"] not in ("T21", "T22", "T23"): verdict = "Collecting"
        elif n < 30: verdict = "Collecting"
        elif n >= tgt and w >= (10 if tgt == 100 else 20):
            verdict = ("Confirmed" if (ae <= 0.85 if neg else ae >= 1.10) else "Not confirmed")
        else:
            verdict = "On track" if (ae is not None and (ae < 1.0 if neg else ae > 1.0)) else "Behind"
        out.append(dict(t, runners=n, winners=w, ae=ae, roi=round(100 * pl / n, 1) if n else None,
                        win=round(100 * w / n, 1) if n else None, verdict=verdict, target=(100 if t["id"] in ("T21", "T22", "T23", "T24", "T25", "T26") else TARGET)))
    return dict(locked=LOCK_DATE, tests=out, races=len({x["race_id"] for x in new}))


# ---------------------------------------------------------------- combinations (pairs) + chance control
COMBO_MIN = 40          # runners with both factors
COMBO_SKIP = ("m: ", "verdict: ", "reliability", "o: ", "box: ")


def _pair_scan(sub, fpkey, mid):
    """All factor pairs in `sub` with 40+ runners. Returns list of dicts (A/E uses fair market chance)."""
    import itertools, collections
    def st(rs):
        w = sum(1 for x in rs if x[fpkey] == 1); e = sum(x["p"] for x in rs); return len(rs), w, (w / e if e else 0.0)
    tc = collections.Counter(t for x in sub for t in x["tags"] if not t.startswith(COMBO_SKIP))
    tags = sorted(t for t, c in tc.items() if c >= COMBO_MIN)
    idx = {t: [i for i, x in enumerate(sub) if t in x["tags"]] for t in tags}
    single = {t: st([sub[i] for i in idx[t]])[2] for t in tags}
    out = []
    for a, b in itertools.combinations(tags, 2):
        ib = set(idx[b]); both = [sub[i] for i in idx[a] if i in ib]
        if len(both) < COMBO_MIN: continue
        n, w, A = st(both)
        _, _, A1 = st([x for x in both if x["date"] < mid]); _, _, A2 = st([x for x in both if x["date"] >= mid])
        out.append(dict(a=a, b=b, n=n, w=w, ae=A, ae1=A1, ae2=A2, best_single=max(single[a], single[b]),
                        pl=sum((x["sp"] - 1) if x[fpkey] == 1 else -1 for x in both) / n * 100))
    return out


def _strong(o): return o["w"] >= 6 and o["ae"] >= 1.3 and o["ae1"] >= 1.1 and o["ae2"] >= 1.1 and o["ae"] > o["best_single"] + 0.1
def _weak(o): return o["w"] >= 3 and o["ae"] <= 0.6 and o["ae1"] <= 0.8 and o["ae2"] <= 0.8


def combo_table(rows, n_null=5, seed=7):
    """Every pair of factors by race type, plus how many 'strong'/'weak' pairs chance alone produces:
    winners are re-drawn n_null times from the fair SP chances (a world where the market is exactly right)."""
    import random, collections
    dates = sorted({x["date"] for x in rows}); mid = dates[len(dates) // 2] if dates else ""
    byrace = collections.defaultdict(list)
    for x in rows: byrace[x["race_id"]].append(x)
    out = {}
    for code in ("all", "flat", "hurdle", "chase"):
        sub = [x for x in rows if code == "all" or x["code"] == code]
        if not sub: continue
        real = _pair_scan(sub, "fp", mid)
        nulls = []
        rnd = random.Random(seed)
        for k in range(n_null):
            for rs in byrace.values():
                r = rnd.random() * sum(x["p"] for x in rs); acc = 0.0; win = rs[-1]
                for x in rs:
                    acc += x["p"]
                    if r <= acc: win = x; break
                for x in rs: x["_fn"] = 1 if x is win else 9
            sc = _pair_scan(sub, "_fn", mid)
            nulls.append(dict(strong=sum(_strong(o) for o in sc), weak=sum(_weak(o) for o in sc)))
        strong = sorted([o for o in real if _strong(o)], key=lambda o: -o["ae"])
        weak = sorted([o for o in real if _weak(o)], key=lambda o: o["ae"])
        fmt = lambda o: dict(a=label(o["a"]), b=label(o["b"]), runners=o["n"], winners=o["w"], ae=round(o["ae"], 2),
                             ae1=round(o["ae1"], 2), ae2=round(o["ae2"], 2), best_single=round(o["best_single"], 2), roi=round(o["pl"], 1))
        ns = sorted(x["strong"] for x in nulls); nw = sorted(x["weak"] for x in nulls)
        out[code] = dict(pairs=len(real), strong_n=len(strong), weak_n=len(weak),
                         chance_strong=ns, chance_weak=nw,
                         chance_strong_avg=round(sum(ns) / len(ns)) if ns else 0, chance_weak_avg=round(sum(nw) / len(nw)) if nw else 0,
                         strong=[fmt(o) for o in strong[:40]], weak=[fmt(o) for o in weak[:25]], mid=mid)
    return out


def build(combos=True):
    races, cards = load()
    rows = runner_rows(races, cards)
    ft = factor_table(rows); fw = forward_tests(rows)
    json.dump(ft, open(os.path.join(HERE, "factor_table.json"), "w", encoding="utf-8"), indent=1, default=list)
    json.dump(fw, open(os.path.join(HERE, "forward_tests.json"), "w", encoding="utf-8"), indent=1)
    json.dump(calibration(rows), open(os.path.join(HERE, "odds_calibration.json"), "w", encoding="utf-8"), indent=1)
    if combos:
        import datetime as _dt
        ct = combo_table(rows)
        ct["_built"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        json.dump(ct, open(os.path.join(HERE, "combo_table.json"), "w", encoding="utf-8"), indent=1)
    return ft, fw


if __name__ == "__main__":
    ft, fw = build()
    for k, v in ft.items():
        print(f"{k}: {v['races']} races, {v['n_tests']} factors, "
              f"{sum(1 for r in v['rows'] if r['status'].startswith('Established'))} established")
    print(f"forward tests: {len(fw['tests'])} locked {fw['locked']}, {fw['races']} new races so far")
