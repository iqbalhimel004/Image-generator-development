#!/usr/bin/env python3
"""Worker-level inpaint test: masks on a bench image, saves before/after/mask sheets."""
import io, json, os, sys, time
import modal
from PIL import Image, ImageDraw

out_dir = sys.argv[1]; os.makedirs(out_dir, exist_ok=True)
vol = modal.Volume.from_name("juggernaut-models")
src = b"".join(vol.read_file("outputs/realism_bench/05_models/p2_realvis.png"))
img = Image.open(io.BytesIO(src)).convert("RGB"); W, H = img.size
print("source", img.size)

def box_mask(rel):
    m = Image.new("L", (W, H), 0); d = ImageDraw.Draw(m)
    d.rectangle([int(W*rel[0]), int(H*rel[1]), int(W*rel[2]), int(H*rel[3])], fill=255); return m

cases = [
  {"name": "saree_green", "mask": (0.22, 0.42, 0.80, 1.0), "prompt": "deep emerald green silk saree with a thin golden zari border, natural fabric folds, soft daylight", "strength": 0.6, "blur": 12, "pad": 64},
  {"name": "saree_blue_strong", "mask": (0.22, 0.42, 0.80, 1.0), "prompt": "royal blue cotton saree with white block-print pattern, natural fabric folds, soft daylight", "strength": 0.85, "blur": 12, "pad": 64},
  {"name": "add_sunglasses", "mask": (0.42, 0.20, 0.62, 0.30), "prompt": "black aviator sunglasses on her face, realistic reflections, photo", "strength": 1.0, "blur": 8, "pad": 96},
  {"name": "bg_left_basket", "mask": (0.0, 0.55, 0.22, 1.0), "prompt": "a wooden cart stacked with ripe mangoes at a street market, soft daylight", "strength": 1.0, "blur": 16, "pad": 96},
]
Model = modal.Cls.from_name("juggernaut-ragnarok-web", "Model"); worker = Model()
ib = io.BytesIO(); img.save(ib, "PNG"); image_png = ib.getvalue()
index = []
for c in cases:
    m = box_mask(c["mask"]); mb = io.BytesIO(); m.save(mb, "PNG")
    t0 = time.monotonic(); payload = None; last = ""
    for ev in worker.inpaint_one_progress.remote_gen(image_png, mb.getvalue(), c["prompt"], "cartoon, painting, blurry, deformed", "DPM++ 2M SDE Karras", 34, 4.0, c["strength"], c["blur"], c["pad"], 777, True, False, 0.25, 12, "RealVisXL V5.0"):
        if ev[2] != last: print(f"   {ev[1]:>3}% {ev[2]}", flush=True); last = ev[2]
        if ev[0] == "done": payload = ev[3]
        if ev[0] == "error": print("ERROR", ev[2])
    secs = time.monotonic() - t0
    if payload is None: index.append({"name": c["name"], "error": True}); continue
    res = Image.open(io.BytesIO(payload[0])).convert("RGB")
    res.save(os.path.join(out_dir, f"{c['name']}.png"))
    # sheet: original with mask overlay | result
    ov = img.copy(); red = Image.new("RGB", (W, H), (255, 0, 0)); ov = Image.composite(Image.blend(ov, red, 0.45), ov, m)
    sheet = Image.new("RGB", (W*2, H)); sheet.paste(ov, (0, 0)); sheet.paste(res, (W, 0)); sheet.thumbnail((1800, 1800)); sheet.save(os.path.join(out_dir, f"{c['name']}_sheet.jpg"), quality=86)
    print(f"=== {c['name']} done in {secs:.1f}s", flush=True)
    index.append({"name": c["name"], "seconds": round(secs, 1), **{k: c[k] for k in ("prompt", "strength", "blur", "pad", "mask")}})
json.dump(index, open(os.path.join(out_dir, "index.json"), "w"), indent=1)
print("INDEX:", json.dumps(index))
