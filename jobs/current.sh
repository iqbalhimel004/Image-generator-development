# JOB 12: [B] realism benchmark - baseline (Fast preset) vs Highest Quality preset vs steps30/cfg4.5. Fixed seeds. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
OUT=results/bench/01_baseline
rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py baseline tools/cases_baseline.json "$OUT" 2>&1 | tail -80
echo "=== keep originals in B volume, only previews in git ==="
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/01_baseline | tail -3
find "$OUT" -name "*.png" -delete
du -sh "$OUT"; ls -la "$OUT"
