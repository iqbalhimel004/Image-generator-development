"""Generate an isolated Modal A web entrypoint without modifying B's source.

Usage: python3 migration/build_modal_a_app.py OUTPUT_PATH
Never run or deploy here. Fails closed if upstream source unexpectedly changes.
"""
import ast
import hashlib
import os
from pathlib import Path
import re
import sys

BASE = Path(__file__).resolve().parents[1]
ORIGINAL = BASE / "app" / "juggernaut_app.py"
EXPECTED_SHA256 = "0b87310b1717f753ab2b39e940ee03efbb1cbbaa76d52b58ec42d9ce741dec76"
TARGET_APP = "aperture-studio-modal-a"
ADMIN_HASH_HELPER = '''
    def _load_admin_hash():
        """Return A's independently provisioned admin hash, or deny all access."""
        try:
            admin_path = "/config/admin.json"
            if _os.path.islink(admin_path) or not _os.path.isfile(admin_path):
                return ""
            with open(admin_path, "r", encoding="utf-8") as handle:
                payload = _json.load(handle)
            encoded = payload.get("admin_secret_hash")
            if not isinstance(encoded, str):
                return ""
            algo, count, salt, encoded_digest = encoded.split("$", 3)
            if algo != "pbkdf2_sha256" or int(count) != 200000:
                return ""
            if not salt or not encoded_digest:
                return ""
            return encoded
        except (OSError, ValueError, TypeError, AttributeError):
            return ""

'''

def substitute_once(text, old, new):
    count = text.count(old)
    if count != 1:
        raise RuntimeError("A source patch anchor count mismatch: " + str(count))
    return text.replace(old, new, 1)

def substitute_regex_once(text, pattern, replacement):
    updated, n = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if n != 1:
        raise RuntimeError("A source constant anchor count mismatch: " + pattern)
    return updated

def make_source():
    original_bytes = ORIGINAL.read_bytes()
    digest = hashlib.sha256(original_bytes).hexdigest()
    if digest != EXPECTED_SHA256:
        raise RuntimeError("Upstream B application source SHA-256 changed; A patch aborted")
    code = original_bytes.decode("utf-8")
    code = substitute_once(code, 'APP_NAME = "juggernaut-ragnarok-web"', 'APP_NAME = "aperture-studio-modal-a"')
    code = substitute_regex_once(code, r'^UI_USER = .*$', 'UI_USER = "aperture-a"')
    code = substitute_regex_once(code, r'^UI_PASSWORD = .*$', 'UI_PASSWORD = ""  # A: no password fallback')
    code = substitute_regex_once(code, r'^ADMIN_SECRET_HASH = .*$', 'ADMIN_SECRET_HASH = ""  # A: no built-in admin secret')
    code = substitute_once(code,
        'config_volume = modal.Volume.from_name("aperture-config", create_if_missing=True)',
        'config_volume = modal.Volume.from_name("aperture-config", create_if_missing=False)')
    code = substitute_once(code,
        'PUBLIC_PROXY_HOSTS = ("image.iqbalsir.tech",)',
        'PUBLIC_PROXY_HOSTS = ()  # A must never impersonate production B domain')
    code = substitute_once(code,
        '    _auth_state = {"checked": 0.0, "mtime": None, "user": UI_USER, "hash": None}',
        '    _auth_state = {"checked": 0.0, "mtime": None, "user": UI_USER, "hash": None}')
    # Only A checks a committed bootstrap-ready marker. Incomplete bootstrap
    # or a missing/invalid marker always denies login and admin changes.
    code = substitute_once(code,
        '    def _check_login(username, password):\n        _load_auth_config()',
        '    def _check_login(username, password):\n'
        '        try:\n'
        '            with open("/config/bootstrap.ready", "rb") as readiness:\n'
        '                if readiness.read() != b"modal-a-ready-v1\\n":\n'
        '                    return False\n'
        '        except (OSError, ValueError):\n'
        '            return False\n'
        '        _load_auth_config()')
    code = substitute_once(code,
        '        return secrets.compare_digest(password, UI_PASSWORD)',
        '        return False  # A: missing/unreadable auth.json always denies login')
    code = substitute_once(code,
        '    _pw_guard = {"failures": 0, "locked_until": 0.0}',
        ADMIN_HASH_HELPER + '    _pw_guard = {"failures": 0, "locked_until": 0.0}')
    code = substitute_once(code,
        '            admin_secret, ADMIN_SECRET_HASH',
        '            admin_secret, _load_admin_hash()')
    code = substitute_once(code,
        '        if not _pbkdf2_verify((admin_secret or "").strip(), ADMIN_SECRET_HASH):',
        '        if not _pbkdf2_verify((admin_secret or "").strip(), _load_admin_hash()):')
    # Modal A must refuse a named Secret with the wrong environment key.
    # This modifies only the isolated generated A source; original stays intact.
    gemini_legacy = 'modal.Secret.from_name("gemini-api-key")'
    if code.count(gemini_legacy) != 2:
        raise RuntimeError("A Gemini Secret usage changed unexpectedly")
    code = code.replace(
        gemini_legacy,
        'modal.Secret.from_name("gemini-api-key", required_keys=["GEMINI_API_KEY"])',
    )
    # No Modal B hostname, old password or legacy admin hash may survive.
    if 'image.iqbalsir.tech' in code:
        raise RuntimeError("B production domain still present in A source")
    if 'secrets.compare_digest(password, UI_PASSWORD)' in code:
        raise RuntimeError("Source-defined login fallback remains")
    if code.count("ADMIN_SECRET_HASH") != 1 or code.count("UI_PASSWORD") != 2:
        # UI_PASSWORD remains only in its empty declaration and one legacy\n        # comment; a third reference means an unsafe fallback may remain.
        raise RuntimeError("Unexpected legacy authentication references")
    tree = ast.parse(code, filename="modal_a_generated.py")
    names = {n.targets[0].id: n.value.value for n in tree.body
             if isinstance(n, ast.Assign) and len(n.targets) == 1
             and isinstance(n.targets[0], ast.Name)
             and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    if names.get("APP_NAME") != TARGET_APP or names.get("UI_USER") != "aperture-a":
        raise RuntimeError("App identity guard mismatch")
    return code

def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: build_modal_a_app.py OUTPUT_PATH")
    output = Path(sys.argv[1]).resolve()
    if ORIGINAL.resolve() == output:
        raise RuntimeError("Refusing to overwrite original B app source")
    if output.is_symlink() or output.exists():
        raise RuntimeError("Output path must be a new regular path")
    output.parent.mkdir(parents=True, exist_ok=True)
    source = make_source()
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(str(output), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(source)
    print("MODAL_A_SOURCE_GENERATED=YES", flush=True)

if __name__ == "__main__":
    main()
