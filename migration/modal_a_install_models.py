"""Manual Modal A-only CPU installer. NEVER executes automatically.

All writes are restricted to the pre-existing A 'juggernaut-models' Volume.
No credentials or access to Modal B. Requires a separate approved Actions run.
"""
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request

import modal

app = modal.App("modal-a-checkpoint-installer")
volume = modal.Volume.from_name(
    "juggernaut-models", environment_name="main", create_if_missing=False
)
image = modal.Image.debian_slim(python_version="3.12").add_local_file(
    "migration/modal_a_sources.json", "/opt/source-manifest.json"
)
CHUNK = 4 * 1024 * 1024
MAX_ATTEMPTS = 5
EXPECTED_TARGET = {
    "profile": "account-a",
    "workspace": "iqbalhimel004",
    "environment": "main",
    "volume": "juggernaut-models",
}
EXPECTED_FILES = {
    "checkpoints/RealVisXL_V5.0_fp16.safetensors": (
        "SG161222/RealVisXL_V5.0", "RealVisXL_V5.0_fp16.safetensors",
        6938065488, "6a35a7855770ae9820a3c931d4964c3817b6d9e3c6f9c4dabb5b3a94e5643b80",
    ),
    "checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors": (
        "cyberdelia/CyberRealisticXL", "CyberRealisticXLPlay_V10.0_FP16.safetensors",
        6938041288, "fd5e870b5bbce4bddeb64f4bb8e49c57f84ab793c0262a503f0123be435e667d",
    ),
    "checkpoints/staging/RealVisXL_V5_0_Lightning.safetensors": (
        "SG161222/RealVisXL_V5.0_Lightning", "RealVisXL_V5.0_Lightning_fp16.safetensors",
        6938065512, "fabcadd9330dcc4f9702063428d40b9d4d07168d8acefc819b8d1d9db466b3ec",
    ),
    "loras/Detail_Tweaker_XL.safetensors": (
        "Planningo/detail-tweaker-XL", "add-detail-xl.safetensors",
        228452344, "0d9bd1b873a7863e128b4672e3e245838858f71469a3cec58123c16c06f83bd7",
    ),
}
JUGGERNAUT = (
    "juggernautXL_ragnarokBy.safetensors",
    7105350162,
    "dd08fa32f98d05a2443ca1419e46df1575a0811f6e3b246d9dd47ff20f5eb66a",
)


def sha256_file(path):
    digest = hashlib.sha256()
    count = 0
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
            count += len(block)
    return count, digest.hexdigest()


def verify(path, expected_bytes, expected_hash):
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    return sha256_file(path) == (expected_bytes, expected_hash)


def load_manifest():
    with open("/opt/source-manifest.json", encoding="utf-8") as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1 or payload.get("target") != EXPECTED_TARGET:
        raise RuntimeError("Modal A target guard or schema mismatch")
    retained = payload.get("retain_existing", {})
    if (retained.get("path"), retained.get("bytes"), retained.get("sha256")) != JUGGERNAUT:
        raise RuntimeError("Existing Juggernaut identity mismatch")
    entries = payload.get("downloads")
    if not isinstance(entries, list) or len(entries) != len(EXPECTED_FILES):
        raise RuntimeError("Unexpected model list")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RuntimeError("Malformed model entry")
        dest = entry.get("destination")
        if not isinstance(dest, str) or dest not in EXPECTED_FILES or dest in seen:
            raise RuntimeError("Unexpected or duplicate model destination")
        seen.add(dest)
        if (entry.get("repo"), entry.get("filename"),
                entry.get("bytes"), entry.get("sha256")) != EXPECTED_FILES[dest]:
            raise RuntimeError("Model source/hash does not match approved manifest")
    if seen != set(EXPECTED_FILES):
        raise RuntimeError("Missing model")
    return entries


def checked_destination(relative):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", relative):
        raise RuntimeError("Unsafe model path")
    root = "/models"
    path = os.path.join(root, relative)
    current = root
    for component in relative.split("/")[:-1]:
        current = os.path.join(current, component)
        if os.path.islink(current):
            raise RuntimeError("Symlink directory prohibited")
        if os.path.exists(current) and not os.path.isdir(current):
            raise RuntimeError("Invalid destination directory")
    return path


def download_with_range_retry(url, temp, expected_bytes):
    # A leftover regular .download file can be resumed. Only the FINAL
    # full-file SHA-256 is accepted as validation; no partial file is promoted.
    if os.path.lexists(temp) and (os.path.islink(temp) or not os.path.isfile(temp)):
        raise RuntimeError("Unexpected temporary file type")
    size = os.path.getsize(temp) if os.path.isfile(temp) else 0
    if size > expected_bytes:
        raise RuntimeError("Temporary model exceeds expected size")
    for attempt in range(MAX_ATTEMPTS):
        if size == expected_bytes:
            return
        headers = {"User-Agent": "ApertureStudio-ModalA-Installer/1", "Accept-Encoding": "identity"}
        if size:
            headers["Range"] = "bytes=" + str(size) + "-"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                if size:
                    if response.status != 206:
                        raise RuntimeError("Server did not honor HTTP Range")
                    start = response.headers.get("Content-Range", "").split(" ", 1)[-1].split("-", 1)[0]
                    if start != str(size):
                        raise RuntimeError("Unexpected Content-Range")
                with open(temp, "ab" if os.path.isfile(temp) else "xb") as handle:
                    while True:
                        chunk = response.read(CHUNK)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > expected_bytes:
                            raise RuntimeError("Remote file exceeds expected size")
                        handle.write(chunk)
            if size == expected_bytes:
                return
            print("DOWNLOAD_SHORT_RESPONSE retrying", flush=True)
        except (TimeoutError, ConnectionError, OSError, urllib.error.URLError,\n                http.client.IncompleteRead) as error:
            # Only a bounded network/IO retry. Incomplete content is never
            # committed to the Volume as a completed model.
            print("DOWNLOAD_RETRY attempt=" + str(attempt + 1)
                  + " error=" + type(error).__name__, flush=True)
            size = os.path.getsize(temp) if os.path.isfile(temp) else 0
        if attempt + 1 < MAX_ATTEMPTS:
            time.sleep(min(2 ** attempt, 12))
    raise RuntimeError("Download attempts exhausted")


@app.function(
    image=image, volumes={"/models": volume}, cpu=2, memory=4096,
    timeout=18000, max_containers=1,
)
def install():
    entries = load_manifest()
    path, expected_size, expected_hash = JUGGERNAUT
    if not verify(checked_destination(path), expected_size, expected_hash):
        raise RuntimeError("A existing Juggernaut SHA-256 mismatch")
    print("A_JUGGERNAUT_VERIFIED_AND_RETAINED", flush=True)

    for entry in entries:
        relative = entry["destination"]
        destination = checked_destination(relative)
        if verify(destination, entry["bytes"], entry["sha256"]):
            print("A_MODEL_ALREADY_VERIFIED " + relative, flush=True)
            continue
        if os.path.lexists(destination):
            raise RuntimeError("Existing nonmatching model; no overwrite: " + relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        temp = destination + ".download"
        url = ("https://huggingface.co/" + entry["repo"]
               + "/resolve/main/" + entry["filename"])
        print("A_DOWNLOAD_START " + relative, flush=True)
        download_with_range_retry(url, temp, entry["bytes"])
        if not verify(temp, entry["bytes"], entry["sha256"]):
            if os.path.isfile(temp) and not os.path.islink(temp):
                os.unlink(temp)
            raise RuntimeError("Full-file SHA-256 mismatch: " + relative)
        if os.path.lexists(destination):
            raise RuntimeError("Destination appeared during download")
        os.rename(temp, destination)
        volume.commit()
        print("A_MODEL_VERIFIED_AND_COMMITTED " + relative, flush=True)
    print("MODAL_A_MODEL_INSTALL_COMPLETE=YES", flush=True)


@app.local_entrypoint()
def main():
    install.remote()
