#!/usr/bin/env python3
"""Exercise the Inpaint UI handler through the Gradio API (same path as the browser)."""
import io, os, re, sys, time
from PIL import Image, ImageDraw
from gradio_client import Client, handle_file

out_dir = sys.argv[1]; os.makedirs(out_dir, exist_ok=True)
src = open("app/juggernaut_app.py").read()
user = re.search(r'UI_USER = "([^"]+)"', src).group(1); pw = re.search(r'UI_PASSWORD = "([^"]+)"', src).group(1)
url = "https://iqbal-himel018--juggernaut-ragnarok-web-web.modal.run/"

# test image: simulate a large phone photo (3000x4380) like a real user
base = Image.open("/tmp/p2.png").convert("RGB")
big = base.resize((3000, 4380), Image.LANCZOS); big.save("/tmp/big.jpg", quality=90)
W, H = big.size
mask = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(mask)
d.rounded_rectangle([int(W*0.25), int(H*0.45), int(W*0.78), int(H*0.98)], radius=200, fill=(255, 255, 255, 255))
mask.save("/tmp/mask_layer.png")
comp = big.copy(); comp.paste((255, 255, 255), mask=mask.split()[-1]); comp.save("/tmp/composite_white.jpg", quality=92)

import base64, httpx
hdr = {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}
for attempt in range(12):  # warm up the web container (basic-auth app, not gradio login)
    try:
        r = httpx.get(url, headers=hdr, timeout=60); print("warm-up GET", r.status_code, flush=True)
        if r.status_code == 200: break
    except Exception as e:
        print("warm-up retry", attempt, repr(e)[:80], flush=True)
    time.sleep(8)
client = Client(url, headers=hdr, verbose=False, httpx_kwargs={"timeout": 120})
print("api endpoints:", [k for k in client.view_api(return_format="dict")["named_endpoints"].keys()][:8])

def run(tag, editor):
    t0 = time.monotonic(); last = None
    job = client.submit(editor, "royal blue silk saree with golden zari border, natural fabric folds", "cartoon, blurry, deformed",
                        0.85, 12, 64, 30, 4.0, 777, 1, False, 0.25,
                        "L4 | 24 GB | $0.80/h", "DPM++ 2M SDE Karras", True, False, "RealVisXL V5.0",
                        api_name="/inpaint_stream")
    try:
        for o in job.outputs():
            last = o
            prog = str(o[3])[:80].replace("\n", " ") if isinstance(o, (list, tuple)) and len(o) > 3 else str(o)[:80]
            print(f"   [{tag}] {time.monotonic()-t0:5.1f}s {prog}", flush=True)
        final = job.result(timeout=900)
        if last is None:
            last = final
    except Exception as e:
        print(f"   [{tag}] EXCEPTION: {repr(e)[:400]}", flush=True)
        try:
            print(f"   [{tag}] status: {job.status()}", flush=True)
        except Exception:
            pass
    res = last[4] if last and len(last) > 4 else None
    path = res.get("path") if isinstance(res, dict) else res
    print(f"=== {tag}: done in {time.monotonic()-t0:.1f}s result={path}", flush=True)
    if path and os.path.exists(path):
        im = Image.open(path); print(f"   result size {im.size}"); im.thumbnail((1024, 1024)); im.save(os.path.join(out_dir, f"{tag}.jpg"), quality=86)

run("layers_mask", {"background": handle_file("/tmp/big.jpg"), "layers": [handle_file("/tmp/mask_layer.png")], "composite": handle_file("/tmp/big.jpg")})
run("composite_only", {"background": handle_file("/tmp/big.jpg"), "layers": [], "composite": handle_file("/tmp/composite_white.jpg")})
