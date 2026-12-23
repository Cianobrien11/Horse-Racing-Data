"""shadow_review.py - "review v2", scored alongside the live rules but NEVER shown on the site (10 Dec 2026).

Same evidence as the live review (positives / negatives / tags already on the LOCKED card). Three changes,
taken from the 'Hits and misses' review of 244 races, each written down before any new race is seen:
  1. Unknown is neutral, not negative: untried track / trip / going, unproven off a mark, never won a
     handicap and 'very low evidence' no longer cost a point; the horse is flagged 'unexposed' instead.
  2. A bad last run with a reason is excused: a negative last-run comment does not count when today's
     conditions differ (new trip / track / going, class drop, first-time headgear, or 60+ days off).
  3. Change gets credit: first-time headgear, stepping up in trip and a class drop each add a point.
Related evidence is counted once (consistent / won in last 6 / placed off higher count as one 'form' point).

shadow_rank(race) -> {horse: dict(points, rank, verdict)}; compare() scores v1 vs v2 on every settled race.
Locked: version shadow-v2-2026-12-10. Do not edit - add a v3 instead.
"""
import json
import os

VERSION = "shadow-v2-2026-12-10"
HERE = os.path.dirname(os.path.abspath(__file__))

UNKNOWN = ("untried_track", "untried_trip", "untried_going", "hcap: Unproven off a mark", "never_won_hcap",
           "reliability: Very low", "no_code_form")
CHANGE = ("extra: x_first_headgear", "extra: x_up_in_trip", "class_drop")
CONDITION_CHANGE = ("untried_trip", "untried_track", "untried_going", "class_drop", "extra: x_first_headgear",
                    "extra: x_up_in_trip", "extra: x_down_in_trip", "long_absence", "extra: m_surface_switch_winner")
FORM_GROUP = ("consistent", "recent_winner", "placed_off_higher_12m", "good_recent_form")


def _neg_unknown(txt):
    t = (txt or "").lower()
    return any(k in t for k in ("untried", "unproven", "yet to win a handicap", "never won", "no previous mark", "no form in this code"))


def score(h, race):
    tags = set(h.get("tags") or [])
    pos = list(h.get("positives") or []); neg = list(h.get("negatives") or [])
    # start from the live balance
    pts = len(pos) - len(neg)
    # 1. unknown is neutral
    unk = [n for n in neg if _neg_unknown(n)]
    pts += len(unk)
    # 2. excuse a bad last run when conditions change today
    if "comment_negative" in tags and tags & set(CONDITION_CHANGE):
        pts += sum(1 for n in neg if n.lower().startswith("last-run negatives"))
    # 3. credit for change
    pts += sum(1 for t in CHANGE if t in tags)
    # count related form evidence once
    fg = [t for t in FORM_GROUP if t in tags]
    if len(fg) > 1: pts -= (len(fg) - 1)
    # proven conditions half-point (as live)
    pts += 0.5 * sum(1 for t in ("proven_going", "proven_track", "proven_trip") if t in tags)
    unexposed = bool(tags & set(UNKNOWN))
    return round(pts, 2), unexposed


def shadow_rank(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    sc = {h["horse"]: score(h, race) for h in rs}
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else
             "Needs to improve" if p >= -1 else "Opposable")
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


def compare():
    """v1 (live) vs v2 (shadow) on every settled race that has a locked card."""
    import glob
    log = {}
    lp = os.path.join(HERE, "handicap_forward_log.jsonl")
    for l in open(lp, encoding="utf-8"):
        if l.strip():
            r = json.loads(l); log[r["race_id"]] = r
    cards = {}
    for f in glob.glob(os.path.join(HERE, "predictions", "handicap_2*.json")):
        for r in json.load(open(f, encoding="utf-8")): cards[r["race_id"]] = r
    fp = lambda h: h["fp"] if isinstance(h.get("fp"), int) else 99
    agg = {v: dict(n=0, w=0, e=0.0, pl=0.0, t3=0, lc_n=0, lc_w=0, lc_e=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    by_code = {}
    after = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    after3 = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    after4 = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    after5 = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    after7 = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    after8 = {v: dict(n=0, w=0, e=0.0, pl=0.0) for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8")}
    for rid, L in log.items():
        c = cards.get(rid)
        if not c or rid.split("|")[1] in ("happy-valley", "sha-tin"): continue
        res = {h["horse"]: h for h in L.get("runners") or [] if isinstance(h.get("sp"), (int, float)) and h["sp"] > 1}
        if not res: continue
        bk = sum(1 / h["sp"] for h in res.values())
        sh = shadow_rank(c); sh3 = shadow_rank_v3(c)
        _v1c = {h["horse"]: h["v1"] for h in c.get("runners") or [] if h.get("v1")}
        if _v1c:   # card locked under live v7: score v1 from the hidden copy
            for k_, h_ in res.items():
                if k_ in _v1c: h_ = dict(h_); h_.update(rank=_v1c[k_].get("rank"), verdict=_v1c[k_].get("verdict")); res[k_] = h_
        v1top = (c.get("prediction_v1") or {}).get("selection") if _v1c else L.get("top"); v2top = min(sh, key=lambda k: sh[k]["rank"]) if sh else None
        v3top = min(sh3, key=lambda k: sh3[k]["rank"]) if sh3 else None
        sh4 = shadow_rank_v4(c); v4top = min(sh4, key=lambda k: sh4[k]["rank"]) if sh4 else None
        sh5 = shadow_rank_v5(c); v5top = min(sh5, key=lambda k: sh5[k]["rank"]) if sh5 else None
        sh6 = shadow_rank_v6(c); v6top = min(sh6, key=lambda k: sh6[k]["rank"]) if sh6 else None
        sh7 = shadow_rank_v7(c); v7top = min(sh7, key=lambda k: sh7[k]["rank"]) if sh7 else None
        sh8 = shadow_rank_v8(c); v8top = min(sh8, key=lambda k: sh8[k]["rank"]) if sh8 else None
        win = next((k for k, h in res.items() if fp(h) == 1), None)
        for ver, top, rank_of, verd_of in (("v1", v1top, lambda k: (res.get(k) or {}).get("rank"), lambda k: (res.get(k) or {}).get("verdict")),
                                           ("v2", v2top, lambda k: (sh.get(k) or {}).get("rank"), lambda k: (sh.get(k) or {}).get("verdict")),
                                           ("v3", v3top, lambda k: (sh3.get(k) or {}).get("rank"), lambda k: (sh3.get(k) or {}).get("verdict")),
                                           ("v4", v4top, lambda k: (sh4.get(k) or {}).get("rank"), lambda k: (sh4.get(k) or {}).get("verdict")),
                                           ("v5", v5top, lambda k: (sh5.get(k) or {}).get("rank"), lambda k: (sh5.get(k) or {}).get("verdict")),
                                           ("v6", v6top, lambda k: (sh6.get(k) or {}).get("rank"), lambda k: (sh6.get(k) or {}).get("verdict")),
                                           ("v7", v7top, lambda k: (sh7.get(k) or {}).get("rank"), lambda k: (sh7.get(k) or {}).get("verdict")),
                                           ("v8", v8top, lambda k: (sh8.get(k) or {}).get("rank"), lambda k: (sh8.get(k) or {}).get("verdict"))):
            a = agg[ver]
            if top in res:
                h = res[top]; a["n"] += 1; a["w"] += fp(h) == 1; a["e"] += (1 / h["sp"]) / bk; a["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                bc = by_code.setdefault((c.get("code"), ver), dict(n=0, w=0, e=0.0, pl=0.0))
                bc["n"] += 1; bc["w"] += fp(h) == 1; bc["e"] += (1 / h["sp"]) / bk; bc["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-10":
                    b = after[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-17":
                    b = after4[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-24":
                    b = after8[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-21":
                    b = after7[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-20":
                    b = after5[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
                if rid[:10] >= "2026-12-13":
                    b = after3[ver]; b["n"] += 1; b["w"] += fp(h) == 1; b["e"] += (1 / h["sp"]) / bk; b["pl"] += (h["sp"] - 1) if fp(h) == 1 else -1
            if win and (rank_of(win) or 99) <= 3: a["t3"] += 1
            for k, h in res.items():
                if verd_of(k) == "Leading claims":
                    a["lc_n"] += 1; a["lc_w"] += fp(h) == 1; a["lc_e"] += (1 / h["sp"]) / bk
    f = lambda d: dict(n=d["n"], won=d["w"], win=round(100 * d["w"] / d["n"], 1) if d["n"] else None,
                       ae=round(d["w"] / d["e"], 2) if d["e"] else None, roi=round(100 * d["pl"] / d["n"], 1) if d["n"] else None)
    out = dict(version=VERSION, note="Both versions scored on the same locked cards. Races before 10 Dec were used to design v2, so only "
                                     "the 'from 10 Dec' rows are a fair test.",
               all={v: dict(f(a), top3=a["t3"], lc_n=a["lc_n"], lc_won=a["lc_w"], lc_ae=round(a["lc_w"] / a["lc_e"], 2) if a["lc_e"] else None)
                    for v, a in agg.items()},
               from_10_dec={v: f(b) for v, b in after.items()},
               from_13_dec={v: f(b) for v, b in after3.items()},
               from_17_dec={v: f(b) for v, b in after4.items()},
               from_20_dec={v: f(b) for v, b in after5.items()},
               from_21_dec={v: f(b) for v, b in after7.items()},
               from_24_dec={v: f(b) for v, b in after8.items()},
               note_v8="v8 = v7 minus credit for weight drops / winning-mark positives, +1 each (max 2) good jumper / beaten fav / fast finisher, +0.5 young or lightly raced (going/track rule dropped before its test). Fair test from 24 Dec.",
               note_v7="v7 = v6 plus jumps favourite +1, 18/1+ -2 in chases and small-field hurdles, +1 for 17/1+ last time but top 3 in today's betting (all codes). Designed on 2024-25 jumps and flat history; fair test from 21 Dec.",
               note_v6="v6 = v4 plus two flat-only changes from two years of flat history (favourite +1 and never Opposable; 18/1+ morning price -2). Fair test: races from 20 Dec, flat rows matter most.",
               note_v5="v5 (no penalty for being above its highest winning mark, off X days or unfranked form; +1 hidden-performer sectional) was designed on races up to 17 Dec, so only the 'from 20 Dec' rows test it fairly.",
               note_v4="v4 (4-6 lb drop negative, no trouble-in-running credit, flat trip change and hurdle jumping-error credit) was designed on races up to 12 Dec, so only the 'from 17 Dec' rows test it fairly.",
               note_v3="v3 (improving horses not marked down) was designed on races up to 11 Dec, so only the 'from 13 Dec' rows are a fair test of it.",
               by_code={f"{c}|{v}": f(d) for (c, v), d in by_code.items()})
    json.dump(out, open(os.path.join(HERE, "shadow_compare.json"), "w", encoding="utf-8"), indent=1)
    return out


# ----------------------------------------------------------------------------------------------------------
# v3 (locked 2026-12-12 19:50): v2 + improving horses are not marked down.
# From the 284-race deep breakdown: 'on the up', raised 5+ lb, career-high mark and well above highest winning
# mark were over-represented among winners and beat the market in both halves (strongest over jumps).
VERSION_V3 = "shadow-v3-2026-12-12"
IMPROVING = ("hcap: On the up", "raised_5plus", "extra: m_career_high", "well_above_highest_win")
_IMPROVING_NEG = ("above highest winning mark", "raised", "career-high", "career high", "needs to find improvement")


def score_v3(h, race):
    pts, unexp = score(h, race)
    tags = set(h.get("tags") or [])
    if tags & set(IMPROVING):
        # give back the points the live review took off for being high in the weights / rising
        pts += sum(1 for n in (h.get("negatives") or []) if any(k in n.lower() for k in _IMPROVING_NEG))
        pts += 1   # and one point of credit for being an improving horse
    return round(pts, 2), unexp


def shadow_rank_v3(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    sc = {h["horse"]: score_v3(h, race) for h in rs}
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


# ----------------------------------------------------------------------------------------------------------
# v4 (locked 2026-12-16 11:30): v3 + four changes from the 16 Dec backtests (309 races, both halves checked).
#   1. a 4-6 lb drop since last run is a NEGATIVE (A/E 0.57-0.61 in every race type), not a positive
#   2. no credit for 'trouble in running' as an excuse (A/E 0.64 next time)
#   3. +1 for a 2f+ trip change after a poor run on the flat (A/E 1.43)
#   4. +1 for jumping errors last time after a poor hurdle run (A/E 1.21)
VERSION_V4 = "shadow-v4-2026-12-16"
import re as _re
_TROUBLE = _re.compile(r"hampered|short of room|no room|not clear run|blocked|checked|squeezed|bumped|carried (left|right|wide)|denied|stumbled|slowly away|dwelt|missed the break|awkward start", _re.I)
_JUMP = _re.compile(r"mistake|blunder|not fluent|jumped (left|right|slowly|poorly)|untidy|clumsy|pecked|nodded", _re.I)


def _furl(d):
    f = 0.0
    for pp, k in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        m = _re.search(pp, str(d or ""))
        if m: f += float(m.group(1)) * k
    return f or None


def _poor_last(h):
    lr = h.get("last_run") or {}; pos = str(lr.get("pos") or "")
    try: bl = float(lr.get("beaten")) if lr.get("beaten") else None
    except Exception: bl = None
    good = pos == "1" or (pos.isdigit() and int(pos) <= 3) or (bl is not None and bl <= 3)
    return bool(lr) and bool(pos) and not good


def score_v4(h, race):
    pts, unexp = score_v3(h, race)
    tags = set(h.get("tags") or [])
    mk = h.get("mark") or {}; ch = mk.get("change"); lr = h.get("last_run") or {}; cm = lr.get("comment") or ""
    neg = [n.lower() for n in (h.get("negatives") or [])]; pos = [p_.lower() for p_ in (h.get("positives") or [])]
    # 1. 4-6 lb drop: undo the live credit and count it against
    if isinstance(ch, int) and -6 <= ch <= -4 and not mk.get("check"):
        pts -= sum(1 for p_ in pos if p_.startswith("dropped"))
        pts -= 1
    # 2. trouble in running is not an excuse
    if "comment_excuse" in tags and _TROUBLE.search(cm):
        pts -= sum(1 for p_ in pos if p_.startswith("last-run excuse"))
    if _poor_last(h):
        # 3. flat: big trip change after a poor run
        ft, fl = _furl(race.get("distance")), _furl(lr.get("dist"))
        if race.get("code") == "flat" and ft and fl and abs(ft - fl) >= 2: pts += 1
        # 4. hurdles: jumping errors after a poor run
        if race.get("code") == "hurdle" and _JUMP.search(cm): pts += 1
    return round(pts, 2), unexp


def shadow_rank_v4(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    sc = {h["horse"]: score_v4(h, race) for h in rs}
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


# ----------------------------------------------------------------------------------------------------------
# v5 (locked 2026-12-19 11:30): v4 + four changes from the 'bottom-third winners' review (362 races, 24 Nov-17 Dec).
# Penalties that hit bottom-third WINNERS as often as (or more than) losers are dropped; one ignored positive is credited.
#   1. 'X lb above highest winning mark' is no longer a negative for ANY horse (19% of buried winners vs 8% of losers)
#   2. 'off X days' is no longer a negative (20% vs 19% - no separation)
#   3. 'last-run form not franked' is no longer a negative (24% vs 18%)
#   4. +1 for a hidden-performer sectional last time (17% vs 9%, A/E 1.16 in the bottom third)
# Designed on races up to 17 Dec, so only races from 20 Dec test it fairly.
VERSION_V5 = "shadow-v5-2026-12-19"
_ABOVE_WIN = _re.compile(r"above (its )?highest winning mark", _re.I)
_OFF_DAYS = _re.compile(r"^off \d+ days", _re.I)
_NOT_FRANKED = _re.compile(r"form not franked", _re.I)


def score_v5(h, race):
    pts, unexp = score_v4(h, race)
    tags = set(h.get("tags") or [])
    for n in (h.get("negatives") or []):
        t = (n or "").strip()
        if _ABOVE_WIN.search(t):
            # v3 already gave this back for improving horses - don't give it back twice
            if not (tags & set(IMPROVING)): pts += 1
        elif _OFF_DAYS.search(t) or _NOT_FRANKED.search(t):
            pts += 1
    if "extra: sect_hidden_performer" in tags: pts += 1
    return round(pts, 2), unexp


def shadow_rank_v5(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    sc = {h["horse"]: score_v5(h, race) for h in rs}
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


# ----------------------------------------------------------------------------------------------------------
# v6 (locked 2026-12-19 14:30): v4 + two FLAT-only changes from two years of flat handicap history
# (10,630 races, 20 Oct 2024 - 23 Nov 2026, both halves checked). Jumps races are scored exactly as v4.
#   1. Flat morning favourite is never marked down for being favourite: +1, and never 'Opposable'
#      (history: flat favourites A/E 1.12 on turf and all-weather, both halves - the market UNDER-rates them)
#   2. Flat morning price 18/1 or bigger: -2 (history: 18/1-33/1 A/E 0.87-0.90, 40/1+ A/E 0.68)
# Built on v4, not v5 (v5 did worse than v4 on its own design races). Fair test: races from 20 Dec.
VERSION_V6 = "shadow-v6-2026-12-19"


def score_v6(h, race, fav_price=None):
    pts, unexp = score_v4(h, race)
    if race.get("code") == "flat":
        mp = h.get("morning_price")
        if isinstance(mp, (int, float)) and mp > 1:
            if fav_price and mp <= fav_price: pts += 1
            if mp >= 19: pts -= 2
    return round(pts, 2), unexp


def shadow_rank_v6(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    pr = [h["morning_price"] for h in rs if isinstance(h.get("morning_price"), (int, float)) and h["morning_price"] > 1]
    fav = min(pr) if pr else None
    sc = {h["horse"]: score_v6(h, race, fav) for h in rs}
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        if v == "Opposable" and race.get("code") == "flat" and fav and h.get("morning_price") == fav:
            v = "Needs to improve"
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


# ----------------------------------------------------------------------------------------------------------
# v7 (locked 2026-12-19 14:10): v6 + changes from the 2024-25 jumps season (1,557 handicap hurdles, 1,267 handicap
# chases, both halves checked) and two years of flat history. Designed on history only; fair test = races from 21 Dec.
#   1. Jumps morning favourite +1 (history: hurdles A/E 1.15, chases 1.08; v6 already does this on the flat)
#   2. 18/1+ morning price -2 in chases and in hurdles with 11 or fewer runners (A/E 0.59-0.81).
#      Big-field hurdles (12+) are left alone (A/E 1.02). Flat keeps v6's -2.
#   3. All codes: +1 when the horse was 17/1+ (SP) last time but is top 3 in today's morning betting
#      (A/E 1.10 flat, 1.23 hurdles, 1.25 chases)
VERSION_V7 = "shadow-v7-2026-12-19"


def _last_sp(h):
    fr = h.get("form_rows") or []
    v = (fr[0] or {}).get("sp_dec") if fr else None
    return v if isinstance(v, (int, float)) else None


def shadow_rank_v7(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    pr = sorted(h["morning_price"] for h in rs if isinstance(h.get("morning_price"), (int, float)) and h["morning_price"] > 1)
    fav = pr[0] if pr else None
    third = pr[2] if len(pr) >= 3 else (pr[-1] if pr else None)
    code = race.get("code"); n = len(rs)
    sc = {}
    for h in rs:
        pts, unexp = score_v6(h, race, fav)
        mp = h.get("morning_price")
        if isinstance(mp, (int, float)) and mp > 1:
            if code in ("hurdle", "chase"):
                if fav and mp <= fav: pts += 1
                if mp >= 19 and (code == "chase" or n <= 11): pts -= 2
            ls = _last_sp(h)
            if ls and ls >= 18 and third and mp <= third: pts += 1
        sc[h["horse"]] = (round(pts, 2), unexp)
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        if v == "Opposable" and fav and h.get("morning_price") == fav:
            v = "Needs to improve"
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


# ----------------------------------------------------------------------------------------------------------
# v8 (locked 2026-12-23 10:00): v7 + changes from the winners/close-ups review (432 races 24 Nov-18 Dec, 431 winners,
# 240 beaten 1 length or less) and the short/mid/long split. Fair test: races from 24 Dec.
#   1. No credit for 'dropped X lb since last run', 'on a winning mark' or 'has won off X or higher'
#      (lift 0.70-0.77; below 1.00 in nearly every code/distance group)
#   2. +1 each (max +2) for improving signals v3 did not already credit: good jumper, beaten favourite last time,
#      fast finisher last time (lift 1.57-2.03)
#   3. Young (flat 3yo or younger, jumps 5yo or younger) or lightly raced (5 or fewer runs in the code): +0.5
#      (young A/E 1.10; unknowns are already neutral since v2)
#   4. (dropped 23 Dec before the fair test started: going/track flat-heavy rule - two seasons of history showed
#      proven going matters MORE over jumps (lift 1.51) than on the flat (1.20-1.26))
VERSION_V8 = "shadow-v8-2026-12-23"
_NO_CREDIT = _re.compile(r"^(dropped \d+ ?lb|on a winning mark|has won off)", _re.I)
_IMP8 = ("extra: x_good_jumper", "extra: x_beaten_fav", "extra: sect_fast_finisher")


def _v7_points(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    pr = sorted(h["morning_price"] for h in rs if isinstance(h.get("morning_price"), (int, float)) and h["morning_price"] > 1)
    fav = pr[0] if pr else None
    third = pr[2] if len(pr) >= 3 else (pr[-1] if pr else None)
    code = race.get("code"); n = len(rs); out = {}
    for h in rs:
        pts, unexp = score_v6(h, race, fav)
        mp = h.get("morning_price")
        if isinstance(mp, (int, float)) and mp > 1:
            if code in ("hurdle", "chase"):
                if fav and mp <= fav: pts += 1
                if mp >= 19 and (code == "chase" or n <= 11): pts -= 2
            ls = _last_sp(h)
            if ls and ls >= 18 and third and mp <= third: pts += 1
        out[h["horse"]] = (pts, unexp)
    return rs, fav, out


def shadow_rank_v8(race):
    rs, fav, base = _v7_points(race)
    code = race.get("code"); sc = {}
    for h in rs:
        pts, unexp = base[h["horse"]]
        tags = set(h.get("tags") or []); mk = h.get("mark") or {}; ch = mk.get("change")
        v4_drop = isinstance(ch, int) and -6 <= ch <= -4 and not mk.get("check")   # v4 already removed the drop credit
        for p_ in (h.get("positives") or []):
            t = (p_ or "").strip().lower()
            if _NO_CREDIT.search(t) and not (t.startswith("dropped") and v4_drop): pts -= 1
        pts += min(2, sum(1 for t in _IMP8 if t in tags))
        age = h.get("age") or 0
        same = [r for r in (h.get("form_rows") or []) if r.get("code") == code or (code != "flat" and r.get("code") in ("hurdle", "chase"))]
        if (age and ((code == "flat" and age <= 3) or (code != "flat" and age <= 5))) or len(same) <= 5: pts += 0.5
        sc[h["horse"]] = (round(pts, 2), unexp)
    order = sorted(rs, key=lambda h: (-sc[h["horse"]][0], h.get("morning_price") or 99))
    top = sc[order[0]["horse"]][0] if order else 0
    out = {}
    for k, h in enumerate(order, 1):
        p, unexp = sc[h["horse"]]
        v = ("Leading claims" if p >= 3 and top - p <= 1 else "Each-way claims" if p >= 1 else "Needs to improve" if p >= -1 else "Opposable")
        if v == "Opposable" and fav and h.get("morning_price") == fav: v = "Needs to improve"
        out[h["horse"]] = dict(points=p, rank=k, verdict=v, unexposed=unexp)
    return out


if __name__ == "__main__":
    o = compare()
    for v in ("v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8"):
        a = o["all"][v]; b = o["from_10_dec"][v]
        print(f"{v}: selection {a['won']}/{a['n']} won, A/E {a['ae']}, ROI {a['roi']}% | winner in top 3 {a['top3']} | "
              f"Leading claims {a['lc_won']}/{a['lc_n']} A/E {a['lc_ae']} || from 10 Dec: {b['won']}/{b['n']} A/E {b['ae']}")
