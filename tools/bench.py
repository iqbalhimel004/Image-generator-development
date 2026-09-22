#!/usr/bin/env python3
"""Fixed-seed realism benchmark against the deployed juggernaut-ragnarok-web app.

Usage: MODAL_PROFILE=account-b python3 tools/bench.py <tag> <cases.json> <out_dir>

cases.json: list of {"name":..., "prompt":..., "negative":..., "seed":..., "cfg":{...}}
cfg keys (all optional, defaults = app "Fast" preset):
  mode, sampler, width, height, steps, cfg, upscale, detail_steps,
  face_detailer, face_prompt, face_confidence, hand_detailer, hand_prompt,
  hand_confidence, detail_strength
Saves <out_dir>/<name>.png (original) and <name>.jpg (max 1024px preview) + index.json
"""
import io, json, os, sys, time
import modal
from PIL import Image

tag, cases_path, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out_dir, exist_ok=True)
cases = json.load(open(cases_path))

DEFAULTS = dict(
    mode="Fast", sampler="DPM++ 2M SDE Karras", width=768, height=1024,
    steps=20, cfg=3.5, upscale=1.0, detail_steps=8,
    face_detailer=True, face_prompt="", face_confidence=0.30,
    hand_detailer=True, hand_prompt="", hand_confidence=0.30,
    detail_strength=0.20,
    hires_refine=False, refine_strength=0.30, refine_steps=12, use_fixed_vae=False,
    model_name="Juggernaut XL Ragnarok",
    lora_path="", lora_strength=0.8,   # optional per-case LoRA (kind="lora" entries in models.json)
)

Model = modal.Cls.from_name("juggernaut-ragnarok-web", "Model")
if os.environ.get("BENCH_WITH_OPTIONS") == "1":
    # Same code path as the web UI: a with_options() variant of the class.
    Model = Model.with_options(gpu=os.environ.get("BENCH_GPU", "L4"), max_containers=1, scaledown_window=int(os.environ.get("BENCH_SCALEDOWN", "600")))
    print("using Model.with_options(...) variant", flush=True)
worker = Model()
index = []

for case in cases:
    c = {**DEFAULTS, **case.get("cfg", {})}
    name = case["name"]
    print(f"\n=== [{tag}] {name} seed={case['seed']} {c['width']}x{c['height']} steps={c['steps']} cfg={c['cfg']} up={c['upscale']} refine={c['hires_refine']}/{c['refine_strength']}/{c['refine_steps']} sampler={c['sampler']} model={c['model_name']} lora={c['lora_path'] or '-'}@{c['lora_strength']}", flush=True)
    t0 = time.monotonic()
    payload = None
    last_stage = ""
    for event in worker.generate_one_progress.remote_gen(
        case["prompt"], case.get("negative", ""), c["mode"], c["sampler"],
        c["width"], c["height"], c["steps"], c["cfg"], c["upscale"], c["detail_steps"],
        int(case["seed"]), bool(c["face_detailer"]), c["face_prompt"], float(c["face_confidence"]),
        bool(c["hand_detailer"]), c["hand_prompt"], float(c["hand_confidence"]), float(c["detail_strength"]),
        bool(c["hires_refine"]), float(c["refine_strength"]), int(c["refine_steps"]),
        bool(c["use_fixed_vae"]), str(c["model_name"]),
        lora_path=str(c["lora_path"] or ""), lora_strength=float(c["lora_strength"]),
    ):
        kind, percent, stage = event[0], event[1], event[2]
        if stage != last_stage:
            print(f"   {percent:>3}% {stage}", flush=True)
            last_stage = stage
        if kind == "done":
            payload = event[3]
        elif kind == "error":
            print("   ERROR:", stage, flush=True)
    secs = time.monotonic() - t0
    if payload is None:
        index.append({"name": name, "error": True, "seconds": round(secs, 1)})
        continue
    png_bytes, seed_used, w, h = payload[0], payload[1], payload[2], payload[3]
    with open(os.path.join(out_dir, f"{name}.png"), "wb") as f:
        f.write(png_bytes)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    img.thumbnail((1024, 1024))
    img.save(os.path.join(out_dir, f"{name}.jpg"), quality=88)
    print(f"   done {w}x{h} seed={seed_used} in {secs:.1f}s", flush=True)
    index.append({"name": name, "seed": seed_used, "size": [w, h], "seconds": round(secs, 1), "cfg": c, "prompt": case["prompt"]})

json.dump(index, open(os.path.join(out_dir, "index.json"), "w"), indent=1, ensure_ascii=False)
print("\nINDEX:", json.dumps([{k: v for k, v in i.items() if k in ('name', 'seconds', 'size', 'error')} for i in index]))
