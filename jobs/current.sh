# JOB 58: [B] build test -> (if PASS) golden backup -> deploy v31 (speed plan: scaledown 600s GPU/web, page-open GPU wake, Gemini direct from web, working-model memory) -> stop containers -> PRE-WARM the web GPU pool (creates the snapshot so the user's first image is not 2 min). A untouched.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet "gradio==5.49.1" fastapi pillow 2>&1 | tail -1
python3 -m py_compile app/juggernaut_app.py && echo "syntax OK"
python3 tools/ui_build_test.py app/juggernaut_app.py app/baseline_prev.py > /tmp/uitest.log 2>&1
grep -v DeprecationError /tmp/uitest.log | tail -6
grep -q "UI_BUILD_TEST PASS" /tmp/uitest.log || { echo "BUILD TEST FAILED — not deploying"; exit 1; }
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py /tmp/golden/stable-$STAMP | tail -1
echo "Golden $STAMP — v30 idle logout + header (job 55). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -2
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
sleep 5
echo "== PRE-WARM web GPU pool (snapshot creation) =="; S=$(date +%s); BENCH_WITH_OPTIONS=1 BENCH_SCALEDOWN=600 python3 tools/bench.py prewarm tools/cases_cold.json /tmp/pw 2>&1 | tail -1; echo "prewarm wall=$(( $(date +%s) - S ))s"
echo "== direct Gemini check via web (login + tiny translation is exercised on first generation; here: ping only) =="; curl -s -o /dev/null -w "web http %{http_code}\n" -u iqbal:Test123 --max-time 120 https://iqbal-himel018--juggernaut-ragnarok-web-web.modal.run/auth/ping
echo done
