"""test_pages.py - quick check that every site page loads. Usage: python test_pages.py"""
import app

c = app.app.test_client()
for path in ("/racecards", "/reviews", "/race-results", "/whats-working", "/results", "/app", "/app/results", "/app/performance", "/app/shortlist", "/app/api/runners", "/app/health", "/ping", "/manifest.webmanifest"):
    r = c.get(path)
    html = r.get_data(as_text=True)
    extra = f", {html.count('class=' + chr(34) + 'race' + chr(34))} races" if path == "/race-results" else ""
    print(f"{path}: {r.status_code}{extra}")
    if r.status_code != 200:
        print(html[-1500:])
