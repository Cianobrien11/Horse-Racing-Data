"""
log_and_resolve_results.py — CI driver that (1) logs today's Race IQ top picks
from the freshly-built cache and (2) resolves finishing positions for past
unresolved races by crawling Racing TV result pages through the same headless
Playwright + residential-proxy path the cache crawler uses.

Run by the GitHub Action right after crawl_raceiq_ci.py. Exit code is always 0
so the commit step still runs. Prints a confidence-split summary at the end.
"""
from __future__ import annotations
import os
import re
import sys
import datetime as _dt

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()


def _build_proxy_launch_args():
    """Mirror crawl_raceiq_ci.py's proxy parsing so results resolution uses the
    same residential IP (Racing TV blocks datacenter IPs)."""
    launch_args = {"headless": True}
    proxy = os.environ.get("PLAYWRIGHT_PROXY")
    if proxy:
        proxy = proxy.strip().strip('"').strip("'").strip()
    if not proxy:
        print("[proxy] PLAYWRIGHT_PROXY empty/unset — resolving without proxy", flush=True)
        return launch_args
    from urllib.parse import urlparse
    pu = urlparse(proxy if "://" in proxy else "http://" + proxy)
    host = pu.hostname
    if not host:
        print(f"[proxy] WARNING: no hostname parsed (scheme={pu.scheme!r}) — no proxy", flush=True)
        return launch_args
    server = f"{pu.scheme or 'http'}://{host}" + (f":{pu.port}" if pu.port else "")
    pcfg = {"server": server}
    user = os.environ.get("PLAYWRIGHT_PROXY_USER") or pu.username
    pwd = os.environ.get("PLAYWRIGHT_PROXY_PASS") or pu.password
    if user:
        pcfg["username"] = user
    if pwd:
        pcfg["password"] = pwd
    launch_args["proxy"] = pcfg
    print(f"[proxy] results resolution via {server} (auth: {'yes' if user else 'no'})", flush=True)
    return launch_args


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
    R = {}
    with open(os.path.join(HERE, "raceiq_results_log.py"), encoding="utf-8") as fh:
        exec(compile(fh.read(), "raceiq_results_log.py", "exec"), R)

    cache_path = os.path.join(HERE, "raceiq_cache.json")

    # 1) Log today's picks (pure file read; no browser needed)
    try:
        R["log_from_cache"](cache_path)
    except Exception as e:  # noqa: BLE001
        print(f"[results] log_from_cache error: {type(e).__name__}: {e}", flush=True)

    # 2) Resolve past unresolved results via Playwright + proxy
    try:
        from playwright.sync_api import sync_playwright
        launch_args = _build_proxy_launch_args()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**launch_args)
            ctx = browser.new_context(
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"),
                viewport={"width": 1366, "height": 900}, locale="en-GB")
            page = ctx.new_page()
            fetch = _make_fetcher(page)
            R["resolve_results"](fetch)
            browser.close()
    except Exception as e:  # noqa: BLE001
        print(f"[results] resolve error: {type(e).__name__}: {e}", flush=True)

    # 3) Print the running summary
    try:
        print("[results] summary:", json.dumps(R["summary"](), indent=1), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[results] summary error: {type(e).__name__}: {e}", flush=True)


if __name__ == "__main__":
    main()
    sys.exit(0)
