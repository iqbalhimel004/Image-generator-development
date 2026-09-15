# JOB 01: read-only inspection of both accounts (no containers started, zero GPU cost)
set -u
for p in account-a account-b; do
  echo; echo "################ $p ################"
  modal profile activate "$p" >/dev/null
  echo "--- profile ---";       modal profile list 2>&1
  echo "--- environments ---";  modal environment list 2>&1
  echo "--- apps ---";          modal app list 2>&1
  echo "--- volumes ---";       modal volume list 2>&1
  echo "--- secrets ---";       modal secret list 2>&1
  echo "--- images ---";        modal image list 2>&1 | head -40
done

echo; echo "################ account-a: app details ################"
modal profile activate account-a >/dev/null
modal app list --json 2>/dev/null > /tmp/apps.json || true
python3 - <<'EOF'
import json, subprocess
try:
    apps = json.load(open("/tmp/apps.json"))
except Exception as e:
    print("no json app list:", e); apps = []
for a in apps:
    name = a.get("Name") or a.get("name") or a.get("Description") or a.get("description")
    print(f"\n=== app: {name} | state={a.get('State') or a.get('state')} | id={a.get('App ID') or a.get('app_id')}")
    print(subprocess.run(["modal", "app", "history", name], capture_output=True, text=True).stdout[-3000:])
EOF

echo; echo "################ account-a: volume contents ################"
modal volume list --json 2>/dev/null > /tmp/vols.json || true
python3 - <<'EOF'
import json, subprocess
try:
    vols = json.load(open("/tmp/vols.json"))
except Exception as e:
    print("no json volume list:", e); vols = []
for v in vols:
    name = v.get("Name") or v.get("name")
    print(f"\n=== volume: {name}")
    print(subprocess.run(["modal", "volume", "ls", name, "/"], capture_output=True, text=True).stdout[-4000:])
EOF
