"""racecard_extras.py - per-runner racecard extras from the Racing TV racecard page (already fetched by the
morning freeze, so no extra requests): draw, saddlecloth, jockey, jockey claim, trainer, weight, headgear, OR.

Card block layout (innerText, verified Kempton 25 Nov 2026):
  saddlecloth / (draw) / form / NAME / [(IRE)] / [days since run] / J: / jockey [n(lb)] / T: / trainer / age / st-lb / [headgear] / [OR n]
"""
import re


def parse_card_runners(txt):
    L = [l.strip() for l in (txt or "").split("\n") if l.strip()]
    out = {}
    for i, l in enumerate(L):
        if l != "J:" or i < 3: continue
        k = next((j for j in range(i - 1, max(-1, i - 7), -1) if re.fullmatch(r"\((\d{1,2})\)", L[j])), None)
        if k is None: continue                      # odds-table block (no draw) - skip
        draw = int(L[k][1:-1]); saddle = L[k - 1] if k >= 1 else None
        name = next((L[j] for j in range(k + 1, i) if re.search(r"[A-Za-z]{2}", L[j]) and not re.fullmatch(r"\([A-Z]{2,3}\)", L[j])), None)
        if not name: continue
        jk = L[i + 1] if i + 1 < len(L) else ""
        tr = L[i + 3] if i + 3 < len(L) and L[i + 2] == "T:" else None
        cm = re.search(r"\s*(\d{1,2})\(lb\)", jk)
        rest = L[i + 4:i + 10]
        wt = next((s for s in rest if re.fullmatch(r"\d{1,2}-\d{1,2}", s)), None)
        hg = next((s for s in rest if re.fullmatch(r"(?:[a-z]{1,2}\d?|ht|tt|cp|b|v|p|h|e/s)", s)), None)
        orv = next((int(s[3:]) for s in rest if re.fullmatch(r"OR \d{2,3}", s)), None)
        out[nkey(name)] = dict(name=name, draw=draw, saddle=saddle, jockey=re.sub(r"\s*\d{1,2}\(lb\)", "", jk) if jk != "Non Runner" else None,
                               claim=int(cm.group(1)) if cm else 0, trainer=tr, nr=(jk == "Non Runner" or saddle == "NR"),
                               weight_lbs=(int(wt.split("-")[0]) * 14 + int(wt.split("-")[1])) if wt else None, headgear=hg, or_card=orv)
    return out


def nkey(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\([A-Z]{2,3}\)", "", s or "").lower())


def attach(runners, card):
    """Copy card extras onto frozen runners (matched by name)."""
    for h in runners:
        c = card.get(nkey(h["horse"]))
        if not c: continue
        h["card"] = {k: c[k] for k in ("draw", "saddle", "jockey", "claim", "trainer", "weight_lbs", "headgear", "nr")}
        if not h.get("trainer") and c.get("trainer"): h["trainer"] = c["trainer"]
    ws = [h["card"]["weight_lbs"] - (h["card"].get("claim") or 0) for h in runners if (h.get("card") or {}).get("weight_lbs")]
    top = max(ws) if ws else None
    for h in runners:
        c = h.get("card") or {}
        if c.get("weight_lbs") and top:
            c["weight_carried"] = c["weight_lbs"] - (c.get("claim") or 0)
            c["vs_top"] = c["weight_carried"] - top
    return runners
