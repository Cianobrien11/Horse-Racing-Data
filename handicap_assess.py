import re
import os
import json
"""handicap_assess.py - three separate assessments per handicap runner, built at page time from the
frozen pre-race evidence (never changes the locked prediction):

  1. HANDICAP assessment  - ability vs mark (mark history, OR trend over 3/6 runs, runs/days since last win,
                            estimated performance rating vs today's OR, opportunity category)
  2. RACE SUITABILITY     - going / track / trip records SMOOTHED towards a population average with a
                            sample-size reliability band, plus fit to the forecast pace
  3. BETTING assessment   - market chance with the bookmaker margin removed. A model probability is NOT shown
                            until the review has been calibrated on settled races (see dashboard()).

Plus data-quality warnings, split evidence measures, race shape, daily opportunities and the
performance dashboard. Everything here is pre-race only.
"""
import math, re

try:
    import handicap_review as HR
except Exception:      # tests inject HR
    HR = None

PRIOR_PLACE, PRIOR_WIN, K_SMOOTH = 0.30, 0.12, 5   # population averages for a typical handicap runner
IRE = {"dundalk", "curragh", "leopardstown", "navan", "galway", "cork", "gowran-park", "limerick", "listowel", "naas",
       "roscommon", "sligo", "tipperary", "tramore", "wexford", "killarney", "bellewstown", "ballinrobe", "downpatrick",
       "kilbeggan", "laytown", "fairyhouse", "punchestown", "down-royal", "clonmel", "thurles"}
_LEN = {"nse": 0.05, "shd": 0.1, "sh": 0.1, "hd": 0.2, "nk": 0.3, "dht": 0.0, "dist": 30.0}
_FR = {"\u00bc": 0.25, "\u00bd": 0.5, "\u00be": 0.75}


# ------------------------------------------------------------------ small helpers
def beaten_lengths(b):
    if b is None: return None
    s = str(b).strip().lower()
    if s in ("", "-"): return None
    if s in _LEN: return _LEN[s]
    tot, num = 0.0, ""
    for ch in s:
        if ch in _FR: tot += _FR[ch]
        elif ch.isdigit() or ch == ".": num += ch
    try:
        return tot + (float(num) if num else 0.0)
    except ValueError:
        return None


def furlongs(d):
    if not d: return None
    m = re.findall(r"(\d+)\s*([mfy])", str(d).lower())
    if not m: return None
    return sum(int(v) * {"m": 8, "f": 1, "y": 1 / 220}[u] for v, u in m)


def lb_per_length(f, code):
    """Approximate pounds per length by trip (standard handicapping scale)."""
    if not f: return 2.0
    if code == "flat":
        return 3.0 if f <= 5.5 else 2.5 if f <= 6.5 else 2.25 if f <= 7.5 else 2.0 if f <= 8.5 else 1.75 if f <= 10.5 else 1.5 if f <= 12.5 else 1.25 if f <= 14.5 else 1.0
    return 2.0 if f <= 17 else 1.75 if f <= 21 else 1.5 if f <= 25 else 1.25


def reliability(n):
    n = n or 0
    return "None" if n == 0 else "Very low" if n <= 2 else "Low" if n <= 5 else "Moderate" if n <= 10 else "Good" if n <= 20 else "Strong"


REL_W = {"None": 0.0, "Very low": 0.15, "Low": 0.35, "Moderate": 0.6, "Good": 0.8, "Strong": 1.0}


def wilson(k, n, z=1.96):
    if not n: return (None, None)
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n); h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (round(100 * (c - h) / d, 1), round(100 * (c + h) / d, 1))


def _rec(s):
    m = re.match(r"(\d+) runs?, (\d+) wins?, (\d+) placed", s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _same_code(h, code):
    rows = h.get("form_rows") or []
    same = [r for r in rows if r.get("code") == code]
    return same or [r for r in rows if r.get("code") in (("hurdle", "chase") if code != "flat" else ("flat",))]


def _frac(dec):
    return HR.frac_price(dec) if HR and dec else (f"{dec:.2f}" if dec else "")


# ------------------------------------------------------------------ 1. handicap assessment
def perf_ratings(same, code):
    """Estimated performance rating per rated run: the mark carried, less beaten lengths x lb-per-length.
    A winner is credited with its mark (winning margin not known). Proxy only - NOT an RPR/Topspeed figure."""
    out = []
    for r in same[:6]:
        o = r.get("or_")
        if not o: continue
        if r.get("finish_pos") == 1:
            out.append(dict(date=r["date"], or_=o, perf=float(o), beaten=0.0)); continue
        bl = beaten_lengths(r.get("beaten"))
        if bl is None or not r.get("finish_pos"): continue
        bl = min(bl, 20.0)
        out.append(dict(date=r["date"], or_=o, perf=round(o - bl * lb_per_length(furlongs(r.get("dist")), code), 1), beaten=bl))
    return out


def handicap_assessment(h, race):
    code = race.get("code"); m = h.get("mark") or {}; od = m.get("today"); same = _same_code(h, code)
    out = dict(today=od, last_win=m.get("last_win"), highest_win=m.get("highest_win"), best_placed=m.get("best_placed_12m"),
               change=m.get("change"), trend3=None, trend6=None, runs_since_win=None, days_since_win=None, perf=[], perf_avg=None,
               perf_adv=None, cat="Insufficient handicap evidence", cat_cls="n", why="", rated_runs=0, class_move=None)
    if not od:
        out["why"] = "No official rating found."; return out
    rated = [r for r in same if r.get("or_")]
    out["rated_runs"] = len(rated) if rated else (1 if m.get("last_run") else 0)
    if len(rated) >= 3: out["trend3"] = od - rated[2]["or_"]
    if len(rated) >= 6: out["trend6"] = od - rated[5]["or_"]
    elif len(rated) >= 4: out["trend6"] = od - rated[-1]["or_"]
    if same:
        k = next((i for i, r in enumerate(same) if r.get("finish_pos") == 1), None)
        out["runs_since_win"] = k if k is not None else f"{len(same)}+"
        if k is not None and race.get("date"):
            import datetime as dt
            out["days_since_win"] = (dt.date.fromisoformat(race["date"]) - dt.date.fromisoformat(same[k]["date"])).days
    pr = perf_ratings(same, code); out["perf"] = pr
    pro = h.get("pro") or {}
    out["rpr"], out["ts"] = pro.get("rpr"), pro.get("ts")
    out["perf_source"] = "estimate (mark less beaten lengths)"
    prpr = [x for x in (pro.get("prev_rprs") or []) if x]
    if len(prpr) >= 2:
        pr = [dict(perf=float(x)) for x in prpr]; out["perf"] = pr; out["perf_source"] = "Racing Post Ratings"
    if len(pr) >= 2:
        w = [0.5, 0.3, 0.2, 0.1, 0.05, 0.05][:len(pr)]
        out["perf_avg"] = round(sum(a * p["perf"] for a, p in zip(w, pr)) / sum(w), 1)
        out["perf_adv"] = round(out["perf_avg"] - od, 1)
    recent = [r for r in same[:3] if r.get("finish_pos") or r.get("pos_token")]
    close = [r for r in recent if r.get("finish_pos") and (r["finish_pos"] <= 3 or (beaten_lengths(r.get("beaten")) or 99) <= 4)]
    trend = out["trend6"] if out["trend6"] is not None else out["trend3"] if out["trend3"] is not None else out["change"]
    bp, hw, lw, adv = out["best_placed"], out["highest_win"], out["last_win"], out["perf_adv"]
    # categories, most specific first
    if out["rpr"] and out["rpr"] - od >= 4 and adv is None:
        adv = out["perf_adv"] = out["rpr"] - od; out["perf_avg"] = out["rpr"]
    if adv is not None and adv >= 2 and len(pr) >= 2:
        cat, cls, why = "Mark may understate ability", "g", f"recent estimated performances average {out['perf_avg']} vs a mark of {od} ({adv:+.0f})"
    elif bp and bp - od >= 3 and len(close) >= 1:
        cat, cls, why = "Mark may understate ability", "g", f"placed off {bp} in the last year and runs off {od}, with a close finish in its last 3"
    elif trend is not None and trend <= -3 and len(close) >= 2:
        cat, cls, why = "Dropping despite running well", "g", f"mark down {-trend} lb while finishing close up in {len(close)} of its last {len(recent)}"
    elif trend is not None and trend <= -3:
        cat, cls, why = "Dropping - out of form", "r", f"mark down {-trend} lb because it has not been running well (close up in {len(close)} of last {len(recent)})"
    elif trend is not None and trend >= 3 and same and same[0].get("finish_pos") == 1:
        cat, cls, why = "On the up", "a", f"raised {trend} lb after winning; has to prove it can cope with the rise"
    elif (hw is not None and od - hw >= 6) or (adv is not None and adv <= -6):
        cat, cls, why = "Needs to find improvement", "r", (f"{od - hw} lb above its highest winning mark" if hw is not None and od - hw >= 6
                                                          else f"recent estimated performances {-adv:.0f} lb below today's mark")
    elif lw is not None and abs(od - lw) <= 3:
        cat, cls, why = "Fairly treated", "a", f"within 3 lb of its last winning mark ({lw})"
    elif lw is None and out["rated_runs"] < 3:
        cat, cls, why = "Unproven off a mark", "n", "lightly raced in handicaps - its mark is still unknown territory"
    elif lw is not None and od < lw:
        cat, cls, why = "Below last winning mark", "a", f"{lw - od} lb below its last winning mark ({lw}); check whether it is still as good"
    else:
        cat, cls, why = "No clear handicap edge", "n", "nothing in its mark history stands out either way"
    if isinstance(out["runs_since_win"], int) and out["runs_since_win"] >= 10 and cls == "g":
        why += f"; but it has not won for {out['runs_since_win']} runs"
    if out["days_since_win"] and out["days_since_win"] > 730 and cls == "g":
        why += f"; its last win was {out['days_since_win'] // 365} years ago"
    out.update(cat=cat, cat_cls=cls, why=why)
    return out


# ------------------------------------------------------------------ 2. race suitability
def smoothed(s, prior=PRIOR_PLACE, k=K_SMOOTH):
    rc = _rec(s)
    if not rc: return None
    runs, w, p = rc
    return dict(runs=runs, wins=w, placed=p, raw=round(100 * p / runs) if runs else None,
                smooth=round(100 * (p + k * prior) / (runs + k)), win_smooth=round(100 * (w + k * PRIOR_WIN) / (runs + k)),
                rel=reliability(runs))


def suitability(h, race, shape=None):
    parts, pts = [], 0.0
    for key, lab in (("going_record", "going"), ("course_record", "track"), ("trip_record", "trip")):
        s = smoothed(h.get(key))
        if not s:
            parts.append(dict(lab=lab, txt="untried", rel="None")); continue
        delta = (s["smooth"] - 100 * PRIOR_PLACE) / 100     # vs an average runner
        pts += delta * 3
        parts.append(dict(s, lab=lab, txt=f"{s['placed']}/{s['runs']} top-3 (raw {s['raw']}%, smoothed {s['smooth']}%)"))
    si = h.get("style_info"); pace_fit = None
    if shape and shape.get("pace") in ("strong", "slow", "even") and si:
        st = si["style"]; conf = 1.0 if si["n"] >= 2 and si["consistent"] else 0.5
        if shape["pace"] == "strong":
            pace_fit = "+ pace may suit (held up)" if st == "held up" else "- may be pressured up front" if st == "led" else None
        elif shape["pace"] == "slow":
            pace_fit = "+ should be handy in a steady race" if st in ("led", "prominent") else "- may be too far back if the pace is steady" if st == "held up" else None
        if pace_fit: pts += (0.15 if pace_fit.startswith("+") else -0.15) * conf
    days = (h.get("last_run") or {}).get("days")
    if days is not None and days >= 365: pts -= 0.3
    elif days is not None and days >= 180: pts -= 0.15
    lab = "Well suited" if pts >= 0.45 else "Suited" if pts >= 0.15 else "Questionable" if pts <= -0.2 else "Neutral / unknown"
    return dict(label=lab, cls={"Well suited": "g", "Suited": "a", "Questionable": "r"}.get(lab, "n"), pts=round(pts, 2), parts=parts, pace_fit=pace_fit)


# ------------------------------------------------------------------ connections, weight, draw
def connections(h, race):
    c = h.get("card") or {}; pro = h.get("pro") or {}
    out = dict(trainer=h.get("trainer") or c.get("trainer") or pro.get("trainer"), jockey=c.get("jockey") or pro.get("jockey"),
               claim=c.get("claim") or 0, headgear=c.get("headgear") or pro.get("headgear"), wind=pro.get("wind_surgery"),
               weight=c.get("weight_lbs"), carried=c.get("weight_carried"), vs_top=c.get("vs_top"), draw=c.get("draw") or pro.get("draw"),
               trainer_14=pro.get("trainer_14"), jockey_14=pro.get("jockey_14"))
    if out["weight"]: out["weight_txt"] = f"{out['weight'] // 14}-{out['weight'] % 14}"
    return out


def draw_note(h, race, shape):
    """Draw only matters on the flat; flag where the draw helps or hinders the horse's usual position."""
    d = (h.get("card") or {}).get("draw"); n = race.get("n") or len(race.get("runners") or [])
    if race.get("code") != "flat" or not d or n < 6: return None
    third = "low" if d <= n / 3 else "high" if d > 2 * n / 3 else "middle"
    st = (h.get("style_info") or {}).get("style")
    txt = f"drawn {d} of {n} ({third})"
    if st in ("led", "prominent") and third == "high" and (furlongs(race.get("distance")) or 99) <= 8:
        txt += " - may struggle to get its usual forward position from a wide draw"
    elif st == "held up" and third == "low":
        txt += " - low draw may leave it boxed in if held up"
    return txt


# ------------------------------------------------------------------ data quality + evidence
RACE_WORDS = ["led", "held up", "rear", "prominent", "tracked", "chased", "ridden", "pushed", "kept on", "weakened", "headway", "mid",
              "outpaced", "jumped", "stayed", "switched", "towards", "behind", "pace", "inside", "outside", "furlong", "out", "last",
              "lead", "close up", "faded", "no extra", "started", "slowly", "hampered", "run-in", "early", "closing", "dwelt"]
SUSPICIOUS = ["owner", "owned by", "bred by", "syndicate", "partnership", "racing club", " ltd", "limited", "plc", "www.", "http"]


def warnings(h, race):
    w = []; lr = h.get("last_run") or {}; days = lr.get("days"); m = h.get("mark") or {}
    if days is not None and days >= 365: w.append(("severe", f"Returning after {days} days (over a year off) - fitness and current ability unknown"))
    elif days is not None and days >= 180: w.append(("warn", f"Returning after {days} days (6 months+)"))
    c = (lr.get("comment") or "").strip()
    if lr and not c: w.append(("info", "No in-running comment found for its last run"))
    elif c:
        cl = c.lower()
        if any(s in cl for s in SUSPICIOUS) or not any(x in cl for x in RACE_WORDS):
            w.append(("warn", f"Last-run comment looks wrong (not an in-running note): \u201c{c[:70]}\u201d - ignored"))
    if m.get("today") and m.get("last_run") is None: w.append(("warn", "No OR history in this code - first handicap or ratings missing"))
    if not m.get("today"): w.append(("warn", "No official rating found"))
    toks = [t for t in (h.get("form_string") or "").split("-") if t and t != "no form"]
    if len(toks) < 3: w.append(("warn", f"Only {len(toks)} run{'s' if len(toks) != 1 else ''} in this code - very limited evidence"))
    if "code_switch" in (h.get("tags") or []): w.append(("info", "Switching code since its last run"))
    gr, cr = _rec(h.get("going_record")), _rec(h.get("course_record"))
    if gr and cr and gr[0] < cr[0] and race.get("code") != "flat":
        w.append(("info", "Track record has more runs than its going record - going data may be incomplete"))
    return w


def comment_ok(h):
    return not any(t == "warn" and "comment looks wrong" in s for t, s in warnings(h, {}))


def evidence(h, race, hc):
    toks = [t for t in (h.get("form_string") or "").split("-") if t and t != "no form"]
    form = min(1.0, len(toks) / 6)
    hcap = min(1.0, (hc.get("rated_runs") or 0) / 6) * (1.0 if hc.get("last_win") is not None else 0.8)
    cond = sum(REL_W[reliability((_rec(h.get(k)) or (0,))[0])] for k in ("going_record", "course_record", "trip_record")) / 3
    si = h.get("style_info"); style = min(1.0, (si["n"] if si else 0) / 3)
    overall = (max(form, .05) * max(hcap, .05) * max(cond, .05) * max(style, .05)) ** 0.25
    lab = "High" if overall >= 0.7 else "Moderate" if overall >= 0.45 else "Low" if overall >= 0.25 else "Very low"
    return dict(form=round(100 * form), hcap=round(100 * hcap), cond=round(100 * cond), style=round(100 * style),
                style_runs=si["n"] if si else 0, overall=round(100 * overall), label=lab)


# ------------------------------------------------------------------ race shape (pre-race only)
def race_shape(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]; n = len(rs)
    st = [h.get("style_info") for h in rs]
    cnt = {"led": 0, "prominent": 0, "mid-division": 0, "held up": 0}
    for s in st:
        if s: cnt[s["style"]] += 1
    known = sum(1 for s in st if s); solid = sum(1 for s in st if s and s["n"] >= 2)
    challengers = sum(1 for s in st if s and s["style"] == "prominent" and s["avg"] <= 1.2)
    out = dict(counts=cnt, known=known, solid=solid, n=n, challengers=challengers, pace="unknown", collapse=None, notes=[])
    # draw x pace (flat only): where the likely leaders are drawn
    dl = [((h.get("card") or {}).get("draw"), h["horse"]) for h, s_ in zip(rs, st) if s_ and s_["style"] in ("led", "prominent") and (h.get("card") or {}).get("draw")]
    out["draw_known"] = sum(1 for h in rs if (h.get("card") or {}).get("draw"))
    if race.get("code") == "flat" and dl and n >= 6:
        lo = [x for d, x in dl if d <= n / 3]; hi = [x for d, x in dl if d > 2 * n / 3]
        out["draw_pace"] = (f"Pace drawn low: {', '.join(lo)}. " if lo else "") + (f"Pace drawn high: {', '.join(hi)}." if hi else "")
        if lo and not hi: out["draw_pace"] += " Speed is concentrated low - a high-drawn front-runner may have to work to lead."
        if hi and not lo: out["draw_pace"] += " Speed is concentrated high."
    if n == 0 or known < max(3, math.ceil(n / 2)) or solid < 2:
        out["confidence"] = "Low"
        out["notes"].append(f"Low-confidence pace: running style known for {known} of {n} runners ({solid} with 2+ runs). No pace forecast.")
        if out.get("draw_pace"): out["notes"].append(out["draw_pace"])
        return out
    out["confidence"] = "Moderate" if solid >= n / 2 else "Low"
    L, P = cnt["led"], challengers
    if L >= 3 or (L >= 2 and P >= 2): pace = "strong"
    elif L == 0 and P <= 1: pace = "slow"
    else: pace = "even"
    out["pace"] = pace
    if pace == "strong":
        out["collapse"] = "Elevated"
        out["notes"] += ["Positive: hold-up horses if the leaders go too quickly.",
                         "Negative: horses that need an uncontested lead.",
                         "Watch: prominent runners vulnerable to pressure. In our hurdle backtest a contested lead cut the leader's win rate from 29% to 18%, but hold-up horses gained only slightly."]
    elif pace == "slow":
        out["collapse"] = "Low"
        out["notes"] += ["Positive: horses ridden handily; a lone or unchallenged leader.", "Negative: hold-up horses may be left with too much to do."]
    else:
        out["collapse"] = "Normal"
        out["notes"].append("Even gallop expected; no strong pace bias.")
    if out.get("draw_pace"): out["notes"].append(out["draw_pace"])
    out["notes"].append("Draw effects vary by course and are not yet measured; treat draw notes as descriptive. Course running-style bias is not used: in our two-season test it did not repeat from one season to the next (correlation 0.00).")
    return out


# ------------------------------------------------------------------ 3. betting assessment
def market(race):
    ps = [h.get("morning_price") for h in race.get("runners") or []]
    priced = [p for p in ps if p and p > 1]
    if not priced or len(priced) < 0.6 * len(ps): return None
    book = sum(1 / p for p in priced)
    return dict(book=round(100 * book, 1), priced=len(priced), n=len(ps), norm=book)


def betting(h, mk):
    p = h.get("morning_price")
    if not p or not mk: return dict(price=None, mkt=None, raw=None)
    return dict(price=_frac(p), raw=round(100 / p, 1), mkt=round(100 / p / mk["norm"], 1),
                model=None, note="Model probability not shown until the review is calibrated on settled races.")


# ------------------------------------------------------------------ enrich a race (page time)
FOREIGN = ("happy valley", "sha tin", "kranji", "meydan", "saratoga", "auteuil", "bahrain", "sakhir", "vaal", "kenilworth", "turffontein", "greyville", "scottsville", "fairview", "south africa", "doha", "riyadh")


def is_foreign(race):
    return any(f in (race.get("course") or "").lower() for f in FOREIGN)


def clean_prices(race):
    """A 1/5 shot in a 5+ runner handicap is a scraping artefact (seen as 1.2 values) - drop it."""
    rs = race.get("runners") or []
    if len(rs) >= 5:
        for h in rs:
            if h.get("morning_price") and h["morning_price"] <= 1.25:
                h["morning_price"] = None; h["price"] = ""; h.setdefault("notes", []).append("morning price discarded (looked wrong)")


def enrich_race(race, amap=None):
    clean_prices(race)
    rs = race.get("runners") or []
    for h in rs:
        if "style_info" not in h and HR: h["style_info"] = HR.running_style(h)
    shape = race_shape(race); race["shape"] = shape
    mk = market(race); race["market"] = mk
    for h in rs:
        hc = handicap_assessment(h, race); su = suitability(h, race, shape); bt = betting(h, mk)
        wn = warnings(h, race); ev = evidence(h, race, hc)
        pos = [p for p in (h.get("positives") or [])]
        if not comment_ok(h): pos = [p for p in pos if "last-run excuse" not in p]
        neg = list(h.get("negatives") or [])
        if su.get("pace_fit") and su["pace_fit"].startswith("-"): neg.append(su["pace_fit"][2:])
        if su.get("pace_fit") and su["pace_fit"].startswith("+"): pos.append(su["pace_fit"][2:])
        neg += [s for t, s in wn if t == "severe"]
        si = h.get("style_info")
        cx = connections(h, race); dn = draw_note(h, race, shape)
        if dn and " - " in dn: neg.append(dn)
        if (h.get("card") or {}).get("nr"): wn.insert(0, ("severe", "Declared NON-RUNNER on the racecard"))
        if cx["claim"]: pos.append(f"jockey claims {cx['claim']} lb")
        if cx["trainer_14"] and (cx["trainer_14"].get("runs") or 0) >= 5:
            tp = 100 * (cx["trainer_14"].get("wins") or 0) / cx["trainer_14"]["runs"]
            (pos if tp >= 20 else neg if tp == 0 and cx["trainer_14"]["runs"] >= 10 else []).append(
                f"trainer {cx['trainer_14'].get('wins')}/{cx['trainer_14']['runs']} in the last 14 days")
        h["assess"] = dict(hcap=hc, suit=su, bet=bt, warn=wn, evid=ev, pos=pos[:5], neg=neg[:5], cx=cx, draw=dn,
                           severe=any(t == "severe" for t, _ in wn))
        h["cmp"] = dict(horse=h["horse"], race=f"{race.get('time')} {race.get('course')}", verdict=h.get("verdict"),
                        age=h.get("age"), OR=hc["today"], price=bt["price"], mkt=bt["mkt"], hcap=hc["cat"], adv=hc["perf_adv"],
                        trend6=hc["trend6"] if hc["trend6"] is not None else hc["change"], suit=su["label"],
                        style=(si["label"] + f" ({si['n']} runs)") if si else "unknown", form=h.get("form_string"),
                        days=(h.get("last_run") or {}).get("days"),
                        going=next((p["txt"] for p in su["parts"] if p["lab"] == "going"), ""),
                        track=next((p["txt"] for p in su["parts"] if p["lab"] == "track"), ""),
                        trip=next((p["txt"] for p in su["parts"] if p["lab"] == "trip"), ""),
                        evidence=f"{ev['label']} ({ev['overall']}%)", warnings=len(wn),
                        draw=cx["draw"], jockey=(cx["jockey"] or "") + (f" ({cx['claim']})" if cx["claim"] else ""), trainer=cx["trainer"],
                        weight=cx.get("weight_txt"), rpr=hc.get("rpr"), ts=hc.get("ts"))
    try: today_patterns(race)
    except Exception: pass
    return race


def learn_tags(h, race):
    """Extra tags logged at settle so 'What's working' can test the new assessments."""
    a = h.get("assess") or {}
    t = []
    if a.get("hcap"): t.append("hcap: " + a["hcap"]["cat"])
    if a.get("suit"): t.append("suit: " + a["suit"]["label"])
    if a.get("evid"): t.append("reliability: " + a["evid"]["label"])
    if a.get("severe"): t.append("warning: 365+ days off")
    cx = a.get("cx") or {}
    if cx.get("claim"): t.append("jockey claim")
    if cx.get("headgear"): t.append("headgear")
    if a.get("draw") and " - " in a["draw"]: t.append("draw: unhelpful for style")
    return t


# ------------------------------------------------------------------ daily opportunities
def opportunities(races):
    allh = [(r, h) for r in races for h in r.get("runners") or [] if h.get("assess")]
    it = lambda r, h, why: dict(horse=h["horse"], race=f"{r.get('time')} {r.get('course')}", rid=(r.get("race_id") or "").replace("|", "-"),
                                price=h["assess"]["bet"]["price"], why=why)
    ok = lambda h: not h["assess"]["severe"] and h["assess"]["evid"]["label"] != "Very low"
    out = {}
    hc = [(r, h) for r, h in allh if ok(h) and h["assess"]["hcap"]["cat_cls"] == "g"]
    hc.sort(key=lambda x: -((x[1]["assess"]["hcap"]["perf_adv"] or 0) + REL_W.get(reliability(x[1]["assess"]["hcap"]["rated_runs"]), 0)))
    out["Best handicap position"] = [it(r, h, h["assess"]["hcap"]["cat"] + ": " + h["assess"]["hcap"]["why"]) for r, h in hc[:6]]
    su = sorted([(r, h) for r, h in allh if ok(h) and h["assess"]["suit"]["label"] == "Well suited"], key=lambda x: -x[1]["assess"]["suit"]["pts"])
    out["Best suited by today's conditions"] = [it(r, h, "; ".join(p["lab"] + " " + p["txt"] for p in h["assess"]["suit"]["parts"] if p.get("runs"))) for r, h in su[:6]]
    ew = [(r, h) for r, h in allh if ok(h) and h.get("verdict") in ("Leading claims", "Each-way claims") and (h.get("morning_price") or 0) >= 7
          and h["assess"]["suit"]["label"] != "Questionable"]
    ew.sort(key=lambda x: -(x[1].get("review_points") or 0))
    out["Each-way candidates (6/1+)"] = [it(r, h, f"{h['verdict']}, {h['assess']['hcap']['cat'].lower()}, {h['assess']['suit']['label'].lower()}") for r, h in ew[:6]]
    im = [(r, h) for r, h in allh if ok(h) and (h["assess"]["hcap"]["cat"] in ("Mark may understate ability", "Dropping despite running well")
                                               or ("comment_excuse" in (h.get("tags") or []) and comment_ok(h)))]
    im.sort(key=lambda x: -(x[1]["assess"]["hcap"]["perf_adv"] or -1))
    out["Potential improvers"] = [it(r, h, h["assess"]["hcap"]["why"] if h["assess"]["hcap"]["cat_cls"] == "g" else "trouble in running last time") for r, h in im[:6]]
    op = [(r, h) for r, h in allh if (h.get("morning_price") or 99) <= 4.0 and (h.get("verdict") == "Opposable" or h["assess"]["severe"]
                                                                              or h["assess"]["suit"]["label"] == "Questionable" or h["assess"]["hcap"]["cat_cls"] == "r")]
    op.sort(key=lambda x: x[1].get("morning_price") or 99)
    out["Short-priced horses to oppose"] = [it(r, h, "; ".join(x for x in [h.get("verdict") if h.get("verdict") == "Opposable" else "",
                                            h["assess"]["hcap"]["cat"] if h["assess"]["hcap"]["cat_cls"] == "r" else "",
                                            h["assess"]["suit"]["label"] if h["assess"]["suit"]["label"] == "Questionable" else "",
                                            "365+ days off" if h["assess"]["severe"] else ""] if x)) for r, h in op[:6]]
    return out


# ------------------------------------------------------------------ performance dashboard (settled races)
def _country(rid):
    try: return "IRE" if rid.split("|")[1] in IRE else "UK"
    except Exception: return "?"


def dashboard(log):
    bets = []
    for r in log:
        sp = r.get("top_sp"); rs = r.get("runners") or []
        if not isinstance(sp, (int, float)) or sp <= 1: continue
        book = sum(1 / q["sp"] for q in rs if isinstance(q.get("sp"), (int, float)) and q["sp"] > 1) or 1
        bets.append(dict(date=r["date"], code=r.get("code"), cty=_country(r["race_id"]), conf=r.get("confidence") or "-", ran=r.get("ran") or 0,
                         sp=sp, won=bool(r.get("top_won")), placed=bool(r.get("top_placed")), fair=(1 / sp) / book,
                         pl=10 * (sp - 1) if r.get("top_won") else -10.0, fav_won=bool(r.get("fav_won"))))
    if not bets: return None
    bets.sort(key=lambda b: b["date"])

    def summ(bs):
        n = len(bs); w = sum(b["won"] for b in bs); pl = sum(b["pl"] for b in bs); exp = sum(b["fair"] for b in bs)
        return dict(n=n, win=round(100 * w / n, 1), ci=wilson(w, n), place=round(100 * sum(b["placed"] for b in bs) / n, 1),
                    pl=round(pl, 2), roi=round(100 * pl / (10 * n), 1), ae=round(w / exp, 2) if exp else None,
                    fav=round(100 * sum(b["fav_won"] for b in bs) / n, 1))
    run = peak = dd = 0.0
    for b in bets:
        run += b["pl"]; peak = max(peak, run); dd = min(dd, run - peak)
    tot = summ(bets); tot["drawdown"] = round(dd, 2)
    groups = []
    band = lambda sp: "evens-2/1" if sp <= 3 else "9/4-5/1" if sp <= 6 else "11/2-10/1" if sp <= 11 else "11/1+"
    fs = lambda n: "2-7 runners" if n <= 7 else "8-11" if n <= 11 else "12-15" if n <= 15 else "16+"
    for title, key in (("Code", lambda b: b["code"]), ("Country", lambda b: b["cty"]), ("Confidence", lambda b: b["conf"]),
                       ("Selection SP", lambda b: band(b["sp"])), ("Field size", lambda b: fs(b["ran"]))):
        g = {}
        for b in bets: g.setdefault(key(b), []).append(b)
        groups.append(dict(title=title, rows=[dict(label=k, **summ(v)) for k, v in sorted(g.items(), key=lambda kv: str(kv[0]))]))
    # calibration: all runners by market chance (SP, margin removed) - actual vs expected
    cal = {}
    for r in log:
        rs = [q for q in r.get("runners") or [] if isinstance(q.get("sp"), (int, float)) and q["sp"] > 1]
        book = sum(1 / q["sp"] for q in rs) or 1
        for q in rs:
            p = (1 / q["sp"]) / book
            k = "0-5%" if p < .05 else "5-10%" if p < .10 else "10-20%" if p < .20 else "20-35%" if p < .35 else "35%+"
            c = cal.setdefault((q.get("verdict") or "-", k), [0, 0.0, 0]); c[0] += q.get("fp") == 1; c[1] += p; c[2] += 1
    calib = [dict(verdict=v, band=b, n=c[2], wins=c[0], exp=round(c[1], 1), ae=round(c[0] / c[1], 2) if c[1] else None)
             for (v, b), c in sorted(cal.items())]
    return dict(tot=tot, groups=groups, calib=calib, days=len({b["date"] for b in bets}))



# ------------------------------------------------------------------ post-race review + "why it won" tracking
FACTORS = [  # (key, label, test on an enriched runner h)
    ("verdict_lead", "Verdict: Leading claims", lambda h: h.get("verdict") == "Leading claims"),
    ("verdict_ew", "Verdict: Each-way claims", lambda h: h.get("verdict") == "Each-way claims"),
    ("verdict_opp", "Verdict: Opposable", lambda h: h.get("verdict") == "Opposable"),
    ("hcap_understate", "Handicap: mark may understate ability", lambda h: _a(h, "hcap", "cat") == "Mark may understate ability"),
    ("hcap_drop_well", "Handicap: dropping despite running well", lambda h: _a(h, "hcap", "cat") == "Dropping despite running well"),
    ("hcap_fair", "Handicap: fairly treated / below last win", lambda h: _a(h, "hcap", "cat") in ("Fairly treated", "Below last winning mark")),
    ("hcap_drop_bad", "Handicap: dropping - out of form", lambda h: _a(h, "hcap", "cat") == "Dropping - out of form"),
    ("hcap_unproven", "Handicap: unproven off a mark", lambda h: _a(h, "hcap", "cat") == "Unproven off a mark"),
    ("hcap_needs", "Handicap: needs to find improvement", lambda h: _a(h, "hcap", "cat") == "Needs to find improvement"),
    ("suit_well", "Suitability: well suited", lambda h: _a(h, "suit", "label") == "Well suited"),
    ("suit_q", "Suitability: questionable", lambda h: _a(h, "suit", "label") == "Questionable"),
    ("proven_going", "Proven on the going", lambda h: "proven_going" in (h.get("tags") or [])),
    ("proven_track", "Proven at the track", lambda h: "proven_track" in (h.get("tags") or [])),
    ("proven_trip", "Proven at the trip", lambda h: "proven_trip" in (h.get("tags") or [])),
    ("good_form", "Good recent form", lambda h: "good_recent_form" in (h.get("tags") or [])),
    ("recent_winner", "Won in last 6", lambda h: "recent_winner" in (h.get("tags") or [])),
    ("excuse", "Last-run excuse / eye-catcher", lambda h: "comment_excuse" in (h.get("tags") or [])),
    ("franked", "Last-run form franked", lambda h: "form_franked" in (h.get("tags") or [])),
    ("class_drop", "Dropping in class", lambda h: "class_drop" in (h.get("tags") or [])),
    ("drop_1to4", "Dropped 1-4 lb", lambda h: "dropped_1to4" in (h.get("tags") or [])),
    ("drop_5", "Dropped 5+ lb", lambda h: "dropped_5plus" in (h.get("tags") or [])),
    ("raised_5", "Raised 5+ lb", lambda h: "raised_5plus" in (h.get("tags") or [])),
    ("long_abs", "Off 120+ days", lambda h: "long_absence" in (h.get("tags") or [])),
    ("quick", "Quick return (<7 days)", lambda h: "quick_return" in (h.get("tags") or [])),
    ("claim", "Jockey claiming", lambda h: (_a(h, "cx", "claim") or 0) > 0),
    ("style_front", "Usually leads / prominent", lambda h: (h.get("style_info") or {}).get("style") in ("led", "prominent")),
    ("style_held", "Usually held up", lambda h: (h.get("style_info") or {}).get("style") == "held up"),
    ("fav", "Market favourite", lambda h: h.get("_fav", False)),
    ("top3_mkt", "Top 3 in the market", lambda h: (h.get("_mrank") or 99) <= 3),
    ("big_price", "Morning price 10/1+", lambda h: (h.get("morning_price") or 0) >= 11),
    ("evid_low", "Very low / low evidence", lambda h: _a(h, "evid", "label") in ("Low", "Very low")),
]


def _a(h, part, key):
    return ((h.get("assess") or {}).get(part) or {}).get(key)


def _mark_market(race):
    rs = [h for h in race.get("runners") or [] if h.get("morning_price")]
    rs.sort(key=lambda h: h["morning_price"])
    for k, h in enumerate(rs, 1): h["_mrank"] = k
    if rs: rs[0]["_fav"] = True


def actual_pace(comments):
    """Rough actual-pace read from the result comments of the first 4 home + leader words."""
    txt = " ".join(c.lower() for c in comments if c)
    if not txt: return None
    contested = sum(txt.count(w) for w in ("disputed lead", "with leader", "pressed leader", "joint lead", "dueled", "duelled"))
    strong = sum(txt.count(w) for w in ("strong pace", "good pace", "went off fast", "set strong", "overraced", "weakened", "faded", "tired"))
    slow = sum(txt.count(w) for w in ("steady pace", "slow pace", "steadily run", "dawdled", "made all", "made virtually all", "led throughout"))
    if strong + contested >= 3 and strong + contested > slow: return "strong"
    if slow >= 2 and slow > strong: return "slow"
    return "even"


def _nk(x):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\s*\([A-Z]{2,3}\)\s*$", "", x or "").lower())


def post_race_review(race, result, comments):
    """race: frozen race already enriched; result: [{horse, fp, sp}] all finishers/non-finishers;
    comments: {horse: in-running comment}. Returns a dict stored in the log and shown on the page."""
    _mark_market(race)
    by = {_nk(h["horse"]): h for h in race.get("runners") or []}
    res = sorted([x for x in result if x.get("fp")], key=lambda x: x["fp"])
    if not res: return None
    win = res[0]; wh = by.get(_nk(win["horse"])) or {}
    pred = race.get("prediction") or {}; sel = pred.get("selection")
    fp_of = {_nk(x["horse"]): x["fp"] for x in result}
    selfp = fp_of.get(_nk(sel))
    stood = [lab for key, lab, f in FACTORS if wh and _safe(f, wh)]
    # areas where winner ranked best in the field (pre-race)
    rs = race.get("runners") or []
    best = []
    def rank_of(val_fn, high=True):
        vals = [(val_fn(h), h) for h in rs if val_fn(h) is not None]
        if not vals or val_fn(wh) is None: return None
        vals.sort(key=lambda x: -x[0] if high else x[0])
        return 1 + [h for _, h in vals].index(wh) if wh in [h for _, h in vals] else None
    for lab, fn, hi in (("review rank", lambda h: -(h.get("rank") or 99), True),
                        ("performance vs OR", lambda h: _a(h, "hcap", "perf_adv"), True),
                        ("suitability", lambda h: _a(h, "suit", "pts"), True),
                        ("evidence", lambda h: _a(h, "evid", "overall"), True),
                        ("market", lambda h: h.get("morning_price"), False)):
        try:
            rk = rank_of(fn, hi)
        except Exception:
            rk = None
        if rk: best.append((lab, rk))
    cm = {_nk(k): v for k, v in (comments or {}).items()}
    wc = cm.get(_nk(win["horse"])) or ""
    try:
        import handicap_review as _HR
        wstyle = _HR.style_from_comment(wc)
    except Exception:
        wstyle = None
    ap = actual_pace([cm.get(_nk(x["horse"])) for x in res[:4]] + [wc])
    pp = (race.get("shape") or {}).get("pace")
    # written review
    P = []
    wp = _frac(win.get("sp")) if win.get("sp") else "?"
    P.append(f"{win['horse']} won at {wp}" + (f" ({wh.get('verdict')} on our review, ranked {wh.get('rank')} of {len(rs)})" if wh else "") + ".")
    if wc: P.append(f"How it won: \u201c{wc}\u201d" + (f" - raced {wstyle}." if wstyle else "."))
    if wh:
        A = wh.get("assess") or {}
        bits = []
        if A.get("hcap"): bits.append(f"handicap: {A['hcap']['cat'].lower()}" + (f" ({A['hcap']['why']})" if A['hcap'].get('why') else ""))
        if A.get("suit"): bits.append(f"conditions: {A['suit']['label'].lower()}")
        if wh.get("positives"): bits.append("for it beforehand: " + "; ".join(wh["positives"][:3]))
        if wh.get("negatives"): bits.append("against it: " + "; ".join(wh["negatives"][:2]))
        if bits: P.append("Pre-race evidence - " + ". ".join(bits) + ".")
        top_areas = [f"{lab} ({'best' if rk == 1 else _ord(rk)} in the field)" for lab, rk in best if rk <= 3]
        if top_areas: P.append("Where it stood out before the race: " + ", ".join(top_areas) + ".")
        else: P.append("It did not stand out on any of our pre-race measures - a result the review missed.")
    if pp and pp != "unknown" or ap:
        P.append(f"Pace: forecast {pp or 'not forecast'}, actual looked {ap or 'unclear'} from the race comments"
                 + (" - forecast right." if pp == ap else " - forecast wrong." if pp not in (None, 'unknown') and ap else "."))
    if sel:
        P.append(f"Our selection {sel} finished {_ord(selfp) if selfp else 'unplaced / did not finish'}"
                 + (f"; comment: \u201c{cm.get(_nk(sel))}\u201d." if cm.get(_nk(sel)) else "."))
    if len(res) >= 2:
        P.append("Placed: " + ", ".join(f"{_ord(x['fp'])} {x['horse']} ({_frac(x.get('sp')) or '?'}, {(by.get(_nk(x['horse'])) or {}).get('verdict', '-')})" for x in res[1:4]) + ".")
    missed = "review" if wh and (wh.get("rank") or 99) <= 3 else "missed"
    return dict(winner=win["horse"], winner_sp=win.get("sp"), winner_verdict=wh.get("verdict"), winner_rank=wh.get("rank"),
                winner_hcap=_a(wh, "hcap", "cat"), winner_suit=_a(wh, "suit", "label"), winner_style=wstyle,
                winner_mrank=wh.get("_mrank"), factors=[k for k, lab, f in FACTORS if wh and _safe(f, wh)], stood=stood,
                best_areas=best, pace_forecast=pp, pace_actual=ap, sel=sel, sel_fp=selfp, found=missed, text=P,
                field_factors={k: sum(1 for h in rs if _safe(f, h)) for k, lab, f in FACTORS}, n=len(rs))


def _safe(f, h):
    try: return bool(f(h))
    except Exception: return False


def _ord(n):
    try: n = int(n)
    except Exception: return str(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def winner_tracker(log):
    """Across settled races: for each factor, share of WINNERS that had it vs share of RUNNERS that had it.
    Lift > 1 = factor shows up in winners more often than chance; wins/runners with a 95% range."""
    races = [r.get("review") for r in log if r.get("review")]
    if not races: return None
    rows = []
    for key, lab, f in FACTORS:
        w = sum(1 for v in races if key in v.get("factors", []))
        n = sum(v.get("field_factors", {}).get(key, 0) for v in races)
        if not n: continue
        lo, hi = wilson(w, n)
        base = len(races) / max(1, sum(v.get("n", 0) for v in races))
        rows.append(dict(label=lab, winners=w, runners=n, win=round(100 * w / n, 1), lo=lo, hi=hi,
                         lift=round((w / n) / base, 2) if base else None, share=round(100 * w / len(races))))
    rows.sort(key=lambda r: -(r["lift"] or 0))
    pf = [v for v in races if v.get("pace_forecast") not in (None, "unknown") and v.get("pace_actual")]
    found = sum(1 for v in races if v.get("found") == "review")
    return dict(races=len(races), rows=rows, base=round(100 * len(races) / max(1, sum(v.get("n", 0) for v in races)), 1),
                pace_n=len(pf), pace_right=sum(1 for v in pf if v["pace_forecast"] == v["pace_actual"]),
                found=found, sel_won=sum(1 for v in races if v.get("sel_fp") == 1),
                styles={s: sum(1 for v in races if v.get("winner_style") == s) for s in ("led", "prominent", "mid-division", "held up")})



# ------------------------------------------------------------------ combination PATTERNS (tracked like factors)
def _lr(h): return h.get("last_run") or {}
def _m(h): return h.get("mark") or {}
def _pos(h):
    p = str(_lr(h).get("pos") or "")
    return int(p) if p.isdigit() else None
def _bl(h): return beaten_lengths(_lr(h).get("beaten"))
def ran_well_last(h):
    """Ran well last time = won, placed 2nd/3rd, or beaten 3 lengths or less."""
    p = _pos(h)
    return p is not None and (p <= 3 or ((_bl(h) or 99) <= 3))
def won_last(h): return _pos(h) == 1
def close_2nd3rd(h): p = _pos(h); return p in (2, 3) and (_bl(h) or 99) <= 2
def below_win(h, n):
    m = _m(h); return m.get("today") and m.get("last_win") is not None and m["last_win"] - m["today"] >= n
def at_or_below_win(h): m = _m(h); return m.get("today") and m.get("last_win") is not None and m["today"] <= m["last_win"]
def below_best_placed(h, n):
    m = _m(h); return m.get("today") and m.get("best_placed_12m") and m["best_placed_12m"] - m["today"] >= n
def ch(h): return _m(h).get("change")
def days(h): return _lr(h).get("days")
def tg(h, t): return t in (h.get("tags") or [])
def proven_n(h): return sum(tg(h, t) for t in ("proven_going", "proven_track", "proven_trip"))
def mrank(h): return h.get("_mrank") or 99

PATTERNS = [
    ("p_ranwell", "Ran well last time (top 3 or beaten 3 l or less)", ran_well_last),
    ("p_wonlast", "Won last time out", won_last),
    ("p_close_placed", "Placed 2nd/3rd last time, beaten 2 l or less", close_2nd3rd),
    ("p_wonlast_up", "Won last time and raised in the weights", lambda h: won_last(h) and (ch(h) or 0) > 0),
    ("p_wonlast_up5", "Won last time and raised 5+ lb", lambda h: won_last(h) and (ch(h) or 0) >= 5),
    ("p_ranwell_drop", "Ran well last time AND dropped in the weights", lambda h: ran_well_last(h) and (ch(h) or 0) < 0),
    ("p_ranwell_same", "Ran well last time AND same mark", lambda h: ran_well_last(h) and ch(h) == 0),
    ("p_below5_ranwell", "5+ lb below last winning mark AND ran well last time", lambda h: below_win(h, 5) and ran_well_last(h)),
    ("p_below5_poor", "5+ lb below last winning mark but ran poorly last time", lambda h: below_win(h, 5) and _pos(h) is not None and not ran_well_last(h)),
    ("p_atwin_ranwell", "On/below last winning mark AND ran well last time", lambda h: at_or_below_win(h) and ran_well_last(h)),
    ("p_belowplaced_ranwell", "3+ lb below best placed mark (12m) AND ran well last time", lambda h: below_best_placed(h, 3) and ran_well_last(h)),
    ("p_ranwell_fresh", "Ran well last time AND back within 30 days", lambda h: ran_well_last(h) and days(h) is not None and days(h) <= 30),
    ("p_ranwell_quick", "Ran well last time AND quick return (under 8 days)", lambda h: ran_well_last(h) and days(h) is not None and days(h) < 8),
    ("p_ranwell_classdrop", "Ran well last time AND dropping in class", lambda h: ran_well_last(h) and tg(h, "class_drop")),
    ("p_ranwell_classrise", "Ran well last time AND up in class", lambda h: ran_well_last(h) and tg(h, "class_rise")),
    ("p_ranwell_franked", "Ran well last time AND that form franked since", lambda h: ran_well_last(h) and tg(h, "form_franked")),
    ("p_excuse_drop", "Excuse last time AND dropped in the weights", lambda h: tg(h, "comment_excuse") and (ch(h) or 0) < 0),
    ("p_excuse_below_win", "Excuse last time AND on/below last winning mark", lambda h: tg(h, "comment_excuse") and at_or_below_win(h)),
    ("p_drop5_ranwell", "Dropped 5+ lb but still ran well last time", lambda h: (ch(h) or 0) <= -5 and ran_well_last(h)),
    ("p_drop5_poor", "Dropped 5+ lb after a poor run", lambda h: (ch(h) or 0) <= -5 and _pos(h) is not None and not ran_well_last(h)),
    ("p_track_trip", "Proven at the track AND the trip", lambda h: tg(h, "proven_track") and tg(h, "proven_trip")),
    ("p_all3", "Proven on going, track AND trip", lambda h: proven_n(h) == 3),
    ("p_cd_ranwell", "Course-and-distance proven AND ran well last time", lambda h: tg(h, "proven_track") and tg(h, "proven_trip") and ran_well_last(h)),
    ("p_going_ranwell", "Proven on the going AND ran well last time", lambda h: tg(h, "proven_going") and ran_well_last(h)),
    ("p_absence_atwin", "Off 120+ days AND on/below last winning mark", lambda h: (days(h) or 0) > 120 and at_or_below_win(h)),
    ("p_consistent_below_win", "Consistent (placed 3 of 6) AND on/below last winning mark", lambda h: tg(h, "consistent") and at_or_below_win(h)),
    ("p_never_won_ranwell", "Never won a handicap but ran well last time", lambda h: tg(h, "never_won_hcap") and ran_well_last(h)),
    ("p_claim_ranwell", "Jockey claiming AND ran well last time", lambda h: (_a(h, "cx", "claim") or 0) > 0 and ran_well_last(h)),
    ("p_fav_ranwell", "Favourite AND ran well last time", lambda h: h.get("_fav") and ran_well_last(h)),
    ("p_top3mkt_below_win", "Top 3 in the market AND on/below last winning mark", lambda h: mrank(h) <= 3 and at_or_below_win(h)),
    ("p_big_ranwell", "10/1+ AND ran well last time", lambda h: (h.get("morning_price") or 0) >= 11 and ran_well_last(h)),
    ("p_big_below5", "10/1+ AND 5+ lb below last winning mark", lambda h: (h.get("morning_price") or 0) >= 11 and below_win(h, 5)),
    ("p_held_strongpace", "Usually held up AND strong pace forecast", lambda h: (h.get("style_info") or {}).get("style") == "held up" and h.get("_pace") == "strong"),
    ("p_front_slowpace", "Usually leads/prominent AND slow pace forecast", lambda h: (h.get("style_info") or {}).get("style") in ("led", "prominent") and h.get("_pace") == "slow"),
]
PATTERN_KEYS = {k for k, _, _ in PATTERNS}
FACTORS.extend(PATTERNS)

_orig_review = post_race_review


def post_race_review(race, result, comments):
    pace = (race.get("shape") or {}).get("pace")
    for h in race.get("runners") or []: h["_pace"] = pace
    v = _orig_review(race, result, comments)
    if v:
        pats = [lab for k, lab, f in PATTERNS if k in v["factors"]]
        v["patterns"] = pats
        if pats: v["text"].insert(min(3, len(v["text"])), "Patterns it matched: " + "; ".join(pats) + ".")
        else: v["text"].insert(min(3, len(v["text"])), "It matched none of the tracked patterns (e.g. ran well last time, below its last winning mark).")
    return v


_orig_tracker = winner_tracker


def winner_tracker(log):
    t = _orig_tracker(log)
    if t:
        lab2key = {lab: k for k, lab, _ in FACTORS}
        t["patterns"] = [r for r in t["rows"] if lab2key.get(r["label"]) in PATTERN_KEYS]
        t["rows"] = [r for r in t["rows"] if lab2key.get(r["label"]) not in PATTERN_KEYS]
    return t


def today_patterns(race):
    """Pre-race: which tracked patterns each runner matches today (shown on the horse card)."""
    _mark_market(race); pace = (race.get("shape") or {}).get("pace")
    for h in race.get("runners") or []:
        h["_pace"] = pace
        h["patterns"] = [lab for k, lab, f in PATTERNS if _safe(f, h)]



# ------------------------------------------------------------------ more patterns (v2, 25 Nov 2026)
def _rows(h):
    rc = h.get("_rc") or {}
    rows = h.get("form_rows") or []
    same = [r for r in rows if r.get("code") == rc.get("code")]
    return rows, same
def _bl_r(r): return beaten_lengths(r.get("beaten"))
def _well_r(r): return bool(r.get("finish_pos")) and (r["finish_pos"] <= 3 or (_bl_r(r) or 99) <= 3)
def _days_between(a, b):
    import datetime as dt
    try: return (dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days
    except Exception: return None
def _recn(h, key):
    rc = _rec(h.get(key)); return rc if rc else (0, 0, 0)
def _wt(h): return (h.get("card") or {}).get("weight_carried") or (h.get("card") or {}).get("weight_lbs")
def _field_wts(h): return (h.get("_rc") or {}).get("wts") or []
def _dist_up(h):
    rc = h.get("_rc") or {}; _, same = _rows(h)
    if not same or not rc.get("f"): return None
    f0 = furlongs(same[0].get("dist")); return (rc["f"] - f0) if f0 else None
def _in6_won(h): _, s = _rows(h); return any(r.get("finish_pos") == 1 for r in s[:6])
def _yr_ago(h):
    import datetime as dt
    d = (h.get("_rc") or {}).get("date")
    return (dt.date.fromisoformat(d) - dt.timedelta(days=365)).isoformat() if d else None

PATTERNS2 = [
    # consistency / improving form
    ("q_close2", "Beaten 3 l or less in each of its last 2 runs", lambda h: len(_rows(h)[1]) >= 2 and all(_well_r(r) for r in _rows(h)[1][:2])),
    ("q_placed2of3", "Placed in 2 of its last 3 runs", lambda h: sum(1 for r in _rows(h)[1][:3] if r.get("finish_pos") and r["finish_pos"] <= 3) >= 2),
    ("q_improving3", "Finishing position improved on each of its last 3 runs", lambda h: (lambda p: len(p) == 3 and all(p[i] is not None for i in range(3)) and p[0] < p[1] < p[2])([r.get("finish_pos") for r in _rows(h)[1][:3]])),
    ("q_nonfin_last", "Failed to finish last time", lambda h: bool(_rows(h)[1]) and not _rows(h)[1][0].get("finish_pos")),
    # deeper mark
    ("q_near_hiwin_well", "Within 3 lb of its highest winning mark AND ran well last time", lambda h: _m(h).get("highest_win") and abs(_m(h)["today"] - _m(h)["highest_win"]) <= 3 and ran_well_last(h)),
    ("q_won_higher_12m", "Won off a higher mark in the last 12 months", lambda h: any(r.get("finish_pos") == 1 and r.get("or_") and _m(h).get("today") and r["or_"] > _m(h)["today"] and (_yr_ago(h) or "") <= r["date"] for r in _rows(h)[1])),
    ("q_down5_6runs_well", "Mark down 5+ lb over its last 6 runs AND ran well last time", lambda h: (lambda rr: len(rr) >= 4 and _m(h).get("today") and rr[-1] - _m(h)["today"] >= 5)([r["or_"] for r in _rows(h)[1][:6] if r.get("or_")]) and ran_well_last(h)),
    ("q_up5_6runs", "Mark up 5+ lb over its last 6 runs", lambda h: (lambda rr: len(rr) >= 4 and _m(h).get("today") and _m(h)["today"] - rr[-1] >= 5)([r["or_"] for r in _rows(h)[1][:6] if r.get("or_")])),
    # course / going
    ("q_cwin_atwin", "Course winner AND on/below last winning mark", lambda h: _recn(h, "course_record")[1] >= 1 and at_or_below_win(h)),
    ("q_goingproven_classdrop", "Proven on the going AND dropping in class", lambda h: tg(h, "proven_going") and tg(h, "class_drop")),
    ("q_cwin_fresh60", "Course winner returning after 60+ days", lambda h: _recn(h, "course_record")[1] >= 1 and (days(h) or 0) >= 60),
    ("q_cwin_2plus", "Won 2+ times at this course", lambda h: _recn(h, "course_record")[1] >= 2),
    ("q_going_win", "Has won on today's going", lambda h: _recn(h, "going_record")[1] >= 1),
    ("q_going_untried", "Untried on today's going", lambda h: tg(h, "untried_going")),
    # fitness / timing
    ("q_second_back", "Second run back after a 90+ day break", lambda h: (lambda s: len(s) >= 2 and (_days_between(s[0]["date"], s[1]["date"]) or 0) >= 90)(_rows(h)[0])),
    ("q_won_back14", "Back within 14 days after a win", lambda h: won_last(h) and (days(h) or 99) <= 14),
    ("q_fresh_proven", "First run for 60+ days AND has won fresh before", lambda h: (days(h) or 0) >= 60 and any(
        r.get("finish_pos") == 1 and (_days_between(r["date"], s2["date"]) or 0) >= 60 for r, s2 in zip(_rows(h)[0][:-1], _rows(h)[0][1:]))),
    ("q_busy", "3+ runs in the last 60 days", lambda h: (lambda d: d is not None and sum(1 for r in _rows(h)[0] if (_days_between(d, r["date"]) or 999) <= 60) >= 3)((h.get("_rc") or {}).get("date"))),
    # code / trip / first handicap
    ("q_switch_well", "Switching code AND ran well in the other code last time", lambda h: tg(h, "code_switch") and bool(_rows(h)[0]) and _well_r(_rows(h)[0][0])),
    ("q_first_hcap_well", "First handicap (no previous mark) AND ran well last time", lambda h: _m(h).get("today") and _m(h).get("last_run") is None and bool(_rows(h)[0]) and _well_r(_rows(h)[0][0])),
    ("q_uptrip_strong", "Up in trip AND finished strongly last time", lambda h: (_dist_up(h) or 0) >= 1 and any(w in (_lr(h).get("comment") or "").lower() for w in ("stayed on", "kept on", "ran on", "finished well", "nearest finish"))),
    ("q_downtrip_faded", "Down in trip AND faded last time", lambda h: (_dist_up(h) or 0) <= -1 and any(w in (_lr(h).get("comment") or "").lower() for w in ("weakened", "faded", "no extra", "tired"))),
    # weight / claim / draw
    ("q_claim_light", "Jockey claiming AND carrying under 8-7 (119 lb)", lambda h: (_a(h, "cx", "claim") or 0) > 0 and (_wt(h) or 999) < 119),
    ("q_lowwt_well", "Lowest weight in the field AND ran well last time", lambda h: _wt(h) and _field_wts(h) and _wt(h) == min(_field_wts(h)) and ran_well_last(h)),
    ("q_topwt_well", "Top weight AND ran well last time", lambda h: _wt(h) and _field_wts(h) and _wt(h) == max(_field_wts(h)) and ran_well_last(h)),
    ("q_lowdraw_front", "Flat: drawn in the lowest third AND usually leads/prominent", lambda h: (h.get("_rc") or {}).get("code") == "flat" and (h.get("card") or {}).get("draw") and (h["card"]["draw"] <= (h["_rc"].get("n") or 99) / 3) and (h.get("style_info") or {}).get("style") in ("led", "prominent")),
    ("q_highdraw_front", "Flat: drawn in the highest third AND usually leads/prominent", lambda h: (h.get("_rc") or {}).get("code") == "flat" and (h.get("card") or {}).get("draw") and (h["card"]["draw"] > 2 * (h["_rc"].get("n") or 0) / 3) and (h.get("style_info") or {}).get("style") in ("led", "prominent")),
    # market
    ("q_fav_poorlast", "Favourite AND ran poorly last time", lambda h: h.get("_fav") and _pos(h) is not None and not ran_well_last(h)),
    ("q_mkt3to5_well", "3rd-5th in the market AND ran well last time", lambda h: 3 <= mrank(h) <= 5 and ran_well_last(h)),
    ("q_20plus_won6", "20/1+ AND won in its last 6", lambda h: (h.get("morning_price") or 0) >= 21 and _in6_won(h)),
]
PATTERNS.extend(PATTERNS2); FACTORS.extend(PATTERNS2); PATTERN_KEYS.update(k for k, _, _ in PATTERNS2)


def _set_rc(race):
    wts = [((h.get("card") or {}).get("weight_carried") or (h.get("card") or {}).get("weight_lbs")) for h in race.get("runners") or []]
    rc = dict(code=race.get("code"), f=furlongs(race.get("distance")), n=race.get("n") or len(race.get("runners") or []),
              date=race.get("date") or (race.get("race_id") or "").split("|")[0], wts=[w for w in wts if w])
    for h in race.get("runners") or []: h["_rc"] = rc


_tp_prev = today_patterns
def today_patterns(race):
    _set_rc(race); _tp_prev(race)

_prr_prev = post_race_review
def post_race_review(race, result, comments):
    _set_rc(race); v = _prr_prev(race, result, comments)
    if v: v["date"] = race.get("date") or (race.get("race_id") or "").split("|")[0]
    return v

_wt_prev = winner_tracker
def winner_tracker(log):
    """Adds a stability check: lift in the earlier half of settled races vs the later half.
    A pattern is only 'holding up' if it is above average in BOTH halves with 15+ runners in each."""
    t = _wt_prev(log)
    if not t: return t
    revs = sorted([r["review"] for r in log if r.get("review")], key=lambda v: v.get("date") or "")
    half = len(revs) // 2
    lab2key = {lab: k for k, lab, _ in FACTORS}
    def lift(vs, key):
        n = sum(v.get("field_factors", {}).get(key, 0) for v in vs); w = sum(1 for v in vs if key in v.get("factors", []))
        base = len(vs) / max(1, sum(v.get("n", 0) for v in vs))
        return (round((w / n) / base, 2) if n and base else None), n
    for rows in (t["rows"], t.get("patterns", [])):
        for r in rows:
            k = lab2key.get(r["label"])
            (l1, n1), (l2, n2) = lift(revs[:half], k), lift(revs[half:], k)
            r["lift1"], r["lift2"] = l1, l2
            r["holds"] = bool(l1 and l2 and l1 > 1.1 and l2 > 1.1 and n1 >= 15 and n2 >= 15)
    t["n_tests"] = len(t["rows"]) + len(t.get("patterns", []))
    return t



# ------------------------------------------------------------------ winners tab: track / race type / going breakdowns
GOING_GRP = [("heavy", "Heavy"), ("soft to heavy", "Soft/Heavy"), ("yielding to soft", "Soft"), ("soft", "Soft"), ("good to soft", "Good to soft"),
             ("yielding", "Good to soft"), ("good to yielding", "Good to soft"), ("good to firm", "Good to firm"), ("firm", "Firm"), ("good", "Good"),
             ("standard to slow", "Standard/Slow"), ("slow", "Standard/Slow"), ("standard", "Standard")]


def going_group(g):
    g0 = (g or "").lower().strip()
    if not g0: return "Unknown"
    for k, lab in GOING_GRP:
        if k in g0: return lab
    return g0.title()


def trip_band(dist, code):
    f = furlongs(dist)
    if not f: return "Unknown"
    if code == "flat": return "5-6f" if f <= 6.5 else "7f-1m" if f <= 8.5 else "1m1f-1m4f" if f <= 12.5 else "1m5f+"
    return "Up to 2m2f" if f <= 18.5 else "2m3f-2m7f" if f <= 23 else "3m+"


_prr_prev2 = post_race_review
def post_race_review(race, result, comments):
    v = _prr_prev2(race, result, comments)
    if v:
        v.update(course=race.get("course"), code=race.get("code"), going=race.get("going"), going_grp=going_group(race.get("going")),
                 cls=race.get("cls"), distance=race.get("distance"), trip=trip_band(race.get("distance"), race.get("code")),
                 time=race.get("time"), race_id=race.get("race_id"))
    return v


def _summ(revs):
    n = len(revs)
    sps = [v["winner_sp"] for v in revs if isinstance(v.get("winner_sp"), (int, float))]
    st = {s: sum(1 for v in revs if v.get("winner_style") == s) for s in ("led", "prominent", "mid-division", "held up")}
    known = sum(st.values())
    pat = {}
    for v in revs:
        for p in v.get("patterns", []): pat[p] = pat.get(p, 0) + 1
    top = sorted(pat.items(), key=lambda kv: -kv[1])[:3]
    return dict(races=n, found=round(100 * sum(1 for v in revs if v.get("found") == "review") / n) if n else 0,
                sel=round(100 * sum(1 for v in revs if v.get("sel_fp") == 1) / n) if n else 0,
                fav=round(100 * sum(1 for v in revs if v.get("winner_mrank") == 1) / n) if n else 0,
                med_sp=_frac(sorted(sps)[len(sps) // 2]) if sps else "-",
                big=round(100 * sum(1 for s in sps if s >= 11) / len(sps)) if sps else 0,
                front=round(100 * (st["led"] + st["prominent"]) / known) if known else None,
                held=round(100 * st["held up"] / known) if known else None,
                top=[(p, round(100 * c / n)) for p, c in top])


def winners_page_data(log, f_course="", f_code="", f_going="", f_trip=""):
    revs_all = [r["review"] for r in log if r.get("review")]
    def keep(v):
        return ((not f_course or v.get("course") == f_course) and (not f_code or v.get("code") == f_code)
                and (not f_going or v.get("going_grp") == f_going) and (not f_trip or v.get("trip") == f_trip))
    sel = [r for r in log if r.get("review") and keep(r["review"])]
    revs = [r["review"] for r in sel]
    opts = dict(course=sorted({v.get("course") for v in revs_all if v.get("course")}),
                code=sorted({v.get("code") for v in revs_all if v.get("code")}),
                going=sorted({v.get("going_grp") for v in revs_all if v.get("going_grp")}),
                trip=sorted({v.get("trip") for v in revs_all if v.get("trip")}))
    groups = []
    for title, key in (("By track", "course"), ("By race type", "code"), ("By going", "going_grp"), ("By trip", "trip"),
                       ("By class", "cls"), ("Race type x going", None)):
        g = {}
        for v in revs:
            k = f"{(v.get('code') or '?').title()} - {v.get('going_grp') or '?'}" if key is None else (
                f"Class {v.get('cls')}" if key == "cls" and v.get("cls") else (v.get(key) or "Unknown"))
            g.setdefault(k, []).append(v)
        rows = [dict(label=k, **_summ(vs)) for k, vs in g.items()]
        rows.sort(key=lambda r: (-r["races"], r["label"]))
        groups.append(dict(title=title, rows=rows))
    recent = sorted(revs, key=lambda v: ((v.get("date") or ""), (v.get("time") or "")), reverse=True)[:60]
    return dict(tracker=winner_tracker(sel), groups=groups, recent=recent, opts=opts, total=len(revs_all), shown=len(revs),
                summary=_summ(revs) if revs else None)


PATTERNS3 = [
    ("q_franked2", "Second-last race franked (a horse from it has won since)", lambda h: ((h.get("franked2") or {}).get("wins") or 0) > 0),
    ("q_franked_any", "Last OR second-last race franked", lambda h: ((h.get("franked") or {}).get("wins") or 0) > 0 or ((h.get("franked2") or {}).get("wins") or 0) > 0),
    ("q_franked_both", "Last AND second-last race both franked", lambda h: ((h.get("franked") or {}).get("wins") or 0) > 0 and ((h.get("franked2") or {}).get("wins") or 0) > 0),
    ("q_franked_any_well", "Last or second-last race franked AND ran well in it", lambda h: (((h.get("franked") or {}).get("wins") or 0) > 0 and ran_well_last(h))
        or (((h.get("franked2") or {}).get("wins") or 0) > 0 and (lambda s: len(s) >= 2 and _well_r(s[1]))(_rows(h)[1]))),
    ("q_franked2_drop", "Second-last race franked AND dropped in the weights", lambda h: ((h.get("franked2") or {}).get("wins") or 0) > 0 and (ch(h) or 0) < 0),
]
PATTERNS.extend(PATTERNS3); FACTORS.extend(PATTERNS3); PATTERN_KEYS.update(k for k, _, _ in PATTERNS3)



# =====================================================================================
# v3 (28 Nov 2026): validation, reliability, True Ability vs OR, form-strength
# =====================================================================================
WIN_WORDS = ("won", "asserted", "cosily", "comfortably", "readily", "easily", "led final", "led last", "led inside final", "led close home",
             "kept on to lead", "led towards finish", "made all", "made virtually all", "ran on to lead", "led near finish")
LOSE_WORDS = ("weakened", "faded", "no extra", "headed", "one pace", "outpaced", "never dangerous", "tailed off", "behind")


def validate(h):
    """Cross-check last-run position, margin and comment. Returns (issues, fixes) - fixes are applied to h."""
    lr = h.get("last_run") or {}; issues = []
    if not lr: return issues
    pos = str(lr.get("pos") or ""); c = (lr.get("comment") or "").lower()
    if pos == "1" and lr.get("beaten") not in (None, "", "-"):
        # Racing TV form shows the WINNING margin in the 'beaten' column for winners
        lr["won_by"] = lr.pop("beaten")
    says_won = any(w in c for w in WIN_WORDS) and not any(w in c for w in ("headed", "caught", "pipped", "beaten"))
    if pos.isdigit() and pos != "1" and says_won and "won" in c:
        issues.append(f"Last-run comment suggests it won but the form shows {pos}th - comment may belong to another race")
    if pos == "1" and c and any(w in c for w in ("tailed off", "pulled up", "never dangerous", "always behind")):
        issues.append("Form shows a win but the comment describes a poor run - check the result")
    if pos.isdigit() and lr.get("field") and int(pos) > int(lr["field"]):
        issues.append(f"Finishing position {pos} is greater than the field size {lr['field']}")
    bl = beaten_lengths(lr.get("beaten"))
    if pos.isdigit() and int(pos) > 1 and bl is not None and bl == 0:
        issues.append("Placed behind the winner but recorded as beaten 0 lengths")
    return issues


def style_reliability(si):
    if not si: return dict(level="None", note="no running-style evidence", use=False)
    n = si.get("n", 0); cons = si.get("consistent", False)
    lvl = "Very low" if n <= 1 else "Low" if n == 2 or not cons else "Moderate" if n == 3 else "Good"
    return dict(level=lvl, use=n >= 2, note=f"{n} supporting run{'s' if n != 1 else ''}" + ("" if cons or n <= 1 else ", positions vary"))


def true_ability(h, race):
    """Demonstrated ability vs today's OR. Like-for-like: same code only. Uses RPRs when The Racing API is
    connected, otherwise our performance estimate (mark +/- margin converted to lb). Heavy beatings (>10 l) are
    treated as unreliable and excluded from 'best' figures; non-completions are ignored."""
    code = race.get("code"); od = (h.get("mark") or {}).get("today")
    rows = [r for r in (h.get("form_rows") or []) if r.get("code") == code][:6]
    pro = h.get("pro") or {}; prpr = [x for x in (pro.get("prev_rprs") or []) if x]
    src = "Racing Post Ratings" if len(prpr) >= 2 else "estimate (mark +/- lengths)"
    figs = []
    if len(prpr) >= 2:
        figs = [dict(perf=float(x), rel=True, date=None, going=None, dist=None) for x in prpr[:6]]
    else:
        for r in rows:
            o = r.get("or_"); fp = r.get("finish_pos")
            if not o or not fp: continue
            f = furlongs(r.get("dist")); lpl = lb_per_length(f, code)
            bl = beaten_lengths(r.get("beaten"))
            if fp == 1:
                perf = o + min(bl or 0.0, 3.0) * lpl          # credit the winning margin, capped at 3 l
                rel = True
            else:
                if bl is None: continue
                perf = o - min(bl, 20.0) * lpl
                rel = bl <= 10
            figs.append(dict(perf=round(perf, 1), rel=rel, date=r.get("date"), going=r.get("going"), dist=r.get("dist"), f=f))
    out = dict(source=src, today=od, figs=figs, n=len(figs))
    if not od or len(figs) < 2:
        out.update(cat="Not enough rated runs", cls="n"); return out
    l3 = figs[:3]; w = [0.5, 0.3, 0.2][:len(l3)]
    out["wavg3"] = round(sum(a * b["perf"] for a, b in zip(w, l3)) / sum(w), 1)
    rel = [x["perf"] for x in figs if x["rel"]]
    out["best6"] = max(rel) if rel else None
    tf = furlongs(race.get("distance")); tg_ = going_group(race.get("going"))
    sim = [x["perf"] for x in figs if x["rel"] and x.get("f") and tf and abs(x["f"] - tf) <= (1 if code == "flat" else 2)
           and (not race.get("going") or going_group(x.get("going")) == tg_ or not x.get("going"))]
    out["best_similar"] = max(sim) if sim else None
    out["adv"] = round(out["wavg3"] - od, 1)
    out["best_adv"] = round(out["best6"] - od, 1) if out["best6"] is not None else None
    if len(figs) >= 4:
        rec_ = sum(x["perf"] for x in figs[:2]) / 2; prev = sum(x["perf"] for x in figs[2:4]) / 2
        out["trend"] = round(rec_ - prev, 1)
        out["direction"] = "Improving" if out["trend"] >= 3 else "Declining" if out["trend"] <= -3 else "Maintaining"
    else:
        out["trend"], out["direction"] = None, "Not enough runs"
    a = out["adv"]
    out["cat"] = ("Potentially well handicapped" if a >= 3 else "Slightly well treated" if a >= 1 else
                  "Fairly handicapped" if a > -3 else "Needs to improve on recent form")
    out["cls"] = "g" if a >= 1 else "a" if a > -3 else "r"
    if out["direction"] == "Declining" and a >= 1: out["cat"] += " (but form declining)"
    return out


def form_strength(fr, code):
    """Quality-weighted franking for one previous race. Credit depends on how close OUR horse finished:
    2nd behind a subsequent winner counts far more than 8th behind one."""
    if not fr or not fr.get("horses"): return None
    import datetime as dt
    mine = fr.get("mine") or {}; det = fr.get("details") or []
    pos = mine.get("pos"); bl = beaten_lengths(mine.get("beaten")) if pos and pos != 1 else 0.0
    closeness = 1.0 if pos == 1 else (1.0 if (bl or 99) <= 1 else 0.8 if (bl or 99) <= 3 else 0.5 if (bl or 99) <= 6 else 0.2) if pos else 0.3
    rise = [d["or_change"] for d in det if d.get("or_change") is not None]
    ors = [d["or_then"] for d in det if d.get("or_then")]
    ahead_w = sum(1 for d in det if d.get("wins") and pos and d.get("pos") and d["pos"] < pos)
    behind_w = sum(1 for d in det if d.get("wins") and pos and d.get("pos") and d["pos"] > pos)
    try: age = (dt.date.today() - dt.date.fromisoformat(fr["date"])).days
    except Exception: age = None
    raw = 1.0 * fr.get("wins", 0) + 0.35 * max(0, fr.get("places", 0) - fr.get("wins", 0))
    raw += 0.08 * sum(max(0, x) for x in rise)           # rivals raised = they outran their marks
    score = round(raw * closeness, 2)
    lab = "Strong" if score >= 1.5 else "Useful" if score >= 0.7 else "Weak" if fr.get("runs", 0) >= 3 else "Unproven"
    # rival-by-rival rows (names that are really beaten distances, e.g. '1/2 l', are an old reading bug)
    rows_ = []
    for d in det:
        nm = d.get("horse") or ""
        bad = bool(re.match(r"^(\d+(\s+\d+/\d+)?|\d+/\d+)\s*l?$|^(nose|head|neck|short head|dist)$", nm.strip().lower()))
        rows_.append(dict(horse="(name not read)" if bad else re.sub(r"\s*\([A-Z]{2,3}\)$", "", nm), pos=d.get("pos"),
                          ahead=bool(pos and d.get("pos") and d["pos"] < pos), beaten=d.get("beaten"), runs=d.get("runs", 0),
                          wins=d.get("wins", 0), places=d.get("places", 0), or_then=d.get("or_then"), or_now=d.get("or_now"),
                          or_change=d.get("or_change"), weight=d.get("weight")))
    rows_.sort(key=lambda r: r["pos"] or 99)
    # plain-English summary
    nr = fr.get("runs", 0); nw = fr.get("wins", 0); npl = fr.get("places", 0)
    me = ("won" if pos == 1 else f"finished {pos}" + (f", beaten {mine.get('beaten')} l" if mine.get("beaten") else "")) if pos else "ran"
    if not nr:
        summ = f"It {me}. None of the first four home have run since, so this form can't be judged yet."
    else:
        bits = [f"It {me}. Since then the first four home (other than it) have run {nr} time{'s' if nr != 1 else ''}: {nw} win{'s' if nw != 1 else ''} and {npl} top-three finish{'es' if npl != 1 else ''}."]
        if ahead_w or behind_w:
            bits.append(f"{ahead_w} winner{'s' if ahead_w != 1 else ''} finished ahead of it and {behind_w} behind it" +
                        (" - beating a subsequent winner is the strongest sign." if behind_w else "."))
        if rise:
            av = sum(rise) / len(rise)
            bits.append(f"The handicapper has moved those rivals {'+' if av >= 0 else ''}{av:.1f} lb on average since, " +
                        ("so the race is now rated stronger than it looked." if av >= 2 else "so the race now looks weaker than it did." if av <= -2 else "so the race is rated about the same."))
        if closeness < 0.5:
            bits.append("It was well beaten, so the race's strength only counts for a fifth.")
        summ = " ".join(bits)
    return dict(score=score, label=lab, closeness=closeness, my_pos=pos, my_beaten=mine.get("beaten"),
                rivals=rows_, summary=summ, my_or=mine.get("or_"), my_weight=mine.get("weight"), field=mine.get("field"), dist=mine.get("dist"), date=fr.get("date"),
                winners=fr.get("wins", 0), placed=fr.get("places", 0), runs=fr.get("runs", 0),
                avg_or_rise=round(sum(rise) / len(rise), 1) if rise else None, n_rise=len(rise),
                avg_or=round(sum(ors) / len(ors)) if ors else None, ahead_w=ahead_w, behind_w=behind_w,
                days=age, details=det, has_details=bool(det))


_enrich_prev3 = enrich_race
def enrich_race(race, amap=None):
    race = _enrich_prev3(race, amap)
    # Our estimate puts every beaten horse below the mark it carried, so raw advantage is biased low for everyone.
    # Compare each horse with the rest of TODAY's field instead (same bias cancels): adv_field = adv - median(adv).
    tas = {}
    for h in race.get("runners") or []: tas[h["horse"]] = true_ability(h, race)
    advs = sorted(t["adv"] for t in tas.values() if t.get("adv") is not None)
    med = advs[len(advs) // 2] if advs else None
    for h in race.get("runners") or []:
        t = tas[h["horse"]]
        if t.get("adv") is not None and med is not None and "estimate" in t["source"]:
            t["raw_adv"] = t["adv"]; t["field_med"] = med; t["adv"] = round(t["adv"] - med, 1)
            if t.get("best_adv") is not None: t["best_adv"] = round(t["best_adv"] - med, 1)
            a = t["adv"]
            t["cat"] = ("Potentially well handicapped" if a >= 4 else "Slightly well treated" if a >= 1.5 else
                        "Fairly handicapped" if a > -3 else "Needs to improve on recent form")
            if t.get("direction") == "Declining" and a >= 1.5: t["cat"] += " (but form declining)"
            t["cls"] = "g" if a >= 1.5 else "a" if a > -3 else "r"
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        iss = validate(h)
        for s_ in iss: A.setdefault("warn", []).insert(0, ("warn", "Data check: " + s_))
        sr = style_reliability(h.get("style_info")); A["style_rel"] = sr
        if h.get("style_info") and not sr["use"]:
            A.setdefault("warn", []).append(("info", f"Running style ({h['style_info']['label'].lower()}) rests on {sr['note']} - low confidence"))
        ta = tas[h["horse"]]; A["ability"] = ta
        A["fs1"] = form_strength(h.get("franked"), race.get("code")); A["fs2"] = form_strength(h.get("franked2"), race.get("code"))
        try:
            import race_strength as _RS
            A["rs1"] = _RS.assess(h.get("franked"), race.get("code"), race.get("date"), h.get("form_rows")); A["rs2"] = _RS.assess(h.get("franked2"), race.get("code"), race.get("date"), h.get("form_rows"))
        except Exception:
            A["rs1"] = A["rs2"] = None
        ev = A.get("evid") or {}
        ev["completeness"] = h.get("evidence")
        rel_parts = [ev.get("form", 0), ev.get("hcap", 0), ev.get("cond", 0), {"None": 0, "Very low": 15, "Low": 40, "Moderate": 70, "Good": 100}[sr["level"]]]
        ev["reliability"] = round((max(rel_parts[0], 5) * max(rel_parts[1], 5) * max(rel_parts[2], 5) * max(rel_parts[3], 5)) ** 0.25)
        ev["label"] = "High" if ev["reliability"] >= 70 else "Moderate" if ev["reliability"] >= 45 else "Low" if ev["reliability"] >= 25 else "Very low"
        A["evid"] = ev
        if ta.get("cls") == "g" and ta.get("adv") is not None:
            A.setdefault("pos", []).insert(0, f"recent figures {ta['adv']:+.0f} lb better than the typical rival's relative to their marks")
        for k, lab in (("fs1", "last race"), ("fs2", "second-last race")):
            f = A.get(k)
            if f and f["label"] == "Strong": A.setdefault("pos", []).append(f"{lab} form strongly franked (finished {f['my_pos']}, {f['winners']} winner(s) since)")
        h["assess"] = A
    # pace: ignore single-run styles
    sh = race.get("shape") or {}
    if sh:
        sh["one_run"] = sum(1 for h in race.get("runners") or [] if h.get("style_info") and h["style_info"].get("n", 0) <= 1)
    return race


def data_freshness(card_date, today, frozen_ts, is_preview):
    if not card_date: return None
    if card_date < today:
        return dict(level="sev", text=f"These reviews are for {card_date}, not today ({today}). Today's cards have not been published yet - "
                                       "the morning job may still be running or its save failed (check GitHub Actions).")
    if card_date > today:
        return dict(level="warn", text=f"Preview for {card_date}: built the night before; prices and going are not final.") if is_preview else None
    if frozen_ts and frozen_ts[:10] != today:
        return dict(level="warn", text=f"Locked at {frozen_ts.replace('T', ' ')} - not this morning.")
    return None



# =====================================================================================
# v4 (28 Nov 2026): race-anchored figures, field-size-aware smoothing, hidden ability,
# each-way terms, protected tracker, forward-test comparisons
# =====================================================================================
def anchored_from_race(fr, code):
    """Race-anchored figure for OUR horse in one previous race, from the first 4 home's marks and margins.
    Anchor (winner's figure) = median over rivals of (their OR that day + their beaten lengths x lb/length),
    i.e. assume the typical rival ran to its mark; ours = anchor - our margin x lb/length. Weight carried vs
    what each OR implied is adjusted when weights are known. Needs 2+ rivals with a mark and a margin."""
    if not fr: return None
    mine = fr.get("mine") or {}; det = fr.get("details") or []
    f = furlongs(mine.get("dist")); L = lb_per_length(f, code)
    pts = []
    for d in det:
        if not d.get("or_then") or not d.get("pos"): continue
        bl = 0.0 if d["pos"] == 1 else beaten_lengths(d.get("beaten"))
        if bl is None or bl > 10: continue
        pts.append(d["or_then"] + bl * L)
    if len(pts) < 2 or not mine.get("pos"): return None
    pts.sort(); anchor = pts[len(pts) // 2] if len(pts) % 2 else (pts[len(pts) // 2 - 1] + pts[len(pts) // 2]) / 2
    my_bl = 0.0 if mine["pos"] == 1 else beaten_lengths(mine.get("beaten"))
    if my_bl is None: return None
    fig = anchor - min(my_bl, 20) * L
    return dict(fig=round(fig, 1), anchor=round(anchor, 1), rivals=len(pts), my_or=mine.get("or_"), date=fr.get("date"),
                vs_own_mark=round(fig - mine["or_"], 1) if mine.get("or_") else None)


def expected_place_rate(h):
    """Average share of a field that finishes in the first three, over the horse's own past runs
    (3 / field, capped at 1). Replaces the universal 30% prior."""
    fs = [r.get("field") for r in (h.get("form_rows") or []) if r.get("field")]
    if not fs: return PRIOR_PLACE, False
    return round(sum(min(3, n) / n for n in fs) / len(fs), 3), True


def smoothed2(s, prior, k=K_SMOOTH):
    rc = _rec(s)
    if not rc: return None
    runs, w, p = rc
    sm = (p + k * prior) / (runs + k)
    return dict(runs=runs, wins=w, placed=p, raw=round(100 * p / runs) if runs else None, smooth=round(100 * sm),
                expected=round(100 * prior), adv=round(100 * (sm - prior)), rel=reliability(runs))


def standard_ew_terms(n, is_hcap=True):
    """UK/IRE standard each-way terms by field size (bookmakers may offer extra places)."""
    if n <= 4: return None
    if n <= 7: return dict(places=2, frac=0.25, label="1/4 odds, 2 places")
    if n <= 11 or not is_hcap: return dict(places=3, frac=0.2, label="1/5 odds, 3 places")
    if n <= 15: return dict(places=3, frac=0.25, label="1/4 odds, 3 places")
    return dict(places=4, frac=0.25, label="1/4 odds, 4 places")


HIDDEN_ROOM = ("short of room", "not clear run", "no clear run", "hampered", "denied", "checked", "squeezed", "blocked", "interfered")
HIDDEN_FINISH = ("stayed on", "kept on well", "ran on", "finished well", "nearest finish", "closing", "running on")
HIDDEN_START = ("slowly away", "missed break", "dwelt", "awkward start", "too much to do")


def hidden_ability(h, race, A):
    """Evidence-led: each indicator must be backed by data. Needs 2+ indicators to call it."""
    lr = h.get("last_run") or {}; c = (lr.get("comment") or "").lower() if comment_ok(h) else ""
    pos = str(lr.get("pos") or ""); bl = beaten_lengths(lr.get("beaten")) if pos != "1" else 0.0
    found = []
    if pos.isdigit() and int(pos) >= 5 and bl is not None and bl <= 3:
        found.append(("Beaten close despite a poor finishing position", f"{pos}th but only {lengths_txt(bl)} behind"))
    if any(w in c for w in HIDDEN_ROOM): found.append(("Trouble in running", f"comment: \u201c{lr.get('comment')}\u201d"))
    if any(w in c for w in HIDDEN_START): found.append(("Lost ground at the start or was left with too much to do", "from the race comment"))
    if any(w in c for w in HIDDEN_FINISH) and pos.isdigit() and int(pos) > 1:
        found.append(("Finished its race strongly", "from the race comment (finishing-speed figures are not available for every code)"))
    f1 = A.get("fs1") or {}
    if f1.get("ahead_w"): found.append(("Horses that beat it have won since", f"{f1['ahead_w']} of those ahead of it have won"))
    ta = A.get("ability") or {}; hc = A.get("hcap") or {}
    if hc.get("cat") == "Dropping despite running well": found.append(("Dropping in the weights while running close", hc.get("why")))
    an = A.get("anchored1") or {}
    if an.get("vs_own_mark") is not None and an["vs_own_mark"] >= 3:
        found.append(("Ran above its own mark on the race-anchored figure", f"{an['vs_own_mark']:+.0f} lb in its last race (anchored on {an['rivals']} rivals)"))
    tf = furlongs(race.get("distance")); lf = furlongs(lr.get("dist")); code = race.get("code")
    gap = 1.0 if code == "flat" else 2.0
    if tf and lf and abs(tf - lf) >= gap and pos.isdigit() and int(pos) > 3:
        tr = _rec(h.get("trip_record"))
        if tr and tr[0] >= 2 and tr[2] / tr[0] >= 0.4:
            found.append(("Last run was at an unsuitable trip", f"{lr.get('dist')} last time; {tr[2]} top-3s from {tr[0]} at today's trip"))
    if "class_drop" in (h.get("tags") or []): found.append(("Dropping in class", "easier opposition on paper"))
    if len(found) < 2: return dict(found=found, call=False, text=None)
    bits = [x[0].lower() for x in found[:4]]
    txt = (f"{h['horse']} finished {pos if pos else '?'}{'th' if pos.isdigit() and pos not in ('1', '2', '3') else ''} last time, but "
           + ", ".join(bits[:-1]) + (" and " if len(bits) > 1 else "") + bits[-1] + ". "
           + ("Today's conditions may offer a better opportunity." if (A.get("suit") or {}).get("label") in ("Well suited", "Suited")
              else "Whether today's conditions suit is less clear."))
    return dict(found=found, call=True, text=txt)


def lengths_txt(v):
    try: return HR.lengths(v) if HR else f"{v} l"
    except Exception: return f"{v} l"


_enrich_prev4 = enrich_race
def enrich_race(race, amap=None):
    race = _enrich_prev4(race, amap)
    n = sum(1 for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")) or race.get("n") or 0
    race["active"] = n
    terms = standard_ew_terms(n, True); race["ew_terms"] = terms
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        A["anchored1"] = anchored_from_race(h.get("franked"), race.get("code"))
        A["anchored2"] = anchored_from_race(h.get("franked2"), race.get("code"))
        # rename the old estimate
        ta = A.get("ability") or {}
        if "estimate" in (ta.get("source") or ""): ta["source"] = "OR-adjusted finishing-margin index"
        # field-size-aware smoothing
        prior, own = expected_place_rate(h)
        A["records"] = []
        for key, lab in (("going_record", "Going"), ("course_record", "Track"), ("trip_record", "Trip")):
            s = smoothed2(h.get(key), prior)
            A["records"].append(dict(lab=lab, **s) if s else dict(lab=lab, runs=0))
        A["prior_note"] = (f"expected {round(100 * prior)}% top-3 from the field sizes it usually meets" if own
                           else "expected 30% top-3 (field sizes unknown)")
        A["hidden"] = hidden_ability(h, race, A)
        # each-way maths
        p = h.get("morning_price")
        if terms and p and p > 1:
            po = 1 + (p - 1) * terms["frac"]
            A["ew"] = dict(terms=terms["label"], place_odds=round(po, 2), breakeven=round(100 / po, 1), places=terms["places"])
        h["assess"] = A
    return race


_opps_prev = opportunities
def opportunities(races):
    out = _opps_prev(races)
    allh = [(r, h) for r in races for h in r.get("runners") or [] if h.get("assess")]
    def item(r, h, why, ok):
        return dict(horse=h["horse"], race=f"{r.get('time')} {r.get('course')}", rid=(r.get("race_id") or "").replace("|", "-"),
                    price=h["assess"]["bet"]["price"], why=why, ok=ok)
    # each-way: competitive place chance + terms, explained consistently
    ew = []
    for r, h in allh:
        A = h["assess"]; e = A.get("ew")
        if not e or A.get("severe") or A["evid"]["label"] == "Very low" or (h.get("morning_price") or 0) < 6: continue
        pl = [x for x in A.get("records", []) if x.get("runs")]
        place_adv = max((x["adv"] for x in pl), default=None)
        form_ok = "consistent" in (h.get("tags") or []) or "good_recent_form" in (h.get("tags") or [])
        if not (form_ok or (place_adv or 0) >= 10): continue
        why = (f"{e['terms']}: needs a {e['breakeven']}% place chance to break even on the place part. "
               f"Evidence: {'consistent recent form' if form_ok else 'no consistent form'}; "
               f"best conditions record {place_adv:+d} pts vs expected." if place_adv is not None else
               f"{e['terms']}: needs a {e['breakeven']}% place chance. Evidence: consistent recent form; conditions untried.")
        ew.append((r, h, why, (place_adv or 0)))
    ew.sort(key=lambda x: -x[3])
    out["Each-way candidates (6/1+)"] = [item(r, h, w, True) for r, h, w, _ in ew[:6]]
    # hidden ability list
    hid = [(r, h) for r, h in allh if (h["assess"].get("hidden") or {}).get("call") and not h["assess"].get("severe")]
    out["Hidden ability"] = [item(r, h, h["assess"]["hidden"]["text"], True) for r, h in hid[:6]]
    # oppose: poor bet vs potential lay
    op = []
    for r, h in allh:
        A = h["assess"]; p = h.get("morning_price") or 99
        if p > 4.0: continue
        reasons = [x for x in [("verdict Opposable" if h.get("verdict") == "Opposable" else ""),
                               (A["hcap"]["cat"].lower() if A["hcap"].get("cat_cls") == "r" else ""),
                               ("questionable conditions" if A["suit"]["label"] == "Questionable" else ""),
                               ("365+ days off" if A.get("severe") else ""),
                               (f"figures {A['ability']['adv']:+.0f} lb vs field" if (A.get("ability") or {}).get("adv") is not None and A["ability"]["adv"] <= -3 else "")] if x]
        if not reasons: continue
        kind = "Potential lay" if len(reasons) >= 2 and p <= 3.0 else "Poor bet at the price"
        op.append((r, h, f"{kind}: " + "; ".join(reasons), p))
    op.sort(key=lambda x: x[3])
    out["Short-priced horses to oppose"] = [item(r, h, w, False) for r, h, w, _ in op[:6]]
    return out


# ---------------------------------------------------------------- protected tracker
K_SHRINK = 30


def _protect(rows, base):
    for r in rows:
        n, w = r["runners"], r["winners"]
        r["shrunk"] = round(100 * (w + K_SHRINK * base / 100) / (n + K_SHRINK), 1)
        r["shrunk_lift"] = round(r["shrunk"] / base, 2) if base else None
        if n < 30 or w < 3: r["status"] = "Too few"
        elif n >= 200 and w >= 20 and r.get("holds"): r["status"] = "Established"
        else: r["status"] = "Exploratory"
    rows.sort(key=lambda r: (-(r["shrunk_lift"] or 0)))
    return rows


_wt_prev2 = winner_tracker
def winner_tracker(log):
    t = _wt_prev2(log)
    if not t: return t
    _protect(t["rows"], t["base"]); _protect(t.get("patterns", []), t["base"])
    by = {}
    for r in log:
        v = r.get("review")
        if not v: continue
        k = r.get("code") or v.get("code") or "?"
        b = by.setdefault(k, dict(races=0, found=0, sel=0)); b["races"] += 1; b["found"] += v.get("found") == "review"; b["sel"] += v.get("sel_fp") == 1
    t["by_code"] = by
    revs = sorted([r for r in log if r.get("review")], key=lambda r: r.get("date") or "")
    t["discovery_until"] = revs[len(revs) // 2]["date"] if revs else None
    return t


# ---------------------------------------------------------------- forward test: vs favourite / market top 3 / place / price move
def forward_compare(log, morning=None):
    """morning: {race_id: {horse_key: decimal morning price}} from the frozen files."""
    rows = [r for r in log if isinstance(r.get("top_sp"), (int, float)) and r.get("runners")]
    if not rows: return None
    m = dict(sel=dict(n=0, w=0, p=0, pl=0.0, ew=0.0), fav=dict(n=0, w=0, p=0, pl=0.0, ew=0.0), top3=dict(n=0, w=0), beat_fav=0, both=0, mv=[])
    for r in rows:
        rs = [q for q in r["runners"] if isinstance(q.get("sp"), (int, float)) and q["sp"] > 1]
        if len(rs) < 4: continue
        n = r.get("ran") or len(rs); terms = standard_ew_terms(n) or dict(places=1, frac=0)
        sel = next((q for q in rs if q["horse"] == r.get("top")), None)
        fav = min(rs, key=lambda q: q["sp"]); top3 = sorted(rs, key=lambda q: q["sp"])[:3]
        if not sel: continue
        for key, q in (("sel", sel), ("fav", fav)):
            won = q.get("fp") == 1; placed = bool(q.get("fp")) and q["fp"] <= terms["places"]
            m[key]["n"] += 1; m[key]["w"] += won; m[key]["p"] += placed
            m[key]["pl"] += 10 * (q["sp"] - 1) if won else -10
            m[key]["ew"] += ((5 * (q["sp"] - 1)) if won else -5) + ((5 * (q["sp"] - 1) * terms["frac"]) if placed else -5)
        m["top3"]["n"] += 1; m["top3"]["w"] += any(q.get("fp") == 1 for q in top3)
        if sel.get("fp") and fav.get("fp") and sel["fp"] < fav["fp"]: m["beat_fav"] += 1
        if sel["horse"] == fav["horse"]: m["both"] += 1
        mk = (morning or {}).get(r["race_id"]) or {}
        mp = mk.get(re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", sel["horse"]).lower())) or mk.get(re.sub(r"[^a-z0-9]", "", sel["horse"].lower()))
        if mp and mp > 1: m["mv"].append((mp, sel["sp"]))
    S = m["sel"]["n"] or 1
    f = lambda d: dict(n=d["n"], win=round(100 * d["w"] / max(1, d["n"]), 1), place=round(100 * d["p"] / max(1, d["n"]), 1),
                       roi_win=round(100 * d["pl"] / (10 * max(1, d["n"])), 1), roi_ew=round(100 * d["ew"] / (10 * max(1, d["n"])), 1))
    mv = m["mv"]
    shortened = sum(1 for a, b in mv if b < a)
    return dict(sel=f(m["sel"]), fav=f(m["fav"]), top3_win=round(100 * m["top3"]["w"] / max(1, m["top3"]["n"]), 1),
                beat_fav=round(100 * m["beat_fav"] / S, 1), same_as_fav=round(100 * m["both"] / S, 1),
                clv_n=len(mv), shortened=round(100 * shortened / len(mv), 1) if mv else None,
                avg_move=round(100 * sum((1 / b) - (1 / a) for a, b in mv) / len(mv), 1) if mv else None)



# =====================================================================================
# v5 (28 Nov 2026): extra free evidence -> pros / cons, all logged as tags for tracking
# =====================================================================================
_CONN = None


def _conn_log():
    """Our own 14-day trainer / jockey form, built from every settled result (connections_log.jsonl)."""
    global _CONN
    if _CONN is None:
        _CONN = []
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connections_log.jsonl")
        if os.path.exists(p):
            for l in open(p, encoding="utf-8"):
                try: _CONN.append(json.loads(l))
                except Exception: pass
    return _CONN


def _nm(s): return re.sub(r"[^a-z]", "", re.sub(r"\s*\(.*?\)", "", (s or "").lower()))


def form14(name, kind, date):
    import datetime as dt
    if not name or not date: return None
    try: lo = (dt.date.fromisoformat(date) - dt.timedelta(days=14)).isoformat()
    except Exception: return None
    k = _nm(name); rows = [r for r in _conn_log() if lo <= r.get("date", "") < date and _nm(r.get(kind)) == k]
    if not rows: return None
    w = sum(1 for r in rows if r.get("fp") == 1)
    return dict(runs=len(rows), wins=w, pct=round(100 * w / len(rows)))


def _jump_profile(h):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hurdle_data", "raceiq_history.json")
    global _RIQ
    try: _RIQ
    except NameError: _RIQ = None
    if _RIQ is None:
        try: _RIQ = json.load(open(p, encoding="utf-8")).get("horses", {}) if os.path.exists(p) else {}
        except Exception: _RIQ = {}
    k = re.sub(r"\s*\([A-Z]{2,3}\)\s*$", "", h["horse"]).lower().strip()
    runs = _RIQ.get(k) or _RIQ.get(h["horse"].lower()) or []
    lg = [x[1].get("lgj_lengths") for x in runs[-4:] if isinstance(x, (list, tuple)) and len(x) > 1 and x[1].get("lgj_lengths") is not None]
    return (round(sum(lg) / len(lg), 1), len(lg)) if lg else (None, 0)


def extra_evidence(h, race):
    """-> (pros, cons, tags). Every point names its evidence."""
    pros, cons, tags = [], [], []
    cd = h.get("card") or {}; rows = h.get("form_rows") or []; code = race.get("code"); lr = h.get("last_run") or {}
    same = [r for r in rows if r.get("code") == code]
    b = cd.get("badges") or []
    if "CD" in b: pros.append("course-and-distance winner (racecard CD)"); tags.append("x_cd_winner")
    elif "C" in b: pros.append("course winner (racecard C)"); tags.append("x_c_winner")
    elif "D" in b: pros.append("distance winner (racecard D)"); tags.append("x_d_winner")
    if "BF" in b: cons.append("beaten favourite last time (racecard BF)"); tags.append("x_beaten_fav")
    if cd.get("wind_op"): pros.append("first run after a wind operation"); tags.append("x_wind_op")
    elif cd.get("first_time") and cd.get("headgear"): pros.append(f"first time in headgear ({cd['headgear']})"); tags.append("x_first_headgear")
    # market last time (from the form table SP)
    if same and same[0].get("sp_dec"):
        s0 = same[0]; fp = s0.get("finish_pos")
        if s0.get("fav") and fp and fp > 3: cons.append(f"was favourite last time and finished {fp}"); tags.append("x_fav_beaten_last")
        elif s0["sp_dec"] >= 15 and fp and fp <= 3: pros.append(f"ran well at {s0['sp_dec'] - 1:.0f}/1 last time (finished {fp})"); tags.append("x_unfancied_ran_well")
        elif s0["sp_dec"] <= 3.5 and fp == 1: tags.append("x_won_as_fancied")
    # jockey / trainer change since last run
    lc = h.get("last_conn") or {}
    if lc.get("trainer") and cd.get("trainer") and _nm(lc["trainer"])[:6] != _nm(cd["trainer"])[:6]:
        pros.append(f"first run for a new trainer ({cd['trainer']}, was {lc['trainer']})"); tags.append("x_new_trainer")
    if lc.get("jockey") and cd.get("jockey") and _nm(lc["jockey"]) != _nm(cd["jockey"]):
        tags.append("x_jockey_change")
        if cd.get("claim"): cons.append(f"claiming rider replaces last time's jockey ({lc['jockey']})"); tags.append("x_claimer_replaces")
    # going and trip change
    tg = going_group(race.get("going")); tf = furlongs(race.get("distance"))
    if same and tg and tg != "Unknown":
        lg = going_group(same[0].get("going"))
        gw = [r for r in same if going_group(r.get("going")) == tg and r.get("finish_pos") == 1]
        if lg != tg and gw: pros.append(f"back on {tg.lower()} ground, where it has won {len(gw)} time{'s' if len(gw) != 1 else ''}"); tags.append("x_back_on_winning_going")
    if same and tf:
        lf = furlongs(same[0].get("dist"))
        if lf:
            dlt = tf - lf; step = 1.0 if code == "flat" else 3.0
            if dlt >= step: tags.append("x_up_in_trip"); (pros if "stayed on" in (lr.get("comment") or "").lower() or "kept on" in (lr.get("comment") or "").lower() else cons).append(
                f"up {dlt:.0f}f in trip" + (" after staying on last time" if "stayed on" in (lr.get("comment") or "").lower() or "kept on" in (lr.get("comment") or "").lower() else " - stamina untested at this trip"))
            elif dlt <= -step: tags.append("x_down_in_trip")
    # class of past wins
    try: tc = int(race.get("cls")) if race.get("cls") else None
    except Exception: tc = None
    wcl = []
    for r in same:
        if r.get("finish_pos") == 1:
            try: wcl.append(int(re.search(r"\d", str(r.get("cl"))).group()))
            except Exception: pass
    if tc and wcl:
        if min(wcl) <= tc: pros.append(f"has won at Class {min(wcl)}, {'the same as' if min(wcl) == tc else 'higher than'} today"); tags.append("x_won_at_class")
        else: cons.append(f"wins have come at Class {min(wcl)} or lower - today is Class {tc}"); tags.append("x_up_in_class_vs_wins")
    # trainer / jockey 14-day form (our own)
    date = race.get("date") or (race.get("race_id") or "").split("|")[0]
    t14 = form14(cd.get("trainer") or h.get("trainer"), "trainer", date); j14 = form14(cd.get("jockey"), "jockey", date)
    if t14 and t14["runs"] >= 8:
        if t14["pct"] >= 20: pros.append(f"trainer in form: {t14['wins']} from {t14['runs']} in 14 days"); tags.append("x_trainer_hot")
        elif t14["wins"] == 0 and t14["runs"] >= 15: cons.append(f"trainer out of form: 0 from {t14['runs']} in 14 days"); tags.append("x_trainer_cold")
    if j14 and j14["runs"] >= 10 and j14["pct"] >= 20: pros.append(f"jockey in form: {j14['wins']} from {j14['runs']} in 14 days"); tags.append("x_jockey_hot")
    # jumping (hurdles / chases, Race IQ lengths gained or lost jumping)
    if code in ("hurdle", "chase"):
        lg, n = _jump_profile(h)
        if lg is not None and n >= 2:
            if lg >= 2: pros.append(f"jumps well: gains about {lg:.1f} lengths at its obstacles (last {n} runs)"); tags.append("x_good_jumper")
            elif lg <= -2: cons.append(f"loses about {-lg:.1f} lengths jumping (last {n} runs)"); tags.append("x_poor_jumper")
    return pros, cons, dict(t14=t14, j14=j14, tags=tags)


_enrich_prev5 = enrich_race
def enrich_race(race, amap=None):
    race = _enrich_prev5(race, amap)
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        try: pr, cn, ex = extra_evidence(h, race)
        except Exception: pr, cn, ex = [], [], dict(tags=[])
        A["extra"] = dict(pros=pr, cons=cn, **ex)
        # merge: keep the strongest existing points first, then the new ones
        A["pos"] = (A.get("pos") or [])[:3] + [p for p in pr if p not in (A.get("pos") or [])]
        A["neg"] = (A.get("neg") or [])[:2] + [c for c in cn if c not in (A.get("neg") or [])]
        h["assess"] = A
    return race


_learn_prev5 = learn_tags
def learn_tags(h, race):
    return _learn_prev5(h, race) + [("extra: " + t) for t in ((h.get("assess") or {}).get("extra") or {}).get("tags", [])]



# =====================================================================================
# v6 (28 Nov 2026): runner validation, form-strength positions, "why rated highest",
# three-way contenders, race summary, pace scenarios, glossary
# =====================================================================================
NAME_SUFFIX = re.compile(r"\s+(United States|United Kingdom|Great Britain|New Zealand|South Africa|Ireland|France|Germany|Usa|Australia|Japan|Italy)$")
LETTER_SUFFIX = re.compile(r"\s+[A-Z]$")      # e.g. "Electric Avenue B" - but "Patricia R" is a real name, so only when unmatched


def clean_name(n, unmatched=False):
    n2 = NAME_SUFFIX.sub("", n or "")
    if unmatched: n2 = LETTER_SUFFIX.sub("", n2)
    return n2 or n


def validate_runner(h):
    """Publishing checks. Returns (issues, unconfirmed)."""
    iss = []; cd = h.get("card") or {}
    unmatched = not cd or (not cd.get("saddle") and not cd.get("jockey"))
    if NAME_SUFFIX.search(h.get("horse") or "") or (unmatched and LETTER_SUFFIX.search(h.get("horse") or "")):
        iss.append("name carries an appended country / duplicate identifier")
    if unmatched: iss.append("not matched to the racecard - no number, jockey or weight")
    else:
        if not cd.get("saddle"): iss.append("no racecard number")
        if not cd.get("jockey") and not cd.get("nr"): iss.append("no jockey")
        if not cd.get("weight_lbs"): iss.append("no weight")
    if not h.get("morning_price") and not cd.get("nr"): iss.append("no morning price")
    return iss, (not cd) or (not cd.get("saddle") and not cd.get("jockey"))


def _f(x, k): return ((x.get("assess") or {}).get(k) or {})


def why_factors(h, race):
    """Six-factor reasoning table for a runner: (factor, 'Positive'|'Neutral'|'Negative'|'Unknown', detail)."""
    t = set(h.get("tags") or []); A = h.get("assess") or {}; out = []
    if "good_recent_form" in t or "consistent" in t: out.append(("Recent form", "Positive", "consistent" if "consistent" in t else "good recent form"))
    elif "poor_recent_form" in t: out.append(("Recent form", "Negative", "poor recent form"))
    else: out.append(("Recent form", "Neutral", "mixed"))
    for lab, key in (("Course", "track"), ("Distance", "trip"), ("Going", "going")):
        if f"proven_{key}" in t: out.append((lab, "Positive", "proven"))
        elif f"poor_{key}" in t: out.append((lab, "Negative", "poor record"))
        elif f"untried_{key}" in t: out.append((lab, "Unknown", "untried"))
        else: out.append((lab, "Neutral", "no clear pattern"))
    hc = A.get("hcap") or {}
    out.append(("Handicap position", {"g": "Positive", "a": "Neutral", "r": "Negative"}.get(hc.get("cat_cls"), "Unknown"), (hc.get("cat") or "-").lower()))
    ta = A.get("ability") or {}
    d = ta.get("direction")
    out.append(("Recent performance trend", "Positive" if d == "Improving" else "Negative" if d == "Declining" else "Neutral" if d == "Maintaining" else "Unknown",
                (d or "not enough runs").lower() + (f" ({', '.join(str(round(f['perf'])) for f in (ta.get('figs') or [])[:3][::-1])}, oldest to newest)" if ta.get("figs") else "")))
    pf = (A.get("suit") or {}).get("pace_fit")
    out.append(("Pace suitability", "Positive" if pf and pf.startswith("+") else "Negative" if pf and pf.startswith("-") else "Unknown", pf[2:] if pf else "no forecast"))
    return out


def why_text(h, factors):
    pos = [f for f, v, _ in factors if v == "Positive"]; neg = [f for f, v, _ in factors if v == "Negative"]
    unk = [f for f, v, _ in factors if v == "Unknown"]
    if not pos and not neg: return f"{h['horse']} is rated on limited evidence - most factors are neutral or unknown."
    s = f"{h['horse']} is rated highest because of {', '.join(p.lower() for p in pos[:4]) or 'no clear strengths'}."
    if neg:
        s += f" Against that, {', '.join(n.lower() for n in neg)} {'is' if len(neg) == 1 else 'are'} negative"
        s += (" - the positives clearly outweigh it." if len(pos) >= len(neg) + 2 else
              " - the case is finely balanced, so treat it with caution." if len(pos) >= len(neg) else
              " - the negatives match or outweigh the positives, so it leads a weak field rather than holding strong claims.")
    if len(unk) >= 2: s += f" {len(unk)} factors are unknown ({', '.join(u.lower() for u in unk)})."
    return s


def pace_story(race):
    S = race.get("shape") or {}; rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr")]
    sty = lambda h: (h.get("style_info") or {})
    leaders = [h["horse"] for h in rs if sty(h).get("style") == "led"]
    prom = [h for h in rs if sty(h).get("style") == "prominent"]
    contest = leaders + [h["horse"] for h in prom if (sty(h).get("avg") or 9) <= 1.2]
    held = [h["horse"] for h in rs if sty(h).get("style") == "held up"]
    pace = S.get("pace")
    interp, alt = None, None
    if pace == "slow":
        interp = ("No obvious natural leader. The most likely scenario is a steady early pace, which gives the prominent runners a tactical edge"
                  + (f" ({', '.join(h['horse'] for h in prom[:3])})." if prom else "."))
        if prom: alt = f"If {prom[0]['horse']} goes on, it may get an easy, uncontested lead - the pace would stay steady and hold-up horses would have more to do."
    elif pace == "strong":
        interp = f"Several likely pace-setters ({', '.join(contest[:4])}) - a contested lead could tire the front-runners and help those held up" + (f" ({', '.join(held[:3])})." if held else ".")
        if contest: alt = f"If {contest[0]} is allowed to lead alone instead, the pace may settle and favour the prominent runners."
    elif pace == "even":
        interp = "An even gallop is expected with no strong pace bias" + (f"; {', '.join(contest[:2])} likely to set it." if contest else ".")
        if prom: alt = f"If {prom[0]['horse']} kicks on early, the race could become more strongly run than forecast."
    return dict(leaders=leaders, contest=contest, n_prom=len(prom), held=held, interp=interp, alt=alt)


def race_summary(race):
    """Max three sentences: shape, strongest contender, who the shape may hurt."""
    S = race.get("shape") or {}; ps = race.get("pace_story") or pace_story(race)
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr") and not h.get("_unconfirmed")]
    sel = next((h for h in sorted(rs, key=lambda h: h.get("rank") or 99) if h.get("verdict") in ("Leading claims", "Each-way claims")), None)
    out = []
    pace = S.get("pace")
    if pace == "slow": out.append("This looks likely to be steadily run, with no obvious natural leader.")
    elif pace == "strong": out.append("This could be strongly run, with several horses likely to want the lead.")
    elif pace == "even": out.append("An even gallop looks likely.")
    else: out.append("There is not enough running-style evidence to call the pace.")
    if sel:
        pos = [p.split(": ", 1)[-1] for p in ((sel.get("assess") or {}).get("pos") or [])][:2]
        out.append(f"{sel['horse']} has the strongest overall claims on the review" + (f", based on {pos[0]}" + (f" and {pos[1]}" if len(pos) > 1 else "") if pos else "") + ".")
    vul = []
    if pace == "slow": vul = ps["held"][:2]
    elif pace == "strong": vul = ps["contest"][:2]
    if vul: out.append(f"{' and '.join(vul)} could be inconvenienced by the pace" + (" if ridden too far back." if pace == "slow" else " if they take each other on."))
    return " ".join(out[:3])


def three_way(race):
    rs = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr") and not h.get("_unconfirmed")]
    if not rs: return {}
    strongest = min(rs, key=lambda h: h.get("rank") or 99)
    hc = [h for h in rs if (_f(h, "ability").get("adv") is not None and _f(h, "ability").get("cls") == "g") or _f(h, "hcap").get("cat_cls") == "g"]
    hc.sort(key=lambda h: -(_f(h, "ability").get("adv") or 0))
    longest = [h for h in rs if h.get("verdict") in ("Leading claims", "Each-way claims") and h.get("morning_price")]
    longest.sort(key=lambda h: -h["morning_price"])
    return dict(strongest=strongest, handicap=hc[0] if hc else None, longshot=longest[0] if longest and longest[0] is not strongest else None)


_enrich_prev6 = enrich_race
def enrich_race(race, amap=None):
    # validation first so unconfirmed runners stay out of counts, pace and each-way terms
    for h in race.get("runners") or []:
        iss, unc = validate_runner(h)
        h["data_issues"] = iss; h["_unconfirmed"] = bool(unc)
        if unc: (h.setdefault("card", {}) if h.get("card") is not None else h.__setitem__("card", {}))
        if unc: h["card"]["nr"] = h["card"].get("nr", False)
    race = _enrich_prev6(race, amap)
    act = [h for h in race.get("runners") or [] if not (h.get("card") or {}).get("nr") and not h.get("_unconfirmed")]
    race["active"] = len(act); race["ew_terms"] = standard_ew_terms(len(act), True)
    race["unconfirmed"] = [h["horse"] for h in race.get("runners") or [] if h.get("_unconfirmed")]
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        # form-strength position: fall back to the horse's own form row for that race
        for k, src in (("fs1", "franked"), ("fs2", "franked2")):
            F = A.get(k); fr = h.get(src) or {}
            if F and not F.get("my_pos"):
                row = next((r for r in (h.get("form_rows") or []) if r.get("date") == fr.get("date")), None)
                if row: F["my_pos"] = row.get("finish_pos") or row.get("pos_token"); F["my_beaten"] = F.get("my_beaten") or row.get("beaten")
                elif k == "fs1" and (h.get("last_run") or {}).get("pos"): F["my_pos"] = h["last_run"]["pos"]
        # declining figures become a stated concern
        ta = A.get("ability") or {}
        if ta.get("direction") == "Declining":
            figs = ", ".join(str(round(f["perf"])) for f in (ta.get("figs") or [])[:3][::-1])
            msg = f"recent performance figures declining ({figs}, oldest to newest)"
            if msg not in (A.get("neg") or []): A["neg"] = [msg] + (A.get("neg") or [])
        for s_ in h.get("data_issues") or []:
            A.setdefault("warn", []).insert(0, ("warn", "Data check: " + s_))
        A["why"] = why_factors(h, race); A["why_text"] = why_text(h, A["why"])
        h["display_name"] = clean_name(h["horse"], bool(h.get("_unconfirmed")))
        h["assess"] = A
    race["pace_story"] = pace_story(race)
    race["summary"] = race_summary(race)
    race["three"] = three_way(race)
    return race


GLOSSARY = {
    "evidence": "Evidence reliability weighs how much data each part of the review rests on (form, handicap history, conditions, running style). One thin area pulls it down. It is not a confidence score in the horse.",
    "style": "Running style is where the horse usually races early, read from Racing TV sectionals and in-running comments. The number in brackets is how many runs it rests on; one run is very weak evidence.",
    "figures": "Performance figures are our OR-adjusted finishing-margin index: the mark the horse carried, plus or minus its winning or beaten margin converted to pounds by trip. It is an estimate, not an official RPR or a verified rating.",
    "anchored": "The race-anchored figure sets the winner's level from the marks and margins of the rivals around it, then subtracts each horse's margin. Still an estimate; in testing it added little beyond simply having handicap form.",
    "franked": "Form franked means horses that finished near this one in a previous race have won or placed since. Credit is scaled by how close this horse finished in that race.",
    "handicap": "Handicap assessment compares the horse's recent level with today's official rating (OR). 'Mark may understate ability' means recent runs suggest it is better than its mark.",
    "hidden": "Hidden ability is only called when at least two independent pieces of evidence agree (e.g. trouble in running plus subsequent winners from that race).",
    "collapse": "Pace-collapse risk is the chance the early leaders go too fast and tire. It rises with the number of likely front-runners; it is an indication, not a prediction.",
    "records": "Course, distance and going records: W = wins/runs; top-3 = top-three finishes/runs (including wins). 'vs expected' compares its top-3 rate with what its usual field sizes would give an average horse.",
}



# =====================================================================================
# v7 (30 Nov 2026): Handicap & weight context, sectional evidence
# =====================================================================================
def weight_context(h):
    """OR movement vs actual weight-carried movement since the last run (one handicap move, not two positives)."""
    m = h.get("mark") or {}; cd = h.get("card") or {}; lw = h.get("last_weight") or {}
    od, op = m.get("today"), (lw.get("or_") or m.get("last_run"))
    wt = (cd.get("weight_lbs") - (cd.get("claim") or 0)) if cd.get("weight_lbs") else None
    pw = (lw["lbs"] - (lw.get("claim") or 0)) if lw.get("lbs") else None
    if od is None or op is None: return None
    dor = od - op; dw = (wt - pw) if (wt is not None and pw is not None) else None
    if dw is None: scen, txt = None, "Weight carried last time not available."
    elif dor < 0 and dw < 0: scen, txt = "A", "Lower mark and less weight - the same handicap move seen twice; count it once."
    elif dor > 0 and dw > 0: scen, txt = "B", "Raised in the weights and carrying more - needs to show it can cope."
    elif dor < 0 and dw > 0: scen, txt = "C", "Mark down but carrying more weight - check claims, penalties or a different race weight range."
    elif dor > 0 and dw < 0: scen, txt = "D", "Mark up but carrying less - likely a jockey claim or a higher-rated field."
    else: scen, txt = "-", "Mark and weight broadly unchanged."
    fmt = lambda x: f"{x // 14}-{x % 14}" if x else "-"
    return dict(or_now=od, or_prev=op, d_or=dor, w_now=wt, w_prev=pw, d_w=dw, w_now_txt=fmt(wt), w_prev_txt=fmt(pw), scenario=scen, text=txt,
                claim_now=cd.get("claim") or 0, claim_prev=lw.get("claim") or 0)


def sectional_evidence(h):
    secs = h.get("sectionals") or []
    if not secs: return None
    lab = [l for s in secs for l in (s.get("labels") or [])]
    fast = sum(1 for s in secs if s.get("last1_med_diff", 0) >= 0.2)
    slow = sum(1 for s in secs if s.get("last1_med_diff", 0) <= -0.4)
    hidden = any("poor position" in l or "gained" in l for l in (secs[0].get("labels") or []))
    types = []
    if fast >= 2: types.append("Fast finisher")
    if hidden: types.append("Hidden performer (last run)")
    if any("slow early pace" in l for l in lab): types.append("Early pace exploiter")
    if slow >= 2: types.append("Late weakener")
    s0 = secs[0]
    txt = None
    if s0.get("pos_fin") and s0["pos_fin"] >= 4 and s0["last1_rank"] <= max(2, s0["n"] // 4):
        txt = (f"Finished {s0['pos_fin']} of {s0['n']} last time but ran the {_ord_(s0['last1_rank'])} fastest final furlong "
               f"({s0['last1']}s, {s0['last1_med_diff']:+.2f}s vs the field median)"
               + (f" and gained {s0['gained']} places from two out" if (s0.get("gained") or 0) >= 2 else "")
               + (" in a strongly run race" if s0.get("early_pace") == "strong" else "") + ".")
    return dict(runs=secs, n=len(secs), types=types, text=txt, one_off=(len(secs) == 1 or (fast == 1 and not hidden)))


def _ord_(n): return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_enrich_prev7 = enrich_race
def enrich_race(race, amap=None):
    race = _enrich_prev7(race, amap)
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        A["wctx"] = weight_context(h); A["sect"] = sectional_evidence(h)
        se = A["sect"]
        if se and se.get("text") and not se.get("one_off"): A.setdefault("pos", []).append("sectionals: " + se["text"][0].lower() + se["text"][1:])
        if se and "Late weakener" in se["types"]: A.setdefault("neg", []).append("slowed more than its field late on in 2+ recent runs")
        if se:
            A.setdefault("extra", {}).setdefault("tags", [])
            A["extra"]["tags"] += ["sect_" + t.split(" (")[0].lower().replace(" ", "_") for t in se["types"]]
        if A.get("wctx") and A["wctx"].get("scenario") in ("A", "B", "C", "D"):
            A.setdefault("extra", {}).setdefault("tags", []).append("wt_scenario_" + A["wctx"]["scenario"])
        h["assess"] = A
    race["sect_cov"] = sum(1 for h in race.get("runners") or [] if (h.get("assess") or {}).get("sect"))
    return race


GLOSSARY.update({
    "sectionals": "Sectionals are each horse's time for every furlong, from Racing TV's sectionals tab. 'vs field' is the field median final-furlong time minus the horse's (positive = faster than the field). FSP is Racing TV's finishing speed %. Times are raw - not yet adjusted for course par, going or weight.",
    "weight": "OR movement and weight-carried movement usually come from the same handicap change (1 rating point = 1 lb), so they are shown together and should not be counted as two separate positives. Claims, penalties and weight-for-age can make them differ.",
})



# =====================================================================================
# v8 (30 Nov 2026): more pros / cons from data already saved (no extra crawling)
# =====================================================================================
_SOFT = {"Firm": 0, "Good to firm": 1, "Good": 2, "Good to soft": 3, "Soft": 4, "Soft/Heavy": 5, "Heavy": 5}
_AW = ("std", "standard", "slow", "fast", "std/slw", "std/fst")
_NF = ("F", "UR", "PU", "BD", "RO", "REF", "SU", "CO")


def more_evidence(h, race):
    pros, cons, tags = [], [], []
    code = race.get("code"); m = h.get("mark") or {}; od = m.get("today")
    rows = h.get("form_rows") or []; same = [r for r in rows if r.get("code") == code]
    lr = same[0] if same else None
    days = (h.get("last_run") or {}).get("days")
    bl = lambda r: beaten_lengths(r.get("beaten")) if r.get("finish_pos") != 1 else 0.0
    # 1. won last time and not yet re-assessed
    if lr and lr.get("finish_pos") == 1 and days is not None and days <= 14 and m.get("change") == 0:
        pros.append(f"won {days} days ago and runs before the handicapper has raised it"); tags.append("m_not_reassessed")
    # 2. close finishes
    rec2 = [r for r in same[:2] if r.get("finish_pos")]
    if len(rec2) == 2 and all(r["finish_pos"] > 1 and (bl(r) or 99) <= 3 for r in rec2):
        pros.append("beaten 3 lengths or less in each of its last 2 runs"); tags.append("m_close_twice")
    pl4 = sum(1 for r in same[:4] if r.get("finish_pos") and r["finish_pos"] <= 3)
    if len(same) >= 4 and pl4 >= 3: pros.append(f"placed in {pl4} of its last 4"); tags.append("m_placed_3of4")
    # 3. losing run
    wins_any = [i for i, r in enumerate(same) if r.get("finish_pos") == 1]
    if len(same) >= 10 and not wins_any: cons.append(f"no win in its last {len(same)} {code} runs"); tags.append("m_long_losing_run")
    elif wins_any and wins_any[0] >= 8: cons.append(f"without a win in {wins_any[0]} runs"); tags.append("m_long_losing_run")
    # 4. lightly raced / exposed
    if 1 <= len(same) <= 5 and len(rows) < 12:
        if any(r.get("finish_pos") and (r["finish_pos"] <= 2 or (bl(r) or 99) <= 2) for r in same[:2]):
            pros.append(f"lightly raced ({len(same)} {code} run{'s' if len(same) != 1 else ''}) and still open to improvement"); tags.append("m_lightly_raced")
    # 5. mark range
    yr = [r["or_"] for r in rows if r.get("or_") and r.get("code") == code][:8]
    if od and len(yr) >= 4:
        if od <= min(yr): pros.append(f"on its lowest mark of its last {len(yr)} runs ({od})"); tags.append("m_lowest_mark")
        elif od >= max(yr) and od > (m.get("highest_win") or 0) + 3: cons.append(f"on a career-high mark ({od}) and above its highest win"); tags.append("m_career_high")
    # 6. completion (jumps)
    if code in ("hurdle", "chase"):
        nf = [r for r in same[:6] if (r.get("pos_token") or "").upper() in _NF]
        if lr and (lr.get("pos_token") or "").upper() in ("F", "UR", "BD"): cons.append(f"{'fell' if lr['pos_token'].upper() == 'F' else 'unseated' if lr['pos_token'].upper() == 'UR' else 'brought down'} last time"); tags.append("m_nonfin_last")
        if len(nf) >= 2: cons.append(f"failed to complete {len(nf)} of its last {min(6, len(same))}"); tags.append("m_nonfin_2plus")
    # 7. class: ran well in a better race
    try: tc = int(race.get("cls")) if race.get("cls") else None
    except Exception: tc = None
    if lr and tc:
        try: lc = int(re.search(r"\d", str(lr.get("cl"))).group())
        except Exception: lc = None
        if lc and lc < tc and lr.get("finish_pos") and (lr["finish_pos"] <= 3 or (bl(lr) or 99) <= 4):
            pros.append(f"ran well in a Class {lc} race last time; drops to Class {tc}"); tags.append("m_ran_well_higher_class")
    # 8. surface switch (flat)
    tg = going_group(race.get("going")); t_aw = (race.get("going") or "").lower().startswith(("std", "standard", "slow", "fast"))
    if code == "flat" and lr:
        l_aw = (lr.get("going") or "").lower().startswith(_AW)
        if l_aw != t_aw:
            sw = [r for r in same if ((r.get("going") or "").lower().startswith(_AW)) == t_aw]
            ws = sum(1 for r in sw if r.get("finish_pos") == 1)
            surf = "all-weather" if t_aw else "turf"
            if ws: pros.append(f"back on {surf}, where it has won {ws} time{'s' if ws != 1 else ''}"); tags.append("m_surface_switch_winner")
            elif len(sw) >= 3: cons.append(f"switches to {surf}: {len(sw)} runs there without a win"); tags.append("m_surface_switch_poor")
            elif not sw: tags.append("m_surface_switch_untried")
    # 9. much softer ground, untried on it
    if lr and tg in _SOFT:
        lg = going_group(lr.get("going"))
        if lg in _SOFT and _SOFT[tg] - _SOFT[lg] >= 2 and not any(going_group(r.get("going")) == tg for r in same):
            cons.append(f"much softer ground than last time ({tg.lower()} vs {lg.lower()}) and untried on it"); tags.append("m_big_softer_switch")
    # 10. course specialist
    cr = _rec(h.get("course_record"))
    if cr and cr[1] >= 2: pros.append(f"won {cr[1]} times at this course"); tags.append("m_course_multi_winner")
    # 11. returns from a break
    if days is not None and days >= 60 and len(rows) >= 4:
        rets = []
        for a_, b_ in zip(rows[:-1], rows[1:]):
            try:
                import datetime as dt
                gap = (dt.date.fromisoformat(a_["date"]) - dt.date.fromisoformat(b_["date"])).days
            except Exception:
                continue
            if gap >= 60: rets.append(a_)
        if rets:
            w = sum(1 for r in rets if r.get("finish_pos") == 1); p = sum(1 for r in rets if r.get("finish_pos") and r["finish_pos"] <= 3)
            if w: pros.append(f"has won after a break before ({w} of {len(rets)} returns)"); tags.append("m_wins_fresh")
            elif len(rets) >= 3 and not p: cons.append(f"unplaced on all {len(rets)} returns from a break"); tags.append("m_poor_fresh")
    return pros, cons, tags


_enrich_prev8 = enrich_race
def enrich_race(race, amap=None):
    race = _enrich_prev8(race, amap)
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        try: pr, cn, tg = more_evidence(h, race)
        except Exception: pr, cn, tg = [], [], []
        ex = A.setdefault("extra", {}); ex.setdefault("pros", []); ex.setdefault("cons", []); ex.setdefault("tags", [])
        ex["pros"] += [p for p in pr if p not in ex["pros"]]; ex["cons"] += [c for c in cn if c not in ex["cons"]]; ex["tags"] += tg
        A["pos"] = (A.get("pos") or []) + [p for p in pr if p not in (A.get("pos") or [])]
        A["neg"] = (A.get("neg") or []) + [c for c in cn if c not in (A.get("neg") or [])]
        h["assess"] = A
    return race

_enrich_prev9 = enrich_race
def enrich_race(race, amap=None):
    """9 Dec 2026: handicap-debut mark check + quick-take summary per runner (descriptive only)."""
    race = _enrich_prev9(race, amap)
    try:
        import horse_notes as _HN
    except Exception:
        return race
    for h in race.get("runners") or []:
        A = h.get("assess") or {}
        try: A["debut"] = _HN.debut_mark(h, race)
        except Exception: A["debut"] = None
        h["assess"] = A
        try: A["quick"] = _HN.summary(h, race, amap)
        except Exception: A["quick"] = []
        try: A["fits"] = _HN.fits(h, race); A["last4"] = _HN.last_runs(h, race, 4)
        except Exception: A["fits"], A["last4"] = [], []
        try: A["decision"] = _HN.bet_decision(h, race); A["pos_plain"] = [_HN.plain(x) for x in (A.get("pos") or [])]; A["neg_plain"] = [_HN.plain(x) for x in (A.get("neg") or [])]
        except Exception: A["decision"] = None
    return race

# ------------------------------------------------------------------ box layout v2 (12 Dec 2026, from the 16-day box review)
_opps_v1 = opportunities
def opportunities(races):
    old = _opps_v1(races)
    allh = [(r, h) for r in races for h in r.get("runners") or [] if h.get("assess")]
    def item(r, h, why):
        return dict(horse=h["horse"], race=f"{r.get('time')} {r.get('course')}", rid=(r.get("race_id") or "").replace("|", "-"),
                    price=h["assess"]["bet"]["price"], why=why, ok=True)
    code_of = {(r.get("race_id") or "").replace("|", "-"): r.get("code") for r in races}
    flat_only = lambda items: [x for x in (items or []) if code_of.get(x.get("rid")) == "flat"]
    # NEW: short-priced horses we fancy = Leading claims, morning 4/1 or shorter, no warning flag
    fan = []
    for r, h in allh:
        A = h["assess"]; mp = h.get("morning_price") or 99
        if mp > 5.0 or h.get("verdict") != "Leading claims" or A.get("severe"): continue
        if (A.get("hcap") or {}).get("cat_cls") == "r" or (A.get("suit") or {}).get("label") == "Questionable": continue
        bits = [(A.get("hcap") or {}).get("cat", "").lower(), (A.get("suit") or {}).get("label", "").lower()]
        why = "Leading claims, no warning flags" + (": " + "; ".join(b for b in bits if b and "unknown" not in b) if any(bits) else "")
        if r.get("code") == "chase": why += " (chases: weaker so far)"
        fan.append((mp, item(r, h, why)))
    fan.sort(key=lambda x: x[0])
    out = {}
    out["Best handicap position"] = old.get("Best handicap position") or []
    out["Short-priced horses we fancy"] = [x for _, x in fan[:6]]
    out["Short-priced horses to oppose (flat)"] = flat_only(old.get("Short-priced horses to oppose"))
    out["Each-way candidates (flat, 6/1+)"] = flat_only(old.get("Each-way candidates (6/1+)"))
    out["Worth watching (not a bet)"] = old.get("Potential improvers") or []
    # NEW (12 Dec): form franked - its last race has since been proved strong by horses it finished AHEAD of
    fr = []
    for r, h in allh:
        A = h["assess"]; R = A.get("rs1") or {}
        if A.get("severe") or (A.get("evid") or {}).get("label") == "Very low": continue
        if R.get("call") not in ("Stronger than the result suggests", "Form well confirmed"): continue
        P = R.get("perf") or {}; Hc = R.get("hcap") or {}
        if isinstance(Hc.get("mean"), (int, float)) and Hc["mean"] < -1: continue   # rivals' marks dropped: race likely weaker than it looked
        if (P.get("runs") or 0) >= 10: continue   # rivals have run 10+ times since: old form, edge gone in the 2-week review
        me = "won" if R.get("my_pos") == 1 else f"finished {R.get('my_pos')}" + (f", btn {R.get('my_beaten')} l" if R.get("my_beaten") else "")
        why = (f"Last time it {me}; {P.get('win_behind', 0)} horse{'s' if P.get('win_behind', 0) != 1 else ''} it beat "
               f"{'have' if P.get('win_behind', 0) != 1 else 'has'} won since (from {P.get('runs', 0)} run{'s' if P.get('runs', 0) != 1 else ''} by its rivals)"
               + (f", {P.get('plc_behind')} placed" if P.get("plc_behind") else "")
               + (f"; rivals' marks {Hc['mean']:+.1f} lb" if isinstance(Hc.get("mean"), (int, float)) else ""))
        key = (P.get("win_behind", 0), P.get("plc_behind", 0), Hc.get("mean") or 0)
        fr.append((key, item(r, h, why)))
    fr.sort(key=lambda x: x[0], reverse=True)
    out["Form franked: beat horses that have won since"] = [x for _, x in fr[:6]]
    return _exclusive_boxes(out, races)


EXCLUSIVE_FROM = "2026-12-24"   # cards locked from this date: a horse appears in one box only
_OPPOSE_BOX = "Short-priced horses to oppose (flat)"; _WATCH_BOX = "Worth watching (not a bet)"


def _exclusive_boxes(out, races):
    """From 24 Dec: no contradictions between boxes. Priority: oppose (or an Opposable verdict) > worth watching > betting boxes.
    Cards locked before 24 Dec keep their original boxes so the box records are not rewritten."""
    if not races or min((r.get("race_id") or "")[:10] for r in races) < EXCLUSIVE_FROM: return out
    verdict = {((r.get("race_id") or "").replace("|", "-"), x["horse"]): x.get("verdict") for r in races for x in r.get("runners") or []}
    key = lambda it: (it.get("rid"), it.get("horse"))
    opp = {key(it) for it in out.get(_OPPOSE_BOX) or []} | {k for k, v in verdict.items() if v == "Opposable"}
    watch = {key(it) for it in out.get(_WATCH_BOX) or [] if key(it) not in opp}
    res = {}
    for box, items in out.items():
        if box == _OPPOSE_BOX: res[box] = list(items or [])
        elif box == _WATCH_BOX: res[box] = [it for it in items or [] if key(it) not in opp]
        else: res[box] = [it for it in items or [] if key(it) not in opp and key(it) not in watch]
    return res
