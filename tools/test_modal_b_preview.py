"""Offline smoke test of the two patched gallery paths, without Modal or GPU."""
import io
import os
from pathlib import Path
import tempfile
import textwrap

from PIL import Image

source = Path("app/juggernaut_app.py").read_text()
assert 'APP_NAME = "juggernaut-ragnarok-web"' in source
assert 'PUBLIC_PROXY_HOSTS = ("image.iqbalsir.tech",)' in source
assert "if (s > 1 && loadOriginal) loadOriginal();" in source
assert "probe.src" not in source.split("function show(i) {")[1].split("function fetchForZoom")[0]

for w, h in [(768, 1024), (1024, 1024), (1280, 1024), (2048, 1536)]:
    image = Image.effect_noise((w, h), 45).convert("RGB")
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=1)
    png_bytes = buf.getvalue()
    for start, end in [
        ("_original_name = (", "gallery_items.append("),
        ("original_name = f\"inpaint_seed-", "seeds.append(str(used_seed))"),
    ]:
        a = source.index(start)
        block = textwrap.dedent(source[source.rfind("\n", 0, a)+1:source.index(end, a)])
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            env = dict(Image=Image, io=io, image=image, png_bytes=png_bytes,
                       _ip_os=os, _ui_os=os, _download_dir=folder, download_dir=folder,
                       out_width=w, out_height=h, out_w=w, out_h=h, used_seed=42,
                       _safe_session="test", safe_session="test", download_paths=paths,
                       _remember_originals=lambda session, items: None)
            exec(block, env)
            assert len(paths) == 1 and Path(paths[0]).read_bytes() == png_bytes
            with Image.open(env["gallery_media"]) as preview:
                preview.load()
                assert preview.format == "WEBP"
                assert preview.size == ((w, h) if w <= 1280 else (1280, 960))
                assert os.path.getsize(env["gallery_media"]) < len(png_bytes)
print("B gallery and byte-identical original PNG tests passed")
