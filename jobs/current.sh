# JOB 28: [B] golden backup -> deploy multi-model version -> stop stale containers -> bench 3 models x 2 prompts (HQ). A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
echo "=== checkpoints on volume ==="; python3 tools/volsync.py ls juggernaut-models /checkpoints
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
echo "Golden $STAMP — auto-grow boxes version (before multi-model dropdown). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -2
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
sleep 10
echo "=== bench: 3 models ==="
OUT=results/bench/05_models; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py models tools/cases_models.json "$OUT" 2>&1 | grep -vE "^\s+[0-9]+% Diffusion" | tail -50
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/05_models | tail -2
find "$OUT" -name "*.png" -delete; ls -la "$OUT"
echo "=== model load timings ==="
timeout 30 modal app logs juggernaut-ragnarok-web 2>&1 | grep -E "JUGGERNAUT_MODEL" | tail -12 || true
