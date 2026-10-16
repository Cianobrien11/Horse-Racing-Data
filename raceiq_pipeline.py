"""
raceiq_pipeline.py  —  Reusable "any race" Racing TV Race IQ extractor + workbook builder.

Point it at ANY Racing TV racecard URL (…/racecards/{YYYY-MM-DD}/{course}/{time})
and it will:
  1. Read the racecard  -> list of runners + each horse's profile URL
  2. Read each profile   -> that horse's last-N result-page URLs (default 3)
  3. Visit each UNIQUE result page -> parse the Race IQ "By Horse" block
     (0-20MPH / Stride Length / FSP / Top Speed, each with within-race rank)
     + finishing position + field size + optional furlong sectionals
  4. Aggregate -> per-horse summary (last-N averages & ranks)
  5. Build a multi-sheet .xlsx (Summary / Full Detail / Sectionals / Read Me)

IMPORTANT — browser dependency
------------------------------
Race IQ data is rendered client-side, so plain HTTP (requests/url_fetch) returns
only the nav shell. This module therefore needs a *browser fetcher*: a callable
`fetch(url) -> page_text` that navigates to the URL in a real browser, waits for
the async "By Horse" table, and returns the rendered page text.

In an Amazon Quick session the browser tools are injected into run_python as e.g.
`DUB_TX8HX4K64XS_browser_navigate` / `_browser_read_page`. Build a fetcher with
`make_browser_fetcher(nav, read_page, wait)` and pass it to `run_pipeline(...)`.

Legitimate non-scrape alternative: Total Performance Data (tpd.zone) is the B2B
source of these figures — see run_pipeline(..., note) if you license it.

Pure-Python parsing/aggregation/Excel below has NO browser dependency and is unit-testable.
"""
from __future__ import annotations
import re, os, json, datetime as _dt

# --------------------------------------------------------------------------
# Name handling
# --------------------------------------------------------------------------
_COUNTRY = re.compile(r'\s*\((?:IRE|GB|USA|FR|GER|JPN|AUS|NZ|CAN|SAF|UAE|ITY|SPA|BRZ|ARG|CHI|HUN|POL|SWE|TUR|KOR|HK)\)\s*', re.I)

def normalize_horse_name(name: str) -> str:
    """Strip country suffix, apostrophes/punctuation, collapse spaces, lowercase."""
    if not name:
        return ""
    s = _COUNTRY.sub('', str(name))
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()
    return re.sub(r'\s+', ' ', s)

# --------------------------------------------------------------------------
# Racecard + profile link extraction (regex over rendered page text/markdown)
# --------------------------------------------------------------------------
_PROFILE_RE = re.compile(r'/profiles/horse/[a-z0-9-]+')
_RESULT_RE  = re.compile(r'/results/\d{4}-\d{2}-\d{2}/[a-z0-9-]+/\d{3,4}')
BASE = "https://www.racingtv.com"

def extract_profile_links(text: str) -> list[str]:
    seen = []
    for m in _PROFILE_RE.findall(text):
        if m not in seen:
            seen.append(m)
    return seen

def extract_result_links(text: str, limit: int | None = 3) -> list[str]:
    seen = []
    for m in _RESULT_RE.findall(text):
        if m not in seen:
            seen.append(m)
    return seen[:limit] if limit else seen

def extract_runner_names(text: str) -> dict[str, str]:
    """Map profile_path -> display name from a racecard markdown block.
    Racing TV renders '[Horse Name 26D](/profiles/horse/slug)'. We capture the
    anchor text and strip the trailing 'days since run' token (e.g. '26D','14')."""
    out = {}
    for m in re.finditer(r'\[([^\]]+?)\]\((/profiles/horse/[a-z0-9-]+)\)', text):
        label, path = m.group(1).strip(), m.group(2)
        # drop trailing days token like '26D' / '14' / '102'
        label = re.sub(r'\s*\d+[A-Za-z]?$', '', label).strip()
        if path not in out and label and not label.startswith('J:') and not label.startswith('T:'):
            out[path] = label
    return out

def parse_race_meta(text: str) -> dict:
    """Pull race title/class/distance/going from the racecard header text."""
    meta = {}
    m = re.search(r'#\s*(\d{1,2}:\d{2})\s+([A-Za-z ]+)', text)
    if m:
        meta['time'] = m.group(1); meta['course'] = m.group(2).strip()
    m = re.search(r'###\s*([^\n]+Handicap[^\n]*|[^\n]*Stakes[^\n]*|[^\n]*Maiden[^\n]*)', text)
    if m: meta['race_name'] = m.group(1).strip()
    m = re.search(r'(\dYO\+?[^\n]*?\d+[fy][^\n]*?)(?:Winner|\(|$)', text)
    if m: meta['conditions'] = m.group(1).strip()
    return meta

# --------------------------------------------------------------------------
# Race IQ "By Horse" parsing  (each metric independent; some races omit 0-20MPH)
# --------------------------------------------------------------------------
_ORD = r'(?:ST|ND|RD|TH)'
_METRICS = [
    ('0-20MPH',       'S',   'accel_rank',  'accel_s'),
    ('Stride Length', 'M',   'stride_rank', 'stride_m'),
    ('FSP',           '%',   'fsp_rank',    'fsp_pct'),
    ('Top Speed',     'MPH', 'topspd_rank', 'topspd_mph'),
]

def parse_raceiq_by_horse_block(text: str, horse_names: list[str] | None = None) -> dict:
    """Parse the 'By Horse' Race IQ block. Returns {display_name: {key: value,...}}.
    If horse_names given, only those (matched by normalized name) are returned."""
    i = text.find('By Horse')
    if i < 0:
        return {}
    block = text[i:]
    j = block.find('Timing Data')
    if j > 0:
        block = block[:j]
    headers = [m.start() for m in re.finditer(r'METRIC\nRANK\nDATA', block)]
    names = []
    for pos in headers:
        pre = block[:pos].rstrip('\n')
        names.append(pre.split('\n')[-1].strip())
    out = {}
    for k, pos in enumerate(headers):
        start = pos + len('METRIC\nRANK\nDATA')
        end = headers[k + 1] if k + 1 < len(headers) else len(block)
        seg = block[start:end]
        d = {}
        for metric, unit, rk, vk in _METRICS:
            # Racing TV renders the value and its unit either joined ("3.00S") or
            # split across lines ("3.00\nS"); \s* tolerates both layouts.
            mm = re.search(re.escape(metric) + r'\n(\d+)\n' + _ORD + r'\n([\d.]+)\s*' + re.escape(unit), seg)
            if mm:
                d[rk] = int(mm.group(1)); d[vk] = float(mm.group(2))
        if d:
            out[names[k]] = d
    if horse_names:
        want = {normalize_horse_name(h): h for h in horse_names}
        filtered = {}
        for disp, metrics in out.items():
            nd = normalize_horse_name(disp)
            for wn, orig in want.items():
                if nd == wn or wn in nd or nd in wn:
                    filtered[disp] = metrics; break
        return filtered
    return out

def parse_field_size(text: str) -> int | None:
    m = re.search(r'(\d+)\s*ran', text)
    return int(m.group(1)) if m else None

def parse_vspar(text: str) -> dict:
    """Extract the Sectionals pace header: Time Index, Meeting Avg, Vs.Par (s).
    Vs.Par negative = faster than par (truly-run race); positive = slow race.
    Ported verbatim from the v2 research crawler (crawl_full_v2.parse_vspar),
    unit-tested there against captured Racing TV result-page sample strings."""
    out = {}
    m = re.search(r"Time Index:\s*\n?\s*([\d.]+)\s*/\s*10", text)
    if m:
        out["time_index"] = float(m.group(1))
    m = re.search(r"Meeting Avg:\s*\n?\s*([\d.]+)", text)
    if m:
        out["meeting_avg"] = float(m.group(1))
    m = re.search(r"Vs\.?Par:\s*\n?\s*([+-]?[\d.]+)s", text)
    if m:
        out["vs_par_s"] = float(m.group(1))
    return out

def parse_finish_pos(text: str, horse: str) -> int | None:
    ordmap = {f"{n}{s}": n for n, s in
              [(1,'st'),(2,'nd'),(3,'rd')] + [(k,'th') for k in range(4,21)]}
    for m in re.finditer(r'\n(1st|2nd|3rd|\d+th)\n', text):
        seg = text[m.start():m.start()+120]
        if normalize_horse_name(horse) in normalize_horse_name(seg):
            return ordmap.get(m.group(1))
    return None

# --------------------------------------------------------------------------
# Sectionals (furlong splits + running position per furlong) — optional
# --------------------------------------------------------------------------
def parse_sectionals(text: str, horse: str, fsp_hint: float | None = None) -> dict | None:
    """Parse the per-furlong split block for one horse from the Timing Data section.
    Returns {'total_time', 'fsp', 'splits':[{'furlong','time','pos','gap'}]} or None.

    Sectional split-blocks appear in FINISHING ORDER, each terminated by
    'Nm, NN.NNs\\nFSP: NN.NN%'. Rather than align by the (fragile) Pos list, we
    anchor on each block's own FSP and match it to the horse's FSP from the
    By Horse block (`fsp_hint`), which is unique per horse within a race. If no
    hint is given we fall back to Pos-list order (best effort)."""
    ti = text.find('Timing Data')
    if ti < 0:
        return None
    block = text[ti:]
    totals = list(re.finditer(r'(\d+m,\s*[\d.]+s)\nFSP:\s*([\d.]+)%', block))
    if not totals:
        return None

    def splits_before(end_pos, start_pos):
        seg = block[max(start_pos, 0):end_pos]
        out = []
        for fm, mm in enumerate(
                re.finditer(r'([\d]{1,2}\.\d{2})\n(\d+)(?:st|nd|rd|th)\s*\|\s*\+([\d.]+)', seg),
                start=1):
            out.append({'furlong': fm, 'time': float(mm.group(1)),
                        'pos': int(mm.group(2)), 'gap': float(mm.group(3))})
        return out

    idx = None
    if fsp_hint is not None:
        best, bestd = None, 1e9
        for n, t in enumerate(totals):
            d = abs(float(t.group(2)) - float(fsp_hint))
            if d < bestd:
                bestd, best = d, n
        if bestd <= 0.3:          # FSP values are to 2dp and unique within a race
            idx = best
    if idx is None:               # fallback: Pos-list order (may miss winner row)
        pos_names = re.findall(r'\n(?:1st|2nd|3rd|\d+th)\n[^\n]*\n\d+\n\(\d+\)\n([^\n]+)', block)
        hn = normalize_horse_name(horse)
        for n, nm in enumerate(pos_names):
            if normalize_horse_name(nm) == hn or hn in normalize_horse_name(nm):
                idx = n
                break
    if idx is None or idx >= len(totals):
        return None
    seg_start = totals[idx-1].end() if idx > 0 else block.find('Total Time')
    return {'total_time': totals[idx].group(1), 'fsp': float(totals[idx].group(2)),
            'splits': splits_before(totals[idx].end(), seg_start)}

# --------------------------------------------------------------------------
# Browser fetcher factory
# --------------------------------------------------------------------------
def make_browser_fetcher(nav, read_page, wait=None, wait_text='RACEiQ COMPARISON',
                         wait_ms=9000, retries=2):
    """Return fetch(url)->text using injected browser tool callables.
    `read_page` is preferred (waits for async content); falls back cleanly."""
    def fetch(url):
        txt = ""
        for _ in range(retries):
            nav(url=url)
            if wait is not None:
                try:
                    wait(condition="text_visible", text=wait_text, timeout=wait_ms)
                except Exception:
                    pass
            r = read_page()
            txt = (r.get('text') or r.get('raw_text') or '') if isinstance(r, dict) else str(r)
            if 'By Horse' in txt or 'RACEiQ COMPARISON' in txt or '/results/' in txt or '/profiles/horse/' in txt:
                break
        return txt
    return fetch

# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def run_pipeline(racecard_url: str, fetch, out_xlsx: str, last_n: int = 3,
                 want_sectionals: bool = True, progress=print) -> dict:
    """Full crawl+parse+build. `fetch(url)->text` must be browser-backed.
    Returns the assembled data dict (also written to out_xlsx)."""
    progress(f"[1/5] Reading racecard: {racecard_url}")
    card_txt = fetch(racecard_url)
    meta = parse_race_meta(card_txt)
    runners = extract_runner_names(card_txt)          # profile_path -> name
    if not runners:                                    # fallback: links only
        runners = {p: p.split('/')[-1].replace('-', ' ').title()
                   for p in extract_profile_links(card_txt)}
    progress(f"      {len(runners)} runners found")

    # last-N result links per horse
    last3 = {}
    for path, name in runners.items():
        prof_txt = fetch(BASE + path)
        last3[name] = extract_result_links(prof_txt, limit=last_n)
        progress(f"      {name}: {len(last3[name])} recent races")

    # unique result pages
    unique = {}
    for name, links in last3.items():
        for l in links:
            unique.setdefault(l, []).append(name)
    progress(f"[2/5] {len(unique)} unique result pages to fetch")

    pages = {}
    for n, path in enumerate(unique, 1):
        pages[path] = fetch(BASE + path)
        progress(f"      ({n}/{len(unique)}) {path}")

    progress("[3/5] Parsing Race IQ + sectionals")
    records, sect_rows = [], []
    for name, links in last3.items():
        for ridx, path in enumerate(links, 1):
            txt = pages.get(path, "")
            iq = parse_raceiq_by_horse_block(txt, [name])
            metrics = next(iter(iq.values()), {})
            rec = {'horse': name, 'race_idx': ridx, 'path': path,
                   'field_size': parse_field_size(txt),
                   'finish_pos': parse_finish_pos(txt, name)}
            rec.update(metrics)
            # Race-level pace context (same for every runner on this result page).
            # vs_par_s negative = truly-run race; positive = slowly-run. Used by
            # the pace-adjusted FSP feature (iq_fsp_pace_adj) in raceiq_amr.
            rec.update(parse_vspar(txt))
            records.append(rec)
            if want_sectionals:
                s = parse_sectionals(txt, name, fsp_hint=metrics.get('fsp_pct'))
                if s:
                    for sp in s['splits']:
                        sect_rows.append({'horse': name, 'race_idx': ridx, 'path': path,
                                          'total_time': s['total_time'], 'fsp': s['fsp'], **sp})

    progress("[4/5] Aggregating")
    data = {'meta': meta, 'generated': _dt.datetime.now().isoformat(timespec='seconds'),
            'records': records, 'sectionals': sect_rows, 'last_n': last_n,
            'racecard_url': racecard_url}

    progress(f"[5/5] Building workbook -> {out_xlsx}")
    build_workbook(data, out_xlsx)
    data['out_xlsx'] = out_xlsx
    return data

# --------------------------------------------------------------------------
# Aggregation + Excel
# --------------------------------------------------------------------------
def summarize(records):
    import pandas as pd, numpy as np
    df = pd.DataFrame(records)
    rows = []
    for horse, g in df.groupby('horse', sort=False):
        g = g.sort_values('race_idx')
        row = {'Horse': horse,
               'Finishes': '-'.join('?' if pd.isna(x) else str(int(x)) for x in g['finish_pos'])}
        for vk, label in [('topspd_mph','Avg TopSpd(mph)'), ('fsp_pct','Avg FSP%'),
                          ('stride_m','Avg Stride(m)'), ('accel_s','Avg Accel(s)')]:
            row[label] = round(g[vk].mean(), 2) if vk in g and g[vk].notna().any() else np.nan
        row['Best FSP%'] = round(g['fsp_pct'].max(), 2) if 'fsp_pct' in g and g['fsp_pct'].notna().any() else np.nan
        for rk, label in [('topspd_rank','Avg TopSpd Rank'), ('fsp_rank','Avg FSP Rank'),
                          ('stride_rank','Avg Stride Rank')]:
            row[label] = round(g[rk].mean(), 1) if rk in g and g[rk].notna().any() else np.nan
        rows.append(row)
    return pd.DataFrame(rows)

def build_workbook(data: dict, out_xlsx: str):
    import xlsxwriter, pandas as pd, numpy as np
    try:
        from excel_write import set_cell_range, cell, valid_save
        HAVE_HELPERS = True
    except Exception:
        HAVE_HELPERS = False

    os.makedirs(os.path.dirname(out_xlsx) or '.', exist_ok=True)
    df = pd.DataFrame(data['records'])
    sumdf = summarize(data['records'])
    wb = xlsxwriter.Workbook(out_xlsx)
    hdr = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF',
                         'border': 1, 'align': 'center', 'valign': 'vcenter', 'text_wrap': True})
    dat = wb.add_format({'border': 1, 'align': 'center'})
    datl = wb.add_format({'border': 1, 'align': 'left', 'bold': True})

    # Summary
    ws = wb.add_worksheet('Summary')
    meta = data.get('meta', {})
    title = f"{meta.get('time','')} {meta.get('course','')} — {meta.get('race_name','Race IQ review')}".strip()
    ws.write('A1', title, wb.add_format({'bold': True, 'font_size': 14}))
    ws.write('A2', f"Race IQ averages over each horse's last {data.get('last_n',3)} runs. "
                   "Finishes most-recent-first. Ranks within-race (1=best). "
                   f"Generated {data.get('generated','')}.",
             wb.add_format({'italic': True, 'font_size': 9, 'font_color': '#555555'}))
    cols = list(sumdf.columns)
    _write_df(wb, ws, 'Summary', sumdf, cols, 3, hdr, dat, datl, HAVE_HELPERS)
    ws.set_column('A:A', 19); ws.set_column('B:B', 10); ws.set_column('C:K', 12)
    ws.freeze_panes(4, 1)

    # Full Detail
    ws2 = wb.add_worksheet('Full Detail')
    dcols = ['horse','race_idx','path','finish_pos','field_size',
             'accel_s','accel_rank','stride_m','stride_rank','fsp_pct','fsp_rank','topspd_mph','topspd_rank']
    dcols = [c for c in dcols if c in df.columns]
    _write_df(wb, ws2, 'Full Detail', df[dcols], dcols, 0, hdr, dat, datl, HAVE_HELPERS)
    ws2.set_column('A:A', 19); ws2.set_column('C:C', 34); ws2.freeze_panes(1, 1)

    # Sectionals
    if data.get('sectionals'):
        ws3 = wb.add_worksheet('Sectionals')
        sdf = pd.DataFrame(data['sectionals'])
        scols = ['horse','race_idx','path','furlong','time','pos','gap','fsp','total_time']
        scols = [c for c in scols if c in sdf.columns]
        _write_df(wb, ws3, 'Sectionals', sdf[scols], scols, 0, hdr, dat, datl, HAVE_HELPERS)
        ws3.set_column('A:A', 19); ws3.set_column('C:C', 34); ws3.freeze_panes(1, 1)

    # Read Me
    ws4 = wb.add_worksheet('Read Me')
    ws4.set_column('A:A', 22); ws4.set_column('B:B', 95)
    ws4.write('A1', 'Racing TV "Race IQ" metrics', wb.add_format({'bold': True, 'font_size': 13}))
    tw = wb.add_format({'text_wrap': True, 'valign': 'top', 'border': 1})
    kf = wb.add_format({'bold': True, 'border': 1, 'valign': 'top'})
    bb = wb.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF', 'border': 1})
    ws4.write('A3', 'Metric', bb); ws4.write('B3', 'Definition', bb)
    rm = [('0-20 MPH (Accel)', 'Seconds to reach 20mph from start. LOWER = sharper early speed. Missing on some turf races.'),
          ('Stride Length', 'Average stride in metres. Read with cadence; longer is not automatically better.'),
          ('Finishing Speed % (FSP)', 'Closing speed vs own race average. >100% = quickened. Par ~101.6%. Most predictive single metric.'),
          ('Top Speed', 'Peak mph in the race. Compare WITHIN a race only (course/going differ).'),
          ('Rank', 'Each metric has a within-race rank (1 = best in field that day) — fairer across a horse\'s different races.'),
          ('Finishes', 'Last-3 finishing positions, most-recent-first.'),
          ('Source', 'Racing TV result pages (RaceiQ "By Horse"). Underlying data provider: Total Performance Data (tpd.zone).')]
    for i, (k, v) in enumerate(rm):
        ws4.write(3+i, 0, k, kf); ws4.write(3+i, 1, v, tw)

    if HAVE_HELPERS:
        valid_save(wb, out_xlsx)
    else:
        wb.close()
    return out_xlsx

def _write_df(wb, ws, sheet, df, cols, start_row, hdr, dat, datl, have_helpers):
    import pandas as pd
    vals = [list(cols)] + df.where(pd.notna(df), '').values.tolist()
    nrow, ncol = len(df), len(cols)
    if have_helpers:
        from excel_write import set_cell_range, cell
        styles = [[hdr]*ncol]
        for _ in range(nrow):
            r = [dat]*ncol
            r = list(r); r[0] = datl
            styles.append(r)
        rng = f"'{sheet}'!{cell(start_row,0)}:{cell(start_row+nrow,ncol-1)}"
        set_cell_range(wb, rng, values=vals, styles=styles)
    else:
        for c, name in enumerate(cols):
            ws.write(start_row, c, name, hdr)
        for ri, row in enumerate(df.where(pd.notna(df), '').values.tolist(), 1):
            for c, v in enumerate(row):
                ws.write(start_row+ri, c, v, datl if c == 0 else dat)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description="Build a Race IQ workbook from a Racing TV racecard URL.")
    ap.add_argument('racecard_url')
    ap.add_argument('-o', '--out', default='RaceIQ.xlsx')
    ap.add_argument('-n', '--last-n', type=int, default=3)
    ap.add_argument('--no-sectionals', action='store_true')
    args = ap.parse_args()
    print("This module needs a browser-backed fetcher; run it from an Amazon Quick "
          "session via run_pipeline(url, make_browser_fetcher(nav, read_page, wait), out).")
