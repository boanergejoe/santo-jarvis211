"""core/cad.validation — honest local checks for generated triangle meshes.

These checks prove topology, bounds, volume and coarse AABB collisions for the
meshes this module generates. They do not prove manufacturability or substitute
for a CAD kernel, a slicer or a physical inspection.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Iterable

from .mesh import Mesh, assembly_bounds, bounds


def _key(v: tuple[float, float, float]) -> tuple[float, float, float]:
    return (round(float(v[0]), 5), round(float(v[1]), 5), round(float(v[2]), 5))


def validate_mesh(mesh: Mesh, *, min_feature: float = 0.2) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(mesh, Mesh):
        return {"ok": False, "errors": ["part is not a Mesh"], "warnings": []}
    if len(mesh.vertices) < 4 or len(mesh.triangles) < 4:
        errors.append("mesh has too few vertices or triangles")
    mapping: dict[tuple[float, float, float], int] = {}
    vertices: list[tuple[float, float, float]] = []
    remapped: list[tuple[int, int, int]] = []
    for vertex in mesh.vertices:
        key = _key(vertex)
        if key not in mapping:
            mapping[key] = len(vertices)
            vertices.append(key)
    for tri in mesh.triangles:
        if len(tri) != 3 or any(not isinstance(i, int) or i < 0 or i >= len(mesh.vertices)
                                for i in tri):
            errors.append("triangle has an invalid index")
            continue
        ids = tuple(mapping[_key(mesh.vertices[i])] for i in tri)
        if len(set(ids)) != 3:
            errors.append("triangle has repeated vertices")
            continue
        remapped.append(ids)
    undirected: Counter[tuple[int, int]] = Counter()
    directed: Counter[tuple[int, int]] = Counter()
    signed_volume = 0.0
    degenerate = 0
    for a, b, c in remapped:
        va, vb, vc = vertices[a], vertices[b], vertices[c]
        u = [vb[i] - va[i] for i in range(3)]
        v = [vc[i] - va[i] for i in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1],
                 u[2] * v[0] - u[0] * v[2],
                 u[0] * v[1] - u[1] * v[0])
        area2 = math.sqrt(sum(component * component for component in cross))
        if area2 < 1e-9:
            degenerate += 1
            continue
        signed_volume += (va[0] * cross[0] + va[1] * cross[1] + va[2] * cross[2]) / 6.0
        for x, y in ((a, b), (b, c), (c, a)):
            undirected[tuple(sorted((x, y)))] += 1
            directed[(x, y)] += 1
    if degenerate:
        errors.append(f"{degenerate} degenerate triangle(s)")
    open_edges = [edge for edge, count in undirected.items() if count != 2]
    if open_edges:
        errors.append(f"{len(open_edges)} non-manifold or open edge(s)")
    bad_winding = [edge for edge, count in directed.items()
                   if undirected[tuple(sorted(edge))] == 2
                   and directed[(edge[1], edge[0])] != 1]
    if bad_winding:
        errors.append(f"{len(bad_winding)} inconsistently wound edge(s)")
    volume = abs(signed_volume)
    if volume <= 1e-7:
        errors.append("mesh has no enclosed volume")
    lo, hi = bounds(mesh)
    size = [hi[i] - lo[i] for i in range(3)]
    if size and min(size) < float(min_feature):
        warnings.append(f"thin feature: smallest bound is {min(size):.3f} mm")
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "vertices": len(vertices),
        "triangles": len(remapped),
        "volume_mm3": round(volume, 4),
        "bounds_mm": [[round(v, 4) for v in lo], [round(v, 4) for v in hi]],
    }


def _overlap(a: tuple[tuple[float, float, float], tuple[float, float, float]],
             b: tuple[tuple[float, float, float], tuple[float, float, float]]) -> float:
    span = 1.0
    for i in range(3):
        span *= max(0.0, min(a[1][i], b[1][i]) - max(a[0][i], b[0][i]))
    return span


def validate_assembly(parts: Iterable[Mesh], *, min_feature: float = 0.2,
                      check_collisions: bool = True) -> dict:
    parts = list(parts)
    results = [validate_mesh(p, min_feature=min_feature) for p in parts]
    errors: list[str] = []
    warnings: list[str] = []
    for part, result in zip(parts, results):
        for error in result["errors"]:
            errors.append(f"{part.name}: {error}")
        for warning in result["warnings"]:
            warnings.append(f"{part.name}: {warning}")
    collisions: list[dict] = []
    if check_collisions:
        for i, left in enumerate(parts):
            for right in parts[i + 1:]:
                if left.allow_overlap or right.allow_overlap:
                    continue
                volume = _overlap(bounds(left), bounds(right))
                if volume > 1e-5:
                    collisions.append({"a": left.name, "b": right.name,
                                       "aabb_overlap_mm3": round(volume, 4)})
    lo, hi = assembly_bounds(parts)
    if lo == hi:
        warnings.append("assembly has no bounds")
    return {
        "ok": not errors,
        "production_ready": False,  # never claim this from an offline mesh check
        "errors": errors,
        "warnings": warnings,
        "parts": [{"name": p.name, **r} for p, r in zip(parts, results)],
        "collisions": collisions,
        "total_volume_mm3": round(sum(r["volume_mm3"] for r in results), 4),
        "bounds_mm": [[round(v, 4) for v in lo], [round(v, 4) for v in hi]],
    }


def bom(parts: Iterable[Mesh]) -> list[dict]:
    """A component list built only from facts the generator actually knows."""
    rows: list[dict] = []
    for part in parts:
        rows.append({
            "name": part.name,
            "quantity": part.quantity,
            "material": part.material,
            "source": part.source,
            "volume_mm3": validate_mesh(part)["volume_mm3"],
            "specification": part.metadata.get("specification")
                             or "confirm exact part number and ratings before purchase",
        })
    return rows
