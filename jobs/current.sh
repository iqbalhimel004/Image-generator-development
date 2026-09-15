# JOB 03: copy volumes A -> B (A read-only; B: create volumes + upload). No containers, no GPU.
set -u
X=/tmp/xfer; mkdir -p $X
df -h /tmp | tail -1

echo "=== [A] download juggernaut-models ==="
modal profile activate account-a >/dev/null
time modal volume get juggernaut-models /juggernautXL_ragnarokBy.safetensors $X/juggernautXL_ragnarokBy.safetensors --force 2>&1 | tail -3
modal volume get juggernaut-models /adetailer $X/adetailer --force 2>&1 | tail -3
modal volume get juggernaut-models /outputs $X/outputs --force 2>&1 | tail -3
for f in juggernaut_app.py first_test.png juggernaut_app_backup_before_bn_translation.py juggernaut_app_backup_before_stop_time.py juggernaut_app_backup_before_gpu_warmup.py juggernaut_app_backup_before_gpu_selector.py juggernaut_app_backup_before_progress.py juggernaut_app_backup_v2.py; do
  modal volume get juggernaut-models "/$f" "$X/$f" --force 2>&1 | tail -1
done
echo "=== [A] download juggernaut-backups ==="
modal volume get juggernaut-backups / $X/backups_vol --force 2>&1 | tail -3
echo "--- local copy ---"; du -sh $X/* $X/backups_vol/* 2>/dev/null; ls -la $X | head -30
find $X/backups_vol -type f | head -60

echo "=== [B] create volumes + upload ==="
modal profile activate account-b >/dev/null
modal volume create juggernaut-models 2>&1 || true
modal volume create juggernaut-backups 2>&1 || true
time modal volume put juggernaut-models $X/juggernautXL_ragnarokBy.safetensors /juggernautXL_ragnarokBy.safetensors --force 2>&1 | tail -3
modal volume put juggernaut-models $X/adetailer /adetailer --force 2>&1 | tail -3
modal volume put juggernaut-models $X/outputs /outputs --force 2>&1 | tail -3
for f in juggernaut_app.py first_test.png juggernaut_app_backup_before_bn_translation.py juggernaut_app_backup_before_stop_time.py juggernaut_app_backup_before_gpu_warmup.py juggernaut_app_backup_before_gpu_selector.py juggernaut_app_backup_before_progress.py juggernaut_app_backup_v2.py; do
  modal volume put juggernaut-models "$X/$f" "/$f" --force 2>&1 | tail -1
done
for d in $X/backups_vol/*; do
  [ -d "$d" ] && modal volume put juggernaut-backups "$d" "/$(basename $d)" --force 2>&1 | tail -1
done

echo "=== [B] verify ==="
modal volume ls juggernaut-models / --json 2>&1
modal volume ls juggernaut-models /adetailer --json 2>&1
modal volume ls juggernaut-backups / --json 2>&1
echo "=== [A] untouched check ==="
modal profile activate account-a >/dev/null
modal volume ls juggernaut-models / --json 2>&1 | grep -c filename
