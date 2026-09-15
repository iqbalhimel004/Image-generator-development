# JOB 06 (retry of 04): deploy juggernaut app to account-b (unchanged source). Builds images (CPU only). A untouched.
set -u
export MODAL_PROFILE=account-b
modal profile current
echo "=== preflight: volume present? ==="
modal volume ls juggernaut-models / --json 2>&1 | grep -E '"filename"|"size"' | paste - - | head -20

echo "=== deploy ==="
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
time modal deploy app/juggernaut_app.py 2>&1 | tail -80

echo "=== apps in B ==="
modal app list 2>&1
echo "=== apps json ==="
modal app list --json 2>/dev/null | head -60 || true
