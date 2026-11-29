"""Offline tests for the one S.A.N.T.O identity across every shell.

Run with the project interpreter:  .venv\\Scripts\\python.exe tests\\test_brand_assets.py

Generation is exercised into a temporary directory only — these tests never
rewrite the shipped artwork. Pillow is already a declared dependency.
"""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import brand_assets as brand                          # noqa: E402
import setup as installer                                       # noqa: E402


class BrandAssetTests(unittest.TestCase):
    def test_master_svg_is_the_shared_source(self):
        text = (ROOT / "assets" / "branding" / "santo.svg").read_text(encoding="utf-8")
        self.assertIn('viewBox="0 0 512 512"', text)
        self.assertIn("<circle", text)
        self.assertIn("<polygon", text)
        for color in (brand.DARK, brand.CYAN, brand.CYAN_DEEP, brand.WHITE):
            self.assertIn(color.lower(), text.lower())
        self.assertIn("core/brand_assets.py", text)  # the mirror is documented

    def test_generation_is_complete_deterministic_and_uses_the_same_mark(self):
        with tempfile.TemporaryDirectory(prefix="santo-brand-") as folder:
            root = Path(folder)
            paths = brand.generate_all(root)
            self.assertEqual(brand.missing(root), [])
            self.assertEqual(len(paths), 21)

            sizes = {
                "master_png_1024": 1024, "master_png_512": 512,
                "pwa_192": 192, "pwa_512": 512, "pwa_180": 180,
                "maskable_192": 192, "maskable_512": 512,
                "desktop_png": 256,
            }
            for key, size in sizes.items():
                with Image.open(paths[key]) as image:
                    self.assertEqual(image.size, (size, size), key)
                    self.assertEqual(image.mode, "RGBA", key)
            for density, size in brand.MIPMAPS.items():
                for key in (f"android_{density}", f"android_{density}_round"):
                    with Image.open(paths[key]) as image:
                        self.assertEqual(image.size, (size, size), key)

            self.assertEqual(paths["desktop_ico"].read_bytes()[:4], b"\x00\x00\x01\x00")
            self.assertEqual(paths["desktop_icns"].read_bytes()[:4], b"icns")
            self.assertEqual(paths["pwa_svg"].read_bytes(),
                             (ROOT / "assets" / "branding" / "santo.svg").read_bytes())

            with Image.open(paths["pwa_192"]) as image:
                self.assertEqual(image.convert("RGBA").getpixel((0, 0))[3], 0)
                center = image.convert("RGBA").getpixel((96, 96))
            with Image.open(paths["maskable_192"]) as image:
                self.assertEqual(image.convert("RGBA").getpixel((0, 0))[3], 255)
            self.assertGreater(center[1], center[0])  # cyan bolt, not a grey disc

            digest = hashlib.sha256(paths["pwa_512"].read_bytes()).hexdigest()
            brand.generate_all(root)
            self.assertEqual(hashlib.sha256(
                paths["pwa_512"].read_bytes()).hexdigest(), digest)

    def test_shipped_assets_are_the_generated_ones(self):
        self.assertEqual(brand.missing(ROOT), [])
        with tempfile.TemporaryDirectory(prefix="santo-brand-check-") as folder:
            generated = brand.generate_all(Path(folder))["pwa_512"]
            shipped = ROOT / "mobile" / "icon-512.png"
            # Compare decoded pixels, not PNG bytes: Pillow/zlib versions may
            # encode the identical image to different but equally valid bytes.
            with Image.open(shipped) as original, Image.open(generated) as rebuilt:
                self.assertEqual(original.size, rebuilt.size)
                self.assertEqual(original.mode, rebuilt.mode)
                self.assertEqual(original.tobytes(), rebuilt.tobytes())

    def test_manifest_service_worker_and_pages_agree(self):
        manifest = json.loads((ROOT / "mobile" / "manifest.webmanifest").read_text(
            encoding="utf-8"))
        sources = {icon["src"] for icon in manifest["icons"]}
        for src in ("/icon-192.png", "/icon-512.png", "/icon-180.png",
                    "/santo.svg", "/icon-maskable-192.png",
                    "/icon-maskable-512.png"):
            self.assertIn(src, sources)
        self.assertTrue(any(icon.get("purpose") == "maskable"
                            for icon in manifest["icons"]))
        self.assertEqual(manifest["theme_color"].lower(), brand.DARK.lower())

        worker = (ROOT / "mobile" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("santo-shell-v12", worker)
        for src in ("/icon-180.png", "/santo.svg"):
            self.assertIn(f"'{src}'", worker)
        for page in ("index.html", "login.html"):
            html = (ROOT / "mobile" / page).read_text(encoding="utf-8")
            self.assertIn('rel="apple-touch-icon" href="/icon-180.png"', html)
            self.assertIn('type="image/svg+xml" href="/santo.svg"', html)
            self.assertIn(f'content="{brand.DARK.lower()}"', html)

        server = (ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"icon-180.png"', server)
        self.assertIn('"/santo.svg"', server)
        self.assertIn('"image/svg+xml"', server)

    def test_desktop_android_and_setup_use_the_shared_set(self):
        window = (ROOT / "gui" / "window.py").read_text(encoding="utf-8")
        self.assertIn('"config" / "santo.ico"', window)
        self.assertIn('"config" / "santo.icns"', window)
        self.assertIn('"config" / "santo.png"', window)

        gradle = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
        self.assertIn("include 'icon-180.png'", gradle)

        res = ROOT / "android" / "app" / "src" / "main" / "res"
        fg = (res / "drawable" / "ic_launcher_foreground.xml").read_text(encoding="utf-8")
        bg = (res / "drawable" / "ic_launcher_background.xml").read_text(encoding="utf-8")
        adaptive = (res / "mipmap-anydpi-v26" / "ic_launcher.xml").read_text(encoding="utf-8")
        self.assertIn("#22D3EE", fg.upper())
        self.assertIn("@color/ic_launcher_background", bg)
        self.assertIn("@drawable/ic_launcher_foreground", adaptive)
        self.assertIn("@color/ic_launcher_background", adaptive)

        setup = (ROOT / "setup.py").read_text(encoding="utf-8")
        self.assertIn("--generate-assets", setup)
        self.assertIn("brand_assets.missing", setup)

        stream = io.StringIO()
        with redirect_stdout(stream):
            installer._check_assets()
        self.assertNotIn("Brand assets are missing", stream.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
