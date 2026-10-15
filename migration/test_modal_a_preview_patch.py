"""Unit tests exercise the actual SHA-guarded generated A source."""
import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

patch = load("modal_a_preview_patch", HERE / "modal_a_preview_patch.py")
generator = load("modal_a_app_generator", HERE / "build_modal_a_app.py")


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = generator.make_source()

    def test_exact_anchor_and_original_png_retained(self):
        updated = patch.patch_source(self.src)
        self.assertEqual(updated.count(patch.NEW), 1)
        self.assertEqual(updated.count("gallery_media = _preview_path"), 1)
        self.assertIn("download_paths.append(", updated)
        self.assertIn("with open(_original_tmp, \"wb\") as _f:", updated)
        self.assertIn("format=\"WEBP\"", updated)

    def test_reject_b_identity(self):
        with self.assertRaises(RuntimeError):
            patch.patch_source(self.src.replace(
                'APP_NAME = "aperture-studio-modal-a"',
                'APP_NAME = "juggernaut-ragnarok-web"'))

    def test_reject_repeated_patch(self):
        with self.assertRaises(RuntimeError):
            patch.patch_source(patch.patch_source(self.src))

    def test_reject_changed_anchor(self):
        with self.assertRaises(RuntimeError):
            patch.patch_source(self.src.replace(patch.OLD, patch.OLD.replace("1500000", "1000000"), 1))


if __name__ == "__main__":
    unittest.main()
