"""Validate Modal A's independent state before deployment; no file/secret writes.

Every API call runs with an A-only CLI profile. No GPU or app creation.
"""
import json
import os
import subprocess
import sys

WORKSPACE = "iqbalhimel004"
VOLUMES = ("juggernaut-models", "aperture-config")
A_APP = "aperture-studio-modal-a"
MODEL_CHECKS = {
    "juggernautXL_ragnarokBy.safetensors": 7105350162,
    "checkpoints/RealVisXL_V5.0_fp16.safetensors": 6938065488,
    "checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors": 6938041288,
    "checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors": 6938065512,
    "loras/Detail_Tweaker_XL.safetensors": 228452344,
}


def cli(*args):
    return json.loads(subprocess.check_output(
        ["modal", *args], text=True, stderr=subprocess.DEVNULL
    ))


def verify():
    if os.environ.get("MODAL_PROFILE") != "account-a":
        raise RuntimeError("Only account-a profile is permitted")
    if subprocess.check_output(
        ["modal", "profile", "current"], text=True, stderr=subprocess.DEVNULL
    ).strip() != "account-a":
        raise RuntimeError("Current Modal profile mismatch")
    volumes = cli("volume", "list", "--env", "main", "--json")
    if not isinstance(volumes, list):
        raise RuntimeError("Volume list format invalid")
    for name in VOLUMES:
        entries = [v for v in volumes if v.get("name") == name]
        if len(entries) != 1 or entries[0].get("created_by") != WORKSPACE:
            raise RuntimeError("Modal A required Volume missing or wrong owner")
    apps = cli("app", "list", "--env", "main", "--json")
    if not isinstance(apps, list):
        raise RuntimeError("App list format invalid")
    if any(a.get("description") in (A_APP, "juggernaut-ragnarok-web") for a in apps):
        raise RuntimeError("Unexpected Modal A web app already exists")
    import modal
    config = modal.Volume.from_name("aperture-config", environment_name="main", create_if_missing=False)
    models = modal.Volume.from_name("juggernaut-models", environment_name="main", create_if_missing=False)
    def read_small(name):
        out = bytearray()
        for chunk in config.read_file(name):
            out.extend(chunk)
            if len(out) > 1048576:
                raise RuntimeError("Oversized A config")
        return bytes(out)
    if read_small("bootstrap.ready") != b"modal-a-ready-v1\n":
        raise RuntimeError("A bootstrap readiness invalid")
    registry = json.loads(read_small("models.json"))
    if not isinstance(registry, dict) or not isinstance(registry.get("models"), list) or len(registry["models"]) != 2:
        raise RuntimeError("A registry state invalid")
    metadata = {x.path.lstrip("/"):int(x.size) for x in models.listdir("/", recursive=True) if x.type.name == "FILE"}
    for name, length in MODEL_CHECKS.items():
        if metadata.get(name) != length:
            raise RuntimeError("A model size not verified: "+name)
    print("MODAL_A_LAUNCH_IDENTITY_AND_CONFIG_PASS=YES", flush=True)


if __name__ == "__main__":
    try:
        verify()
    except Exception as exc:
        print("MODAL_A_LAUNCH_PRECHECK_FAILED=" + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
