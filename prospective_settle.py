"""
prospective_settle.py — CI driver that settles frozen prospective predictions
against real Racing TV results, through the residential-proxy headless browser.

Runs in the GitHub Action AFTER prospective_backtest.py --freeze and after the
day's result pages exist. It:
  1. loads prospective_backtest.settle_results + report,
  2. drives a headless Playwright browser (same proxy parsing as the crawler),
  3. appends settled per-(race,model) rows to prospective_race_log.jsonl,
  4. prints the running report (win rate + CI + field-adjusted baseline).

Exit code always 0 so the commit step still runs. The frozen predictions files
are never modified — only the race log is appended to.
"""
from __future__ import annotations
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()


def _proxy_launch_args():
    launch = {"headless": True}
    proxy = os.environ.get("PLAYWRIGHT_PROXY")
    if proxy:
        proxy = proxy.strip().strip('"').strip("'").strip()
    if not proxy:
        print("[settle] no PLAYWRIGHT_PROXY — settling without proxy", flush=True)
        return launch
    from urllib.parse import urlparse
    pu = urlparse(proxy if "://" in proxy else "http://" + proxy)
    if not pu.hostname:
        print(f"[settle] WARNING: no hostname parsed (scheme={pu.scheme!r}) — no proxy", flush=True)
        return launch
    server = f"{pu.scheme or 'http'}://{pu.hostname}" + (f":{pu.port}" if pu.port else "")
    pcfg = {"server": server}
    user = os.environ.get("PLAYWRIGHT_PROXY_USER") or pu.username
    pwd = os.environ.get("PLAYWRIGHT_PROXY_PASS") or pu.password
    if user:
        pcfg["username"] = user
    if pwd:
        pcfg["password"] = pwd
    launch["proxy"] = pcfg
    print(f"[settle] results via {server} (auth: {'yes' if user else 'no'})", flush=True)
    return launch


def _make_fetcher(page):
    def fetch(url):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(600)
            try:
                page.get_by_text("RESULT", exact=False).first.wait_for(timeout=7000)
            except Exception:
                pass
            txt = page.evaluate("() => document.body.innerText")
            hrefs = page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href]'))"
                ".map(a => a.getAttribute('href')).join('\\n')")
            return txt + "\n" + hrefs
        except Exception as e:  # noqa: BLE001
            print(f"  !! fetch {url}: {type(e).__name__}: {e}", flush=True)
            return ""
    return fetch


def main():
    import json
    P = {"__file__": os.path.join(HERE, "prospective_backtest.py")}
    with open(P["__file__"], encoding="utf-8") as fh:
        exec(compile(fh.read(), "prospective_backtest.py", "exec"), P)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**_proxy_launch_args())
            ctx = browser.new_context(
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
                viewport={"width": 1366, "height": 900}, locale="en-GB")
            page = ctx.new_page()
            P["settle_results"](_make_fetcher(page))
            browser.close()
    except Exception as e:  # noqa: BLE001
        print(f"[settle] error: {type(e).__name__}: {e}", flush=True)

    try:
        print("[settle] report:", json.dumps(P["report"](), indent=1), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[settle] report error: {type(e).__name__}: {e}", flush=True)


if __name__ == "__main__":
    main()
    sys.exit(0)
