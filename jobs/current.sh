# JOB 14: [B] stop stale (pre-deploy) containers, then bench HQ + Hires Refine (6 images). A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
echo "=== containers before ==="
modal container list 2>&1 | tail -8
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop "$cid" 2>&1 | tail -1
done
sleep 10
echo "=== bench: HQ + Hires Refine ==="
OUT=results/bench/02_refine; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py refine tools/cases_refine.json "$OUT" 2>&1 | grep -vE "^\s+[0-9]+% Diffusion" | tail -70
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/02_refine | tail -2
find "$OUT" -name "*.png" -delete; ls -la "$OUT"
