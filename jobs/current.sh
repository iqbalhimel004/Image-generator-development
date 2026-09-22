# JOB 61: [B] BENCHMARK ONLY — no deploy, no container stop, no prewarm. Fixed-seed realism comparison: Juggernaut vs RealVisXL Lightning, Fast vs Ultra, ± LCM LoRA, on the same L4 with_options variant users hit. Results -> results/bench/08_realism (committed by the workflow). Job 60 (deploy) is restored in the next commit.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet modal pillow 2>&1 | tail -1
python3 -m py_compile tools/bench.py && echo "bench syntax OK"
python3 -c "import json; c=json.load(open('tools/cases_realism.json')); print('cases:', len(c), [x['name'] for x in c])"
mkdir -p results/bench/08_realism
echo "== REALISM BENCH (L4, scaledown 300 = app variant) =="; S=$(date +%s)
BENCH_WITH_OPTIONS=1 BENCH_SCALEDOWN=300 python3 tools/bench.py realism tools/cases_realism.json results/bench/08_realism 2>&1 | grep -vE "DeprecationWarning|warnings.warn" | tail -60
echo "bench wall=$(( $(date +%s) - S ))s"
ls -la results/bench/08_realism | tail -25
echo done
