#!/usr/bin/env python3
"""Prove app.dilate_mask is byte-identical to PIL's ImageFilter.MaxFilter.

Loads the real function out of app/juggernaut_app.py (by AST, so the module's
Modal objects are never constructed) and compares it against PIL on a matrix of
masks and filter sizes, including the cases the inpaint path actually produces.

Run:  python3 tools/dilate_mask_test.py [path/to/juggernaut_app.py]
"""
import ast
import sys

import numpy as np
from PIL import Image, ImageFilter

APP = sys.argv[1] if len(sys.argv) > 1 else "app/juggernaut_app.py"


def load_dilate_mask(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "dilate_mask":
            namespace = {}
            exec(compile(ast.Module([node], []), path, "exec"), namespace)  # noqa: S102
            return namespace["dilate_mask"]
    raise SystemExit("dilate_mask not found in " + path)


dilate_mask = load_dilate_mask(APP)


def masks():
    rng = np.random.default_rng(7)
    m = Image.new("L", (40, 30), 0)
    m.paste(255, (10, 10, 20, 20))
    yield "single blob", m

    m = Image.new("L", (120, 90), 0)
    for _ in range(6):
        x, y = int(rng.integers(0, 100)), int(rng.integers(0, 70))
        m.paste(255, (x, y, x + int(rng.integers(3, 20)), y + int(rng.integers(3, 20))))
    yield "scattered blobs", m

    m = Image.new("L", (50, 50), 0)
    m.paste(255, (0, 0, 2, 50))
    yield "touches left edge", m

    m = Image.new("L", (50, 50), 0)
    m.paste(255, (48, 0, 50, 50))
    yield "touches right edge", m

    yield "all white", Image.new("L", (20, 20), 255)
    yield "all black", Image.new("L", (20, 20), 0)
    yield "one pixel image", Image.new("L", (1, 1), 128)
    yield "greyscale noise", Image.fromarray(
        rng.integers(0, 256, (60, 45)).astype(np.uint8)
    )
    # A realistic inpaint crop: portrait-ish, one big painted region.
    m = Image.new("L", (900, 1024), 0)
    m.paste(255, (200, 200, 700, 800))
    yield "inpaint-sized crop", m


# grow = round(mask_blur * scale) * 2 + 1. Mask Blur is 0..48 and scale is
# clamped to [0.5, 3.0], so grow runs from 1 to 289.
SIZES = (1, 3, 5, 13, 25, 41, 67, 101, 145, 201, 289)

failures = 0
checked = 0
for name, mask in masks():
    for size in SIZES:
        reference = np.asarray(mask.filter(ImageFilter.MaxFilter(size=size)))
        got = np.asarray(dilate_mask(mask, size))
        checked += 1
        if reference.shape != got.shape or not (reference == got).all():
            failures += 1
            diff = (
                int((reference != got).sum())
                if reference.shape == got.shape
                else "shape mismatch"
            )
            print(
                f"FAIL {name} size={size} ref={reference.shape} "
                f"got={got.shape} differing_pixels={diff}"
            )

print(f"checked {checked} mask/size combinations, {failures} failures")
if failures:
    print("DILATE_MASK_TEST FAIL")
    raise SystemExit(1)
print("DILATE_MASK_TEST PASS")
