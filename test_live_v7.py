"""test_live_v7.py - apply v7 to a COPY of a past card (nothing is saved), check v1 is kept, v8 view built, pages load."""
import json, copy, glob, os, traceback
import live_rules as LR, shadow_review as SR, app

f = sorted(glob.glob("predictions/handicap_2026-12-1*.json"))[-1]
races = json.load(open(f, encoding="utf-8"))
changed = agree = 0
for r in races:
    c = copy.deepcopy(r); LR.apply(c)
    assert c["prediction_v1"] and all("v1" in h for h in c["runners"])
    changed += c["prediction"]["selection"] != r["prediction"]["selection"]
    agree += bool((c.get("v8_view") or {}).get("same_top"))
print(f"{os.path.basename(f)}: {len(races)} races | v7 top pick differs from v1 in {changed} | v8 agrees with v7 in {agree}")
r = copy.deepcopy(races[0]); LR.apply(r)
print("example:", r["course"], r["time"], "| v1:", r["prediction_v1"]["selection"], "| v7:", r["prediction"]["selection"], "| v8:", r["v8_view"])
ok = True
try:
    o = SR.compare()
    for v in ("v1", "v7", "v8"): print(v, o["all"][v])
except Exception:
    traceback.print_exc(); ok = False
app.app.testing = True; c_ = app.app.test_client()
for p in ("/racecards", "/reviews", "/app", "/app/health", "/results"):
    s = c_.get(p).status_code; print(p, s); ok = ok and s == 200
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
