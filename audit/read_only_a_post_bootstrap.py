#!/usr/bin/env python3
"""A-only, read-only post-bootstrap audit. No deploy, writes, Secret values, or B access.

Run only with MODAL_PROFILE=account-a after identity checks.
Uses Modal's read_file/listdir metadata APIs; no modal.App or GPU creation.
"""
import base64
import binascii
import json
import os
import re
import subprocess
import sys

WORKSPACE = "iqbalhimel004"
PROFILE = "account-a"
MODEL_VOLUME = "juggernaut-models"
CONFIG_VOLUME = "aperture-config"
READY = b"modal-a-ready-v1\n"
EXPECTED_FILES = {
    "juggernautXL_ragnarokBy.safetensors": 7105350162,
    "checkpoints/RealVisXL_V5.0_fp16.safetensors": 6938065488,
    "checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors": 6938041288,
    "checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors": 6938065512,
    "loras/Detail_Tweaker_XL.safetensors": 228452344,
}
EXPECTED_REGISTRY = {
    "version": 1,
    "default": "Juggernaut XL Ragnarok",
    "models": [
        {
            "name": "RealVisXL V5.0 Lightning",
            "path": "/models/checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors",
            "kind": "checkpoint",
            "status": "active",
        },
        {
            "name": "Detail Tweaker XL",
            "path": "/models/loras/Detail_Tweaker_XL.safetensors",
            "kind": "lora",
            "status": "active",
        },
    ],
}
REQUIRED_CONFIG = {"auth.json", "admin.json", "models.json", "session.key", "bootstrap.ready"}
AUX_DIRS = ("adetailer", "sdxl-vae-fp16-fix")
MAX_CONFIG_READ = 1024 * 1024
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


def cli_json(*argv):
    return json.loads(subprocess.check_output(["modal", *argv], text=True, stderr=subprocess.DEVNULL))


def check_identity():
    if os.environ.get("MODAL_PROFILE") != PROFILE:
        raise RuntimeError("A profile environment gate failed")
    profile = subprocess.check_output(
        ["modal", "profile", "current"], text=True, stderr=subprocess.DEVNULL
    ).strip()
    if profile != PROFILE:
        raise RuntimeError("Current profile is not account-a")
    volumes = cli_json("volume", "list", "--env", "main", "--json")
    if not isinstance(volumes, list):
        raise RuntimeError("Unexpected Modal Volume list schema")
    for name in (MODEL_VOLUME, CONFIG_VOLUME):
        matches = [v for v in volumes if isinstance(v, dict) and v.get("name") == name]
        if len(matches) != 1 or matches[0].get("created_by") != WORKSPACE:
            raise RuntimeError("A Volume ownership identity mismatch")
    apps = cli_json("app", "list", "--env", "main", "--json")
    if not isinstance(apps, list):
        raise RuntimeError("Unexpected Modal app list schema")
    if any(isinstance(x, dict) and x.get("description") == "aperture-studio-modal-a"
           and x.get("state") == "deployed" for x in apps):
        raise RuntimeError("A-only web app unexpectedly deployed")
    print("MODAL_A_READONLY_IDENTITY_PASS=YES", flush=True)


def read_limited(volume, filename):
    chunks = []
    total = 0
    for chunk in volume.read_file(filename):
        total += len(chunk)
        if total > MAX_CONFIG_READ:
            raise RuntimeError("Config file exceeds size limit")
        chunks.append(chunk)
    return b"".join(chunks)


def checked_hash(value):
    """Validate PBKDF2 structure only; do not print hash or salt."""
    if not isinstance(value, str):
        return False
    try:
        algorithm, iterations, salt, digest = value.split("$")
        if algorithm != "pbkdf2_sha256" or iterations != "200000":
            return False
        raw_salt = base64.b64decode(salt, validate=True)
        raw_digest = base64.b64decode(digest, validate=True)
        return len(raw_salt) == 16 and len(raw_digest) == 32
    except (ValueError, binascii.Error):
        return False


def file_map(volume, folder, recursive=True):
    result = {}
    for entry in volume.listdir(folder, recursive=recursive):
        if entry.type.name != "FILE":
            continue
        path = entry.path.lstrip("/")
        if path in result:
            raise RuntimeError("Duplicate file metadata")
        result[path] = int(entry.size)
    return result


def validate_config(config):
    # Do not disclose raw listing or content; only fixed booleans/status.
    items = list(config.listdir("/", recursive=False))
    entries = {item.path.lstrip("/").rstrip("/") for item in items}
    if entries != REQUIRED_CONFIG:
        raise RuntimeError("A configuration file set incomplete or unexpected")

    marker = read_limited(config, "bootstrap.ready")
    if marker != READY:
        raise RuntimeError("A bootstrap readiness marker invalid")
    auth = json.loads(read_limited(config, "auth.json"))
    admin = json.loads(read_limited(config, "admin.json"))
    registry = json.loads(read_limited(config, "models.json"))
    key = read_limited(config, "session.key").strip()
    if (not isinstance(auth, dict) or set(auth) != {"username", "password_hash"}
            or auth.get("username") != "aperture-a"
            or not checked_hash(auth.get("password_hash"))):
        raise RuntimeError("A login hash structure invalid")
    if (not isinstance(admin, dict) or set(admin) != {"admin_secret_hash"}
            or not checked_hash(admin.get("admin_secret_hash"))):
        raise RuntimeError("A admin hash structure invalid")
    if auth["password_hash"] == admin["admin_secret_hash"]:
        raise RuntimeError("A login and admin hash must be independent")
    if registry != EXPECTED_REGISTRY:
        raise RuntimeError("A model registry differs from authorized state")
    try:
        decoded = base64.b64decode(key, validate=True)
    except (ValueError, binascii.Error):
        raise RuntimeError("A session key structure invalid") from None
    if len(decoded) != 32:
        raise RuntimeError("A session key length invalid")
    print("MODAL_A_CONFIG_READBACK_PASS=YES; LOGIN_HASH=VALID_FORMAT; ADMIN_HASH=VALID_FORMAT", flush=True)
    print("MODAL_A_SESSION_KEY_FORMAT_PASS=YES; REGISTRY_ENTRIES=2", flush=True)


def inspect_models(models):
    # Only file sizes are read here. Installer run 37838559501 previously
    # verified SHA-256; do NOT misrepresent metadata parity as new hash work.
    root = file_map(models, "/", recursive=True)
    for path, size in EXPECTED_FILES.items():
        if root.get(path) != size:
            raise RuntimeError("A expected model absent or size mismatch: " + path)
        print("A_MODEL_SIZE_PASS " + path, flush=True)
    print("MODAL_A_FIVE_MODEL_SIZES_PASS=YES; SHA256_RECHECK=NO", flush=True)

    for folder in AUX_DIRS:
        try:
            listing = file_map(models, folder, recursive=True)
        except Exception:
            print("A_AUX_" + folder.upper().replace("-", "_") + "=UNVERIFIED", flush=True)
            continue
        total = sum(listing.values())
        print("A_AUX_" + folder.upper().replace("-", "_")
              + "_FILES=" + str(len(listing)) + "; TOTAL_BYTES=" + str(total), flush=True)
        if folder == "adetailer":
            names = set(listing)
            for filename in ("face_yolov9c.pt", "hand_yolov9c.pt"):
                print("A_ADETAILER_" + filename.split("_")[0].upper()
                      + "_PRESENT=" + ("YES" if "adetailer/" + filename in names else "NO"), flush=True)


def check_secret_names():
    data = cli_json("secret", "list", "--env", "main", "--json")
    if not isinstance(data, list) or any(not isinstance(s, dict) for s in data):
        raise RuntimeError("Unexpected Modal Secret list schema")
    names = {s.get("name") for s in data if isinstance(s.get("name"), str)}
    print("MODAL_A_GEMINI_SECRET_PRESENT="
          + ("YES" if "gemini-api-key" in names else "NO"), flush=True)
    # Only names are inspected, NEVER secret values.
    print("MODAL_A_CIVITAI_SECRET_PRESENT="
          + ("YES" if "civitai" in names else "NO"), flush=True)


def main():
    check_identity()
    import modal
    models = modal.Volume.from_name(
        MODEL_VOLUME, environment_name="main", create_if_missing=False
    )
    config = modal.Volume.from_name(
        CONFIG_VOLUME, environment_name="main", create_if_missing=False
    )
    validate_config(config)
    inspect_models(models)
    check_secret_names()
    print("MODAL_A_POST_BOOTSTRAP_READ_ONLY_AUDIT_COMPLETE=YES", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Avoid leaking credentials, hashed data, or arbitrary provider output.
        print("MODAL_A_READ_ONLY_AUDIT_FAILED=" + type(error).__name__,
              file=sys.stderr, flush=True)
        sys.exit(1)
