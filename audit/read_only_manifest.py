#!/usr/bin/env python3
"""READ ONLY Modal A/B manifest. Emits no secret or raw configuration."""
import hashlib
import json
import os
import subprocess
import sys

OWNERS = {"account-a": "iqbalhimel004", "account-b": "iqbal-himel018"}
APP_ID_B = "ap-L4Dce4S9kDiU4mEKgzaygb"

def cli(*args):
    return subprocess.check_output(["modal", *args], text=True)

def run(profile):
    if os.environ.get("MODAL_PROFILE") != profile:
        raise RuntimeError("profile environment mismatch")
    if cli("profile", "current").strip() != profile:
        raise RuntimeError("active Modal profile mismatch")
    volumes = json.loads(cli("volume", "list", "--env", "main", "--json"))
    selected = [v for v in volumes if v.get("name") == "juggernaut-models"]
    if len(selected) != 1 or selected[0].get("created_by") != OWNERS[profile]:
        raise RuntimeError("Volume owner guard failed")
    apps = json.loads(cli("app", "list", "--env", "main", "--json"))
    relevant = [a for a in apps if a.get("description") == "juggernaut-ragnarok-web"]
    if profile == "account-b" and (len(relevant) != 1 or relevant[0].get("app_id") != APP_ID_B or relevant[0].get("state") != "deployed"):
        raise RuntimeError("B production app identity changed")
    if profile == "account-a" and relevant:
        raise RuntimeError("A deployment state changed since preflight")
    print(json.dumps({"profile":profile,"identity":"PASS","workspace":OWNERS[profile]}), flush=True)
    import modal
    volume = modal.Volume.from_name("juggernaut-models", environment_name="main", create_if_missing=False)
    paths = ["juggernautXL_ragnarokBy.safetensors"]
    if profile == "account-b":
        paths += ["loras/Detail_Tweaker_XL.safetensors", "juggernaut_app.py"]
        if os.environ.get("FULL_B_MODEL_HASHES") == "true":
            paths += ["checkpoints/RealVisXL_V5.0_fp16.safetensors", "checkpoints/CyberRealisticXLPlay_V10.0_FP16.safetensors"]
    for path in paths:
        digest = hashlib.sha256()
        size = 0
        for chunk in volume.read_file(path):
            digest.update(chunk)
            size += len(chunk)
        print(json.dumps({"profile":profile,"path":path,"bytes":size,"sha256":digest.hexdigest()},sort_keys=True),flush=True)
    if profile == "account-b":
        cfg=modal.Volume.from_name("aperture-config",environment_name="main",create_if_missing=False)
        data=b""
        for chunk in cfg.read_file("models.json"):
            data+=chunk
            if len(data)>1000000: raise RuntimeError("registry exceeds size limit")
        registry=json.loads(data)
        if not isinstance(registry,dict) or not isinstance(registry.get("models"),list): raise RuntimeError("invalid registry")
        safe=[]
        for entry in registry["models"]:
            if not isinstance(entry,dict): raise RuntimeError("unexpected registry entry")
            name,kind,status,path=(entry.get(k) for k in ("name","kind","status","path"))
            kind=kind or "checkpoint"
            if not all(isinstance(v,str) for v in (name,kind,status,path)): raise RuntimeError("unexpected registry fields")
            if any(ord(c)<32 for c in name+path) or len(name)>90 or len(path)>200 or not path.startswith("/models/") or ".." in path: raise RuntimeError("unsafe registry field")
            if kind not in ("checkpoint","lora") or status not in ("active","hidden","staged","failed","testing"): raise RuntimeError("unexpected registry state")
            safe.append({"name":name,"kind":kind,"status":status,"path":path})
        print(json.dumps({"profile":profile,"safe_registry_entries":safe},sort_keys=True),flush=True)
    print("READ_ONLY_MANIFEST_COMPLETE="+profile,flush=True)

if __name__=="__main__":
    try:
        if len(sys.argv)!=2 or sys.argv[1] not in OWNERS: raise RuntimeError("invalid profile")
        run(sys.argv[1])
    except Exception as e:
        print("READ_ONLY_MANIFEST_FAILED="+type(e).__name__,file=sys.stderr)
        sys.exit(1)
