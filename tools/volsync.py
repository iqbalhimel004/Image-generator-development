#!/usr/bin/env python3
"""Recursive volume copy helpers using the Modal Python SDK.

  python3 volsync.py download <volume> <remote_path> <local_dir>   # uses active/MODAL_PROFILE
  python3 volsync.py upload   <volume> <local_dir>  <remote_path>
  python3 volsync.py rm       <volume> <remote_path>
  python3 volsync.py ls       <volume> <remote_path>
"""
import os, sys
import modal

cmd, vol_name = sys.argv[1], sys.argv[2]
vol = modal.Volume.from_name(vol_name, create_if_missing=(cmd == "upload"))

if cmd == "ls":
    for e in vol.listdir(sys.argv[3], recursive=True):
        print(f"{e.type.name:5} {e.size:>12}  {e.path}")

elif cmd == "download":
    remote, local = sys.argv[3], sys.argv[4]
    n = 0
    try:
        entries = vol.listdir(remote, recursive=True)
    except Exception:
        # remote may be a single file
        os.makedirs(local, exist_ok=True)
        dst = os.path.join(local, os.path.basename(remote))
        with open(dst, "wb") as f:
            for chunk in vol.read_file(remote.lstrip("/")):
                f.write(chunk)
        print(f"  got {remote} -> {dst}")
        sys.exit(0)
    for e in entries:
        if e.type.name != "FILE":
            continue
        rel = e.path[len(remote.strip('/')):].lstrip('/') if e.path.startswith(remote.strip('/')) else e.path
        if not rel:  # remote itself is a single file
            rel = os.path.basename(e.path)
        dst = os.path.join(local, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            for chunk in vol.read_file(e.path):
                f.write(chunk)
        n += 1
        print(f"  got {e.path} -> {dst} ({os.path.getsize(dst)} B)")
    print(f"downloaded {n} files from {vol_name}:{remote}")

elif cmd == "upload":
    local, remote = sys.argv[3], sys.argv[4]
    with vol.batch_upload(force=True) as b:
        b.put_directory(local, remote)
    print(f"uploaded {local} -> {vol_name}:{remote}")
    for e in vol.listdir(remote, recursive=True):
        print(f"  {e.type.name:5} {e.size:>12}  {e.path}")

elif cmd == "rm":
    vol.remove_file(sys.argv[3], recursive=True)
    print(f"removed {vol_name}:{sys.argv[3]}")
