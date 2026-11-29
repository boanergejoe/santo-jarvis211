"""core.cad — dependency-free parametric modelling for Project Lab.

Public surface used by tools, tests and the engineering panel:

    build(kind, spec) -> list[Mesh]
    validate_assembly(parts) -> dict
    bom(parts) -> list[dict]
    export_all(parts, directory, stem, formats) -> dict
"""
from .mesh import Mesh, assembly_bounds, bounds, transform, triangle_count
from .primitives import box, bracket, build, cylinder, motor_propeller_assembly, plate, tube
from .validation import bom, validate_assembly, validate_mesh
from .exporters import export_3mf, export_all, export_step, export_stl, export_svg

__all__ = [
    "Mesh", "bounds", "assembly_bounds", "transform", "triangle_count",
    "box", "bracket", "build", "cylinder", "motor_propeller_assembly", "plate", "tube",
    "validate_mesh", "validate_assembly", "bom",
    "export_stl", "export_step", "export_3mf", "export_svg", "export_all",
]
