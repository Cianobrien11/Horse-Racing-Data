"""
raceiq_fields.py — extra per-race / per-runner field extractors for Racing TV
result pages: race CLASS, GOING, DISTANCE, SURFACE, and per-horse DRAW.

Standalone + pure-Python (no browser, no imports from the live crawler) so it
can be added WITHOUT touching raceiq_pipeline.py while a crawl is mid-run. Wire
these into crawl_raceiq_ci.py / the deep crawler AFTER the current crawl
finishes, then run one repopulating pass so the back-test gains the fields
needed for cause-level loss tagging (pace/trip/class/draw) and the
"FSP at today's distance / surface" predictor variants.

All functions take the rendered result-page text (document.body.innerText with
hrefs appended, same text the By-Horse parser consumes) and return None / {} on
no match, so they are safe to call unconditionally.

Layout reference (consistent across AW tracks, verified 13 Oct 2026):
    19:55 WOLVERHAMPTON
    Follow Attheraces On X Handicap (Class 6) (AllWeather)      <- class, surface
    Standard 3YO+ 1m 4f 51y Winner: £3,245 (10 runners)        <- going, distance
    POS. NO./ DRAW HORSE AGE/WGT. SP
    1st
    3
    (3)            <- draw (parenthesised) ...
    Luan (FR)      <- ... immediately before the horse name
"""
from __future__ import annotations
import re


def parse_race_class(text: str):
    """Return the race class as an int (1-7), 'Listed', or 'Group N'; else None."""
    if not text:
        return None
    m = re.search(r'\(Class\s*(\d+)\)', text, re.I)
    if m:
        return int(m.group(1))
    if re.search(r'\(Listed\)', text, re.I):
        return "Listed"
    g = re.search(r'\(Group\s*([123])\)', text, re.I)
    if g:
        return "Group " + g.group(1)
    return None


def parse_going(text: str):
    """Return the going descriptor (e.g. 'Standard', 'Standard / Slow',
    'Good to Soft') from the conditions line, else None."""
    if not text:
        return None
    m = re.search(
        r'\n(Standard(?:\s*/\s*\w+)?|Slow|Fast|'
        r'Good(?:\s*(?:to|/)\s*\w+)?|Soft|Heavy|Firm|Yielding(?:\s*to\s*\w+)?)\s+\d?YO',
        text, re.I)
    return m.group(1).strip() if m else None


def parse_distance(text: str):
    """Return the race distance string (e.g. '1m 4f 51y', '7f', '6f'), else None."""
    if not text:
        return None
    m = re.search(r'\dYO(?:\+|\s*only)?\s+((?:\d+m\s*)?(?:\d+f\s*)?(?:\d+y)?)', text)
    return m.group(1).strip() if m else None


def parse_surface(text: str):
    """Return the surface token (AllWeather/Polytrack/Tapeta/Fibresand/Turf), else None."""
    if not text:
        return None
    m = re.search(r'\((AllWeather|Polytrack|Tapeta|Fibresand|Turf)\)', text, re.I)
    return m.group(1) if m else None


def furlongs_from_distance(dist: str):
    """Convert a distance string to furlongs (float), else None."""
    if not dist:
        return None
    f = 0.0
    for pat, mult in ((r'(\d+)\s*m\b', 8.0), (r'(\d+)\s*f\b', 1.0), (r'(\d+)\s*y\b', 1 / 220.0)):
        mm = re.search(pat, dist)
        if mm:
            f += float(mm.group(1)) * mult
    return f or None


def _norm(name: str) -> str:
    s = re.sub(r'\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE)\)', '', str(name or ''), flags=re.I)
    s = s.replace("'", "").replace("\u2019", "")
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s.lower())).strip()


def parse_draws(text: str) -> dict:
    """Return {normalized_horse_name: draw_int} from the finishing-order rows.
    The draw is the parenthesised number on the line immediately before the
    horse's name (e.g. '\\n3\\n(3)\\nLuan (FR)')."""
    out = {}
    if not text:
        return out
    for m in re.finditer(r'\n(\d+)\n\((\d+)\)\n([^\n]+)', text):
        name = m.group(3).strip()
        if name.startswith('J:') or name.startswith('T:'):
            continue
        out[_norm(name)] = int(m.group(2))
    return out


def parse_all_race_fields(text: str) -> dict:
    """Convenience: all per-race fields in one dict (draws keyed per horse)."""
    return {
        "race_class": parse_race_class(text),
        "going": parse_going(text),
        "distance": parse_distance(text),
        "surface": parse_surface(text),
        "furlongs": furlongs_from_distance(parse_distance(text)),
        "draws": parse_draws(text),
    }


# --------------------------------------------------------------------------
# Self-test (run `python raceiq_fields.py`)
# --------------------------------------------------------------------------
if __name__ == "__main__":
    samples = [
        ("Standard 3YO+ 1m 4f 51y (Class 6) (AllWeather)",
         "19:55 WOLVERHAMPTON\nFoo Handicap (Class 6) (AllWeather)\n"
         "Standard 3YO+ 1m 4f 51y Winner: \u00a33,245 (10 runners)\n"
         "1st\n3\n(3)\nLuan (FR)\nJ: \nBilly Loughnane\n2nd\n12\n(11)\nCrazy Plan\n"),
        ("Standard / Slow 2YO only 7f (Class 4) (Polytrack)",
         "16:12 KEMPTON PARK\nFoo Novice Stakes (Div 1) (Class 4) (Polytrack)\n"
         "Standard / Slow 2YO only 7f Winner: \u00a35,400 (11 runners)\n1st\n5\n(5)\nThe Sergeon\n"),
    ]
    for label, s in samples:
        print(label, "->", parse_all_race_fields(s))
