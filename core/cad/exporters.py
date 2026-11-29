"""core/cad.exporters — local STL, STEP, 3MF and SVG writers.

These writers use only the standard library. STEP is a faceted AP203-style
B-rep for the meshes generated here; it is deliberately not advertised as a
full OpenCascade/Build123D NURBS exchange file.
"""
from __future__ import annotations

import math
import struct
import time
import zipfile
from html import escape
from pathlib import Path
from typing import Iterable

from .mesh import Mesh, assembly_bounds

_FORMATS = ("stl", "step", "3mf", "svg")


def _prepare(path: Path, overwrite: bool) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    return path


def export_stl(parts: Iterable[Mesh], path: Path, *, overwrite: bool = False) -> Path:
    path = _prepare(path, overwrite)
    triangles = []
    for part in parts:
        for a, b, c in part.triangles:
            va, vb, vc = part.vertices[a], part.vertices[b], part.vertices[c]
            u = [vb[i] - va[i] for i in range(3)]
            v = [vc[i] - va[i] for i in range(3)]
            normal = (u[1] * v[2] - u[2] * v[1],
                      u[2] * v[0] - u[0] * v[2],
                      u[0] * v[1] - u[1] * v[0])
            length = math.sqrt(sum(n * n for n in normal)) or 1.0
            triangles.append((tuple(n / length for n in normal), va, vb, vc))
    header = f"S.A.N.T.O. Project Lab — {len(triangles)} triangles".encode("ascii", "replace")
    with path.open("wb") as handle:
        handle.write(header[:80].ljust(80, b" "))
        handle.write(struct.pack("<I", len(triangles)))
        for normal, va, vb, vc in triangles:
            handle.write(struct.pack("<12fH", *normal, *va, *vb, *vc, 0))
    return path


def export_3mf(parts: Iterable[Mesh], path: Path, *, overwrite: bool = False) -> Path:
    path = _prepare(path, overwrite)
    objects = []
    items = []
    for object_id, part in enumerate(parts, start=1):
        vertices = "\n".join(
            f'<vertex x="{v[0]:.6f}" y="{v[1]:.6f}" z="{v[2]:.6f}"/>'
            for v in part.vertices)
        triangles = "\n".join(
            f'<triangle v1="{t[0]}" v2="{t[1]}" v3="{t[2]}"/>'
            for t in part.triangles)
        objects.append(
            f'<object id="{object_id}" name="{escape(part.name, quote=True)}" '
            f'type="model">\n<mesh>\n<vertices>\n{vertices}\n</vertices>\n'
            f'<triangles>\n{triangles}\n</triangles>\n</mesh>\n</object>')
        items.append(f'<item objectid="{object_id}"/>')
    # Join outside the f-strings: a backslash inside an f-string expression is
    # only legal from Python 3.12, and this app still supports 3.11.
    resources = "\n".join(objects)
    build = "\n".join(items)
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        f'<resources>\n{resources}\n</resources>\n'
        f'<build>\n{build}\n</build>\n</model>\n')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '</Types>\n')
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n')
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", model)
    return path


def export_svg(parts: Iterable[Mesh], path: Path, *, view: str = "top",
               width: int = 900, height: int = 650,
               overwrite: bool = False) -> Path:
    path = _prepare(path, overwrite)
    parts = list(parts)
    axis = (0, 1) if view in ("top", "plan") else ((0, 2) if view in ("side", "front") else (0, 1))
    lo, hi = assembly_bounds(parts)
    span_x = max(hi[axis[0]] - lo[axis[0]], 1e-6)
    span_y = max(hi[axis[1]] - lo[axis[1]], 1e-6)
    margin = 48
    scale = min((width - 2 * margin) / span_x, (height - 2 * margin) / span_y)

    def project(v):
        x = margin + (v[axis[0]] - lo[axis[0]]) * scale
        y = height - margin - (v[axis[1]] - lo[axis[1]]) * scale
        return (round(x, 2), round(y, 2))

    lines = []
    for part in parts:
        seen = set()
        for a, b, c in part.triangles:
            for i, j in ((a, b), (b, c), (c, a)):
                p, q = project(part.vertices[i]), project(part.vertices[j])
                if p == q:
                    continue
                key = tuple(sorted((p, q)))
                if key in seen:
                    continue
                seen.add(key)
                lines.append(
                    f'<line x1="{p[0]}" y1="{p[1]}" x2="{q[0]}" y2="{q[1]}" '
                    f'stroke="{escape(part.color or "#22D3EE", quote=True)}" '
                    f'stroke-width="0.55" stroke-opacity="0.62"/>')
    title = escape("S.A.N.T.O. Project Lab — technical projection", quote=True)
    size = escape(f"{hi[0]-lo[0]:.1f} × {hi[1]-lo[1]:.1f} × {hi[2]-lo[2]:.1f} mm", quote=True)
    # Joined here rather than inside an f-string expression for Python 3.11.
    body = "\n".join(lines)
    document = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'<rect width="100%" height="100%" fill="#07090F"/>\n'
        f'<text x="20" y="30" fill="#22D3EE" font-family="monospace" font-size="16">{title}</text>\n'
        f'<text x="20" y="{height-14}" fill="#94A3B8" font-family="monospace" '
        f'font-size="12">view={escape(view, quote=True)} bounds={size}</text>\n'
        f'{body}\n</svg>\n')
    path.write_text(document, encoding="utf-8")
    return path


class _StepWriter:
    def __init__(self):
        self.lines: list[str] = []
        self._next = 1

    def add(self, text: str) -> int:
        ident = self._next
        self._next += 1
        self.lines.append(f"#{ident}={text};")
        return ident

    @staticmethod
    def ref(ident: int) -> str:
        return f"#{ident}"

    @staticmethod
    def text(value: str) -> str:
        return "'" + str(value).replace("'", "''").replace("\n", " ") + "'"

    @staticmethod
    def numbers(values: Iterable[float]) -> str:
        return "(" + ",".join(f"{float(v):.8g}" for v in values) + ")"

    def ref_many(self, ids: list[int]) -> str:
        return "(" + ",".join(self.ref(i) for i in ids) + ")"


def _direction(w: _StepWriter, values: tuple[float, float, float]) -> int:
    return w.add(f"DIRECTION('',{w.numbers(values)})")


def _axis_placement(w: _StepWriter, point_id: int, normal: tuple[float, float, float]) -> int:
    axis = _direction(w, normal)
    ref_values = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
    ref = _direction(w, ref_values)
    return w.add(f"AXIS2_PLACEMENT_3D('',{w.ref(point_id)},{w.ref(axis)},{w.ref(ref)})")


def export_step(parts: Iterable[Mesh], path: Path, *, overwrite: bool = False) -> Path:
    path = _prepare(path, overwrite)
    w = _StepWriter()
    app = w.add(f"APPLICATION_CONTEXT({w.text('configuration controlled 3d designs')})")
    unit = w.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    uncertainty = w.add(
        f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),{w.ref(unit)},'','')")
    context = w.add("GEOMETRIC_REPRESENTATION_CONTEXT(3)")
    w.add(f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({w.ref(uncertainty)}))")
    product_context = w.add(f"PRODUCT_CONTEXT('',{w.ref(app)},'mechanical')")
    definition_context = w.add(
        f"PRODUCT_DEFINITION_CONTEXT({w.text('part definition')},{w.ref(app)},{w.text('design')})")
    origin_dir = _direction(w, (0.0, 0.0, 1.0))
    origin_ref = _direction(w, (1.0, 0.0, 0.0))
    origin_point = w.add("CARTESIAN_POINT('',(0.,0.,0.))")
    origin_axis = w.add(
        f"AXIS2_PLACEMENT_3D('',{w.ref(origin_point)},{w.ref(origin_dir)},{w.ref(origin_ref)})")

    for part in parts:
        key_to_id: dict[tuple[float, float, float], int] = {}
        for vertex in part.vertices:
            key = tuple(round(float(v), 5) for v in vertex)
            if key not in key_to_id:
                key_to_id[key] = w.add(f"CARTESIAN_POINT('',{w.numbers(key)})")
        edge_ids: dict[tuple[int, int], int] = {}
        for a, b, c in part.triangles:
            for i, j in ((a, b), (b, c), (c, a)):
                va = tuple(round(float(v), 5) for v in part.vertices[i])
                vb = tuple(round(float(v), 5) for v in part.vertices[j])
                id_a, id_b = key_to_id[va], key_to_id[vb]
                canonical = tuple(sorted((id_a, id_b)))
                if canonical in edge_ids:
                    continue
                delta = tuple(vb[k] - va[k] for k in range(3))
                length = math.sqrt(sum(v * v for v in delta)) or 1.0
                vector_dir = _direction(w, tuple(v / length for v in delta))
                vector = w.add(f"VECTOR('',{w.ref(vector_dir)},{length:.8g})")
                line = w.add(f"LINE('',{w.ref(id_a)},{w.ref(vector)})")
                edge_ids[canonical] = w.add(
                    f"EDGE_CURVE('',{w.ref(id_a)},{w.ref(id_b)},{w.ref(line)},.T.)")
        face_ids = []
        for a, b, c in part.triangles:
            va = tuple(round(float(v), 5) for v in part.vertices[a])
            vb = tuple(round(float(v), 5) for v in part.vertices[b])
            vc = tuple(round(float(v), 5) for v in part.vertices[c])
            u = [vb[i] - va[i] for i in range(3)]
            v = [vc[i] - va[i] for i in range(3)]
            normal = (u[1] * v[2] - u[2] * v[1],
                      u[2] * v[0] - u[0] * v[2],
                      u[0] * v[1] - u[1] * v[0])
            length = math.sqrt(sum(n * n for n in normal)) or 1.0
            normal = tuple(n / length for n in normal)
            point_id = key_to_id[va]
            oriented = []
            for i, j in ((a, b), (b, c), (c, a)):
                vi = tuple(round(float(v), 5) for v in part.vertices[i])
                vj = tuple(round(float(v), 5) for v in part.vertices[j])
                id_i, id_j = key_to_id[vi], key_to_id[vj]
                canonical = tuple(sorted((id_i, id_j)))
                edge = edge_ids[canonical]
                flag = ".T." if canonical == (id_i, id_j) else ".F."
                oriented.append(w.add(f"ORIENTED_EDGE('',*,*,{w.ref(edge)},{flag})"))
            loop = w.add(f"EDGE_LOOP('',{w.ref_many(oriented)})")
            bound = w.add(f"FACE_BOUND('',{w.ref(loop)})")
            plane = w.add(f"PLANE('',{w.ref(_axis_placement(w, point_id, normal))})")
            face_ids.append(w.add(
                f"ADVANCED_FACE('',{w.ref_many([bound])},{w.ref(plane)},.T.)"))
        shell = w.add(f"CLOSED_SHELL('',{w.ref_many(face_ids)})")
        solid = w.add(f"MANIFOLD_SOLID_BREP({w.text(part.name)},{w.ref(shell)})")
        rep = w.add(
            f"ADVANCED_BREP_SHAPE_REPRESENTATION('',"
            f"{w.ref_many([origin_axis, solid])},{w.ref(context)})")
        product = w.add(f"PRODUCT({w.text(part.name)},{w.text(part.name)},'',"
                        f"{w.ref_many([product_context])})")
        formation = w.add(f"PRODUCT_DEFINITION_FORMATION('','',{w.ref(product)})")
        definition = w.add(
            f"PRODUCT_DEFINITION('','',{w.ref(formation)},{w.ref(definition_context)})")
        shape = w.add(f"PRODUCT_DEFINITION_SHAPE('','',{w.ref(definition)})")
        w.add(f"SHAPE_DEFINITION_REPRESENTATION({w.ref(shape)},{w.ref(rep)})")

    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    header = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('Faceted model exported by S.A.N.T.O. Project Lab'),'2;1');",
        f"FILE_NAME({w.text(path.name)},{w.text(stamp)},('S.A.N.T.O'),('S.A.N.T.O'),"
        f"{w.text('Project Lab')},{w.text('Project Lab')},'');",
        "FILE_SCHEMA(('CONFIG_CONTROL_DESIGN'));",
        "ENDSEC;",
        "DATA;",
    ]
    path.write_text("\n".join(header + w.lines + ["ENDSEC;", "END-ISO-10303-21;", ""]),
                    encoding="ascii", errors="replace")
    return path


def export_all(parts: Iterable[Mesh], directory: Path, stem: str = "model",
               formats: Iterable[str] = _FORMATS, *, overwrite: bool = False) -> dict:
    """Write the requested formats and return only paths that were actually created."""
    parts = list(parts)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    out: dict[str, str] = {}
    for fmt in formats:
        fmt = str(fmt).strip().lower().lstrip(".")
        if fmt == "stp":
            fmt = "step"
        if fmt not in _FORMATS:
            raise ValueError(f"unsupported export format '{fmt}'")
        path = directory / f"{stem}.{fmt}"
        if fmt == "stl":
            export_stl(parts, path, overwrite=overwrite)
        elif fmt == "3mf":
            export_3mf(parts, path, overwrite=overwrite)
        elif fmt == "svg":
            export_svg(parts, path, overwrite=overwrite)
        else:
            export_step(parts, path, overwrite=overwrite)
        if path.exists() and path.stat().st_size > 0:
            out[fmt] = str(path)
        else:
            raise IOError(f"export did not create {path}")
    return out
