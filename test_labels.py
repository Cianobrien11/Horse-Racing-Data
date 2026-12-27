"""test_labels.py - check the new betting labels show and pages load (saves nothing)."""
import app
app.app.testing = True; c = app.app.test_client()
ok = True
for p in ("/racecards", "/reviews", "/app", "/app/reviews", "/race-results", "/app/results"):
    r = c.get(p); t = r.get_data(as_text=True); ok = ok and r.status_code == 200
    print(p, r.status_code, "| We rate higher:", t.count("We rate higher"), "| Price too short:", t.count("Price too short"),
          "| old 'Looks overpriced' left:", t.count("Looks overpriced"))
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
