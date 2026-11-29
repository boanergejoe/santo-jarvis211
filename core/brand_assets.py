"""core/brand_assets.py — one identity, generated for every platform.

The design master is ``assets/branding/santo.svg``. Pillow does not render SVG,
so the same geometry (108-unit arc-reactor viewport, bolt, arcs and palette) is
mirrored here in plain arithmetic. No new dependency, no Qt, no network: every
target is a deterministic local raster generated from these functions.

Run ``python -m core.brand_assets`` to regenerate the shipped assets. Tests call
``generate_all`` with a temporary root so they never rewrite the repository.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MASTER_SVG = REPO_ROOT / "assets" / "branding" / "santo.svg"

DARK = "#07090F"
CYAN = "#22D3EE"
CYAN_DIM = "#0E7490"
CYAN_DEEP = "#075985"
CYAN_LIGHT = "#67E8F9"
WHITE = "#A5F3FC"

# The three bolt layers match the Android adaptive vector exactly.
BOLT_SHADOW = [(65, 30), (39, 67), (54, 67), (49, 83), (76, 42), (60, 42)]
BOLT_BODY = [(62, 27), (36, 64), (51, 64), (46, 80), (73, 39), (57, 39)]
BOLT_LIGHT = [(59, 34), (42, 61), (54, 61), (50, 72), (67, 44), (55, 44)]

_ARC_TOP = [((27, 39), (33, 29), (44, 24), (55, 24)),
            ((55, 24), (66, 24), (76, 29), (82, 38))]
_ARC_BOTTOM = [((81, 70), (75, 80), (64, 86), (52, 85)),
               ((52, 85), (41, 84), (31, 79), (26, 70))]

MIPMAPS = {"mdpi": 48, "hdpi": 72, "xhdpi": 96,
           "xxhdpi": 144, "xxxhdpi": 192}


def _cubic(p0, p1, p2, p3, steps=40):
    """Sample one cubic Bezier in the 108-unit identity viewport."""
    out = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        out.append((
            u ** 3 * p0[0] + 3 * u * u * t * p1[0]
            + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1]
            + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
        ))
    return out


def render(size: int, *, maskable: bool = False):
    """Return a freshly drawn RGBA Pillow image at ``size`` pixels square."""
    from PIL import Image, ImageDraw

    size = int(size)
    if size < 16:
        raise ValueError("brand assets must be at least 16px")
    factor = 4 if size <= 512 else 3
    s = size * factor
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if maskable:
        # Full-bleed dark field: a launcher mask may crop up to 20% of the
        # canvas, so the bolt lives inside the safe zone with generous air.
        d.rectangle([0, 0, s, s], fill=DARK)

        def point(p):
            return (s / 2 + (p[0] - 54) / 108 * s * 0.56,
                    s / 2 + (p[1] - 54) / 108 * s * 0.56)
    else:
        radius = s * 0.48
        d.ellipse([s / 2 - radius, s / 2 - radius,
                   s / 2 + radius, s / 2 + radius], fill=DARK)
        ring = max(2, int(s * 0.017))
        d.ellipse([s / 2 - radius, s / 2 - radius,
                   s / 2 + radius, s / 2 + radius],
                  outline=CYAN, width=ring)
        inner = radius * 0.72
        d.ellipse([s / 2 - inner, s / 2 - inner,
                   s / 2 + inner, s / 2 + inner],
                  outline=(14, 116, 144, 120), width=max(1, ring // 2))
        arc_width = max(2, int(s * 0.018))
        for segments in (_ARC_TOP, _ARC_BOTTOM):
            for p0, p1, p2, p3 in segments:
                pts = [(x / 108 * s, y / 108 * s)
                       for x, y in _cubic(p0, p1, p2, p3)]
                d.line(pts, fill=CYAN_DIM if segments is _ARC_TOP else CYAN_LIGHT,
                       width=arc_width, joint="curve")

        def point(p):
            return (p[0] / 108 * s, p[1] / 108 * s)

    for points, color in ((BOLT_SHADOW, CYAN_DEEP), (BOLT_BODY, CYAN),
                          (BOLT_LIGHT, WHITE)):
        d.polygon([point(p) for p in points], fill=color)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def asset_paths(root: Path | str) -> dict[str, Path]:
    """Every shipped target, keyed by a stable name."""
    root = Path(root)
    paths = {
        "master_png_1024": root / "assets" / "branding" / "santo-1024.png",
        "master_png_512": root / "assets" / "branding" / "santo-512.png",
        "pwa_192": root / "mobile" / "icon-192.png",
        "pwa_512": root / "mobile" / "icon-512.png",
        "pwa_180": root / "mobile" / "icon-180.png",
        "maskable_192": root / "mobile" / "icon-maskable-192.png",
        "maskable_512": root / "mobile" / "icon-maskable-512.png",
        "pwa_svg": root / "mobile" / "santo.svg",
        "desktop_ico": root / "config" / "santo.ico",
        "desktop_icns": root / "config" / "santo.icns",
        "desktop_png": root / "config" / "santo.png",
    }
    res = root / "android" / "app" / "src" / "main" / "res"
    for density, size in MIPMAPS.items():
        paths[f"android_{density}"] = res / f"mipmap-{density}" / "ic_launcher.png"
        paths[f"android_{density}_round"] = (res / f"mipmap-{density}"
                                             / "ic_launcher_round.png")
    return paths


def generate_all(root: Path | str = REPO_ROOT) -> dict[str, Path]:
    """Write every asset into ``root`` and return the paths actually written."""
    paths = asset_paths(root)
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)

    render(1024).save(paths["master_png_1024"], format="PNG")
    render(512).save(paths["master_png_512"], format="PNG")
    render(192).save(paths["pwa_192"], format="PNG")
    render(512).save(paths["pwa_512"], format="PNG")
    render(180).save(paths["pwa_180"], format="PNG")
    render(192, maskable=True).save(paths["maskable_192"], format="PNG")
    render(512, maskable=True).save(paths["maskable_512"], format="PNG")

    if MASTER_SVG.is_file():
        paths["pwa_svg"].write_bytes(MASTER_SVG.read_bytes())

    render(256).save(paths["desktop_ico"], format="ICO",
                     sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                            (64, 64), (128, 128), (256, 256)])
    render(512).save(paths["desktop_icns"], format="ICNS")
    render(256).save(paths["desktop_png"], format="PNG")

    for density, size in MIPMAPS.items():
        icon = render(size)
        icon.save(paths[f"android_{density}"], format="PNG")
        icon.save(paths[f"android_{density}_round"], format="PNG")
    return paths


def missing(root: Path | str = REPO_ROOT) -> list[str]:
    """Relative names of assets a complete clone should contain."""
    root = Path(root)
    return [str(path.relative_to(root)) for path in asset_paths(root).values()
            if not path.is_file() or path.stat().st_size < 64]


if __name__ == "__main__":
    written = generate_all()
    print(f"Generated {len(written)} brand assets from {MASTER_SVG.name}")
    for key, path in written.items():
        print(f"  {key}: {path.relative_to(REPO_ROOT)}")
