#!/usr/bin/env python3
"""Write ~/.modal.toml with two profiles (account-a, account-b) from env vars.

Env vars (injected by RunWithCredentials):
  MODAL_A_TOKEN_ID, MODAL_A_TOKEN_SECRET  -> profile "account-a" (source)
  MODAL_B_TOKEN_ID, MODAL_B_TOKEN_SECRET  -> profile "account-b" (destination)

Usage:
  python3 setup_profiles.py            # writes config, activates account-a
  python3 setup_profiles.py account-b  # writes config, activates account-b
"""
import os
import sys
from pathlib import Path

profiles = {
    "account-a": ("MODAL_A_TOKEN_ID", "MODAL_A_TOKEN_SECRET"),
    "account-b": ("MODAL_B_TOKEN_ID", "MODAL_B_TOKEN_SECRET"),
}
active = sys.argv[1] if len(sys.argv) > 1 else "account-a"
if active not in profiles:
    sys.exit(f"unknown profile {active}; choose from {list(profiles)}")

lines = []
missing = []
for name, (id_var, secret_var) in profiles.items():
    tid, tsec = os.environ.get(id_var), os.environ.get(secret_var)
    if not tid or not tsec:
        missing.append(name)
        continue
    lines.append(f"[{name}]")
    lines.append(f'token_id = "{tid}"')
    lines.append(f'token_secret = "{tsec}"')
    if name == active:
        lines.append("active = true")
    lines.append("")

if missing:
    print(f"WARNING: credentials missing for {missing}", file=sys.stderr)
if not lines:
    sys.exit("no credentials found in environment")

Path(os.path.expanduser("~/.modal.toml")).write_text("\n".join(lines))
print(f"wrote ~/.modal.toml with profiles {[p for p in profiles if p not in missing]}; active={active}")
