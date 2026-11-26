"""blended.py - ONE blended 0-100 score per runner, combining the hurdle SCORECARD and the HANDICAP REVIEW.
UNTESTED (version blend-v1, 26 Nov 2026): neither input beat the market in testing; this blend has never been
backtested and is forward-tracked only. Built at page time from the frozen files - it never changes either lock.

Per race:
  * hurdle handicap  -> both inputs: blend = 50% scorecard + 50% review   (each min-max scaled within the race)
  * other hurdles    -> scorecard only
  * flat/chase hcaps -> review only
Review input = the review's internal 0-100 index + verdict tier (+10 Leading, +5 Each-way, 0 Needs, -10 Opposable).
Blend chance % = softmax of the blend within the race (b=0.08), so it sums to 100% per race.
"""
import json, math, os, re

VERSION = "blend-v1 (26 Nov 2026, untested)"
TIER = {"Leading claims": 10, "Each-way claims": 5, "Needs to improve": 0, "Opposable": -10}
B = 0.08


def nk(s): return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def _scale(vals):
    vs = [v for v in vals if v is not None]
    if not vs: return [None] * len(vals)
    lo, hi = min(vs), max(vs)
    return [None if v is None else (50.0 if hi == lo else 100 * (v - lo) / (hi - lo)) for v in vals]


def review_value(h):
    return (h.get("score") or 50) + TIER.get(h.get("verdict"), 0)


def merge(score_rows, hcap_races):
    """-> list of races {race_id, course, time, country, code, type, cls, distance, going, n, source, runners:[...]}"""
    sc = {}
    for r in score_rows or []: sc.setdefault(r["race_id"], []).append(r)
    hc = {r["race_id"]: r for r in hcap_races or []}
    out = []
    for rid in sorted(set(sc) | set(hc)):
        s_rows = sorted(sc.get(rid, []), key=lambda x: x.get("rank", 99)); h = hc.get(rid)
        base = s_rows[0] if s_rows else {}
        race = dict(race_id=rid, course=(h or {}).get("course") or base.get("course"), time=(h or {}).get("time") or base.get("time"),
                    country=base.get("country") or ("IRE" if rid.split("|")[1] in IRE else "ENG"),
                    code=(h or {}).get("code") or "hurdle", type=base.get("type") or ("handicap" if h else "other"),
                    grade=base.get("grade"), cls=(h or {}).get("cls"), distance=(h or {}).get("distance") or base.get("distance"),
                    going=(h or {}).get("going") or base.get("going"), title=(h or {}).get("title"),
                    source="both" if (s_rows and h) else "scorecard" if s_rows else "review",
                    prediction=(h or {}).get("prediction"), frozen_ts=(h or {}).get("frozen_ts") or base.get("frozen_ts"))
        names = {}
        for x in s_rows: names.setdefault(nk(x["horse"]), {})["s"] = x
        for x in (h or {}).get("runners", []): names.setdefault(nk(x["horse"]), {})["h"] = x
        rs = []
        for k, d in names.items():
            s, hh = d.get("s"), d.get("h")
            rs.append(dict(horse=(hh or s)["horse"], s=s, h=hh, score=(s or {}).get("score"), win_pct=(s or {}).get("win_pct"),
                           verdict=(hh or {}).get("verdict"), review=review_value(hh) if hh else None, review_rank=(hh or {}).get("rank"),
                           score_rank=(s or {}).get("rank"), price=(hh or {}).get("morning_price") or (s or {}).get("morning_price")))
        sS = _scale([r["score"] for r in rs]); sR = _scale([r["review"] for r in rs])
        for r, a, b in zip(rs, sS, sR):
            parts = [v for v in (a, b) if v is not None]
            r["blend"] = round(sum(parts) / len(parts), 1) if parts else None
            r["s_scaled"], r["r_scaled"] = a, b
        ok = [r for r in rs if r["blend"] is not None]
        z = sum(math.exp(B * r["blend"]) for r in ok) or 1
        for r in ok: r["blend_pct"] = round(100 * math.exp(B * r["blend"]) / z, 1)
        priced = [r["price"] for r in rs if r["price"] and r["price"] > 1]
        book = sum(1 / p for p in priced) if len(priced) >= 0.6 * len(rs) and priced else None
        for r in rs:
            r["mkt"] = round(100 / r["price"] / book, 1) if (book and r["price"]) else None
            r["fair"] = round(100 / r["blend_pct"], 2) if r.get("blend_pct") else None
        rs.sort(key=lambda r: (-(r["blend"] if r["blend"] is not None else -1), r.get("price") or 99))
        for k, r in enumerate(rs, 1): r["blend_rank"] = k
        race["runners"] = rs; race["n"] = len(rs)
        top = rs[0] if rs else None
        race["pick"] = top
        sp = next((r for r in rs if r["score_rank"] == 1), None); rp = next((r for r in rs if r["review_rank"] == 1), None)
        race["agree"] = bool(sp and rp and sp["horse"] == rp["horse"])
        race["gap"] = round(rs[0]["blend"] - rs[1]["blend"], 1) if len(rs) > 1 and rs[1]["blend"] is not None else None
        race["book"] = round(100 * book, 1) if book else None
        out.append(race)
    out.sort(key=lambda r: (r["course"] or "", r["time"] or ""))
    return out


IRE = {"dundalk", "curragh", "leopardstown", "navan", "galway", "cork", "gowran-park", "limerick", "listowel", "naas", "roscommon",
       "sligo", "tipperary", "tramore", "wexford", "killarney", "bellewstown", "ballinrobe", "downpatrick", "kilbeggan", "laytown",
       "fairyhouse", "punchestown", "down-royal", "clonmel", "thurles"}


def shortlist(races, n=8):
    c = [r for r in races if r.get("pick") and r["pick"].get("blend_pct") and r.get("gap") is not None]
    c.sort(key=lambda r: (-(r["agree"] if r["source"] == "both" else 0), -(r["gap"] or 0)))
    return c[:n]


def record(score_log, hcap_log, frozen_by_date):
    """Forward record of the blend's top pick (EUR10 at SP). Results come from the existing settle logs:
    handicap log has every runner (fp, sp); scorecard log has the scorecard top pick, which IS the blend pick in
    scorecard-only races. Hurdle handicaps use the handicap log."""
    hl = {r["race_id"]: r for r in hcap_log}; sl = {r["race_id"]: r for r in score_log}
    bets = []
    for d, races in frozen_by_date.items():
        for r in races:
            p = r.get("pick")
            if not p: continue
            res = None
            if r["race_id"] in hl:
                x = next((q for q in hl[r["race_id"]].get("runners", []) if nk(q["horse"]) == nk(p["horse"])), None)
                if x and isinstance(x.get("sp"), (int, float)): res = (x.get("fp") == 1, x["sp"])
            elif r["race_id"] in sl and nk(sl[r["race_id"]].get("pick")) == nk(p["horse"]):
                x = sl[r["race_id"]]
                if isinstance(x.get("sp"), (int, float)): res = (bool(x.get("won")), x["sp"])
            if res is None: continue
            won, sp = res
            bets.append(dict(date=d, source=r["source"], agree=r["agree"], won=won, sp=sp, pl=10 * (sp - 1) if won else -10.0,
                             pct=p.get("blend_pct") or 0))
    if not bets: return None
    def s(bs):
        n = len(bs); w = sum(b["won"] for b in bs); pl = sum(b["pl"] for b in bs)
        return dict(n=n, win=round(100 * w / n, 1), pl=round(pl, 2), roi=round(100 * pl / (10 * n), 1),
                    exp=round(sum(b["pct"] for b in bs) / n, 1))
    out = dict(all=s(bets), groups=[])
    for lab, f in (("Hurdle handicaps (both)", lambda b: b["source"] == "both"), ("Other hurdles (score only)", lambda b: b["source"] == "scorecard"),
                   ("Flat/chase handicaps (review only)", lambda b: b["source"] == "review"), ("Score and review agree", lambda b: b["agree"])):
        bs = [b for b in bets if f(b)]
        if bs: out["groups"].append(dict(label=lab, **s(bs)))
    return out



def spotlight(x):
    """One-line 'spotlight' for the racecard view, from the review (or scorecard flags)."""
    h = x.get("h") or {}; sc = x.get("s") or {}
    pos = [p for p in (h.get("positives") or []) if p]; neg = [n for n in (h.get("negatives") or []) if n]
    bits = []
    if pos: bits.append(pos[0][0].upper() + pos[0][1:])
    if len(pos) > 1: bits.append(pos[1])
    t = "; ".join(bits)
    if neg: t += (" - but " if t else "") + neg[0]
    if not t and sc.get("flags"): t = sc["flags"]
    if not t: t = "Little evidence either way."
    return t[:220] + ("." if not t.endswith(".") else "")
