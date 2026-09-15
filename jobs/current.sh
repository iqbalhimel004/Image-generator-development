# JOB 27: [B] download 2 extra SDXL realism checkpoints (HF, public) into juggernaut-models Volume under /checkpoints. A untouched. No GPU.
set -u
export MODAL_PROFILE=account-b
pip install -q "huggingface_hub>=0.24"
df -h /tmp | tail -1
mkdir -p /tmp/ckpt
python3 - <<'PY'
import os, time, subprocess
from huggingface_hub import hf_hub_download
jobs = [
  ("SG161222/RealVisXL_V5.0", "RealVisXL_V5.0_fp16.safetensors"),
  ("cyberdelia/CyberRealisticXL", "CyberRealisticXLPlay_V10.0_FP16.safetensors"),
]
for repo, fn in jobs:
    t = time.time()
    p = hf_hub_download(repo, fn, local_dir="/tmp/ckpt")
    print(f"downloaded {fn} {os.path.getsize(p)/1e9:.2f} GB in {time.time()-t:.0f}s", flush=True)
    t = time.time()
    r = subprocess.run(["modal", "volume", "put", "juggernaut-models", p, f"/checkpoints/{fn}", "--force"], capture_output=True, text=True)
    print((r.stdout + r.stderr).strip()[-300:], f"| upload {time.time()-t:.0f}s", flush=True)
    os.remove(p)
PY
echo "=== volume /checkpoints ==="
python3 tools/volsync.py ls juggernaut-models /checkpoints
