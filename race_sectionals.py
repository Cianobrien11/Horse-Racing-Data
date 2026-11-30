"""race_sectionals.py - per-horse sectional evidence from a previous race (Racing TV SECTIONALS tab).

For one horse in one race:
  last1 / last2   final-furlong and final-two-furlong time (s)
  last1_med_diff  field median final 1f minus horse's (positive = faster than the field)
  last1_rank      rank of final 1f among finishers (1 = fastest)
  last2_rank, last2_med_diff
  fsp             Racing TV finishing speed % (as published)
  pos_2out, pos_fin, gained   position two furlongs out -> finish
  gap_2out, gap_fin           seconds behind the leader
  early_pace      race-level: leader's early furlongs vs late furlongs ('strong' / 'even' / 'slow')
Raw times only: no par or weight adjustment (not available yet)."""
import re, statistics as st

try:
    from rtv_sectionals import parse_sectionals
except Exception:
    parse_sectionals = None


def _nk(s): return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def horse_sectionals(sec, horse):
    if not sec or not sec.get("runners"): return None
    rs = [r for r in sec["runners"] if r.get("splits") and len(r["splits"]) >= 3]
    me = next((r for r in rs if _nk(r.get("name")) == _nk(horse) or (len(_nk(horse)) > 6 and _nk(r.get("name")).startswith(_nk(horse)[:10]))), None)
    if not me or not me.get("finish_pos"): return None
    full = [r for r in rs if r.get("finish_pos") and len(r["splits"]) == len(me["splits"])]
    if len(full) < 4: return None
    l1 = lambda r: r["splits"][-1]; l2 = lambda r: r["splits"][-1] + r["splits"][-2]
    m1 = st.median(l1(r) for r in full); m2 = st.median(l2(r) for r in full)
    rank = lambda f: 1 + sorted(f(r) for r in full).index(f(me))
    pa = me.get("pos_at") or []; ga = me.get("gap_at") or []
    out = dict(n=len(full), last1=round(l1(me), 2), last2=round(l2(me), 2), last1_med=round(m1, 2), last2_med=round(m2, 2),
               last1_med_diff=round(m1 - l1(me), 2), last2_med_diff=round(m2 - l2(me), 2),
               last1_rank=rank(l1), last2_rank=rank(l2), fsp=me.get("fsp"), pos_fin=me.get("finish_pos"),
               pos_2out=pa[-3] if len(pa) >= 3 else None, gap_2out=ga[-3] if len(ga) >= 3 else None, gap_fin=ga[-1] if ga else None,
               splits=[round(x, 2) for x in me["splits"]], furlongs=sec.get("furlongs"))
    out["gained"] = (out["pos_2out"] - out["pos_fin"]) if out["pos_2out"] else None
    # race-level early pace from the leader's splits (furlong 1 includes the start, so skip it)
    lead = min(full, key=lambda r: r["finish_pos"])
    sp = lead["splits"][1:]
    if len(sp) >= 4:
        third = max(1, len(sp) // 3); early = sum(sp[:third]) / third; late = sum(sp[-third:]) / third
        out["early_pace"] = "strong" if early < late - 0.6 else "slow" if early > late + 0.3 else "even"
    return out


def classify(s):
    """Evidence labels, not a score. Needs 4+ finishers with splits."""
    if not s: return []
    t = []
    if s["last1_rank"] <= max(2, s["n"] // 4) and s["pos_fin"] >= 4: t.append("fast finish from a poor position")
    elif s["last1_med_diff"] >= 0.2: t.append("closed faster than the field")
    if (s.get("gained") or 0) >= 3: t.append(f"gained {s['gained']} places in the last 2f")
    if s["last1_med_diff"] <= -0.4 and s["pos_fin"] > 3: t.append("slowed more than the field late on")
    if s.get("early_pace") == "slow" and s["last1_rank"] <= 2 and s["pos_fin"] <= 3: t.append("finished fast off a slow early pace")
    return t
