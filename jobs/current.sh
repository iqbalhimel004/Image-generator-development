# JOB 63: [B] build test -> golden backup -> deploy AUDIT 2026-09-22 fixes (inpaint dilation 190x faster, inpaint 2.4 MP budget, atomic auth.json, delete/commit truth, .part reclaim, hidden-tab ping) -> stop old containers -> PRE-WARM web GPU pool. A untouched.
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
echo "Golden $STAMP — state BEFORE audit 2026-09-22 fixes (job 63). Rollback: modal deploy juggernaut_app.py" > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -2
modal deploy app/juggernaut_app.py 2>&1 | tail -4
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force 2>&1 | tail -1
for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do
  echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1
done
sleep 5
echo "== PRE-WARM web GPU pool (snapshot creation; scaledown must equal GPU_SCALEDOWN_SECONDS in the app) =="; S=$(date +%s); BENCH_WITH_OPTIONS=1 BENCH_SCALEDOWN=300 python3 tools/bench.py prewarm tools/cases_cold.json /tmp/pw 2>&1 | tail -1; echo "prewarm wall=$(( $(date +%s) - S ))s"
echo done
