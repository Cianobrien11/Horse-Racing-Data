"""debug_page.py - show the real error behind a 500 page. Usage: python debug_page.py /reviews"""
import sys, traceback
import app

path = sys.argv[1] if len(sys.argv) > 1 else "/reviews"
app.app.config["PROPAGATE_EXCEPTIONS"] = True
app.app.testing = True
c = app.app.test_client()
try:
    r = c.get(path)
    print(path, r.status_code)
except Exception:
    traceback.print_exc()
