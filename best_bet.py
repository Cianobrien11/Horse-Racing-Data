"""best_bet.py - pre-declared 'Best bet of the day' rule (frozen 28 Oct 2026).

Picks ONE horse per day from the locked scorecard rows, using only pre-race information
(score, morning price, race type, runners, trip). Used by the website and by
scorecard_settle.py so the forward record is computed the same way.

Tier 1  RULE BET: top-scored horse is also the morning favourite at 6/4 or shorter,
        not a UK handicap, 7+ runners, under 3 miles.            (backtest -2.4% / -0.9% recent)
(Removed 28 Oct) Tier 2 SHORT TOP PICK: top-scored horse at 4/1 or shorter (morning), not a UK handicap,
        7+ runners, under 3 miles.                                (backtest skip-over-4/1 -2.9%)
Within a tier, the horse with the biggest score gap to the 2nd-best wins; ties -> earlier race.
No qualifier -> no best bet that day (that is a valid answer).
None of these rules has a proven profit; this is a forward test.
"""
import re

RULE_VERSION = "2026-10-28"


def furlongs(d):
    f = 0.0
    for p, m in ((r"(\d+)m", 8), (r"(\d+)f", 1), (r"(\d+)y", 1 / 220)):
        mm = re.search(p, str(d or ""))
        if mm:
            f += float(mm.group(1)) * m
    return f or None


def pick_best_bet(rows):
    """rows: locked scorecard rows (one per runner). Returns dict or None."""
    races = {}
    for r in rows:
        races.setdefault(r["race_id"], []).append(r)
    cands = []
    for rid, hs in races.items():
        hs = sorted(hs, key=lambda h: h.get("rank", 99))
        if len(hs) < 2:
            continue
        top, second = hs[0], hs[1]
        price = top.get("morning_price")
        if not price:
            continue
        n = top.get("runners") or len(hs)
        fu = furlongs(top.get("distance"))
        if top.get("country") == "ENG" and top.get("type") == "handicap":
            continue
        if n < 7 or (fu is not None and fu >= 24):
            continue
        prices = [h.get("morning_price") for h in hs if h.get("morning_price")]
        is_fav = price == min(prices)
        if not (is_fav and price <= 2.5):
            continue          # Tier 1 only (decided 28 Oct 2026; Tier 2 lost ~30% in backtest)
        tier = 1
        gap = (top.get("score") or 0) - (second.get("score") or 0)
        cands.append(dict(tier=tier, gap=round(gap, 1), race_id=rid, horse=top.get("horse"),
                          course=top.get("course"), time=top.get("time"), country=top.get("country"),
                          type=top.get("type"), runners=n, score=top.get("score"), win_pct=top.get("win_pct"),
                          fair_odds=top.get("fair_odds"), morning_price=price, is_fav=is_fav,
                          second=second.get("horse"), rule_version=RULE_VERSION))
    if not cands:
        return None
    cands.sort(key=lambda c: (c["tier"], -c["gap"], c["time"] or ""))
    best = cands[0]
    best["tier_label"] = "Top-scored horse is also the favourite at 6/4 or shorter"
    best["also_qualified"] = len(cands) - 1
    return best
