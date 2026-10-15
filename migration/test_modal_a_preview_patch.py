import importlib.util
import unittest
from pathlib import Path

source = Path(__file__).with_name("modal_a_preview_patch.py")
spec = importlib.util.spec_from_file_location("modal_a_preview_patch", source)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

STUB = '''
APP_NAME = "aperture-studio-modal-a"
def sample():
    download_paths.append("/tmp/a.png")
    gallery_media = image
                    _large_preview = (
                        max(out_width, out_height) > 1280
                        or (out_width * out_height) > 1500000
                    )
    if _large_preview:
        _preview.save(_preview_path, format="WEBP", quality=82, method=4)
        gallery_media = _preview_path
    another.save(path, format="WEBP")
'''

# Real generated source must be validated separately in CI. Here use the
# exact source fragment with valid Python indentation.
STUB = '''APP_NAME = "aperture-studio-modal-a"
def g(image, out_width, out_height, download_paths, _preview, _preview_path):
    download_paths.append("/tmp/a.png")
    gallery_media = image
    if True:
''' + '\n'.join(line[12:] for line in m.OLD.splitlines()) + '''
    if _large_preview:
        _preview.save(_preview_path, format="WEBP", quality=82, method=4)
        gallery_media = _preview_path
    _preview.save(_preview_path, format="WEBP")
'''


class Tests(unittest.TestCase):
    def test_exact_anchor_and_no_domain(self):
        patched = m.patch_source(STUB)
        self.assertEqual(patched.count(m.NEW), 1)
        self.assertIn('download_paths.append("/tmp/a.png")', patched)
        self.assertIn("gallery_media = _preview_path", patched)

    def test_reject_b_identity(self):
        with self.assertRaises(RuntimeError):
            m.patch_source(STUB.replace("aperture-studio-modal-a", "juggernaut-ragnarok-web"))

    def test_reject_repeated_patch(self):
        with self.assertRaises(RuntimeError):
            m.patch_source(m.patch_source(STUB))

    def test_reject_changed_anchor(self):
        with self.assertRaises(RuntimeError):
            m.patch_source(STUB.replace("1500000", "1000000"))

if __name__ == "__main__":
    unittest.main()
