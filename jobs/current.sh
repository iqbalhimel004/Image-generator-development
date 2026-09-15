# JOB 18: [B] golden backup (pre-hint version) -> deploy Gemini-hint + dedupe version -> stop stale containers. A untouched.
set -u
export MODAL_PROFILE=account-b
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
cat > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt <<TXT
Golden $STAMP — realism version with "Ultra Realistic" mode (before Gemini style-hint + dedupe).
Rollback: modal deploy juggernaut_app.py
TXT
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -3
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
echo "=== golden snapshots ==="; python3 tools/volsync.py ls juggernaut-backups /golden | grep RESTORE
