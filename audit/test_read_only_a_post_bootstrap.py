"""Unit tests for read-only Modal A audit using synthetic in-memory resources.

No Modal credentials, real user hashes, or external account access.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent / "read_only_a_post_bootstrap.py"
spec = importlib.util.spec_from_file_location("a_audit", SOURCE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class Metadata:
    def __init__(self, path, size=0, kind="FILE"):
        self.path = path
        self.size = size
        self.type = types.SimpleNamespace(name=kind)


class FakeVolume:
    def __init__(self, data=None, file_sizes=None):
        self.data = data or {}
        self.file_sizes = file_sizes or {}
        self.writes = 0
        self.reads = []

    def read_file(self, name):
        self.reads.append(name)
        value = self.data[name]
        for offset in range(0, len(value), 7):
            yield value[offset:offset + 7]

    def listdir(self, folder, recursive=True):
        if folder == "/" and self.data:
            return [Metadata("/" + k, len(v)) for k, v in self.data.items()]
        if folder == "/" and self.file_sizes:
            return [Metadata("/" + k, v) for k, v in self.file_sizes.items()]
        prefix = folder.strip("/") + "/"
        return [Metadata("/" + k, v) for k, v in self.file_sizes.items()
                if k.startswith(prefix)]

    def commit(self):
        self.writes += 1
        raise AssertionError("Audit must never commit")


def valid_config():
    salt = "AAECAwQFBgcICQoLDA0ODw=="
    digest = "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA="
    another = "AgIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA="
    def payload(data):
        return (json.dumps(data) + "\n").encode()
    return {
        "bootstrap.ready": audit.READY,
        "auth.json": payload({"username": "aperture-a",
                              "password_hash": f"pbkdf2_sha256$200000${salt}${digest}"}),
        "admin.json": payload({"admin_secret_hash":
                               f"pbkdf2_sha256$200000${salt}${another}"}),
        "models.json": payload(audit.EXPECTED_REGISTRY),
        "session.key": b"AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA=\n",
    }


class AuditTests(unittest.TestCase):
    def test_a_config_readback_and_no_secret_value_printing(self):
        v = FakeVolume(data=valid_config())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            audit.validate_config(v)
        message = out.getvalue()
        self.assertIn("MODAL_A_CONFIG_READBACK_PASS=YES", message)
        self.assertIn("MODAL_A_SESSION_KEY_FORMAT_PASS=YES", message)
        for private in ("password_hash", "admin_secret_hash", "AAECAwQF", "AQIDBAUG"):
            self.assertNotIn(private, message)
        self.assertEqual(v.writes, 0)

    def test_missing_marker_and_partial_config_fail_closed(self):
        for case in ("missing", "invalid", "additional"):
            with self.subTest(case=case):
                data = valid_config()
                if case == "missing":
                    del data["bootstrap.ready"]
                if case == "invalid":
                    data["bootstrap.ready"] = b"not-ready"
                if case == "additional":
                    data["old.json"] = b"should-block"
                with self.assertRaises(RuntimeError):
                    audit.validate_config(FakeVolume(data=data))

    def test_login_admin_hashes_must_be_structurally_valid(self):
        data = valid_config()
        auth = json.loads(data["auth.json"])
        auth["password_hash"] = "not-a-pbkdf2-hash"
        data["auth.json"] = json.dumps(auth).encode()
        with self.assertRaisesRegex(RuntimeError, "login hash"):
            audit.validate_config(FakeVolume(data=data))

    def test_model_presence_checks_sizes_not_bytes(self):
        v = FakeVolume(file_sizes=dict(audit.EXPECTED_FILES, **{
            "adetailer/face_yolov9c.pt": 50,
            "adetailer/hand_yolov9c.pt": 50,
        }))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            audit.inspect_models(v)
        self.assertIn("MODAL_A_FIVE_MODEL_SIZES_PASS=YES; SHA256_RECHECK=NO", out.getvalue())
        self.assertIn("A_ADETAILER_FACE_PRESENT=YES", out.getvalue())
        self.assertEqual(v.reads, [])
        self.assertEqual(v.writes, 0)

    def test_wrong_model_size_rejected(self):
        sizes = audit.EXPECTED_FILES.copy()
        sizes["juggernautXL_ragnarokBy.safetensors"] -= 1
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            audit.inspect_models(FakeVolume(file_sizes=sizes))

    def test_a_profile_and_owner_guards(self):
        volumes = [
            {"name": "juggernaut-models", "created_by": audit.WORKSPACE},
            {"name": "aperture-config", "created_by": audit.WORKSPACE},
        ]
        calls = []
        def fake_json(*args):
            calls.append(args)
            if args[0] == "volume":
                return volumes
            if args[0] == "app":
                return []
            raise AssertionError("Unexpected command")
        with patch.object(audit, "cli_json", side_effect=fake_json), \
             patch.object(audit.subprocess, "check_output", return_value="account-a\n"), \
             patch.dict(os.environ, {"MODAL_PROFILE": "account-a"}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                audit.check_identity()
            self.assertIn("MODAL_A_READONLY_IDENTITY_PASS=YES", out.getvalue())
        self.assertEqual([x[0] for x in calls], ["volume", "app"])
        volumes[0]["created_by"] = "other-account"
        with patch.object(audit, "cli_json", side_effect=fake_json), \
             patch.object(audit.subprocess, "check_output", return_value="account-a\n"), \
             patch.dict(os.environ, {"MODAL_PROFILE": "account-a"}):
            with self.assertRaisesRegex(RuntimeError, "ownership"):
                audit.check_identity()
        with patch.dict(os.environ, {"MODAL_PROFILE": "account-b"}):
            with self.assertRaisesRegex(RuntimeError, "profile environment"):
                audit.check_identity()

    def test_only_secret_names_accessed(self):
        calls = []
        def fake_json(*args):
            calls.append(args)
            return [{"name": "gemini-api-key"}, {"name": "civitai"}]
        out = io.StringIO()
        with patch.object(audit, "cli_json", side_effect=fake_json):
            with contextlib.redirect_stdout(out):
                audit.check_secret_names()
        self.assertIn("MODAL_A_GEMINI_SECRET_PRESENT=YES", out.getvalue())
        self.assertIn("MODAL_A_CIVITAI_SECRET_PRESENT=YES", out.getvalue())
        self.assertEqual(calls, [("secret", "list", "--env", "main", "--json")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
