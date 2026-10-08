"""Modal A only. Manual CPU installer. No deployment of the web app."""
import hashlib
import json
import os
import urllib.request
import modal

app = modal.App("modal-a-checkpoint-installer")
models = modal.Volume.from_name("juggernaut-models", create_if_missing=False)
image = modal.Image.debian_slim(python_version="3.12").add_local_file(
    "migration/modal_a_sources.json", "/opt/source-manifest.json"
)
CHUNK = 4 * 1024 * 1024

def digest_file(path):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as handle:
        while data := handle.read(CHUNK):
            h.update(data)
            n += len(data)
    return n, h.hexdigest()

def verified(path, spec):
    return os.path.isfile(path) and digest_file(path) == (spec["bytes"], spec["sha256"])

@app.function(image=image, volumes={"/models": models}, cpu=2, memory=4096,
              timeout=18000, max_containers=1)
def install():
    with open("/opt/source-manifest.json", encoding="utf-8") as f:
        manifest = json.load(f)
    target = manifest["target"]
    assert target == {"profile":"account-a","workspace":"iqbalhimel004",
                      "environment":"main","volume":"juggernaut-models"}
    base = "/models"
    existing = manifest["retain_existing"]
    if not verified(os.path.join(base, existing["path"]), existing):
        raise RuntimeError("Existing Juggernaut failed SHA-256 guard")
    print("JUGGERNAUT_ALREADY_VERIFIED", flush=True)
    for item in manifest["downloads"]:
        relative = item["destination"]
        if relative.startswith("/") or ".." in relative.split("/"):
            raise RuntimeError("Unsafe destination")
        destination = os.path.join(base, relative)
        if verified(destination, item):
            print("ALREADY_VERIFIED", relative, flush=True)
            continue
        if os.path.lexists(destination):
            raise RuntimeError("Existing file differs; refusing overwrite: " + relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        temporary = destination + ".download"
        if os.path.lexists(temporary):
            raise RuntimeError("Pre-existing temporary file: " + relative)
        url = "https://huggingface.co/" + item["repo"] + "/resolve/main/" + item["filename"]
        print("DOWNLOAD_START", relative, flush=True)
        request = urllib.request.Request(url, headers={"User-Agent": "Aperture-Clone/1"})
        h = hashlib.sha256()
        length = 0
        try:
            with urllib.request.urlopen(request, timeout=120) as response, open(temporary, "xb") as out:
                while data := response.read(CHUNK):
                    out.write(data)
                    h.update(data)
                    length += len(data)
                    if length > item["bytes"]:
                        raise RuntimeError("Unexpected file length")
            if (length, h.hexdigest()) != (item["bytes"], item["sha256"]):
                raise RuntimeError("Model checksum mismatch: " + relative)
            os.replace(temporary, destination)
            models.commit()
            print("VERIFIED_COMMITTED", relative, length, flush=True)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    print("MODAL_A_MODEL_INSTALL_COMPLETE", flush=True)

@app.local_entrypoint()
def main():
    install.remote()
