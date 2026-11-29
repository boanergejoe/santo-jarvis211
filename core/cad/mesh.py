"""core/cad.mesh — the tiny triangle-mesh type used by Project Lab.

No CAD kernel is installed or bundled. A model is a list of indexed triangles
in millimetres; that is enough for local preview, validation and the four
requested export formats. Parts stay separate so assemblies, BOMs and version
comparisons are possible without a second scene graph.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Iterable

Vertex = tuple[float, float, float]
Triangle = tuple[int, int, int]


@dataclass
class Mesh:
    name: str
    vertices: list[Vertex]
    triangles: list[Triangle]
    material: str = "unspecified"
    color: str = "#22D3EE"
    quantity: int = 1
    source: str = "generated"
    allow_overlap: bool = False
    metadata: dict = field(default_factory=dict)

    def copy(self) -> "Mesh":
        return copy.deepcopy(self)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "vertices": [[round(float(v), 6) for v in xyz] for xyz in self.vertices],
            "triangles": [list(t) for t in self.triangles],
            "material": self.material,
            "color": self.color,
            "quantity": self.quantity,
            "source": self.source,
            "allow_overlap": self.allow_overlap,
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Mesh":
        data = data or {}
        return cls(
            name=str(data.get("name") or "part"),
            vertices=[tuple(float(c) for c in v) for v in data.get("vertices") or []],
            triangles=[tuple(int(i) for i in t) for t in data.get("triangles") or []],
            material=str(data.get("material") or "unspecified"),
            color=str(data.get("color") or "#22D3EE"),
            quantity=max(1, int(data.get("quantity") or 1)),
            source=str(data.get("source") or "generated"),
            allow_overlap=bool(data.get("allow_overlap")),
            metadata=copy.deepcopy(data.get("metadata") or {}),
        )


def _rotated(x: float, y: float, z: float, rx: float, ry: float, rz: float) -> Vertex:
    """Rotate in degrees, x then y then z. Angles are explicit, never inferred."""
    xr, yr, zr = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(xr), math.sin(xr)
    cy, sy = math.cos(yr), math.sin(yr)
    cz, sz = math.cos(zr), math.sin(zr)
    y1, z1 = y * cx - z * sx, y * sx + z * cx
    x2, z2 = x * cy + z1 * sy, -x * sy + z1 * cy
    x3, y3 = x2 * cz - y1 * sz, x2 * sz + y1 * cz
    return (x3, y3, z2)


def transform(mesh: Mesh, *, translate: Iterable[float] = (0, 0, 0),
              rotate: Iterable[float] = (0, 0, 0), scale: float = 1.0) -> Mesh:
    """Return a transformed copy. The input mesh is never mutated."""
    dx, dy, dz = (float(v) for v in translate)
    rx, ry, rz = (float(v) for v in rotate)
    factor = float(scale)
    out = mesh.copy()
    out.vertices = [
        tuple(float(c) * factor for c in _rotated(x, y, z, rx, ry, rz))
        for x, y, z in mesh.vertices
    ]
    out.vertices = [(x + dx, y + dy, z + dz) for x, y, z in out.vertices]
    return out


def bounds(mesh: Mesh) -> tuple[Vertex, Vertex]:
    if not mesh.vertices:
        return ((0, 0, 0), (0, 0, 0))
    return (
        tuple(min(v[i] for v in mesh.vertices) for i in range(3)),
        tuple(max(v[i] for v in mesh.vertices) for i in range(3)),
    )


def assembly_bounds(parts: Iterable[Mesh]) -> tuple[Vertex, Vertex]:
    parts = list(parts)
    if not parts:
        return ((0, 0, 0), (0, 0, 0))
    lows = [bounds(p)[0] for p in parts]
    highs = [bounds(p)[1] for p in parts]
    return (tuple(min(lo[i] for lo in lows) for i in range(3)),
            tuple(max(hi[i] for hi in highs) for i in range(3)))


def triangle_count(parts: Iterable[Mesh]) -> int:
    return sum(len(p.triangles) for p in parts)
