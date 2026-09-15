# JOB 02: read-only — pull source code from account-a volume, list sizes (no containers, zero GPU cost)
set -u
modal profile activate account-a >/dev/null
mkdir -p results/source_a results/source_a/backups

echo "--- volume juggernaut-models: detailed listing ---"
modal volume ls juggernaut-models / --json 2>&1 || modal volume ls juggernaut-models / 2>&1
for d in adetailer outputs __pycache__; do
  echo "--- juggernaut-models/$d ---"
  modal volume ls "juggernaut-models" "/$d" --json 2>&1 | head -80 || true
done

echo "--- volume juggernaut-backups: detailed listing ---"
modal volume ls juggernaut-backups / --json 2>&1 || true
for d in golden prechange; do
  echo "--- juggernaut-backups/$d ---"
  modal volume ls juggernaut-backups "/$d" --json 2>&1 | head -80 || true
done

echo "--- downloading .py sources ---"
modal volume get juggernaut-models /juggernaut_app.py results/source_a/juggernaut_app.py --force 2>&1
for f in juggernaut_app_backup_before_bn_translation.py juggernaut_app_backup_before_stop_time.py juggernaut_app_backup_before_gpu_warmup.py juggernaut_app_backup_before_gpu_selector.py juggernaut_app_backup_before_progress.py juggernaut_app_backup_v2.py; do
  modal volume get juggernaut-models "/$f" "results/source_a/backups/$f" --force 2>&1
done
echo "--- downloading backup volume python files (if any) ---"
modal volume get juggernaut-backups /golden results/source_a/golden --force 2>&1 | tail -20 || true
modal volume get juggernaut-backups /prechange results/source_a/prechange --force 2>&1 | tail -20 || true
# keep only small text files from backup volume in git
find results/source_a -type f -size +2M -print -delete

echo "--- stopped/all apps (if supported) ---"
modal app list --help 2>&1 | grep -iE "all|stopped" || true

echo "--- sizes ---"
du -ah results/source_a | sort -k2
echo "--- head of main source ---"
head -80 results/source_a/juggernaut_app.py
