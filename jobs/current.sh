# JOB 19: [B] read app logs for the last error (read-only). A untouched.
set -u
export MODAL_PROFILE=account-b
timeout 40 modal app logs juggernaut-ragnarok-web 2>&1 | grep -vE "^\s*$" | grep -iE -B2 -A12 "Traceback|Error|error|exception" | tail -80 || true
echo "=== last 40 raw lines ==="
timeout 25 modal app logs juggernaut-ragnarok-web 2>&1 | tail -40 || true
