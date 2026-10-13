"""
data_feed.py — real racing data integration for the RacePredict app.

Provides fetch_todays_races() -> pandas.DataFrame with the model's feature
columns PLUS display columns (horse, jockey, trainer, course, time, distance,
going). Reads credentials from environment variables (never hard-coded):

    RACING_API_USER / RACING_API_PASS   (The Racing API — HTTP Basic auth)

With no credentials it returns synthetic data so the app always runs.
The returned DataFrame carries df.attrs["source"] describing the origin.

Endpoints (The Racing API, confirmed): /v1/racecards/{tier} where tier is
one of free | basic | standard | pro. standard/pro include odds but need a
paid plan; free always works but has NO live prices. We try richest→cheapest
and fall back on 401/403/404.

Field mapping (racecard schema):
  race:   race_id, course, off_time, distance_f, race_class, going, field_size, runners
  runner: horse, jockey, trainer, age, draw, lbs, form, odds[]
"""

import os
import re
import numpy as np
import pandas as pd

RACING_API_BASE = "https://api.theracingapi.com/v1"

BASE_FEATURES = ["field_size", "recent_form", "days_since_run", "weight",
                 "age", "draw", "jockey_sr", "trainer_sr", "odds"]
RACE_IQ_FEATURES = ["sire_sr_going", "sire_sr_distance", "course_flag",
                    "trainer_in_form", "warning_horse", "sectional_eyecatcher"]
FEATURE_COLS = BASE_FEATURES + RACE_IQ_FEATURES

# Race IQ measured-speed cache. Built OFFLINE (where a browser is available) by
# build_raceiq_cache.py and committed into the repo; the live app only READS it
# (no browser on Render). Schema:
#   {"generated": ISO8601, "horses": {<norm_name>: {"RaceIQ_Speed": float,
#        "iq_fsp_avg": float, "iq_topspd_rank_avg": float, "iq_runs": int}}}
RACEIQ_CACHE_PATH = os.environ.get("RACEIQ_CACHE_PATH", "raceiq_cache.json")

# Records which tier actually served the last successful fetch (for source label)
_LAST_TIER = {"ep": None}


def _has_racing_api():
    return bool(os.environ.get("RACING_API_USER") and os.environ.get("RACING_API_PASS"))


# ==============================================================================
# THE RACING API
# ==============================================================================
def _fetch_racing_api_cards(day="today"):
    import requests
    auth = (os.environ["RACING_API_USER"], os.environ["RACING_API_PASS"])

    # Correct paths are /racecards/<tier>. The old code called /racecards
    # (no tier) which 404s and fell back to synthetic — that was the bug.
    endpoints = ["standard", "pro", "basic", "free"]
    cards, used, last_err = [], None, None
    for ep in endpoints:
        try:
            resp = requests.get(f"{RACING_API_BASE}/racecards/{ep}", auth=auth,
                                timeout=30, params={"day": day})
            if resp.status_code in (401, 403):
                last_err = f"{ep}:{resp.status_code}"      # plan disallows this tier
                continue
            resp.raise_for_status()
            payload = resp.json()
            cards = payload.get("racecards") or payload.get("results") or []
            used = ep
            break
        except Exception as e:                              # noqa: BLE001 — try next tier
            last_err = f"{ep}:{type(e).__name__}"
            continue

    if used is None:
        raise RuntimeError(f"all racecards endpoints failed ({last_err})")
    _LAST_TIER["ep"] = used

    rows = []
    for race in cards:
        runners = race.get("runners", []) or []
        n = len(runners)
        # Forecast (morning-line) odds — a free fallback when live odds absent.
        fc_map = _parse_betting_forecast(race.get("betting_forecast"))
        for r in runners:
            live = _extract_odds(r)
            opening = _extract_opening(r)
            fc = fc_map.get(_norm_name(r.get("horse")), np.nan)
            # odds: prefer live; else forecast. opening: prefer real; else forecast.
            odds = live if not np.isnan(live) else fc
            if np.isnan(opening):
                opening = fc
            rows.append({
                "race_id": race.get("race_id"),
                "course": race.get("course"),
                "time": race.get("off_time"),
                "distance": race.get("distance_f") or race.get("distance"),
                "going": race.get("going"),
                "race_name": race.get("race_name"),
                "horse": r.get("horse"),
                "jockey": r.get("jockey"),
                "trainer": r.get("trainer"),
                "field_size": _num(race.get("field_size"), n),
                "recent_form": _mean_form(r.get("form")),
                "days_since_run": _num(r.get("last_run"), np.nan),
                "weight": _lbs(r.get("lbs")),
                "age": _num(r.get("age"), np.nan),
                "draw": _num(r.get("draw"), 0),
                "jockey_sr": np.nan,
                "trainer_sr": np.nan,
                "odds": odds,
                "opening_odds": opening,
            })
    return pd.DataFrame(rows)


def _parse_betting_forecast(text):
    """Parse a betting_forecast string into {normalised_horse_name: decimal_odds}.

    Example input: "5/2 Worthawhistle, 7/2 War Chest, 9/2 Al Widyan, 10/1 bar"
    Returns {} if nothing parseable.
    """
    out = {}
    if not text:
        return out
    # split on commas; each chunk like "5/2 Horse Name" or "Evens Horse"
    for chunk in str(text).split(","):
        m = re.match(r"\s*(evs|evens|\d+/\d+|\d+(?:\.\d+)?)\s+(.+?)\s*$", chunk.strip(), re.I)
        if not m:
            continue
        price, name = m.group(1), m.group(2)
        if name.lower() in ("bar", "others"):
            continue
        dec = _frac_to_dec(price)
        if not np.isnan(dec):
            out[_norm_name(name)] = dec
    return out


def _norm_name(name):
    s = str(name or "").lower().strip()
    s = re.sub(r"\s*\([a-z]{2,3}\)\s*$", "", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _extract_opening(runner):
    """Best-effort OPENING decimal odds from a runner (Pro tier).

    Looks for an odds-history list or an 'opening'/'sp' style field. The odds
    list is usually ordered with the earliest price first; we also try explicit
    keys. Returns np.nan if no opening price is available on this plan/tier.
    """
    # explicit opening/forecast keys
    for k in ("opening", "opening_odds", "op", "forecast", "morning"):
        v = runner.get(k)
        if v not in (None, ""):
            d = _num(v, np.nan)
            if not np.isnan(d):
                return d
            fd = _frac_to_dec(v)
            if not np.isnan(fd):
                return fd
    # odds history: take the EARLIEST entry
    hist = runner.get("odds")
    if isinstance(hist, list) and hist:
        # if entries carry timestamps, earliest = smallest 'updated'; else first
        try:
            ordered = sorted(
                [e for e in hist if isinstance(e, dict)],
                key=lambda e: str(e.get("updated") or e.get("time") or ""),
            )
        except Exception:
            ordered = [e for e in hist if isinstance(e, dict)]
        for e in ordered:
            d = e.get("decimal") or e.get("dec")
            if d:
                return _num(d, np.nan)
            fd = _frac_to_dec(e.get("fractional") or e.get("odds"))
            if not np.isnan(fd):
                return fd
    return np.nan


def _extract_odds(runner):
    """Best-effort decimal odds from a runner. Returns np.nan if unavailable."""
    o = runner.get("odds")
    if isinstance(o, list) and o:
        for entry in o:
            if isinstance(entry, dict):
                d = entry.get("decimal") or entry.get("dec")
                if d:
                    return _num(d, np.nan)
                fr = entry.get("fractional") or entry.get("odds")
                dec = _frac_to_dec(fr)
                if not np.isnan(dec):
                    return dec
    if isinstance(o, (int, float, str)):
        d = _num(o, np.nan)
        if not np.isnan(d):
            return d
        return _frac_to_dec(o)
    for k in ("sp_dec", "decimal", "sp"):
        if runner.get(k):
            v = _num(runner[k], np.nan)
            if not np.isnan(v):
                return v
            fv = _frac_to_dec(runner[k])
            if not np.isnan(fv):
                return fv
    return np.nan


# ==============================================================================
# HELPERS
# ==============================================================================
def _num(x, default=np.nan):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _mean_form(form_str):
    if not form_str:
        return np.nan
    digits = [int(c) for c in str(form_str) if c.isdigit()]
    return float(np.mean(digits[-3:])) if digits else np.nan


def _lbs(x):
    """Weight like '9-7' (stone-lb) or plain lbs -> total lbs."""
    if x in (None, ""):
        return np.nan
    s = str(x)
    if "-" in s:
        try:
            st, lb = s.split("-")
            return float(st) * 14 + float(lb)
        except ValueError:
            return np.nan
    return _num(s, np.nan)


def _frac_to_dec(odds):
    if odds in (None, ""):
        return np.nan
    s = str(odds).strip().lower()
    if s in ("evs", "evens"):
        return 2.0
    if "/" in s:
        try:
            a, b = s.split("/")
            return round(float(a) / float(b) + 1, 2)
        except (ValueError, ZeroDivisionError):
            return np.nan
    return _num(s, np.nan)


# ==============================================================================
# RACE IQ OVERLAY (reads the offline-built cache; no browser needed)
# ==============================================================================
def _raceiq_norm(name):
    """Match the cache's normalisation (same as raceiq_amr.normalize_horse_name)."""
    import re as _re
    s = _re.sub(r'\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE)\)\s*', '', str(name or ''), flags=_re.I)
    s = s.replace("'", "")
    return _re.sub(r'\s+', ' ', _re.sub(r'[^a-z0-9]+', ' ', s.lower())).strip()


def _load_raceiq_cache(path=None):
    """Load the offline Race IQ cache. Returns ({} , reason) on any problem."""
    import json
    p = path or RACEIQ_CACHE_PATH
    if not os.path.exists(p):
        return {}, "no cache file"
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        horses = data.get("horses", {})
        # stash race_confidence on the returned dict via a sentinel key the
        # caller pops (keeps the simple (horses, reason) contract intact).
        horses = dict(horses)
        horses["__race_confidence__"] = data.get("race_confidence", {})
        return horses, f"{len(horses)-1} horses (built {data.get('generated','?')})"
    except Exception as e:                                   # noqa: BLE001
        return {}, f"cache read error: {type(e).__name__}"


def attach_raceiq(df, path=None):
    """Merge RaceIQ_Speed + iq_* columns onto a races DataFrame from the cache.

    Pure file read — safe on Render (no browser). Unmatched horses get neutral
    defaults (RaceIQ_Speed = 50.0, iq_* = NaN) so the model's Speed input is
    never a hard gap. Sets df.attrs['raceiq'] to a short status string.
    """
    horses, reason = _load_raceiq_cache(path)
    race_conf = {}
    if horses:
        race_conf = horses.pop("__race_confidence__", {}) or {}
    df = df.copy()
    cols = ["RaceIQ_Speed", "iq_fsp_avg", "iq_fsp_rank_avg",
            "iq_topspd_avg", "iq_topspd_rank_avg",
            "iq_stride_avg", "iq_stride_rank_avg",
            "iq_accel_avg", "iq_accel_rank_avg",
            "iq_runs", "iq_trust", "finishes", "spark"]
    for c in cols:
        if c not in df.columns:
            df[c] = None if c in ("spark", "finishes") else np.nan
    matched = 0
    if horses and "horse" in df.columns:
        for i in df.index:
            rec = horses.get(_raceiq_norm(df.at[i, "horse"]))
            if rec:
                for c in cols:
                    if c in rec:
                        if c == "spark":
                            df.at[i, "spark"] = rec[c]      # list; assign via .at
                        elif c == "finishes":
                            df.at[i, "finishes"] = rec[c]   # str
                        else:
                            df.at[i, c] = rec[c]
                matched += 1
    # ---- Per-race coverage / confidence overlay -----------------------------
    # race_conf keys look like "kempton-park 16:12" (slug + off-time). Match a
    # row by its off-time (HH:MM) first, then confirm the course loosely by
    # comparing alpha chars, so "Kempton (AW)" matches "kempton-park".
    for c in ("iq_coverage", "iq_confidence"):
        if c not in df.columns:
            df[c] = None
    if race_conf and {"course", "time"}.issubset(df.columns):
        def _alpha(s):
            return re.sub(r"[^a-z]", "", str(s or "").lower())
        # index race_conf by HH:MM -> list of (slug, info)
        by_time = {}
        for key, info in race_conf.items():
            parts = key.rsplit(" ", 1)
            if len(parts) == 2:
                by_time.setdefault(parts[1], []).append((parts[0], info))
        for i in df.index:
            t = str(df.at[i, "time"] or "").strip()[:5]
            cands = by_time.get(t, [])
            info = None
            if len(cands) == 1:
                info = cands[0][1]
            elif cands:
                rc = _alpha(df.at[i, "course"])
                for slug, cinfo in cands:
                    sa = _alpha(slug)
                    if rc and (rc in sa or sa in rc or rc[:5] == sa[:5]):
                        info = cinfo; break
            if info:
                df.at[i, "iq_coverage"] = info.get("coverage")
                df.at[i, "iq_confidence"] = info.get("confidence")

    # ---- Track-bias confidence downgrade (data-driven) ----------------------
    # Back-test (127 AW handicaps, 22 Sep-12 Oct 2026): the model's top pick won
    # 0% of Newcastle SPRINTS (0/8) and 9% of Newcastle MILES (1/11), vs 23-41%
    # at the other AW tracks and 20% for Newcastle STAYERS. Newcastle's straight
    # course (sprints/miles) carries a draw/pace bias the speed-only Race IQ
    # figures don't capture, so DOWNGRADE confidence to 'low' there. This only
    # ever lowers confidence; it never raises it. Removed once a draw-aware
    # adjustment is added (needs per-horse draw data from raceiq_fields.py).
    if "iq_confidence" not in df.columns:
        df["iq_confidence"] = None
    if "iq_confidence_reason" not in df.columns:
        df["iq_confidence_reason"] = None
    if {"course", "distance"}.issubset(df.columns):
        def _furlongs(dist):
            if not dist:
                return None
            f = 0.0
            for pat, mult in ((r"(\d+)\s*m\b", 8.0), (r"(\d+)\s*f\b", 1.0),
                              (r"(\d+)\s*y\b", 1 / 220.0)):
                mm = re.search(pat, str(dist))
                if mm:
                    f += float(mm.group(1)) * mult
            return f or None
        for i in df.index:
            course = str(df.at[i, "course"] or "").lower()
            if "newcastle" not in course:
                continue
            fl = _furlongs(df.at[i, "distance"])
            if fl is not None and fl < 10:   # sprint (<=6.5f) or mile (<10f)
                df.at[i, "iq_confidence"] = "low"
                df.at[i, "iq_confidence_reason"] = (
                    "Newcastle straight-course sprint/mile — Race IQ figures "
                    "under-predict here (back-test: top pick won 0-9%); likely "
                    "draw/pace bias not captured by speed metrics.")

    # neutral default so downstream Speed bucket always has a value
    df["RaceIQ_Speed"] = df["RaceIQ_Speed"].fillna(50.0)
    df.attrs["raceiq"] = (f"{matched} matched / {reason}" if horses
                          else f"unavailable ({reason})")
    return df


# ==============================================================================
# PUBLIC ENTRY POINT
# ==============================================================================
def fetch_todays_races(day="today"):
    """Return a day's races as a model-ready DataFrame (+ display columns).

    day: "today" (default) or "tomorrow" — selects both the Racing API day
    and the matching Race IQ cache file (raceiq_cache.json vs
    raceiq_cache_tomorrow.json)."""
    _LAST_TIER["ep"] = None
    if _has_racing_api():
        try:
            df = _fetch_racing_api_cards(day=day)
            source = f"the_racing_api ({_LAST_TIER['ep']})"
        except Exception as e:                              # noqa: BLE001
            from model import generate_data
            df = generate_data(n_races=6, seed=int(np.random.randint(0, 10_000)))
            source = f"synthetic (feed error: {type(e).__name__}: {str(e)[:120]})"
        if df is not None and df.empty:
            from model import generate_data
            df = generate_data(n_races=6, seed=int(np.random.randint(0, 10_000)))
            source = "synthetic (racing api returned no cards)"
    else:
        from model import generate_data
        df = generate_data(n_races=6, seed=int(np.random.randint(0, 10_000)))
        source = "synthetic (no API key set)"

    # ensure all feature columns exist; fill neutral defaults for gaps
    for c in FEATURE_COLS:
        if c not in df.columns:
            df[c] = 0.0
    for c in ["jockey_sr", "trainer_sr", "sire_sr_going", "sire_sr_distance"]:
        med = df[c].median() if df[c].notna().any() else 0.1
        df[c] = df[c].fillna(med)
    if "recent_form" in df and df["recent_form"].isna().any():
        df["recent_form"] = df["recent_form"].fillna(
            df["recent_form"].median() if df["recent_form"].notna().any() else 5.0)
    if "days_since_run" in df and df["days_since_run"].isna().any():
        df["days_since_run"] = df["days_since_run"].fillna(30)

    # ---- Betfair live-ish odds overlay (free delayed key) --------------------
    # Fill any missing/placeholder odds with real Betfair exchange back prices.
    if source.startswith("the_racing_api"):
        try:
            import betfair_odds
            bf = betfair_odds.get_todays_odds()   # {norm_name: decimal_odds}
            def _bf_norm(x):
                import re as _re
                s = str(x or "").lower().strip()
                s = _re.sub(r"\s*\([a-z]{2,3}\)\s*$", "", s)
                s = _re.sub(r"[^a-z0-9 ]", "", s)
                return _re.sub(r"\s+", " ", s).strip()
            matched = 0
            if bf:
                for i in df.index:
                    price = bf.get(_bf_norm(df.at[i, "horse"]))
                    if price:
                        df.at[i, "odds"] = price
                        matched += 1
            if matched:
                source += f" + betfair odds ({matched} matched)"
            else:
                # ALWAYS surface the reason, even when bf is empty
                reason = getattr(betfair_odds, "_LAST_ERROR", {}).get("msg") or ("0 matched" if bf else "empty (login/markets)")
                source += f" + betfair: {reason}"
        except Exception as e:
            source += f" + betfair import error: {type(e).__name__}: {str(e)[:80]}"

    # market_prob from odds (per race), if odds present
    if "odds" in df and df["odds"].notna().any():
        if source.startswith("the_racing_api") and _LAST_TIER.get("ep") in ("free", "basic"):
            source += " (forecast odds)"  # morning-line prices, not live
        inv = 1.0 / df["odds"]
        denom = df.groupby("race_id")["odds"].transform(lambda s: (1.0 / s).sum())
        df["market_prob"] = np.clip(inv / denom, 0.01, 0.99)
    else:
        df["market_prob"] = np.nan
        if source.startswith("the_racing_api"):
            source += " — no odds available (no live prices or forecast on this tier)"

    # model needs a numeric odds column; if missing, fill with a neutral mid-price
    if "odds" in df:
        df["odds"] = df["odds"].fillna(10.0)
    else:
        df["odds"] = 10.0

    # ---- Race IQ measured-speed overlay (reads offline cache; no browser) ----
    # Pick the Race IQ cache matching the requested day.
    _cache = RACEIQ_CACHE_PATH
    if day == "tomorrow":
        _tom = os.path.join(os.path.dirname(RACEIQ_CACHE_PATH) or ".", "raceiq_cache_tomorrow.json")
        if os.path.exists(_tom):
            _cache = _tom
    df = attach_raceiq(df, path=_cache)
    source += f" + raceiq: {df.attrs.get('raceiq', 'n/a')}"

    df.attrs["source"] = source
    return df
