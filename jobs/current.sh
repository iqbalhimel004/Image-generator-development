# JOB 07: [B] golden backup of current app -> deploy Gemini translator version. A untouched.
set -u
export MODAL_PROFILE=account-b
modal profile current

echo "=== preflight: gemini-api-key secret present? ==="
if ! modal secret list 2>&1 | grep -q "gemini-api-key"; then
  echo "ABORT: Secret 'gemini-api-key' not found in account-b. Create it in Modal dashboard -> Secrets."
  modal secret list 2>&1
  exit 3
fi
echo "secret OK"

echo "=== golden backup of currently deployed source ==="
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
cp results/source_a/juggernaut_app.py /tmp/golden/stable-$STAMP/juggernaut_app.py
cat > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt <<EOF
Golden restore point created $STAMP UTC by migration runner (account B).
State: exact copy of account A app (juggernaut-ragnarok-web), verified working on B.
Next change: BengaliTranslator -> Gemini (translation + prompt enhancement) with opus-mt fallback.
Rollback: modal deploy this juggernaut_app.py
EOF
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -4

echo "=== deploy new version ==="
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
time modal deploy app/juggernaut_app.py 2>&1 | tail -30

echo "=== also store new source in juggernaut-models volume (like A did) ==="
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
modal app list 2>&1
