# JOB 16: [B] golden backups, deploy "Ultra Realistic" preset version (VAE toggle hidden), bench ADetailer 0.35 + p3 ultra. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
echo "Golden $STAMP: Hires Refine + VAE/Realism toggles version (pre Ultra Realistic preset). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -3
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
echo "=== stop stale containers ==="
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
sleep 10
echo "=== bench: ultra + detailer 0.35 ==="
OUT=results/bench/04_ultra; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py ultra tools/cases_ultra.json "$OUT" 2>&1 | grep -vE "^\s+[0-9]+% Diffusion" | tail -40
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/04_ultra | tail -2
find "$OUT" -name "*.png" -delete; ls -la "$OUT"
echo "=== translator/worker logs (VAE loaded? refine?) ==="
timeout 30 modal app logs juggernaut-ragnarok-web 2>&1 | grep -E "VAE|REFINE|Fixed" | tail -8 || true
