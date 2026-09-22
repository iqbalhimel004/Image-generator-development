# JOB 62: [B] MAINTENANCE + BENCH ONLY — no deploy, no container stop, no prewarm. (1) Remove the orphaned LCM LoRA file left on the models Volume by the pre-#13 Delete bug and confirm /loras contents. (2) Re-bench Detail Tweaker XL @0.7 on Juggernaut (Fast + Ultra, 2 prompts) -> results/bench/09_lora_dt. Job 60 (deploy) is restored in the next commit.
set -u
export MODAL_PROFILE=account-b
python3 -m pip install --quiet modal pillow 2>&1 | tail -1
echo "== /loras BEFORE =="; modal volume ls juggernaut-models /loras 2>&1 | tail -6
echo "== remove orphan LCM file (entry already deleted from registry) =="
modal volume rm juggernaut-models /loras/LCM_LoRA_SDXL.safetensors 2>&1 | tail -2 || echo "rm returned non-zero (file may already be gone)"
echo "== /loras AFTER =="; modal volume ls juggernaut-models /loras 2>&1 | tail -6
echo "== registry (models.json) =="; modal volume get juggernaut-models /models.json /tmp/models_probe.json 2>/dev/null || true
python3 - <<'PY'
import json, subprocess, tempfile, os
# registry lives on the CONFIG volume; read it via the SDK for a consistency check
import modal
vol = modal.Volume.from_name("aperture-config")
data = b"".join(vol.read_file("models.json"))
reg = json.loads(data)
for m in reg.get("models", []):
    print(f"   {m.get('name'):28} kind={m.get('kind','checkpoint'):10} status={m.get('status')}")
names = {m.get("name") for m in reg.get("models", [])}
assert "LCM LoRA SDXL" not in names, "LCM entry unexpectedly present"
assert "Detail Tweaker XL" in names, "Detail Tweaker entry missing"
print("registry consistency OK")
PY
python3 -m py_compile tools/bench.py && echo "bench syntax OK"
mkdir -p results/bench/09_lora_dt
echo "== DETAIL TWEAKER XL @0.7 BENCH (L4, scaledown 300) =="; S=$(date +%s)
BENCH_WITH_OPTIONS=1 BENCH_SCALEDOWN=300 python3 tools/bench.py lora_dt tools/cases_lora_dt.json results/bench/09_lora_dt 2>&1 | grep -vE "DeprecationWarning|warnings.warn" | tail -40
echo "bench wall=$(( $(date +%s) - S ))s"
ls -la results/bench/09_lora_dt | tail -12
echo done
