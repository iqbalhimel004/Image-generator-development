# JOB 30: [B] read app logs around inpaint attempts (read-only). A untouched.
set -u
export MODAL_PROFILE=account-b
timeout 45 modal app logs juggernaut-ragnarok-web 2>&1 | grep -vE "^\s*$" | grep -iE -B3 -A25 "Traceback|Error|inpaint|ImageEditor|predict" | tail -150 || true
