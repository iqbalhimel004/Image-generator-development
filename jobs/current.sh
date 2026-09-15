# JOB 15: [B] fetch sdxl-vae-fp16-fix to Volume, golden backup, deploy VAE+Realism-preset version, stop stale containers, bench. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow huggingface_hub
echo "=== VAE weights -> volume ==="
python3 - <<'PY'
from huggingface_hub import snapshot_download
p = snapshot_download("madebyollin/sdxl-vae-fp16-fix", local_dir="/tmp/vae", allow_patterns=["config.json", "diffusion_pytorch_model.safetensors"])
import os; print(p, os.listdir(p))
PY
python3 tools/volsync.py upload juggernaut-models /tmp/vae /sdxl-vae-fp16-fix | tail -3

echo "=== golden backup + deploy ==="
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
echo "Golden $STAMP: Hires Refine version (pre VAE/Realism preset). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -2
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1

echo "=== stop stale containers ==="
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop "$cid" 2>&1 | tail -1
done
sleep 10

echo "=== bench: VAE + realism preset ==="
OUT=results/bench/03_vae_preset; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py vaepreset tools/cases_vae_preset.json "$OUT" 2>&1 | grep -vE "^\s+[0-9]+% Diffusion" | tail -60
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/03_vae_preset | tail -2
find "$OUT" -name "*.png" -delete; ls -la "$OUT"
