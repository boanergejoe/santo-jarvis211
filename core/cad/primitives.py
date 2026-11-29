"""core/cad.primitives — deterministic parametric meshes with no CAD kernel.

The rectangular plate with circular holes uses a small marching-squares
constructor rather than a purchased/kernel boolean operation. The result is a
faceted approximation: adequate for a preview, a local check and an export, but
it is not a kernel-grade NURBS/CSG model. That limitation is stated in the
acceptance documentation.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

from .mesh import Mesh, transform

_EPS = 1e-9
Point2 = tuple[float, float]


def _clean_number(value: float) -> float:
    value = round(float(value), 8)
    return 0.0 if abs(value) < _EPS else value


def _signed_area(points: Sequence[Point2]) -> float:
    if len(points) < 3:
        return 0.0
    return 0.5 * sum(points[i][0] * points[(i + 1) % len(points)][1]
                     - points[(i + 1) % len(points)][0] * points[i][1]
                     for i in range(len(points)))


def _inside_triangle(p: Point2, a: Point2, b: Point2, c: Point2) -> bool:
    def sign(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
    d1, d2, d3 = sign(p, a, b), sign(p, b, c), sign(p, c, a)
    has_neg = d1 < -_EPS or d2 < -_EPS or d3 < -_EPS
    has_pos = d1 > _EPS or d2 > _EPS or d3 > _EPS
    return not (has_neg and has_pos)


def triangulate(points: Sequence[Point2]) -> list[tuple[int, int, int]]:
    """Ear-clip a simple polygon. Returned indices refer to the input list."""
    pts: list[Point2] = []
    source: list[int] = []
    for index, (x, y) in enumerate(points):
        p = (_clean_number(x), _clean_number(y))
        if not pts or math.dist(pts[-1], p) > _EPS:
            pts.append(p)
            source.append(index)
    if len(pts) > 2 and math.dist(pts[0], pts[-1]) <= _EPS:
        pts.pop()
        source.pop()
    if len(pts) < 3:
        return []
    if _signed_area(pts) < 0:
        order = list(reversed(range(len(pts))))
        pts = [pts[i] for i in order]
        source = [source[i] for i in order]
    indices = list(range(len(pts)))
    out: list[tuple[int, int, int]] = []

    def mapped(tri: tuple[int, int, int]) -> tuple[int, int, int]:
        return (source[tri[0]], source[tri[1]], source[tri[2]])

    guard = len(pts) * len(pts) + 8
    while len(indices) > 3 and guard > 0:
        guard -= 1
        ear = None
        for i in range(len(indices)):
            ia, ib, ic = indices[i - 1], indices[i], indices[(i + 1) % len(indices)]
            a, b, c = pts[ia], pts[ib], pts[ic]
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if cross <= _EPS:
                continue
            blocked = any(_inside_triangle(pts[j], a, b, c)
                          for j in indices if j not in (ia, ib, ic))
            if blocked:
                continue
            ear = (i, (ia, ib, ic))
            break
        if ear is None:
            break
        out.append(mapped(ear[1]))
        indices.pop(ear[0])
    if len(indices) == 3:
        out.append(mapped((indices[0], indices[1], indices[2])))
    elif len(source) >= 3:
        out = [(source[0], source[i], source[(i + 1) % len(source)])
               for i in range(1, len(source) - 1)]
    return out


def box(width: float, depth: float, height: float, *, name: str = "box",
        material: str = "unspecified", color: str = "#22D3EE",
        center_xy: bool = True) -> Mesh:
    w, d, h = float(width), float(depth), float(height)
    if min(w, d, h) <= 0:
        raise ValueError("box dimensions must be positive")
    ox = -w / 2 if center_xy else 0.0
    oy = -d / 2 if center_xy else 0.0
    verts = [
        (ox, oy, 0), (ox + w, oy, 0), (ox + w, oy + d, 0), (ox, oy + d, 0),
        (ox, oy, h), (ox + w, oy, h), (ox + w, oy + d, h), (ox, oy + d, h),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),        # bottom, -Z
        (4, 5, 6), (4, 6, 7),        # top, +Z
        (0, 1, 5), (0, 5, 4),        # front, -Y
        (1, 2, 6), (1, 6, 5),        # right, +X
        (2, 3, 7), (2, 7, 6),        # back, +Y
        (3, 0, 4), (3, 4, 7),        # left, -X
    ]
    return Mesh(name, verts, faces, material=material, color=color)


def cylinder(radius: float, height: float, *, segments: int = 24,
             name: str = "cylinder", material: str = "unspecified",
             color: str = "#7DD3FC") -> Mesh:
    r, h = float(radius), float(height)
    segments = max(8, min(96, int(segments)))
    if r <= 0 or h <= 0:
        raise ValueError("radius and height must be positive")
    verts: list[tuple[float, float, float]] = []
    for z in (0.0, h):
        for i in range(segments):
            angle = 2 * math.pi * i / segments
            verts.append((r * math.cos(angle), r * math.sin(angle), z))
    bottom_centre, top_centre = len(verts), len(verts) + 1
    verts += [(0.0, 0.0, 0.0), (0.0, 0.0, h)]
    tris: list[tuple[int, int, int]] = []
    for i in range(segments):
        j = (i + 1) % segments
        b0, b1, t0, t1 = i, j, segments + i, segments + j
        tris.append((b0, b1, t1))
        tris.append((b0, t1, t0))
        tris.append((bottom_centre, b1, b0))     # bottom cap, -Z
        tris.append((top_centre, t0, t1))        # top cap, +Z
    return Mesh(name, verts, tris, material=material, color=color)


def tube(outer_radius: float, inner_radius: float, height: float, *,
         segments: int = 24, name: str = "tube", material: str = "unspecified",
         color: str = "#7DD3FC") -> Mesh:
    ro, ri, h = float(outer_radius), float(inner_radius), float(height)
    segments = max(8, min(96, int(segments)))
    if not (ro > ri > 0) or h <= 0:
        raise ValueError("require outer radius > inner radius > 0 and height > 0")
    verts: list[tuple[float, float, float]] = []
    for z in (0.0, h):
        for radius in (ro, ri):
            for i in range(segments):
                a = 2 * math.pi * i / segments
                verts.append((radius * math.cos(a), radius * math.sin(a), z))
    tris: list[tuple[int, int, int]] = []
    step = segments * 2
    for i in range(segments):
        j = (i + 1) % segments
        bo, bi, to, ti = i, segments + i, step + i, step + segments + i
        bo2, bi2, to2, ti2 = j, segments + j, step + j, step + segments + j
        tris += [(bo, bo2, to2), (bo, to2, to)]              # outside
        tris += [(bi2, bi, ti), (bi2, ti, ti2)]              # inside
        tris += [(bo2, bo, bi), (bo2, bi, bi2)]              # bottom annulus
        tris += [(to, to2, ti2), (to, ti2, ti)]              # top annulus
    return Mesh(name, verts, tris, material=material, color=color)


def _field(x: float, y: float, width: float, depth: float,
           holes: Sequence[tuple[float, float, float]]) -> float:
    values = [x + width / 2, width / 2 - x, y + depth / 2, depth / 2 - y]
    values += [math.hypot(x - hx, y - hy) - r for hx, hy, r in holes]
    value = min(values)
    return _EPS if abs(value) < _EPS else value


def _cell_polygons(x0: float, y0: float, x1: float, y1: float,
                   width: float, depth: float,
                   holes: Sequence[tuple[float, float, float]]) -> list[list[Point2]]:
    f = [_field(x0, y0, width, depth, holes), _field(x1, y0, width, depth, holes),
         _field(x1, y1, width, depth, holes), _field(x0, y1, width, depth, holes)]
    def oriented(polys: list[list[Point2]]) -> list[list[Point2]]:
        for poly in polys:
            if _signed_area(poly) < 0:
                poly.reverse()
        return polys

    mask = sum((1 << i) for i, value in enumerate(f) if value > 0)
    if mask == 0:
        return []
    if mask == 15:
        return oriented([[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]])

    def interp(a: Point2, b: Point2, fa: float, fb: float) -> Point2:
        t = fa / (fa - fb) if abs(fa - fb) > _EPS else 0.5
        t = min(1.0, max(0.0, t))
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    c0, c1, c2, c3 = (x0, y0), (x1, y0), (x1, y1), (x0, y1)
    e0 = interp(c0, c1, f[0], f[1])
    e1 = interp(c1, c2, f[1], f[2])
    e2 = interp(c2, c3, f[2], f[3])
    e3 = interp(c3, c0, f[3], f[0])
    table = {
        1: [[c0, e0, e3]], 2: [[e0, c1, e1]], 3: [[c0, c1, e1, e3]],
        4: [[e1, c2, e2]], 6: [[e0, c1, c2, e2]], 7: [[c0, c1, c2, e2, e3]],
        8: [[e3, c3, e2]], 9: [[c0, e0, e2, c3]],
        11: [[c0, c1, e1, e2, c3]], 12: [[e1, c2, c3, e3]],
        13: [[c0, e0, e1, c2, c3, e3]], 14: [[e0, c1, c2, c3, e3]],
    }
    if mask in (5, 10):
        centre = _field((x0 + x1) / 2, (y0 + y1) / 2, width, depth, holes) > 0
        if mask == 5:
            return oriented([[c0, e0, e1, c2, e2, e3]] if centre
                            else [[c0, e0, e3], [c2, e1, e2]])
        return oriented([[e0, c1, e1, e2, c3, e3]] if centre
                        else [[e0, c1, e1], [e3, c3, e2]])
    return oriented(table.get(mask, []))


def plate(width: float, depth: float, thickness: float, holes: Iterable[tuple[float, float, float]] = (),
          *, grid: int = 24, name: str = "plate", material: str = "unspecified",
          color: str = "#22D3EE") -> Mesh:
    """Rectangular plate in XY, extruded from z=0 to z=thickness.

    ``holes`` is an iterable of ``(centre_x, centre_y, radius)`` in millimetres.
    """
    w, d, h = float(width), float(depth), float(thickness)
    if min(w, d, h) <= 0:
        raise ValueError("plate dimensions must be positive")
    hole_list = [(float(x), float(y), float(r)) for x, y, r in holes if float(r) > 0]
    steps = max(1, min(160, int(grid)))
    longest = max(w, d)
    nx = max(1, int(round(steps * w / longest)))
    ny = max(1, int(round(steps * d / longest)))
    dx, dy = w / nx, d / ny
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    edges: dict[tuple[str, str], tuple[int, int, int]] = {}

    def key(p: Point2) -> str:
        return f"{_clean_number(p[0])},{_clean_number(p[1])}"

    for iy in range(ny):
        for ix in range(nx):
            x0, x1 = -w / 2 + ix * dx, -w / 2 + (ix + 1) * dx
            y0, y1 = -d / 2 + iy * dy, -d / 2 + (iy + 1) * dy
            for poly in _cell_polygons(x0, y0, x1, y1, w, d, hole_list):
                faces = triangulate(poly)
                if not faces:
                    continue
                base = len(verts)
                verts += [(x, y, 0.0) for x, y in poly]
                verts += [(x, y, h) for x, y in poly]
                n = len(poly)
                for a, b, c in faces:
                    tris.append((base + n + a, base + n + b, base + n + c))
                    tris.append((base + c, base + b, base + a))
                for i, a in enumerate(poly):
                    b = poly[(i + 1) % n]
                    ka, kb = key(a), key(b)
                    if ka == kb:
                        continue
                    canonical = tuple(sorted((ka, kb)))
                    if canonical in edges:
                        edges.pop(canonical)
                    else:
                        edges[canonical] = (base + i, base + (i + 1) % n, 1)
    for a_idx, b_idx, _ in edges.values():
        ax, ay, _ = verts[a_idx]
        bx, by, _ = verts[b_idx]
        top_a, top_b = len(verts), len(verts) + 1
        verts += [(ax, ay, h), (bx, by, h)]
        tris += [(a_idx, b_idx, top_b), (a_idx, top_b, top_a)]
    return Mesh(name, verts, tris, material=material, color=color)


def bracket(width: float = 60, depth: float = 45, height: float = 30,
            thickness: float = 3, hole_radius: float = 2.0,
            *, name: str = "mounting_bracket", material: str = "PLA/PETG",
            grid: int = 24) -> list[Mesh]:
    """An L-shaped mounting bracket with four base holes and two upright holes."""
    w, d, ht, t = map(float, (width, depth, height, thickness))
    if min(w, d, ht, t) <= 0 or t >= min(w, d, ht) / 2:
        raise ValueError("bracket dimensions are inconsistent")
    r = max(0.5, min(float(hole_radius), t * 1.4))
    base_holes = [
        (-w / 2 + t + r + 1, -d / 2 + t + r + 1, r),
        (w / 2 - t - r - 1, -d / 2 + t + r + 1, r),
        (-w / 2 + t + r + 1, d / 2 - t - r - 1, r),
        (w / 2 - t - r - 1, d / 2 - t - r - 1, r),
    ]
    base = plate(w, d, t, base_holes, grid=grid, name=f"{name}_base",
                 material=material, color="#22D3EE")
    upright_holes = [(-w / 4, ht / 2, r + 0.5), (w / 4, ht / 2, r + 0.5)]
    upright = plate(w, ht, t, upright_holes, grid=grid,
                    name=f"{name}_upright", material=material, color="#38BDF8")
    upright = transform(upright, rotate=(-90, 0, 0),
                        translate=(0, d / 2 - t, t))
    return [base, upright]


def motor_propeller_assembly(spec: dict | None = None) -> list[Mesh]:
    """A small DC-motor + propeller + bracket assembly from explicit dimensions.

    Unknown manufacturer dimensions are not invented: the returned BOM metadata
    marks the motor and propeller as generic selections needing confirmation.
    """
    spec = dict(spec or {})
    motor_radius = float(spec.get("motor_radius") or 10)
    motor_height = float(spec.get("motor_height") or 25)
    shaft_radius = float(spec.get("shaft_radius") or 1.5)
    shaft_height = float(spec.get("shaft_height") or 12)
    hub_radius = float(spec.get("hub_radius") or 5)
    hub_height = float(spec.get("hub_height") or 6)
    blade_length = float(spec.get("blade_length") or 46)
    blade_width = float(spec.get("blade_width") or 8)
    blade_thickness = float(spec.get("blade_thickness") or 2)
    blade_count = max(2, min(6, int(spec.get("blade_count") or 2)))
    bracket_spec = {
        "width": float(spec.get("bracket_width") or 60),
        "depth": float(spec.get("bracket_depth") or 45),
        "height": float(spec.get("bracket_height") or 30),
        "thickness": float(spec.get("bracket_thickness") or 3),
        "hole_radius": float(spec.get("mount_hole_radius") or 2.0),
    }
    parts = bracket(**bracket_spec)
    motor = cylinder(motor_radius, motor_height, name="dc_motor_body",
                     material="generic DC motor — confirm part number",
                     color="#818CF8")
    motor = transform(motor, translate=(0, 0, bracket_spec["thickness"]))
    motor.allow_overlap = True
    parts.append(motor)
    shaft = cylinder(shaft_radius, shaft_height, segments=16, name="motor_shaft",
                     material="motor shaft — confirm diameter", color="#E2E8F0")
    shaft = transform(shaft, translate=(0, 0, bracket_spec["thickness"] + motor_height - 2))
    shaft.allow_overlap = True
    parts.append(shaft)
    hub = cylinder(hub_radius, hub_height, segments=20, name="propeller_hub",
                   material="generic propeller — confirm bore", color="#F472B6")
    hub = transform(hub, translate=(0, 0, bracket_spec["thickness"] + motor_height
                                    + shaft_height - 4))
    hub.allow_overlap = True
    parts.append(hub)
    blade_z = bracket_spec["thickness"] + motor_height + shaft_height - 3
    for i in range(blade_count):
        angle = 360.0 * i / blade_count + float(spec.get("blade_angle") or 12)
        blade = box(blade_length, blade_width, blade_thickness,
                    name=f"propeller_blade_{i + 1}",
                    material="generic propeller — confirm part number",
                    color="#F9A8D4")
        blade = transform(blade, rotate=(0, 0, 0),
                          translate=(hub_radius + blade_length / 2 - 1, 0, 0))
        blade = transform(blade, rotate=(float(spec.get("blade_pitch") or 8), 0, angle),
                          translate=(0, 0, blade_z))
        blade.allow_overlap = True
        parts.append(blade)
    return parts


def build(kind: str, spec: dict | None = None) -> list[Mesh]:
    """Dispatch a validated model request to a deterministic builder."""
    spec = dict(spec or {})
    kind = str(kind or "").strip().lower().replace("-", "_")
    if kind in ("motor_propeller", "motor_propeller_assembly", "propeller_assembly"):
        return motor_propeller_assembly(spec)
    if kind == "bracket":
        return bracket(**{k: v for k, v in spec.items() if k in (
            "width", "depth", "height", "thickness", "hole_radius", "grid")})
    if kind == "plate":
        holes = spec.get("holes") or []
        return [plate(float(spec.get("width") or 40), float(spec.get("depth") or 30),
                      float(spec.get("thickness") or 3),
                      [(float(h[0]), float(h[1]), float(h[2])) for h in holes],
                      grid=int(spec.get("grid") or 24), name=str(spec.get("name") or "plate"))]
    if kind == "box":
        return [box(float(spec.get("width") or 20), float(spec.get("depth") or 20),
                    float(spec.get("height") or 10), name=str(spec.get("name") or "box"))]
    if kind == "cylinder":
        return [cylinder(float(spec.get("radius") or 10), float(spec.get("height") or 20),
                         segments=int(spec.get("segments") or 24),
                         name=str(spec.get("name") or "cylinder"))]
    raise ValueError(f"unsupported model kind '{kind}'")
