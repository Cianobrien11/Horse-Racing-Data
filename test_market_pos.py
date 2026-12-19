"""test_market_pos.py - check pages load and show market position; run shadow compare (incl. v5)."""
import re, traceback
import app, shadow_review

app.app.config["PROPAGATE_EXCEPTIONS"] = True
app.app.testing = True
c = app.app.test_client()
ok = True
for p in ("/racecards?date=2026-12-18", "/reviews?date=2026-12-18", "/app?date=2026-12-18", "/app/health", "/racecards", "/reviews", "/results"):
    try:
        r = c.get(p); t = r.get_data(as_text=True)
        print(p, r.status_code, "| betting positions shown:", len(re.findall(r"bet(?:ting)? \d+(?:st|nd|rd|th)", t)),
              "| 'Market fancies it':", t.count("Market fancies it"))
        ok = ok and r.status_code == 200
    except Exception:
        traceback.print_exc(); ok = False
try:
    o = shadow_review.compare()
    for v in ("v1", "v4", "v5"):
        a = o["all"][v]; print(f"{v}: selection {a['won']}/{a['n']} A/E {a['ae']} ROI {a['roi']}% | winner in top 3 {a['top3']}")
    print("from 20 Dec (fair v5 test):", o["from_20_dec"]["v5"])
except Exception:
    traceback.print_exc(); ok = False
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
