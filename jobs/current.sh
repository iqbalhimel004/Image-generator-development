# JOB 34: [B] UI-path inpaint test via gradio_client (with exception reporting). No deploy. A untouched.
set -u
export MODAL_PROFILE=account-b
pip install -q pillow "gradio_client>=1.12,<2" httpx
python3 -c "
import modal; v=modal.Volume.from_name('juggernaut-models'); open('/tmp/p2.png','wb').write(b''.join(v.read_file('outputs/realism_bench/05_models/p2_realvis.png'))); print('ok')"
OUT=results/bench/07_inpaint_ui; rm -rf "$OUT"; mkdir -p "$OUT"
time python3 tools/inpaint_ui_test.py "$OUT" 2>&1 | tail -50
ls -la "$OUT"
echo "=== logs ==="; timeout 30 modal app logs juggernaut-ragnarok-web 2>&1 | grep -E "JUGGERNAUT_INPAINT|Traceback|Error" | tail -12 || true
