"""A-only preview optimization for a SHA-pinned, generated temporary app.

Does not edit app/juggernaut_app.py or deploy anything. The main model output
and the independent original-PNG download path are left unchanged.
"""
import ast
from pathlib import Path
import sys

GENERATED_NAME = "aperture_modal_a_generated.py"
OLD = (
    "                    _large_preview = (\n"
    "                        max(out_width, out_height) > 1280\n"
    "                        or (out_width * out_height) > 1500000\n"
    "                    )"
)
NEW = (
    "                    _large_preview = True  "
    "# Modal A gallery uses compact WebP at every resolution"
)


def patch_source(source: str) -> str:
    # Verify A isolation BEFORE touching the generated file. Anchor-count
    # checks reject future upstream changes and refuse double-patching.
    if 'APP_NAME = "aperture-studio-modal-a"' not in source:
        raise RuntimeError("Not an isolated Modal A application")
    if 'image.iqbalsir.tech' in source or 'APP_NAME = "juggernaut-ragnarok-web"' in source:
        raise RuntimeError("Refusing B source or production-domain content")
    if source.count(OLD) != 1 or source.count(NEW) != 0:
        raise RuntimeError("Unexpected or already modified gallery preview code")
    if source.count("gallery_media = _preview_path") != 1:
        raise RuntimeError("WebP preview filepath assignment changed")
    if source.count("download_paths.append(") < 1:
        raise RuntimeError("Original PNG download plumbing missing")
    if source.count('format="WEBP"') < 2:
        raise RuntimeError("Existing WebP preview logic missing")
    output = source.replace(OLD, NEW, 1)
    ast.parse(output, filename=GENERATED_NAME)
    return output


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 migration/modal_a_preview_patch.py /tmp/" + GENERATED_NAME)
    requested = Path(sys.argv[1])
    if (requested.is_symlink() or requested.name != GENERATED_NAME
            or requested.parent != Path("/tmp")
            or not requested.is_file()):
        raise RuntimeError("Only the generated /tmp Modal A entrypoint may be patched")
    original = requested.read_text(encoding="utf-8")
    patched = patch_source(original)
    requested.write_text(patched, encoding="utf-8")
    print("MODAL_A_COMPACT_WEBP_GALLERY_PATCHED=YES", flush=True)


if __name__ == "__main__":
    main()
