"""test_reviews_lazy.py - check the lighter Reviews page. Usage: python test_reviews_lazy.py"""
import re, time, traceback, html
import app

app.app.config["PROPAGATE_EXCEPTIONS"] = True
app.app.testing = True
c = app.app.test_client()
ok = True
for date in ("2026-12-16", "2026-12-18"):
    try:
        t0 = time.time(); r = c.get("/reviews?date=" + date); t1 = time.time()
        r2 = c.get("/reviews?date=" + date); t2 = time.time()
        page = r.get_data(as_text=True)
        print(f"{date}: status {r.status_code}, page {len(page)/1e6:.2f} MB, first load {t1-t0:.1f}s, second load {t2-t1:.1f}s")
        lazy = re.findall(r'data-rid="([^"]+)" data-horse="([^"]+)"', page)
        print(f"  horses with load-on-open detail: {len(lazy)}")
        total = 0; bad = 0; t3 = time.time()
        for rid, horse in lazy:
            q = c.get("/reviews/runner", query_string={"date": date, "rid": html.unescape(rid), "horse": html.unescape(horse)})
            body = q.get_data(as_text=True)
            if q.status_code != 200 or len(body) < 200:
                bad += 1
                if bad <= 3: print("   problem:", q.status_code, horse, body[:120])
            total += len(body)
        print(f"  opened all {len(lazy)} horses in {time.time()-t3:.1f}s, {bad} problems, detail total {total/1e6:.2f} MB")
        ok = ok and r.status_code == 200 and bad == 0 and r2.status_code == 200
    except Exception:
        traceback.print_exc(); ok = False
for pth in ("/racecards", "/results", "/reviews"):
    print(pth, c.get(pth).status_code)
print("ALL OK" if ok else "SOMETHING FAILED - paste this output")
