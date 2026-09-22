#!/usr/bin/env python3
"""State-transition tests for remove_model_file().

The function's job is to make the registry's view of a model file agree with the
Volume's DURABLE state. Every branch below is a way that can go wrong, so each is
pinned here: a result of ok=True/removed=True must mean the file is really gone
from durable storage, and anything uncertain must return ok=False so delete_model
keeps the registry entry.

The real function is lifted out of app/juggernaut_app.py by AST (decorator
stripped) and run against a temporary directory and a fake Volume, so this tests
the shipped code rather than a copy of it.

Run:  python3 tools/remove_model_file_test.py [path/to/juggernaut_app.py]
"""
import ast
import os
import shutil
import sys
import tempfile

APP = sys.argv[1] if len(sys.argv) > 1 else "app/juggernaut_app.py"


class FakeVolume:
    """commit_fails / reload_fails: how many of the next calls raise.

    restores_on_reload: the durable copy still had the file, so a reload puts it
    back - this is the case where the deletion genuinely did not persist.
    """

    def __init__(self, commit_fails=0, reload_fails=0, restores_on_reload=None):
        self.commit_fails = commit_fails
        self.reload_fails = reload_fails
        self.restores_on_reload = restores_on_reload
        self.commits = 0
        self.reloads = 0

    def commit(self):
        self.commits += 1
        if self.commit_fails > 0:
            self.commit_fails -= 1
            raise RuntimeError("commit boom")

    def reload(self):
        self.reloads += 1
        if self.reload_fails > 0:
            self.reload_fails -= 1
            raise RuntimeError("reload boom")
        if self.restores_on_reload:
            with open(self.restores_on_reload, "wb") as fh:
                fh.write(b"restored")


def load_remove_model_file(path, lora_dir, staging_dir, volume):
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "remove_model_file":
            node.decorator_list = []          # drop @app.function
            ns = {
                "LORA_DIR": lora_dir,
                "MODEL_STAGING_DIR": staging_dir,
                "model_volume": volume,
                "print": lambda *a, **k: None,
            }
            exec(compile(ast.Module([node], []), path, "exec"), ns)  # noqa: S102
            return ns["remove_model_file"]
    raise SystemExit("remove_model_file not found in " + path)


results = []


def check(label, got, want_ok, want_removed, must_contain=None, extra=None):
    ok = got.get("ok") is want_ok and got.get("removed") is want_removed
    if must_contain and must_contain not in (got.get("message", "") + got.get("note", "")):
        ok = False
    if extra is not None and not extra():
        ok = False
    results.append((label, ok, got))
    print(("PASS  " if ok else "FAIL  ") + label)
    if not ok:
        print(f"      got {got}")


def scenario(commit_fails=0, reload_fails=0, restores=False, make_file=True):
    root = tempfile.mkdtemp()
    staging = os.path.join(root, "checkpoints", "staging")
    loras = os.path.join(root, "loras")
    os.makedirs(staging)
    os.makedirs(loras)
    target = os.path.join(staging, "m.safetensors")
    if make_file:
        with open(target, "wb") as fh:
            fh.write(b"x" * 16)
    vol = FakeVolume(
        commit_fails=commit_fails,
        reload_fails=reload_fails,
        restores_on_reload=target if restores else None,
    )
    fn = load_remove_model_file(APP, loras, staging, vol)
    return root, staging, loras, target, vol, fn


# 1 - the ordinary case
root, staging, loras, target, vol, fn = scenario()
check("commit succeeds -> deleted", fn(target), True, True)
check(
    "  and the file is really gone",
    {"ok": not os.path.exists(target), "removed": not os.path.exists(target)},
    True,
    True,
)
shutil.rmtree(root)

# 2 - nothing to do
root, staging, loras, target, vol, fn = scenario(make_file=False)
check("file absent, reload fine -> already gone", fn(target), True, False, "already gone")
shutil.rmtree(root)

# 3 - THE HOLE THE REVIEWER FOUND: stale view must not look like "already gone"
root, staging, loras, target, vol, fn = scenario(make_file=False, reload_fails=1)
check(
    "file absent but reload FAILED -> refuse, keep entry",
    fn(target),
    False,
    False,
    "real state is unknown",
)
shutil.rmtree(root)

# 4 - commit fails once, the retry saves it
root, staging, loras, target, vol, fn = scenario(commit_fails=1)
check("commit fails once, retry succeeds -> deleted", fn(target), True, True)
check("  retry really happened", {"ok": vol.commits == 2, "removed": vol.commits == 2}, True, True)
shutil.rmtree(root)

# 5 - both commits fail, but the durable state confirms the delete
root, staging, loras, target, vol, fn = scenario(commit_fails=2)
got = fn(target)
check("commits fail, durable state confirms gone -> deleted + note", got, True, True,
      "confirms the file is gone")
check("  a verifying reload happened", {"ok": vol.reloads >= 2, "removed": vol.reloads >= 2}, True, True)
shutil.rmtree(root)

# 6 - both commits fail AND the file comes back: the delete did NOT persist
root, staging, loras, target, vol, fn = scenario(commit_fails=2, restores=True)
check(
    "commits fail and the file returns -> refuse, keep entry",
    fn(target),
    False,
    False,
    "did not persist",
)
shutil.rmtree(root)

# 7 - both commits fail and we cannot even verify
root, staging, loras, target, vol, fn = scenario(commit_fails=2, reload_fails=2)
check(
    "commits fail and verification fails -> refuse, keep entry",
    fn(target),
    False,
    False,
    "could not be confirmed",
)
shutil.rmtree(root)

# 7b - the refresh failed but the file is visible anyway: deleting is still safe,
#      because the durability check after os.remove does not depend on that first
#      reload having worked.
root, staging, loras, target, vol, fn = scenario(reload_fails=1)
check("reload fails but file is visible -> deleted", fn(target), True, True)
shutil.rmtree(root)

# 7c - the parent directory itself is gone (isfile() is false for a missing parent)
root, staging, loras, target, vol, fn = scenario()
shutil.rmtree(staging)
check(
    "parent directory gone, reload fine -> already gone",
    fn(target),
    True,
    False,
    "already gone",
)
shutil.rmtree(root)

root, staging, loras, target, vol, fn = scenario(reload_fails=1)
shutil.rmtree(staging)
check(
    "parent directory gone and reload FAILED -> refuse, keep entry",
    fn(target),
    False,
    False,
    "real state is unknown",
)
shutil.rmtree(root)

# 8 - containment is still enforced
root, staging, loras, target, vol, fn = scenario()
outside = os.path.join(root, "escape.safetensors")
with open(outside, "wb") as fh:
    fh.write(b"x")
check("path outside the managed folder -> refused", fn(outside), False, False, "outside")
link = os.path.join(staging, "link.safetensors")
os.symlink(target, link)
check("symlink -> refused", fn(link), False, False, "symlink")
check("traversal -> refused", fn(os.path.join(staging, "..", "..", "escape.safetensors")),
      False, False, "outside")
check("no path recorded -> nothing to do", fn(""), True, False, "no file recorded")
shutil.rmtree(root)

# 9 - a LoRA lives under a different root
root, staging, loras, target, vol, fn = scenario()
lora = os.path.join(loras, "l.safetensors")
with open(lora, "wb") as fh:
    fh.write(b"x")
check("lora kind resolves to LORA_DIR", fn(lora, "lora"), True, True)
check("lora path rejected when kind=checkpoint",
      load_remove_model_file(APP, loras, staging, FakeVolume())(lora, "checkpoint"),
      False, False, "outside")
shutil.rmtree(root)

failed = [label for label, ok, _ in results if not ok]
print(f"\nchecked {len(results)} assertions, {len(failed)} failures")
if failed:
    print("REMOVE_MODEL_FILE_TEST FAIL")
    raise SystemExit(1)
print("REMOVE_MODEL_FILE_TEST PASS")
