"""test_speed.py - page sizes with/without gzip and load times (first = build, second = cached)."""
import time, traceback
import app

app.app.testing = True
c = app.app.test_client()
ok = True
for p in ("/racecards", "/reviews", "/app", "/results", "/app/health"):
    try:
        t0 = time.time(); r1 = c.get(p, headers={"Accept-Encoding": "gzip"}); t1 = time.time()
        r2 = c.get(p, headers={"Accept-Encoding": "gzip"}); t2 = time.time()
        raw = c.get(p).get_data()
        print(f"{p}: {r1.status_code} | {len(raw)/1e6:.2f} MB -> {len(r1.get_data())/1e6:.2f} MB gzipped "
              f"({r1.headers.get('Content-Encoding')}) | first {t1-t0:.1f}s, cached {t2-t1:.1f}s")
        ok = ok and r1.status_code == 200
    except Exception:
        traceback.print_exc(); ok = False
t = time.time(); print("/warm:", c.get("/warm").get_data(as_text=True), f"({time.time()-t:.1f}s)")
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
