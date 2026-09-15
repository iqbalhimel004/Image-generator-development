# JOB 23: [B] measure cold start twice on the SAME deployed version (no deploy). Read-only + 2 tiny test images. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow
stopall(){ for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do modal container stop --yes "$cid" >/dev/null 2>&1; echo "stopped $cid"; done; }
echo "=== previous startup timings / snapshot messages in logs ==="
timeout 40 modal app logs juggernaut-ragnarok-web 2>&1 | grep -iE "STARTUP_TIMING|snapshot|restor" | tail -30 || true
echo "=== cold start #1 (first run after deploy) ==="; stopall; sleep 20
mkdir -p /tmp/c1 /tmp/c2
python3 tools/bench.py cold1 tools/cases_cold.json /tmp/c1 2>&1 | grep -E "Preparing GPU|done|INDEX"
echo "=== cold start #2 (same version, container stopped in between) ==="; stopall; sleep 20
python3 tools/bench.py cold2 tools/cases_cold.json /tmp/c2 2>&1 | grep -E "Preparing GPU|done|INDEX"
echo "=== startup timing lines after the two runs ==="
timeout 40 modal app logs juggernaut-ragnarok-web 2>&1 | grep -iE "STARTUP_TIMING|snapshot|restor|translator ready" | tail -40 || true
stopall
