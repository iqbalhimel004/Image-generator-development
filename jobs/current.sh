# JOB 17: [B] final golden backup of the deployed realism version + status. Read-only otherwise. A untouched.
set -u
export MODAL_PROFILE=account-b
STAMP=$(date -u +%Y-%m-%d_%H-%M-%S)
mkdir -p /tmp/golden/stable-$STAMP
cp app/juggernaut_app.py /tmp/golden/stable-$STAMP/juggernaut_app.py
cat > /tmp/golden/stable-$STAMP/RESTORE_POINT.txt <<TXT
Golden $STAMP — FINAL realism version (deployed):
- Gemini translator (gemini-3.6-flash + fallbacks, opus-mt fallback)
- Hires Refine (toggle; strength/steps sliders)
- Realism Preset toggle; VAE fp16-fix (hidden, no benefit)
- New mode "Ultra Realistic" = HQ + Hires Refine 0.30/12 + Realism preset
Rollback: modal deploy juggernaut_app.py
TXT
python3 tools/volsync.py upload juggernaut-backups /tmp/golden/stable-$STAMP /golden/stable-$STAMP | tail -3
echo "=== golden snapshots in B ==="; python3 tools/volsync.py ls juggernaut-backups /golden | grep RESTORE
echo "=== apps ==="; modal app list 2>&1 | tail -5
echo "=== containers ==="; modal container list 2>&1 | tail -4
