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
    rs = race.get("runners") or []; n = len(rs)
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
FOREIGN = ("happy valley", "sha tin", "kranji", "meydan", "saratoga", "auteuil")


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
