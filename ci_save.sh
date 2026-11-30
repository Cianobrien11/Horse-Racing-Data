#!/usr/bin/env bash
# ci_save.sh "<label>" - commit whatever the job has produced so far and push it. Safe to call after every step.
set +e
label="$1"
python - "$label" <<'PY'
import json, os, sys, glob, datetime as dt, zoneinfo
now = dt.datetime.now(zoneinfo.ZoneInfo("Europe/London"))
p = "predictions/status.json"
s = json.load(open(p)) if os.path.exists(p) else {}
lab = sys.argv[1]
def n_races(pat):
    fs = sorted(glob.glob(pat)); 
    if not fs: return None, None
    try: d = json.load(open(fs[-1], encoding="utf-8")); return os.path.basename(fs[-1]), len({r["race_id"] for r in d}) if isinstance(d, list) else None
    except Exception: return os.path.basename(fs[-1]), None
info = {"at": now.strftime("%Y-%m-%d %H:%M"), "run": os.environ.get("GITHUB_RUN_NUMBER")}
if lab.startswith("lock"): info["file"], info["races"] = n_races(f"predictions/handicap_{now.date().isoformat()}.json")
if lab.startswith("preview"): info["file"], info["races"] = n_races("predictions/handicap_preview_*.json")
if lab.startswith("settle") and os.path.exists("handicap_forward_log.jsonl"):
    info["settled_total"] = sum(1 for l in open("handicap_forward_log.jsonl", encoding="utf-8") if l.strip())
s[lab] = info
os.makedirs("predictions", exist_ok=True); json.dump(s, open(p, "w"), indent=1)
PY
git config user.name "scorecard-bot"
git config user.email "actions@users.noreply.github.com"
# Save = copy this job's output files aside, reset to the latest GitHub version, copy them back, commit, push.
# Never pulls into a dirty tree, so phantom line-ending changes or stray files can't block it.
OUT="predictions handicap_forward_log.jsonl scorecard_forward_log.jsonl handicap_lessons.json style_history_live.json connections_log.jsonl hurdle_data/raceiq_history.json hurdle_data/style_history.json"
TMP=$(mktemp -d)
for f in $OUT; do [ -e "$f" ] && mkdir -p "$TMP/$(dirname "$f")" && cp -r "$f" "$TMP/$f"; done
for i in 1 2 3 4 5 6; do
  git fetch -q origin main || { sleep 15; continue; }
  git reset -q --hard origin/main
  for f in $OUT; do [ -e "$TMP/$f" ] && mkdir -p "$(dirname "$f")" && rm -rf "$f" && cp -r "$TMP/$f" "$f"; done
  git add $OUT 2>/dev/null
  if git diff --cached --quiet; then echo "[save] nothing new ($label)"; exit 0; fi
  git commit -q -m "auto: $label $(date -u +%Y-%m-%dT%H:%MZ)"
  if git push -q origin HEAD:main; then echo "[save] Saved to GitHub ($label)"; exit 0; fi
  echo "[save] push attempt $i rejected - retrying"; sleep 15
done
echo "PUSH FAILED ($label) - results not saved"; git status --short | head -20; exit 1
