#!/usr/bin/env bash
# ci_save.sh "<label>" - commit whatever the job has produced so far and push it. Safe to call after every step.
set +e
label="$1"
OUT="predictions handicap_forward_log.jsonl scorecard_forward_log.jsonl handicap_lessons.json style_history_live.json connections_log.jsonl hurdle_data/raceiq_history.json hurdle_data/style_history.json factor_table.json forward_tests.json combo_table.json odds_model.json odds_calibration.json shadow_compare.json box_record.json"
git config user.name "scorecard-bot"
git config user.email "actions@users.noreply.github.com"
git config core.autocrlf false
# 1. which output files did THIS run create or change? (never touch anything else)
CHANGED=$(git status --porcelain --untracked-files=all -- $OUT | sed -E 's/^.. //; s/^"//; s/"$//' | grep -v '^predictions/status.json$' || true)
if [ -z "$CHANGED" ]; then echo "[save] nothing new ($label)"; fi
TMP=$(mktemp -d)
for f in $CHANGED; do [ -f "$f" ] && mkdir -p "$TMP/$(dirname "$f")" && cp "$f" "$TMP/$f"; done
for i in 1 2 3 4 5 6; do
  git fetch -q origin main || { sleep 15; continue; }
  git reset -q --hard origin/main
  for f in $CHANGED; do [ -f "$TMP/$f" ] && mkdir -p "$(dirname "$f")" && cp "$TMP/$f" "$f"; done
  # 2. status line is updated on top of GitHub's latest copy (merged, not overwritten)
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

  git add -- $CHANGED predictions/status.json 2>/dev/null
  if git diff --cached --quiet; then echo "[save] nothing to push ($label)"; exit 0; fi
  git commit -q -m "auto: $label $(date -u +%Y-%m-%dT%H:%MZ)"
  if git push -q origin HEAD:main; then echo "[save] Saved to GitHub ($label): $(echo $CHANGED | wc -w) file(s)"; exit 0; fi
  echo "[save] push attempt $i rejected - retrying"; sleep 15
done
echo "PUSH FAILED ($label) - results not saved"; exit 1
