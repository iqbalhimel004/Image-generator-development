# JOB 13: [B] golden backup -> deploy Hires Refine version -> bench refine (6 images). A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
cp app/juggernaut_app.py /tmp/golden/stable-$STAMP/juggernaut_app.new.py
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/cur >/dev/null 2>&1 || true
cp /tmp/golden/cur/juggernaut_app.py /tmp/golden/stable-$STAMP/juggernaut_app.py 2>/dev/null || cp app/juggernaut_app.py /tmp/golden/stable-$STAMP/juggernaut_app.py
echo "Golden $STAMP: Gemini translator version (pre Hires Refine). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -3
echo "=== deploy ==="
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -6
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
echo "=== bench: HQ + Hires Refine ==="
OUT=results/bench/02_refine; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/bench.py refine tools/cases_refine.json "$OUT" 2>&1 | grep -vE "^\s+[0-9]+% Diffusion" | tail -60
python3 tools/volsync.py upload juggernaut-models "$OUT" /outputs/realism_bench/02_refine | tail -2
find "$OUT" -name "*.png" -delete; ls -la "$OUT"
