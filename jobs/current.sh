# JOB 57: [B] READ-ONLY follow-up: does the with_options pool restore its snapshot on the 2nd cold start? + cold ready() timing. No deploy. A untouched.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet pillow 2>&1 | tail -1
stopall() { for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1; done; }
stopall; sleep 10
echo "== A2) 2nd COLD via with_options (web path) =="; S=$(date +%s); BENCH_WITH_OPTIONS=1 python3 tools/bench.py optcold2 tools/cases_cold.json /tmp/b5 2>&1 | tail -1; echo "A2 wall=$(( $(date +%s) - S ))s"
stopall; sleep 10
echo "== E) cold ready() only, with_options pool =="; python3 - <<'PY'
import modal, time
M = modal.Cls.from_name("juggernaut-ragnarok-web", "Model").with_options(gpu="L4", max_containers=1, scaledown_window=300)
t=time.monotonic(); M().ready.remote(); print(f"ready() cold: {time.monotonic()-t:.1f}s")
t=time.monotonic(); M().ready.remote(); print(f"ready() warm: {time.monotonic()-t:.2f}s")
PY
echo "== F) translator cold/warm =="; python3 - <<'PY'
import modal, time
T = modal.Cls.from_name("juggernaut-ragnarok-web", "BengaliTranslator")
t=time.monotonic(); r=T().translate_fields.remote("একটি লাল আপেল", "", "", ""); print(f"translate cold: {time.monotonic()-t:.1f}s engine={r[4] if len(r)>4 else '?'}")
t=time.monotonic(); r=T().translate_fields.remote("একটি সবুজ আপেল", "", "", ""); print(f"translate warm: {time.monotonic()-t:.1f}s")
PY
echo "== G) web container cold (HTTP) =="; for i in 1 2; do S=$(date +%s%N); curl -s -o /dev/null -w "http %{http_code} " -u iqbal:Test123 --max-time 120 https://iqbal-himel018--juggernaut-ragnarok-web-web.modal.run/auth/ping; echo "$(( ($(date +%s%N) - S)/1000000 )) ms"; done
stopall
echo done
