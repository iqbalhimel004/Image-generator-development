"""Offline contract tests for the actual A bootstrap logic (no Modal account)."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class FakeVolume:
    def __init__(self):
        self.commits = 0

    def commit(self):
        self.commits += 1


def load_bootstrap(fake_volume):
    """Replace Modal SDK at import time; preserve the real initialize body."""
    fake_modal = types.ModuleType("modal")

    class FakeApp:
        def __init__(self, name):
            self.name = name

        def function(self, **kwargs):
            return lambda fn: fn

        def local_entrypoint(self):
            return lambda fn: fn

    class FakeImage:
        @staticmethod
        def debian_slim(**kwargs):
            return object()

    class FakeVolumeAPI:
        @staticmethod
        def from_name(*args, **kwargs):
            assert args == ("aperture-config",)
            assert kwargs == {"environment_name": "main", "create_if_missing": True}
            return fake_volume

    class FakeSecret:
        @staticmethod
        def from_local_environ(names):
            assert names == ["MODAL_A_WEB_PASSWORD", "MODAL_A_ADMIN_SECRET"]
            return object()

    fake_modal.App = FakeApp
    fake_modal.Image = FakeImage
    fake_modal.Volume = FakeVolumeAPI
    fake_modal.Secret = FakeSecret
    path = Path(__file__).resolve().parent / "modal_a_bootstrap_config.py"
    spec = importlib.util.spec_from_file_location("offline_a_bootstrap", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"modal": fake_modal}):
        spec.loader.exec_module(module)
    return module


class ModalABootstrapTests(unittest.TestCase):
    WEB = "OfflineTest_WebPass_2026_A"
    ADMIN = "OfflineTest_AdminSecret_2026_B"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="a_bootstrap_test_")
        self.addCleanup(self.temp.cleanup)
        self.volume = FakeVolume()
        self.module = load_bootstrap(self.volume)
        self.module.CONFIG_DIR = Path(self.temp.name) / "config"
        self.module.CONFIG_DIR.mkdir()

    def invoke(self, web=None, admin=None):
        with patch.dict(os.environ, {
            "MODAL_A_WEB_PASSWORD": web if web is not None else self.WEB,
            "MODAL_A_ADMIN_SECRET": admin if admin is not None else self.ADMIN,
        }):
            self.module.initialize()

    def test_success_creates_only_expected_files_and_no_plaintext(self):
        self.invoke()
        d = self.module.CONFIG_DIR
        self.assertEqual(self.volume.commits, 1)
        self.assertEqual({f.name for f in d.iterdir()}, set(self.module.FILES))
        self.assertEqual((d / "bootstrap.ready").read_bytes(), self.module.READY_MARKER)
        auth = json.loads((d / "auth.json").read_text())
        admin = json.loads((d / "admin.json").read_text())
        registry = json.loads((d / "models.json").read_text())
        self.assertEqual(auth["username"], "aperture-a")
        self.assertTrue(self.module.verify_password(self.WEB, auth["password_hash"]))
        self.assertFalse(self.module.verify_password("wrong", auth["password_hash"]))
        self.assertTrue(self.module.verify_password(self.ADMIN, admin["admin_secret_hash"]))
        self.assertFalse(self.module.verify_password("wrong", admin["admin_secret_hash"]))
        self.assertEqual(registry, self.module.EXPECTED_REGISTRY)
        self.assertGreaterEqual(len((d / "session.key").read_bytes().strip()), 32)
        for path in d.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            data = path.read_bytes()
            self.assertNotIn(self.WEB.encode(), data)
            self.assertNotIn(self.ADMIN.encode(), data)

    def test_modal_symlinked_mount_is_accepted(self):
        root = self.module.CONFIG_DIR
        actual = Path(self.temp.name) / "volume_mount"
        actual.mkdir()
        root.rmdir()
        root.symlink_to(actual, target_is_directory=True)
        self.invoke()
        self.assertEqual(self.volume.commits, 1)
        self.assertEqual((actual / "bootstrap.ready").read_bytes(), self.module.READY_MARKER)

    def test_unknown_root_file_blocks_any_write(self):
        (self.module.CONFIG_DIR / "unrelated.txt").write_text("keep")
        with self.assertRaisesRegex(RuntimeError, "already initialized"):
            self.invoke()
        self.assertEqual(self.volume.commits, 0)
        self.assertEqual((self.module.CONFIG_DIR / "unrelated.txt").read_text(), "keep")

    def test_duplicate_initialization_refuses_to_write(self):
        self.invoke()
        snapshot = {p.name: p.read_bytes() for p in self.module.CONFIG_DIR.iterdir()}
        with self.assertRaisesRegex(RuntimeError, "already initialized"):
            self.invoke()
        self.assertEqual(self.volume.commits, 1)
        self.assertEqual(snapshot, {p.name: p.read_bytes() for p in self.module.CONFIG_DIR.iterdir()})

    def test_partial_configuration_never_gets_marker(self):
        self.module.CONFIG_DIR.mkdir()
        (self.module.CONFIG_DIR / "auth.json").write_text("partial")
        with self.assertRaisesRegex(RuntimeError, "already initialized"):
            self.invoke()
        self.assertFalse((self.module.CONFIG_DIR / "bootstrap.ready").exists())
        self.assertEqual(self.volume.commits, 0)

    def test_invalid_credentials_never_create_config(self):
        invalid = [
            ("short", self.ADMIN),
            (self.WEB, "short"),
            (self.WEB, self.WEB),
            ("contains:colon_but_long_enough", self.ADMIN),
            (" leading_space_test_2026", self.ADMIN),
            ("nonascii_test_á____2026", self.ADMIN),
        ]
        for web, admin in invalid:
            with self.subTest(web=web[:4], admin=admin[:4]):
                with self.assertRaises(RuntimeError):
                    self.invoke(web, admin)
                self.assertEqual(list(self.module.CONFIG_DIR.iterdir()), [])
                self.assertEqual(self.volume.commits, 0)

    def test_hash_verification_rejects_malformed_values(self):
        for value in ["", "x", "pbkdf2_sha256$bad$salt$hash",
                      "pbkdf2_sha256$0$salt$hash", "bcrypt$1$salt$hash"]:
            with self.subTest(value=value[:8]):
                self.assertFalse(self.module.verify_password("anything", value))


if __name__ == "__main__":
    unittest.main(verbosity=2)
