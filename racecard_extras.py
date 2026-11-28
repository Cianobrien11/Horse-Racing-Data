"""racecard_extras.py - per-runner racecard extras from the Racing TV racecard page (already fetched by the
morning freeze, so no extra requests): draw, saddlecloth, jockey, jockey claim, trainer, weight, headgear, OR.

Card block layout (innerText, verified Kempton 25 Nov 2026):
  saddlecloth / (draw) / form / NAME / [(IRE)] / [days since run] / J: / jockey [n(lb)] / T: / trainer / age / st-lb / [headgear] / [OR n]
"""
import re


def parse_card_runners(txt):
    """Works for flat cards (saddle / (draw) / form / NAME) AND jumps cards, which have NO draw line
    (saddle / form / NAME / [(IRE)] / [days] / [C, D, CD, BF] / J:). Anchors on each 'J:' line and walks back
    to the name. The later odds table repeats saddle / NAME / J: / T: with no age or weight - those blocks are
    skipped by requiring an st-lb weight just after the trainer. First block per horse wins."""
    L = [l.strip() for l in (txt or "").split("\n") if l.strip()]
    out = {}
    skip = re.compile(r"^\([A-Z]{2,3}\)$|^\d{1,4}$|^(?:C|D|CD|BF|C/D)$")
    for i, l in enumerate(L):
        if l != "J:" or i < 2: continue
        rest = L[i + 4:i + 10]
        wt = next((s for s in rest if re.fullmatch(r"\d{1,2}-\d{1,2}", s)), None)
        if not wt: continue
        j = i - 1
        while j >= 0 and skip.match(L[j]): j -= 1
        if j < 0 or not re.search(r"[A-Za-z]{2}", L[j]): continue
        name = L[j]
        draw = None; saddle = None
        k = j - 1
        if k >= 0 and re.fullmatch(r"[0-9PFURBDCO/\-]{1,8}", L[k]) and not re.fullmatch(r"\(\d{1,2}\)", L[k]): k -= 1   # form figures
        if k >= 0 and re.fullmatch(r"\((\d{1,2})\)", L[k]): draw = int(L[k][1:-1]); k -= 1
        if k >= 0 and re.fullmatch(r"\d{1,2}|NR", L[k]): saddle = L[k]
        jk = L[i + 1] if i + 1 < len(L) else ""
        tr = L[i + 3] if i + 3 < len(L) and L[i + 2] == "T:" else None
        cm = re.search(r"\(?(\d{1,2})\s*\(?lb\)", jk)
        hg = next((s for s in rest if re.fullmatch(r"(?:[a-z]{1,2}\d?|ht|tt|cp|tb|e/s)", s)), None)
        orv = next((int(s[3:]) for s in rest if re.fullmatch(r"OR \d{2,3}", s)), None)
        badges = [L[q] for q in range(j + 1, i) if re.fullmatch(r"C|D|CD|BF|C/D", L[q])]
        if "C" in badges and "D" in badges: badges = ["CD"] + [b for b in badges if b not in ("C", "D")]
        hi = next((q for q in range(i + 4, min(i + 10, len(L))) if re.fullmatch(r"(?:[a-z]{1,2}\d?|ht|tt|cp|tb|e/s)", L[q])), None)
        first_time = bool(hi is not None and hi + 1 < len(L) and L[hi + 1] == "1")
        key = nkey(name)
        if key in out: continue
        out[key] = dict(name=name, draw=draw, saddle=saddle,
                        jockey=None if jk == "Non Runner" else re.sub(r"\s*\(?\d{1,2}\s*\(?lb\)", "", jk).strip(),
                        claim=int(cm.group(1)) if cm else 0, trainer=tr, nr=(jk == "Non Runner" or saddle == "NR"),
                        weight_lbs=int(wt.split("-")[0]) * 14 + int(wt.split("-")[1]), headgear=hg, or_card=orv,
                        badges=badges, first_time=first_time, wind_op=bool(hg and "w" in hg and first_time))
    return out


def nkey(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def attach(runners, card):
    """Copy card extras onto frozen runners (matched by name)."""
    for h in runners:
        c = card.get(nkey(h["horse"]))
        if not c: continue
        h["card"] = {k: c.get(k) for k in ("draw", "saddle", "jockey", "claim", "trainer", "weight_lbs", "headgear", "nr", "badges", "first_time", "wind_op")}
        if not h.get("trainer") and c.get("trainer"): h["trainer"] = c["trainer"]
    ws = [h["card"]["weight_lbs"] - (h["card"].get("claim") or 0) for h in runners if (h.get("card") or {}).get("weight_lbs")]
    top = max(ws) if ws else None
    for h in runners:
        c = h.get("card") or {}
        if c.get("weight_lbs") and top:
            c["weight_carried"] = c["weight_lbs"] - (c.get("claim") or 0)
            c["vs_top"] = c["weight_carried"] - top
    return runners
