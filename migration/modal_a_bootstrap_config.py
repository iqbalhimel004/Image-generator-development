"""One-time secure configuration bootstrap for independent Modal A only.

This file is invoked exclusively by a manually confirmed GitHub workflow.
It does not deploy an ASGI/web endpoint or read any Modal B credentials.
"""
import base64
import hashlib
import json
import os
import re
import secrets
from pathlib import Path

import modal

app = modal.App("modal-a-aperture-config-bootstrap")
config_volume = modal.Volume.from_name(
    "aperture-config", environment_name="main", create_if_missing=True
)
local_init_secrets = modal.Secret.from_local_environ(
    ["MODAL_A_WEB_PASSWORD", "MODAL_A_ADMIN_SECRET"]
)
LOGIN_NAME = "aperture-a"
CONFIG_DIR = Path("/config")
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
FILES = ("auth.json", "admin.json", "models.json", "session.key", "bootstrap.ready")
READY_MARKER = b"modal-a-ready-v1\n"


def password_hash(value):
    salt = base64.b64encode(os.urandom(16)).decode("ascii")
    digest = hashlib.pbkdf2_hmac(
        "sha256", value.encode("utf-8"), salt.encode("utf-8"), 200000
    )
    return "pbkdf2_sha256$200000$" + salt + "$" + base64.b64encode(digest).decode("ascii")


def verify_password(value, hashed):
    try:
        method, iterations, salt, expected = hashed.split("$", 3)
        if method != "pbkdf2_sha256" or int(iterations) != 200000:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", value.encode("utf-8"), salt.encode("utf-8"), int(iterations)
        )
        return secrets.compare_digest(base64.b64encode(digest).decode("ascii"), expected)
    except (ValueError, TypeError):
        return False


def validate_password(label, value, min_length):
    if not isinstance(value, str) or not min_length <= len(value) <= 128:
        raise RuntimeError(label + " length outside permitted bounds")
    if value != value.strip() or ":" in value or not value.isascii():
        raise RuntimeError(label + " must be printable ASCII without colon or outer spaces")
    if not re.fullmatch(r"[!-~]+", value):
        raise RuntimeError(label + " contains non-printable characters")


@app.function(
    image=modal.Image.debian_slim(python_version="3.12"),
    secrets=[local_init_secrets],
    volumes={"/config": config_volume},
    cpu=1,
    memory=512,
    timeout=300,
    max_containers=1,
)
def initialize():
    web_password = os.environ.get("MODAL_A_WEB_PASSWORD", "")
    admin_secret = os.environ.get("MODAL_A_ADMIN_SECRET", "")
    validate_password("Web password", web_password, 16)
    validate_password("Admin secret", admin_secret, 20)
    if secrets.compare_digest(web_password, admin_secret):
        raise RuntimeError("Web password and admin secret must differ")

    # Modal can expose the configured Volume mount as a symlink. A symlinked
    # /config is normal; only reject an absent/broken mount or ANY existing
    # content inside the verified A-only Volume. Never overwrite unknown files.
    if not CONFIG_DIR.is_dir():
        raise RuntimeError("A config Volume mount missing or unavailable")
    existing = [entry.name for entry in CONFIG_DIR.iterdir()]
    if existing:
        raise RuntimeError("A config already initialized or partial; refusing overwrite")

    auth = {"username": LOGIN_NAME, "password_hash": password_hash(web_password)}
    admin = {"admin_secret_hash": password_hash(admin_secret)}
    session = base64.b64encode(os.urandom(32))
    if not verify_password(web_password, auth["password_hash"]):
        raise RuntimeError("Generated web password hash failed verification")
    if not verify_password(admin_secret, admin["admin_secret_hash"]):
        raise RuntimeError("Generated admin secret hash failed verification")
    if len(session) < 32:
        raise RuntimeError("Session key generator failed")

    # Only hashes, non-secret registry metadata and random session key reach
    # the durable Modal Volume. Neither plaintext value is logged or saved.
    payloads = {
        "auth.json": (json.dumps(auth, indent=2) + "\n").encode("utf-8"),
        "admin.json": (json.dumps(admin, indent=2) + "\n").encode("utf-8"),
        "models.json": (json.dumps(EXPECTED_REGISTRY, indent=2) + "\n").encode("utf-8"),
        "session.key": session + b"\n",
    }
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in payloads.items():
        dest = CONFIG_DIR / name
        if dest.exists() or dest.is_symlink():
            raise RuntimeError("Config destination appeared during initialization")
        # Exclusive create with restrictive permissions, no plaintext password.
        fd = os.open(str(dest), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)

    # Validate locally BEFORE the readiness marker or durable commit. A web
    # app checks this marker and denies ALL logins until complete.
    if json.loads((CONFIG_DIR / "models.json").read_text()) != EXPECTED_REGISTRY:
        raise RuntimeError("Registry readback mismatch")
    if not verify_password(web_password, json.loads(
        (CONFIG_DIR / "auth.json").read_text()
    )["password_hash"]):
        raise RuntimeError("Auth readback validation mismatch")
    if not verify_password(admin_secret, json.loads(
        (CONFIG_DIR / "admin.json").read_text()
    )["admin_secret_hash"]):
        raise RuntimeError("Admin readback validation mismatch")
    if (CONFIG_DIR / "session.key").read_bytes().strip() != session:
        raise RuntimeError("Session key readback mismatch")
    ready = CONFIG_DIR / "bootstrap.ready"
    fd = os.open(str(ready), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(READY_MARKER)
    config_volume.commit()
    if ready.read_bytes() != READY_MARKER:
        raise RuntimeError("Readiness marker readback mismatch")
    print("MODAL_A_CONFIG_BOOTSTRAP_COMPLETE=YES", flush=True)
    print("MODAL_A_AUTH_HASHED=YES; ADMIN_HASHED=YES; REGISTRY_ENTRIES=2", flush=True)


@app.local_entrypoint()
def main():
    initialize.remote()
