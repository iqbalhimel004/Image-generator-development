# JOB 05: fix folder copies A -> B with Python SDK (adetailer, outputs, juggernaut-backups). A read-only.
set -u
X=/tmp/xfer2; mkdir -p $X

echo "=== [A] recursive listing ==="
export MODAL_PROFILE=account-a
python3 tools/volsync.py ls juggernaut-models /adetailer
python3 tools/volsync.py ls juggernaut-models /outputs | wc -l
python3 tools/volsync.py ls juggernaut-backups / | head -80

echo "=== [A] download ==="
python3 tools/volsync.py download juggernaut-models /adetailer $X/adetailer | tail -4
python3 tools/volsync.py download juggernaut-models /outputs $X/outputs | tail -3
python3 tools/volsync.py download juggernaut-backups / $X/backups_vol | tail -5
du -sh $X/*

echo "=== [B] remove bogus /outputs file, upload folders ==="
export MODAL_PROFILE=account-b
python3 tools/volsync.py rm juggernaut-models /outputs || true
python3 tools/volsync.py upload juggernaut-models $X/adetailer /adetailer
python3 tools/volsync.py upload juggernaut-models $X/outputs /outputs | head -5
python3 tools/volsync.py upload juggernaut-backups $X/backups_vol / | head -40

echo "=== [B] final listing juggernaut-models root ==="
modal volume ls juggernaut-models / --json 2>&1 | grep -E '"filename"|"size"' | paste - -
echo "=== [A] untouched check ==="
export MODAL_PROFILE=account-a
modal volume ls juggernaut-models / --json 2>&1 | grep -c filename
