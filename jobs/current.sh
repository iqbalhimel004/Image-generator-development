# JOB 32: [B] golden backup -> deploy (mask fallback via composite diff) -> stop containers -> UI-path inpaint test via gradio_client. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow "gradio_client>=1.12,<2"
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
echo "Golden $STAMP — inpaint v2 (upload shrink) before composite-diff mask fallback. Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -2
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
sleep 15
echo "=== fetch test image ==="
python3 -c "
import modal; v=modal.Volume.from_name('juggernaut-models'); open('/tmp/p2.png','wb').write(b''.join(v.read_file('outputs/realism_bench/05_models/p2_realvis.png'))); print('ok')"
echo "=== UI-path inpaint test ==="
OUT=results/bench/07_inpaint_ui; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/inpaint_ui_test.py "$OUT" 2>&1 | tail -40
ls -la "$OUT"
echo "=== logs ==="; timeout 30 modal app logs juggernaut-ragnarok-web 2>&1 | grep -E "JUGGERNAUT_INPAINT|shrunk|Traceback|Error" | tail -12 || true
