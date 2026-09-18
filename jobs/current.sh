# JOB 56b: [B] READ-ONLY cold-start diagnosis (no deploy). Measures cold/warm generation via with_options variant (web path) and plain Model, captures container logs. A untouched.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet pillow 2>&1 | tail -1
echo "== deploy history (most recent first) =="; modal app history juggernaut-ragnarok-web 2>&1 | head -25
echo "== containers now =="; modal container list 2>&1 | head -10
stopall() { for cid in $(modal container list --json 2>/dev/null | python3 -c "import json,sys; [print(c.get('Container ID') or c.get('container_id')) for c in json.load(sys.stdin) if 'juggernaut' in json.dumps(c)]"); do echo "stopping $cid"; modal container stop --yes "$cid" 2>&1 | tail -1; done; }
stopall; sleep 8
( timeout 600 modal app logs juggernaut-ragnarok-web --timestamps > /tmp/applogs.txt 2>&1 & ) ; sleep 5
echo "== A) COLD via with_options (web path) =="; S=$(date +%s); BENCH_WITH_OPTIONS=1 python3 tools/bench.py optcold tools/cases_cold.json /tmp/b1 2>&1 | grep -v "^   " | tail -3; echo "A wall=$(( $(date +%s) - S ))s"
echo "== B) WARM via with_options =="; S=$(date +%s); BENCH_WITH_OPTIONS=1 python3 tools/bench.py optwarm tools/cases_cold.json /tmp/b2 2>&1 | tail -2; echo "B wall=$(( $(date +%s) - S ))s"
echo "== C) plain Model right after (is it the same container?) =="; S=$(date +%s); python3 tools/bench.py plain tools/cases_cold.json /tmp/b3 2>&1 | tail -2; echo "C wall=$(( $(date +%s) - S ))s"
echo "== containers after =="; modal container list 2>&1 | head -10
stopall; sleep 8
echo "== D) COLD via plain Model =="; S=$(date +%s); python3 tools/bench.py plaincold tools/cases_cold.json /tmp/b4 2>&1 | grep -v "^   " | tail -3; echo "D wall=$(( $(date +%s) - S ))s"
sleep 20
echo "== container logs: startup / snapshot lines =="; grep -iE "snapshot|JUGGERNAUT_STARTUP_TIMING stage=total|JUGGERNAUT_STARTUP_TIMING total|RUNTIME_READY|Runner|cold|restor|JUGGERNAUT_MODEL" /tmp/applogs.txt | head -60
echo "== all STARTUP_TIMING lines =="; grep -E "JUGGERNAUT_STARTUP_TIMING" /tmp/applogs.txt | head -40
echo "== log line count: $(wc -l < /tmp/applogs.txt) =="
stopall
echo done
