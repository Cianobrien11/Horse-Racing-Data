"""live_rules.py - which review rules are LIVE on the locked card (from 24 Dec 2026: v7).

Called at the morning lock, after the v1 review (handicap_review) has run. It:
  * keeps the v1 result for every horse in h["v1"] and the v1 prediction in race["prediction_v1"] (hidden, for the record)
  * replaces rank / verdict / review_points / prediction with shadow v7 (the live view from now on)
  * stores the v8 view in race["v8_view"] for the banner (display only, never scored as live)
Locked cards from before the switch are never touched.
"""
import shadow_review as SR

LIVE_VERSION = "review-v7-2026-12-24"
LIVE_FROM = "2026-12-24"
TIER = {"Leading claims": 0, "Each-way claims": 1, "Needs to improve": 2, "Opposable": 3}


def apply(race):
    rs = race.get("runners") or []
    if not rs or race.get("prediction_v1"): return race
    race["prediction_v1"] = dict(race.get("prediction") or {})
    for h in rs:
        h["v1"] = dict(rank=h.get("rank"), verdict=h.get("verdict"), review_points=h.get("review_points"))
    v7 = SR.shadow_rank_v7(race)
    for h in rs:
        x = v7.get(h["horse"])
        if not x: continue
        old = h.get("verdict")
        h["rank"] = x["rank"]; h["verdict"] = x["verdict"]; h["review_points"] = x["points"]
        if old and h.get("review"): h["review"] = h["review"].replace(f"Verdict: {old}.", f"Verdict: {x['verdict']}.")
    nr = [h for h in rs if h["horse"] not in v7]
    for k, h in enumerate(nr, len(v7) + 1): h["rank"] = k
    rs.sort(key=lambda h: h.get("rank") or 99)
    act = [h for h in rs if h["horse"] in v7]
    sel = act[0] if act else None
    conf = ("no selection" if not sel or sel["verdict"] in ("Needs to improve", "Opposable") else
            "strong" if sel["verdict"] == "Leading claims" and (len(act) < 2 or act[1]["verdict"] != "Leading claims") else "open race")
    race["prediction"] = dict(selection=sel["horse"] if sel else None, selection_verdict=sel["verdict"] if sel else None,
                              dangers=[h["horse"] for h in act[1:3] if h["verdict"] in ("Leading claims", "Each-way claims")],
                              confidence=conf, version=LIVE_VERSION)
    try:
        v8 = SR.shadow_rank_v8(race)
        order = sorted(v8, key=lambda k: v8[k]["rank"])
        top = order[0] if order else None
        live_top = race["prediction"]["selection"]
        higher = [k for k in order[:3] if (v7.get(k) or {}).get("rank", 99) > 3]
        race["v8_view"] = dict(top=top, top3=order[:3], same_top=top == live_top, rates_higher=higher, version=SR.VERSION_V8)
    except Exception as e:
        print("  (v8 view failed:", e, ")")
    return race
