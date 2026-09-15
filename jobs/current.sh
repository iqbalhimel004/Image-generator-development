# JOB 04: deploy juggernaut app to account-b (unchanged source). Builds images (CPU only). A untouched.
set -u
modal profile activate account-b >/dev/null
modal profile current
echo "=== preflight: volume present? ==="
modal volume ls juggernaut-models / --json 2>&1 | grep -E '"filename"|"size"' | paste - - | head -20

echo "=== deploy ==="
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
time modal deploy app/juggernaut_app.py 2>&1 | tail -60

echo "=== apps in B ==="
modal app list 2>&1
echo "=== web url ==="
modal app list --json 2>/dev/null | head -40 || true
