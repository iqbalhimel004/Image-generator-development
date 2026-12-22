# JOB 64: [B] Compact gallery previews. Keep Modal A's pinned source intact.
set -euo pipefail
export MODAL_PROFILE=account-b
python3 -m pip install --quiet "modal==1.5.5" "gradio==5.49.1" fastapi pillow
# Apply only in this runner. Restore the shared file even on test/deploy failure.
git diff --quiet HEAD -- app/juggernaut_app.py
git apply --check tools/modal_b_preview.patch
git apply tools/modal_b_preview.patch
trap 'git apply -R tools/modal_b_preview.patch' EXIT
python3 -m py_compile app/juggernaut_app.py
python3 tools/test_modal_b_preview.py
python3 tools/ui_build_test.py app/juggernaut_app.py app/baseline_prev.py > /tmp/uitest.log 2>&1 || {
    tail -15 /tmp/uitest.log
    exit 1
}
grep 'UI_BUILD_TEST PASS' /tmp/uitest.log
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
backup="/tmp/golden/stable-$STAMP"
mkdir -p "$backup"
python3 tools/volsync.py download juggernaut-models /juggernaut_app.py "$backup"
test -s "$backup/juggernaut_app.py"
echo "Before B gallery update. Rollback: modal deploy juggernaut_app.py" > "$backup/RESTORE_POINT.txt"
python3 tools/volsync.py upload juggernaut-backups "$backup" "/golden/stable-$STAMP"
modal deploy app/juggernaut_app.py
modal volume put juggernaut-models app/juggernaut_app.py /juggernaut_app.py --force
echo "B preview deployment complete"
