#!/usr/bin/env python3
"""Read-only Modal B staging/model parity inspection. No secrets or writes."""
import hashlib
import json
import os
import re
import subprocess
import sys

WORKSPACE = "iqbal-himel018"
APP_ID = "ap-L4Dce4S9kDiU4mEKgzaygb"
EXPECTED_LIGHTNING = "checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors"
EXPECTED = {
    "checkpoints/RealVisXL_V5.0_fp16.safetensors": (6938065488, "6a35a7855770ae9820a3c931d4964c3817b6d9e3c6f9c4dabb5b3a94e5643b80"),
    "checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors": (6938041288, "fd5e870b5bbce4bddeb64f4bb8e49c57f84ab793c0262a503f0123be435e667d"),
    EXPECTED_LIGHTNING: (6938065512, "fabcadd9330dcc4f9702063428d40b9d4d07168d8acefc819b8d1d9db466b3ec"),
}
SAFE_NAME = re.compile(r"^[a-zA-Z0-9_.-]{1,100}$")

def cli(*args):
    return subprocess.check_output(["modal", *args], text=True)

def stream_sha256(volume, path):
    digest = hashlib.sha256()
    count = 0
    for chunk in volume.read_file(path):
        digest.update(chunk)
        count += len(chunk)
    return count, digest.hexdigest()

def check_identity():
    if os.environ.get("MODAL_PROFILE") != "account-b":
        raise RuntimeError("MODAL_PROFILE guard failed")
    if cli("profile", "current").strip() != "account-b":
        raise RuntimeError("active profile guard failed")
    volumes = json.loads(cli("volume", "list", "--env", "main", "--json"))
    models = [v for v in volumes if v.get("name") == "juggernaut-models"]
    config = [v for v in volumes if v.get("name") == "aperture-config"]
    if any(len(v) != 1 or v[0].get("created_by") != WORKSPACE for v in (models, config)):
        raise RuntimeError("Volume owner identity mismatch")
    apps = json.loads(cli("app", "list", "--env", "main", "--json"))
    matching = [a for a in apps if a.get("description") == "juggernaut-ragnarok-web"]
    if len(matching) != 1 or matching[0].get("app_id") != APP_ID or matching[0].get("state") != "deployed":
        raise RuntimeError("B production application identity mismatch")
    print(json.dumps({"profile":"account-b","workspace":WORKSPACE,"identity":"PASS"}),flush=True)

def inspect():
    check_identity()
    import modal
    volume = modal.Volume.from_name("juggernaut-models", environment_name="main", create_if_missing=False)
    config = modal.Volume.from_name("aperture-config", environment_name="main", create_if_missing=False)
    # B's model registry is read in memory. Only a fixed, non-secret subset is reported.
    raw = bytearray()
    for chunk in config.read_file("models.json"):
        raw.extend(chunk)
        if len(raw) > 1000000:
            raise RuntimeError("model registry exceeds safe size")
    registry = json.loads(raw)
    if not isinstance(registry,dict) or not isinstance(registry.get("models"),list):
        raise RuntimeError("model registry is malformed")
    lightning_entries = [
        item for item in registry["models"]
        if isinstance(item,dict) and item.get("name") == "RealVisXL V5.0 Lightning"
    ]
    if len(lightning_entries) > 1:
        raise RuntimeError("duplicate Lightning registry entries")
    lightning = lightning_entries[0] if lightning_entries else {}
    registered = lightning.get("status") == "active" and lightning.get("path") == "/models/" + EXPECTED_LIGHTNING
    print(json.dumps({"lightning_registered_active_at_expected_path":registered,"lightning_entries_count":len(lightning_entries)}),flush=True)

    # listdir returns metadata, not file bytes; never print raw arbitrary filenames.
    checkpoint_entries = list(volume.listdir("checkpoints", recursive=True))
    files = {}
    staging_names = []
    part_count = 0
    for e in checkpoint_entries:
        path = e.path.lstrip("/")
        kind = e.type.name
        if kind == "FILE":
            files[path] = int(e.size)
            if path.startswith("checkpoints/staging/"):
                basename = path.rsplit("/",1)[-1]
                if basename.endswith(".part"):
                    part_count += 1
                elif basename.endswith(".safetensors") and SAFE_NAME.fullmatch(basename):
                    staging_names.append({"filename":basename,"bytes":int(e.size)})
    if len(staging_names) > 100:
        raise RuntimeError("unexpectedly large staging listing")
    print(json.dumps({"staging_safetensors":sorted(staging_names,key=lambda e:e["filename"]),"staging_partial_file_count":part_count},sort_keys=True),flush=True)

    for folder in ("adetailer", "sdxl-vae-fp16-fix"):
        try:
            entries = list(volume.listdir(folder, recursive=True))
        except Exception:
            print(json.dumps({"aux_folder":folder,"status":"unavailable"}),flush=True)
            continue
        count = sum(e.type.name == "FILE" for e in entries)
        total = sum(int(e.size) for e in entries if e.type.name == "FILE")
        print(json.dumps({"aux_folder":folder,"status":"listed","file_count":count,"total_bytes":total},sort_keys=True),flush=True)

    full = os.environ.get("HASH_B_BUILTINS","false").strip().lower() == "true"
    for path in EXPECTED:
        present = path in files
        size = files.get(path)
        expected_size, expected_hash = EXPECTED[path]
        result = {"path":path,"present":present,"listed_bytes":size,"expected_bytes":expected_size,"size_matches":size==expected_size}
        if present and (path==EXPECTED_LIGHTNING or full):
            count, digest = stream_sha256(volume,path)
            result.update({"hashed_bytes":count,"sha256":digest,"hash_matches_publisher":digest==expected_hash,"size_matches":count==size==expected_size})
        print(json.dumps(result,sort_keys=True),flush=True)
    print("READ_ONLY_B_STAGING_PARITY_COMPLETE=YES",flush=True)

if __name__ == "__main__":
    try:
        inspect()
    except Exception as exc:
        # Do not print exception strings: they may contain user-provided paths or provider credentials.
        print("READ_ONLY_B_STAGING_PARITY_FAILED="+type(exc).__name__,file=sys.stderr,flush=True)
        sys.exit(1)
