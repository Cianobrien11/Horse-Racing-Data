"""test_app_reviews.py - check the new phone Reviews tab and the app pages load (saves nothing)."""
import re, app
app.app.testing = True; c = app.app.test_client()
ok = True
for p in ("/app", "/app/reviews", "/app/reviews?date=2026-12-26", "/app/results", "/app/shortlist", "/app/performance", "/reviews", "/racecards"):
    r = c.get(p); t = r.get_data(as_text=True); ok = ok and r.status_code == 200
    print(p, r.status_code, "| races listed:", t.count("Selection</span>"), "| 'preview' label:", "&middot; preview" in t)
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
