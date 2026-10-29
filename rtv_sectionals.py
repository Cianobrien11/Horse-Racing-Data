"""rtv_sectionals.py - parse Racing TV's SECTIONALS tab (innerText) for a race.

Layout (verified on Ayr 29 Jan 2026 3m hurdle):
  'Sectionals tutorial' / 'Pos.' / 'Horse Information'
  then per runner in finishing order:  <pos token> [<margin>] <saddlecloth> (<draw>) <name>
  then furlong headers '1f' .. 'Nf' and 'Total Time'
  then per runner, same order: N x ('<secs>' , '<pos> | +<gap>'), '<Xm, Ys>' total, 'FSP: <x>%',
  followed by chart-axis numbers (ignored).
Non-finishers (P/F/U...) may have fewer splits and no total.
"""
import re

POS_RE = re.compile(r"^(\d+)(?:st|nd|rd|th)$|^(P|PU|F|U|UR|R|RO|BD|SU|CO|RR|DSQ|REF)$", re.I)
SPLIT_T = re.compile(r"^\d{1,2}\.\d{2}$")
SPLIT_P = re.compile(r"^(\d+)(?:st|nd|rd|th)\s*\|\s*\+?(-?\d+\.\d+)$")
TOTAL = re.compile(r"^(?:(\d+)m,\s*)?(\d+(?:\.\d+)?)s$")
FSP = re.compile(r"^FSP:\s*(-?\d+(?:\.\d+)?)%$")


def parse_sectionals(text):
    """Returns {'furlongs': N, 'runners': [{pos, finish_pos, name, splits:[sec], pos_at:[int], gap_at:[float],
    total_s, fsp}]} or None if no sectional table."""
    if not text or "NO SECTIONALS AVAILABLE" in text.upper():
        return None
    i = text.find("Sectionals tutorial")
    if i < 0:
        return None
    lines = [l.strip() for l in text[i:].splitlines() if l.strip()]
    try:
        h = lines.index("Horse Information")
    except ValueError:
        return None
    # --- runner list until '1f'
    k = h + 1; names = []
    while k < len(lines) and lines[k] != "1f":
        m = POS_RE.match(lines[k])
        if m:
            tok = lines[k]; j = k + 1
            # skip margin, saddlecloth, (draw); name is the first line that isn't numeric/margin/(n)
            while j < len(lines) and (re.match(r"^\(\d+\)$", lines[j]) or re.match(r"^\d+$", lines[j])
                                      or re.search(r"\d\s*l$|^(Head|Nk|Neck|Shd|Short Head|Nse|Nose|Dht|Dist|Hd)$", lines[j], re.I)):
                j += 1
            if j < len(lines) and lines[j] != "1f":
                fp = int(m.group(1)) if m.group(1) else None
                names.append(dict(pos=tok, finish_pos=fp, name=lines[j]))
                k = j + 1; continue
        k += 1
    if k >= len(lines) or not names:
        return None
    # --- furlong headers
    nf = 0
    while k < len(lines) and re.match(r"^\d{1,2}f$", lines[k]):
        nf += 1; k += 1
    if k < len(lines) and lines[k] == "Total Time":
        k += 1
    # --- per-runner blocks
    blocks = []; cur = dict(splits=[], pos_at=[], gap_at=[], total_s=None, fsp=None)
    while k < len(lines) and len(blocks) < len(names):
        ln = lines[k]
        if SPLIT_T.match(ln) and k + 1 < len(lines) and SPLIT_P.match(lines[k + 1]):
            pm = SPLIT_P.match(lines[k + 1])
            cur["splits"].append(float(ln)); cur["pos_at"].append(int(pm.group(1))); cur["gap_at"].append(float(pm.group(2)))
            k += 2; continue
        tm = TOTAL.match(ln)
        if tm and cur["splits"]:
            cur["total_s"] = (int(tm.group(1)) if tm.group(1) else 0) * 60 + float(tm.group(2)); k += 1; continue
        fm = FSP.match(ln)
        if fm and cur["splits"]:
            cur["fsp"] = float(fm.group(1)); blocks.append(cur)
            cur = dict(splits=[], pos_at=[], gap_at=[], total_s=None, fsp=None); k += 1; continue
        # chart axis numbers / non-finisher end: a new block starts when a split appears after a gap
        if cur["splits"] and SPLIT_T.match(ln) is None and not re.match(r"^\d+$", ln):
            pass
        k += 1
    if cur["splits"]:
        blocks.append(cur)
    runners = []
    for n_, b in zip(names, blocks):
        runners.append({**n_, **b})
    for n_ in names[len(blocks):]:
        runners.append({**n_, "splits": [], "pos_at": [], "gap_at": [], "total_s": None, "fsp": None})
    return dict(furlongs=nf, runners=runners) if nf else None


def race_shape(sec):
    """Race-level pace figures from the LEADER's splits (min split per furlong, excluding furlong 1
    which includes the start). early = mean of furlongs 2..third, late = mean of final third."""
    if not sec: return None
    rs = [r for r in sec["runners"] if len(r["splits"]) == sec["furlongs"]]
    nf = sec["furlongs"]
    if len(rs) < 3 or nf < 9: return None
    lead = [min(r["splits"][f] for r in rs) for f in range(nf)]
    winner = next((r for r in rs if r.get("finish_pos") == 1), None)
    a = max(1, nf // 3)
    early = sum(lead[1:a + 1]) / a                    # sec per furlong, early
    mid = sum(lead[a + 1:nf - a]) / max(1, nf - 2 * a - 1)
    late = sum(lead[nf - a:]) / a
    out = dict(furlongs=nf, early_spf=round(early, 3), mid_spf=round(mid, 3), late_spf=round(late, 3),
               early_minus_late=round(early - late, 3), n_tracked=len(rs))
    if winner:
        out.update(win_total_s=winner["total_s"], win_fsp=winner["fsp"],
                   win_pos_early=winner["pos_at"][a] if len(winner["pos_at"]) > a else None,
                   win_pos_mid=winner["pos_at"][nf // 2] if len(winner["pos_at"]) > nf // 2 else None,
                   win_gap_early=winner["gap_at"][a] if len(winner["gap_at"]) > a else None)
    return out
