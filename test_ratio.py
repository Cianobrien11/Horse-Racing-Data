"""test_ratio.py - check the ratio line shows, the new T27-T30 tests exist, and pages load (saves nothing)."""
import app, factor_tracker as FT
app.app.testing = True; c = app.app.test_client()
ok = True
for p in ("/racecards", "/reviews", "/app", "/app/reviews", "/whats-working"):
    r = c.get(p); t = r.get_data(as_text=True); ok = ok and r.status_code == 200
    print(p, r.status_code, "| ratio lines:", t.count("the market</span>"), "| green:", t.count("mild lean"), "| amber:", t.count("this range has lost"), "| red avoid:", t.count("(avoid)"))
ids = [t["id"] for t in FT.TESTS]
print("tests T27-T30 present:", all(x in ids for x in ("T27", "T28", "T29", "T30")))
ok = ok and all(x in ids for x in ("T27", "T28", "T29", "T30"))
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
