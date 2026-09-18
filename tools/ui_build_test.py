#!/usr/bin/env python3
"""Offline Gradio build test for the web UI (no deploy, no GPU).

Imports the app module (Modal objects are created lazily; nothing is deployed),
runs web() locally with gr.mount_gradio_app monkeypatched to capture the Blocks,
then checks the UI graph.  Usage:

    python3 tools/ui_build_test.py app/juggernaut_app.py [baseline.py]

If a baseline file is given, the event-wiring summary (function names + number
of inputs/outputs per handler) must be identical between the two builds.
"""
import importlib.util
import json
import os
import sys


def build(path):
    import gradio as gr

    captured = {}
    orig = gr.mount_gradio_app

    def cap(app, blocks, *a, **k):
        captured["demo"] = blocks
        return orig(app, blocks, *a, **k)

    gr.mount_gradio_app = cap
    try:
        spec = importlib.util.spec_from_file_location("appmod_" + str(abs(hash(path))), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = mod.web
        raw = getattr(fn, "get_raw_f", None)
        raw = raw() if raw else fn.local
        raw()
    finally:
        gr.mount_gradio_app = orig
    demo = captured["demo"]
    cfg = demo.get_config_file()
    return demo, cfg


def wiring_summary(demo):
    out = []
    for dep in demo.fns.values() if isinstance(demo.fns, dict) else demo.fns:
        fn = getattr(dep, "fn", None)
        name = getattr(fn, "__name__", None) if fn else ("js-only" if getattr(dep, "js", None) else None)
        out.append((name, len(getattr(dep, "inputs", []) or []), len(getattr(dep, "outputs", []) or [])))
    return sorted(out, key=lambda t: (str(t[0]), t[1], t[2]))


def main():
    path = sys.argv[1]
    baseline = sys.argv[2] if len(sys.argv) > 2 else None
    demo, cfg = build(path)
    comps = cfg["components"]
    ids = {c.get("props", {}).get("elem_id") for c in comps} - {None, ""}
    required = {
        "main_tabs", "prompt_box", "negative_box", "generate_button", "generated_gallery",
        "download_original_btn", "original_file_link", "lightbox_open_btn", "generation_info_box",
        "inpaint_editor", "inpaint_button", "inpaint_progress", "inpaint_prompt_box",
        "face_prompt_box", "hand_prompt_box",
    }
    missing = required - ids
    summary = wiring_summary(demo)
    print(f"components={len(comps)} dependencies={len(summary)} title={cfg.get('title')!r}")
    print("elem_ids:", ", ".join(sorted(ids)))
    print("wiring:", json.dumps(summary))
    ok = True
    if missing:
        print("MISSING elem_ids:", missing)
        ok = False
    labels = json.dumps([c.get("props", {}).get("label") for c in comps], ensure_ascii=False)
    import re
    if re.search(r"[ঀ-৿]", labels):
        print("Bengali text found in labels")
        ok = False
    if baseline:
        bdemo, _ = build(baseline)
        bsum = wiring_summary(bdemo)
        if bsum == summary:
            print("wiring identical to baseline ✓")
        else:
            # every baseline handler must still exist unchanged; new ones are allowed
            remaining = list(summary)
            missing = []
            for item in bsum:
                if item in remaining:
                    remaining.remove(item)
                else:
                    missing.append(item)
            if missing:
                print("WIRING MISMATCH vs baseline — changed/removed:", json.dumps(missing))
                print(" baseline:", json.dumps(bsum))
                ok = False
            else:
                print("wiring: all baseline handlers unchanged ✓; added:", json.dumps(remaining))
    print("UI_BUILD_TEST", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
