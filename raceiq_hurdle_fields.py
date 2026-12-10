"""
raceiq_hurdle_fields.py — hurdle-specific parsers for the Racing TV crawl.

INNERTEXT-FIRST. The standalone Playwright runner feeds raw
document.body.innerText (+ appended anchor hrefs), NOT the markdown that the
Amazon Quick browser_read_page tool produces. The two differ substantially, so
every parser here is written against raw innerText and validated on real
captures (18 Oct 2026: Sedgefield handicap hurdle result + Natural Ability
profile). Markdown '###'/'[name](path)' forms are ALSO tolerated so the earlier
markdown fixtures still parse.

RESULT PAGE (raw innerText) header looks like:
    15:50 SEDGEFIELD
    Vickers Bookmakers Handicap Hurdle (Class 5) (Turf)
    Good 3YO+ 2m 3f 188y Winner: £3,697 (8 runners)
Runners sit between the 'POS.' header and the 'N ran.' marker, each row starting
with a position marker (1st/2nd/...) or non-completion code (F/PU/UR/BD/RO/REF),
or 'NR' for NON-RUNNERS (withdrawn — MUST be excluded). Horse NAMES are plain
text lines; the profile LINKS are in the appended href block, in finishing order.

RESULT PAGE jumps Race IQ 'By Horse' block metrics (jumps-specific, validated):
    Jump Index (/10), LGJ (L), Top Speed (MPH), Speed Lost (MPH), Entry Speed (MPH).
    NO FSP, NO Stride, NO 0-20MPH, usually NO sectionals.

PROFILE PAGE (raw innerText):
    Header labelled 'Age: / Official Rating: / Last Ran: / Form:'.
    'RECORDS (SINCE YYYY)' block: 'Chase\\n16\\n1\\n1\\n1', 'Hurdle\\n6\\n1\\n0\\n0', ...
    'FORM' table rows: DATE / COURSE / DIST / GOING / CL / TYPE / POS / BEATEN /
    JOCKEY / SP / OR. TYPE is a single letter (H/C/B/F). POS is 'pos/field'
    (e.g. '1/8', 'PU/9', 'F/5'). OR trails SP and is often '-' (non-handicap).
    Jurisdiction per run from the href block: /racecourses/{uk|ireland}/<course>.

RPR (Racing Post Rating) is NOT on Racing TV — every RPR field is the sentinel
'RPR_unavailable', per the agreed OR/FSP(Jump-Index)-proxy plan.
"""
from __future__ import annotations
import re

# severity drives the reliability penalty; jump_error flags horse-jumping faults
NONCOMPLETION = {
    "F":   {"label": "fell",         "jump_error": True,  "severity": 1.0},
    "UR":  {"label": "unseated",     "jump_error": True,  "severity": 0.9},
    "BD":  {"label": "brought_down", "jump_error": False, "severity": 0.5},
    "PU":  {"label": "pulled_up",    "jump_error": False, "severity": 0.7},
    "RO":  {"label": "ran_out",      "jump_error": True,  "severity": 0.6},
    "CO":  {"label": "carried_out",  "jump_error": False, "severity": 0.3},
    "REF": {"label": "refused",      "jump_error": True,  "severity": 0.8},
    "SU":  {"label": "slipped_up",   "jump_error": False, "severity": 0.5},
}
RPR_SENTINEL = "RPR_unavailable"


# ==========================================================================
# RESULT PAGE — header, classification, runners, jumps Race IQ
# ==========================================================================
def result_header(text: str) -> str:
    """Race-name + conditions header. Works on raw innerText (anchor on the
    'HH:MM COURSE' line, take the next two non-empty lines) AND markdown
    ('### ...' lines)."""
    hh = re.findall(r"###\s*([^\n]+)", text)
    if hh:
        return " || ".join(hh[:2])
    lines = [ln.strip() for ln in text.split("\n")]
    for i, ln in enumerate(lines):
        if re.match(r"^\d{1,2}:\d{2}\s+[A-Z][A-Z .'-]+$", ln):
            rest = [x for x in lines[i + 1:] if x][:2]
            return " || ".join(rest)
    return ""


def classify_race_type(header_or_text: str) -> dict:
    """Classify from the header (or whole page). Returns discipline/is_handicap/
    grade/bucket. bucket drives the two checklists."""
    t = header_or_text or ""
    disc = None
    if re.search(r"\bhurdle\b", t, re.I):
        disc = "hurdle"
    elif re.search(r"\bchase\b|\bsteeple", t, re.I):
        disc = "chase"
    elif re.search(r"\b(?:flat|bumper|national hunt flat|nh flat|inh flat)\b", t, re.I):
        disc = "flat"
    is_hcap = bool(re.search(r"\bhandicap\b|\bh'?cap\b", t, re.I))
    grade = None
    g = re.search(r"\bGrade\s*([123])\b", t, re.I)
    if g:
        grade = "Grade " + g.group(1)
    elif re.search(r"\bGroup\s*([123])\b", t, re.I):
        grade = "Grade " + re.search(r"\bGroup\s*([123])\b", t, re.I).group(1)
    elif re.search(r"\bListed\b", t, re.I):
        grade = "Listed"
    bucket = "handicap" if is_hcap else ("graded" if grade else "other")
    return {"discipline": disc, "is_handicap": is_hcap, "grade": grade, "bucket": bucket}


def parse_declared_ran(text: str) -> int | None:
    """Authoritative field size: the 'N ran.' marker (not header '(N runners)')."""
    m = re.search(r"(\d+)\s*ran\.", text)
    return int(m.group(1)) if m else None


_GOING_WORDS = r"(?:Good|Firm|Soft|Heavy|Yielding|Standard|Slow|Fast)"
_GOING_RE = re.compile(
    r"(" + _GOING_WORDS + r"(?:\s+To\s+" + _GOING_WORDS + r")?"
    r"(?:\s*\((?:Good|Soft|Yielding)?\s*In Places\))?)")
_DAY_LABELS = {"Yesterday", "Today", "Monday", "Tuesday", "Wednesday",
               "Thursday", "Friday", "Saturday", "Sunday"}

def parse_race_meta(text: str, path: str | None = None) -> dict:
    """Distance, going, class, prize, field size from the result header.
    `path` (/results/<date>/<course>/<time>) gives the course reliably — the
    header 'HH:MM COURSE' line can collide with the nav 'Yesterday' label."""
    header = result_header(text)
    meta = {"header": header}
    if path:
        parts = path.strip("/").split("/")
        if len(parts) >= 4:
            meta["course"] = parts[2].replace("-", " ").title()
            hhmm = parts[3]
            if len(hhmm) == 4 and hhmm.isdigit():
                meta["off_time"] = f"{hhmm[:2]}:{hhmm[2:]}"
    if "course" not in meta:
        m = re.search(r"\n(\d{1,2}:\d{2})\s+([A-Z][A-Za-z .'-]+)", text)
        if m and m.group(2).strip().title() not in _DAY_LABELS:
            meta["off_time"] = m.group(1)
            meta["course"] = m.group(2).strip().title()
    m = re.search(r"\(Class\s*(\d+)\)", header, re.I)
    meta["race_class"] = int(m.group(1)) if m else None
    meta["field_size"] = parse_declared_ran(text)
    m = re.search(r"\((\d+)\s*runners?\)", text)
    meta["header_runners"] = int(m.group(1)) if m else None
    m = re.search(r"Winner:\s*([£€])\s*([\d,]+)", text)
    if m:
        meta["prize_currency"] = m.group(1)
        meta["prize_winner"] = int(m.group(2).replace(",", ""))
    # distance + going from the conditions line; going matched from a KNOWN
    # vocabulary so a race-name tail (e.g. '...cap') can't bleed into it.
    for line in ([h.strip() for h in header.split("||")] +
                 [ln.strip() for ln in text.split("\n")]):
        if re.search(r"\d?YO|Winner:", line):
            dm = re.search(r"(\d+m(?:\s*\d+f)?(?:\s*\d+y)?|\d+f(?:\s*\d+y)?)", line)
            if dm:
                meta["distance"] = dm.group(1).strip()
            gm = _GOING_RE.match(line)
            if gm:
                meta["going"] = gm.group(1).strip()
            if "distance" in meta or "going" in meta:
                break
    return meta


def _parse_sp_decimal(row_lines):
    """SP (decimal) from a result row: the standalone fractional/Evens odds line
    AFTER the weight (st-lb) line, tolerating a favourite suffix (f/jf/cf). Avoids
    misreading beaten-distance fractions like '1 1/4 l'. Returns float or None."""
    wt_idx = None
    for i, ln in enumerate(row_lines):
        if re.fullmatch(r"\d{1,2}-\d{1,2}", ln):
            wt_idx = i
            break
    for ln in (row_lines[wt_idx + 1:] if wt_idx is not None else row_lines):
        m = re.fullmatch(r"(\d{1,3})/(\d{1,2})(?:\s*[jcf]{1,2})?", ln)
        if m:
            return round(int(m.group(1)) / int(m.group(2)) + 1, 2)
        if re.fullmatch(r"Ev(en)?s?(?:\s*[jcf]{1,2})?", ln, re.I):
            return 2.0
    return None


_MARK = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)$|^(F|PU|UR|BD|RO|REF|SU|CO|NR)$")

def extract_runners(text: str) -> list[dict]:
    """Finishers in order from the result table (POS. -> 'N ran.'), raw innerText.
    Each row = a marker line (position or non-completion) then, after beaten-
    distance/draw cells, the horse-NAME line. Profile paths come from the
    appended href block in finishing order. NR rows excluded.
    Returns [{pos_token, horse, finish_pos, completed, profile_path}]."""
    pos_i = text.find("POS.")
    ran_m = re.search(r"\n(\d+)\s*ran\.", text)
    ran_i = ran_m.start() if ran_m else len(text)
    region = text[pos_i:ran_i] if pos_i >= 0 else text[:ran_i]
    lines = [ln.strip() for ln in region.split("\n")]
    paths = re.findall(r"/profiles/horse/[a-z0-9-]+", text)

    # pre-compute marker line indices so each runner's ROW is [this marker, next)
    marker_idx = [k for k, ln in enumerate(lines) if _MARK.match(ln)]
    runners = []
    for mi, i in enumerate(marker_idx):
        tok = lines[i]
        if tok == "NR":                     # non-runner: withdrawn, exclude
            continue
        row_end = marker_idx[mi + 1] if mi + 1 < len(marker_idx) else len(lines)
        row_lines = lines[i + 1:row_end]
        name = None
        for ln in row_lines:
            if not ln:
                continue
            if re.match(r"^(\d+(\s+\d+/\d+)?|\d+/\d+)\s*l?$", ln, re.I) or \
               ln.lower() in ("short head", "head", "nose", "dist", "distance", "nk", "neck", "sh", "hd", "dht", "dead heat", "dead-heat"):
                continue
            if re.match(r"^\(\d{1,2}\)$", ln):        # flat draw, e.g. '(8)'
                continue
            if re.match(r"^\d{1,2}$", ln):            # draw number
                continue
            if ln.startswith("J:") or ln.startswith("T:"):
                continue
            name = ln
            break
        # WEIGHT: first st-lb token in the row (e.g. '10-11' -> 151 lb). Captured
        # per runner for Test 2b (weight carried / vs top weight / weight change).
        weight_lbs = None
        wm = re.search(r"\b(\d{1,2})-(\d{1,2})\b", "\n".join(row_lines))
        if wm:
            st, lb = int(wm.group(1)), int(wm.group(2))
            if 0 <= lb <= 13 and 8 <= st <= 13:       # sane jockey weight range
                weight_lbs = st * 14 + lb
        is_pos = bool(_MARK.match(tok).group(1))
        runners.append({"pos_token": tok, "horse": name,
                        "finish_pos": int(_MARK.match(tok).group(1)) if is_pos else None,
                        "completed": is_pos, "weight_lbs": weight_lbs,
                        "sp_dec": _parse_sp_decimal(row_lines)})
    # match profiles by name slug first (robust to NR rows / ordering), position only as a fallback
    _slug = lambda s: re.sub(r"[^a-z0-9]+", "-", re.sub(r"\s*\([a-z]{2,3}\)\s*$", "", str(s or "").lower())).strip("-")
    _paths_u = list(dict.fromkeys(paths)); _used = set()
    for r in runners:
        sl = _slug(r.get("horse"))
        hit = next((pp for pp in _paths_u if pp not in _used and sl and (pp.rsplit("/", 1)[-1] == sl or pp.rsplit("/", 1)[-1].startswith(sl + "-"))), None)
        r["profile_path"] = hit
        if hit: _used.add(hit)
    _left = [pp for pp in _paths_u if pp not in _used]
    for r in runners:
        if not r.get("profile_path") and _left: r["profile_path"] = _left.pop(0)
    # weight vs top weight (within race), in lbs
    weights = [r["weight_lbs"] for r in runners if r["weight_lbs"] is not None]
    top_w = max(weights) if weights else None
    for r in runners:
        r["weight_vs_top"] = (r["weight_lbs"] - top_w) if (r["weight_lbs"] is not None and top_w is not None) else None
    return runners


_ORD = r"(?:ST|ND|RD|TH)"
_JUMP_METRICS = [
    ("Jump Index", "/10", "jumpidx_rank", "jumpidx"),
    ("LGJ",        "L",   "lgj_rank",     "lgj_lengths"),
    ("Top Speed",  "MPH", "topspd_rank",  "topspd_mph"),
    ("Speed Lost", "MPH", "spdlost_rank", "spdlost_mph"),
    ("Entry Speed","MPH", "entryspd_rank","entryspd_mph"),
]

def parse_raceiq_jumps_block(text: str, horse_names: list[str] | None = None) -> dict:
    """Parse the jumps 'By Horse' Race IQ block -> {display_name: {k: v}}.
    Each horse block: 'Name\\nMETRIC\\nRANK\\nDATA\\nJump Index\\n6\\nTH\\n7.2/10\\n...'.
    Values may be joined ('7.2/10') or split across lines; \\s* tolerates both."""
    i = text.find("By Horse")
    if i < 0:
        return {}
    block = text[i:]
    for stop in ("NO SECTIONALS", "no sectionals", "Copyright", "SECTIONALS\n"):
        j = block.find(stop)
        if j > 0:
            block = block[:j]
            break
    headers = [m.start() for m in re.finditer(r"METRIC\nRANK\nDATA", block)]
    names = []
    for pos in headers:
        pre = block[:pos].rstrip("\n")
        names.append(pre.split("\n")[-1].strip())
    out = {}
    for k, pos in enumerate(headers):
        start = pos + len("METRIC\nRANK\nDATA")
        end = headers[k + 1] if k + 1 < len(headers) else len(block)
        seg = block[start:end]
        d = {}
        for metric, unit, rk, vk in _JUMP_METRICS:
            mm = re.search(re.escape(metric) + r"\n(\d+)\n" + _ORD +
                           r"\n(-?[\d.]+)\s*" + re.escape(unit), seg)
            if mm:
                d[rk] = int(mm.group(1))
                d[vk] = float(mm.group(2))
        if d:
            out[names[k]] = d
    if horse_names:
        want = {_norm(h): h for h in horse_names}
        filt = {}
        for disp, metrics in out.items():
            nd = _norm(disp)
            for wn in want:
                if nd == wn or wn in nd or nd in wn:
                    filt[disp] = metrics
                    break
        return filt
    return out


# ==========================================================================
# PROFILE PAGE — header, records, form rows, jumping record, OR, jurisdiction
# ==========================================================================
def parse_profile_header(text: str) -> dict:
    out = {}
    for pat, key, cast in [
            (r"Age:\s*\n?\s*(\d{1,2})\b", "age", int),
            (r"Sex:\s*\n?\s*([A-Za-z]+)", "sex", str),
            (r"Official Rating:\s*\n?\s*(\d{2,3})\b", "or_today", int),
            (r"Last Ran:\s*\n?\s*(\d+)\s*days?\s*ago", "days_since_run", int),
            (r"Form:\s*\n?\s*([\dPUFRBC0\-/]+)", "form_string", str)]:
        m = re.search(pat, text, re.I)
        if m:
            out[key] = cast(m.group(1)) if cast is not str else m.group(1).strip()
    return out


def parse_records_block(text: str) -> dict:
    """'RECORDS (SINCE YYYY)' pre-computed counts by race type (innerText) OR
    '### Records' (markdown). Returns {hurdle:{starts,wins,seconds,thirds},...}."""
    out = {}
    u = text.upper()
    i = u.find("RECORDS")
    if i < 0:
        return out
    j = u.find("FORM", i)
    block = text[i: j if j > 0 else i + 500]
    for rt in ("Chase", "Hurdle", "Flat Turf", "Flat", "Bumper", "NH Flat"):
        m = re.search(re.escape(rt) + r"\n(\d+)\n(\d+)\n(\d+)\n(\d+)", block, re.I)
        if m:
            out[rt.lower().replace(" ", "_")] = {
                "starts": int(m.group(1)), "wins": int(m.group(2)),
                "seconds": int(m.group(3)), "thirds": int(m.group(4))}
    return out


def parse_form_rows(text: str, limit: int | None = None) -> list[dict]:
    """Form table rows, most-recent first, raw innerText. Anchors on each DATE
    line (DD Mon YYYY), then finds the single-letter TYPE cell and the POS cell
    after it. Returns {date, type, pos_token, field, finish_pos, completed}."""
    i = text.upper().find("\nFORM\n")
    block = text[i:] if i >= 0 else text
    datelines = [(m.start(), m.group(1)) for m in
                 re.finditer(r"\n(\d{1,2}\s+[A-Z][a-z]{2}\s+\d{4})\n", block)]
    rows = []
    for k, (off, dl) in enumerate(datelines):
        end = datelines[k + 1][0] if k + 1 < len(datelines) else len(block)
        cells = [c for c in block[off:end].split("\n") if c.strip()]
        typ = pos = None
        typ_ci = None
        for ci, c in enumerate(cells):
            if re.fullmatch(r"[HCBF]", c):
                typ = c
                typ_ci = ci
                pos = cells[ci + 1] if ci + 1 < len(cells) else None
                break
        if not typ or not pos:
            continue
        pm = re.match(r"(F|PU|UR|BD|RO|REF|SU|CO|\d{1,2})(?:/(\d{1,2}))?$", pos)
        if not pm:
            continue
        tok = pm.group(1).upper()
        completed = tok.isdigit()
        # Cells before TYPE: [date, course, dist, going, cl]; after POS:
        # [beaten, jockey, sp, OR]. Capture them so features can be rebuilt
        # point-in-time at analysis (leakage-safe). OR is the trailing 2-3 digit
        # cell (or '-'); SP is the fractional cell. Going/dist by position.
        course = cells[1] if typ_ci and typ_ci >= 2 else None
        dist = cells[2] if typ_ci and typ_ci >= 3 else None
        going = cells[3] if typ_ci and typ_ci >= 4 else None
        cl = cells[4] if typ_ci and typ_ci >= 5 else None
        # OR: last cell that is a bare 2-3 digit int (handicap mark); else None
        or_val = None
        for c in reversed(cells[typ_ci + 2:] if typ_ci else []):
            if re.fullmatch(r"\d{2,3}", c):
                or_val = int(c); break
            if c == "-":
                break
        # SP (decimal) for this prior run: fractional/Evens cell after POS/beaten
        sp_dec = None
        for c in (cells[typ_ci + 2:] if typ_ci else []):
            mm = re.fullmatch(r"(\d{1,3})/(\d{1,2})(?:\s*[jcf]{1,2})?", c)
            if mm:
                sp_dec = round(int(mm.group(1)) / int(mm.group(2)) + 1, 2); break
            if re.fullmatch(r"Ev(en)?s?(?:\s*[jcf]{1,2})?", c, re.I):
                sp_dec = 2.0; break
        rows.append({"date": cells[0], "course": course, "dist": dist,
                     "going": going, "cl": cl, "type": typ.upper(),
                     "pos_token": tok,
                     "field": int(pm.group(2)) if pm.group(2) else None,
                     "finish_pos": int(tok) if completed else None,
                     "completed": completed, "or": or_val, "sp_dec": sp_dec})
        if limit and len(rows) >= limit:
            break
    return rows


def jumping_record_from_rows(form_rows: list[dict], discipline: str = "hurdle") -> dict:
    want = "H" if discipline == "hurdle" else ("C" if discipline == "chase" else None)
    disc_rows = [r for r in form_rows if (want is None or r["type"] == want)]
    jumps_rows = [r for r in form_rows if r["type"] in ("H", "C")]
    n = len(disc_rows)
    completions = sum(1 for r in disc_rows if r["completed"])
    last5 = jumps_rows[:5]
    falls = ur = pu = jump_errors = 0
    breakdown = {}
    score = 100.0
    for i, r in enumerate(last5):
        info = NONCOMPLETION.get(r["pos_token"])
        if info:
            breakdown[info["label"]] = breakdown.get(info["label"], 0) + 1
            if r["pos_token"] == "F": falls += 1
            elif r["pos_token"] == "UR": ur += 1
            elif r["pos_token"] == "PU": pu += 1
            if info["jump_error"]: jump_errors += 1
            score -= 22.0 * info["severity"] * ((5 - i) / 5.0)
    return {
        "discipline": discipline, "hurdle_starts": n,
        "hurdle_completions": completions,
        "completion_rate": round(completions / n, 3) if n else None,
        "falls_last5": falls, "unseated_last5": ur, "pulled_up_last5": pu,
        "jump_errors_last5": jump_errors,
        "noncompletion_breakdown_last5": breakdown,
        "jumping_reliability_score": round(max(0.0, score), 1),
    }


def parse_or_trajectory(text: str, limit: int = 6) -> list:
    """OR column per form row (trails SP), most-recent first. int or None('-')."""
    ors = []
    for m in re.finditer(r"\n(\d{1,3}/\d{1,2}|Evens|SP)\n(\d{2,3}|-)\n", text):
        tok = m.group(2)
        ors.append(int(tok) if tok.isdigit() else None)
        if len(ors) >= limit:
            break
    return ors


def country_from_profile(text_with_hrefs: str) -> str | None:
    """IRE vs ENG from the FIRST /racecourses/{ireland|uk}/ link (the most
    recent run = this race's course). Robust jurisdiction source."""
    m = re.search(r"/racecourses/(ireland|uk)/", text_with_hrefs)
    if not m:
        return None
    return "IRE" if m.group(1) == "ireland" else "ENG"


def _norm(name: str) -> str:
    s = re.sub(r"\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE|ITY|UK|United Kingdom|Ireland|France)\)",
               "", str(name or ""), flags=re.I)
    s = s.replace("'", "").replace("\u2019", "")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()
