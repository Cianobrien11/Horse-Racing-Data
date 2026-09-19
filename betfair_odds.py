"""
betfair_odds.py — fetch live-ish odds from the Betfair Exchange API.

Uses the FREE delayed app key (delayData: true, ~1-3 min delay). All login and
session-token handling is contained here; the rest of the app just calls
get_todays_odds() and gets back {normalised_horse_name: decimal_odds}.

Credentials (Render Environment tab, never in code):
    BETFAIR_APP_KEY
    BETFAIR_USERNAME
    BETFAIR_PASSWORD

Flow:
    1. login()               -> interactive login, returns session token (cached)
    2. listMarketCatalogue   -> today's GB/IRE WIN markets (+ runner names)
    3. listMarketBook        -> best back price per runner (selectionId)
    4. map selectionId->name -> {normalised_name: decimal_odds}

Honest notes:
  * Delayed key means prices lag ~1-3 min — fine for racecards.
  * Session tokens expire; we cache and re-login on failure.
  * If anything fails (no creds, login error, no markets), returns {} so the
    caller falls back gracefully (odds stay blank, never fake).
"""

import os
import re
import time

# Betfair endpoints
_LOGIN_URL = "https://identitysso.betfair.com/api/login"
_BETTING_URL = "https://api.betfair.com/exchange/betting/rest/v1.0"
_JSONRPC_URL = "https://api.betfair.com/exchange/betting/json-rpc/v1"

_SESSION = {"token": None, "ts": 0.0}
_LAST_ERROR = {"msg": None}
_TOKEN_TTL = 60 * 60 * 3   # re-login after ~3h to be safe


def _norm_name(name):
    """Match Betfair runner names to racecard horse names."""
    s = str(name or "").lower().strip()
    s = re.sub(r"\s*\([a-z]{2,3}\)\s*$", "", s)   # drop country suffix "(IRE)"
    s = re.sub(r"^\d+\.\s*", "", s)                # drop leading "3. " cloth number
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_creds():
    return bool(os.environ.get("BETFAIR_APP_KEY")
                and os.environ.get("BETFAIR_USERNAME")
                and os.environ.get("BETFAIR_PASSWORD"))


def login(force=False):
    """Certificate (non-interactive) login -> session token.

    Uses cert login (identitysso-cert.betfair.com/api/certlogin) which works
    from datacentre IPs like Render's, unlike the plain interactive login.
    Cert + key come from env vars BETFAIR_CERT / BETFAIR_KEY (PEM contents).
    """
    import requests, tempfile, os as _os
    if not _has_creds():
        return None
    if (not force and _SESSION["token"]
            and (time.time() - _SESSION["ts"]) < _TOKEN_TTL):
        return _SESSION["token"]

    cert_pem = _os.environ.get("BETFAIR_CERT")
    key_pem = _os.environ.get("BETFAIR_KEY")
    if not (cert_pem and key_pem):
        raise RuntimeError("BETFAIR_CERT / BETFAIR_KEY env vars not set")

    # requests needs cert+key as files on disk
    cert_f = tempfile.NamedTemporaryFile("w", suffix=".crt", delete=False)
    key_f = tempfile.NamedTemporaryFile("w", suffix=".key", delete=False)
    cert_f.write(cert_pem); cert_f.close()
    key_f.write(key_pem); key_f.close()

    try:
        resp = requests.post(
            "https://identitysso-cert.betfair.com/api/certlogin",
            data={"username": _os.environ["BETFAIR_USERNAME"],
                  "password": _os.environ["BETFAIR_PASSWORD"]},
            headers={"X-Application": _os.environ["BETFAIR_APP_KEY"],
                     "Content-Type": "application/x-www-form-urlencoded"},
            cert=(cert_f.name, key_f.name),
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("loginStatus") != "SUCCESS":
            raise RuntimeError(f"Betfair cert login failed: {data.get('loginStatus')}")
        _SESSION["token"] = data["sessionToken"]
        _SESSION["ts"] = time.time()
        return _SESSION["token"]
    finally:
        for f in (cert_f.name, key_f.name):
            try:
                _os.unlink(f)
            except OSError:
                pass


def _headers():
    return {
        "X-Application": os.environ["BETFAIR_APP_KEY"],
        "X-Authentication": _SESSION["token"],
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _rpc(method, params):
    """Call the Betfair Betting JSON-RPC endpoint. `method` e.g.
    'listMarketCatalogue'. Returns the 'result' array."""
    import requests
    body = [{
        "jsonrpc": "2.0",
        "method": f"SportsAPING/v1.0/{method}",
        "params": params,
        "id": 1,
    }]
    resp = requests.post(_JSONRPC_URL, headers=_headers(), json=body, timeout=30)
    if resp.status_code == 401:                    # token expired -> re-login once
        login(force=True)
        resp = requests.post(_JSONRPC_URL, headers=_headers(), json=body, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list) and data:
        item = data[0]
        if "error" in item:
            raise RuntimeError(f"betfair rpc error: {str(item['error'])[:150]}")
        return item.get("result", [])
    return []


def get_todays_odds():
    """Return {normalised_horse_name: decimal_odds} for today's GB/IRE win markets.

    Best-effort: returns {} on any failure so the caller falls back cleanly.
    """
    _LAST_ERROR["msg"] = None
    try:
        if not _has_creds():
            _LAST_ERROR["msg"] = "no creds set"
            return {}
        login()

        # 1. Today's GB & IRE WIN markets (horse racing = eventTypeId "7")
        cat = _rpc("listMarketCatalogue", {
            "filter": {
                "eventTypeIds": ["7"],
                "marketCountries": ["GB", "IE"],
                "marketTypeCodes": ["WIN"],
                "marketStartTime": _today_window(),
            },
            "maxResults": 200,
            "marketProjection": ["RUNNER_DESCRIPTION"],
        })
        if not cat:
            _LAST_ERROR["msg"] = "no GB/IE win markets returned"
            return {}

        # selectionId -> runner name, per market
        sel_to_name = {}
        market_ids = []
        for mkt in cat:
            market_ids.append(mkt["marketId"])
            for r in mkt.get("runners", []):
                sel_to_name[r["selectionId"]] = r.get("runnerName")

        # 2. Best back prices (batch marketIds; Betfair caps ~40/req)
        odds = {}
        for chunk in _chunks(market_ids, 40):
            books = _rpc("listMarketBook", {
                "marketIds": chunk,
                "priceProjection": {"priceData": ["EX_BEST_OFFERS"]},
            })
            for book in books:
                for r in book.get("runners", []):
                    name = sel_to_name.get(r["selectionId"])
                    if not name:
                        continue
                    backs = (r.get("ex", {}) or {}).get("availableToBack", [])
                    if backs:
                        price = backs[0].get("price")   # best available back price
                        if price:
                            odds[_norm_name(name)] = float(price)
        if not odds:
            _LAST_ERROR["msg"] = "markets found but no back prices matched"
        return odds
    except Exception as e:                       # graceful, but record why
        _LAST_ERROR["msg"] = f"{type(e).__name__}: {str(e)[:150]}"
        return {}


def _today_window():
    import datetime as dt
    today = dt.date.today()
    start = dt.datetime(today.year, today.month, today.day)
    end = start + dt.timedelta(days=1)
    return {"from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": end.strftime("%Y-%m-%dT%H:%M:%SZ")}


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
