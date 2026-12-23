"""test_split_boxes.py - check the record split and the no-contradiction box rule (saves nothing)."""
import json, glob, copy
import app, handicap_assess as HA

ok = True
app.app.testing = True; c = app.app.test_client()
for p in ("/reviews", "/reviews?rules=v1", "/reviews?rules=v7", "/reviews?rules=all", "/racecards", "/app/health"):
    s = c.get(p).status_code; print(p, s); ok = ok and s == 200
OPP = "Short-priced horses to oppose (flat)"; WATCH = "Worth watching (not a bet)"
amap = json.load(open("course_abbrev_map.json", encoding="utf-8"))
tot_old = tot_new = 0
for f in sorted(glob.glob("predictions/handicap_2026-12-1*.json"))[-5:]:
    races = json.load(open(f, encoding="utf-8"))
    for r in races:
        try: HA.enrich_race(r, amap)
        except Exception: pass
    def clashes(o, rs):
        verd = {((r["race_id"]).split("|", 1)[1], x["horse"]): x.get("verdict") for r in rs for x in r.get("runners") or []}
        where = {}
        for b, items in o.items():
            for it in items or []: where.setdefault((it["rid"][11:], it["horse"]), set()).add(b)
        bad = []
        for k, bs in where.items():
            k2 = (k[0].replace("-", "|"), k[1])
            bet = bs - {OPP, WATCH}
            if bet and (OPP in bs or WATCH in bs or verd.get(k2) == "Opposable"): bad.append((k[1], sorted(bs)))
            elif OPP in bs and WATCH in bs: bad.append((k[1], sorted(bs)))
        return bad
    old = clashes(HA.opportunities(copy.deepcopy(races)), races)
    fake = copy.deepcopy(races)
    for r in fake: r["race_id"] = "2026-12-24|" + r["race_id"].split("|", 1)[1]
    new = clashes(HA.opportunities(fake), fake)
    tot_old += len(old); tot_new += len(new)
    print(f[-15:-5], "contradictions - old rule:", len(old), "| new rule:", len(new), old[:3])
print("TOTAL contradictions - old:", tot_old, "new:", tot_new)
ok = ok and tot_new == 0
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
